"""Seguimiento: ALERTA (candidato) y ENTRADA (confirmada). Resultados a 1h/4h/24h, SL/TP/BE y resumen."""
import json
import logging
import os
import time
from typing import Any, Dict, List

import telegram_notifier as tg
from config import MAX_HOLD_HOURS, SUMMARY_INTERVAL_HOURS, TRACKER_FILE

logger = logging.getLogger(__name__)
HORIZONS = {"1h": 3600, "4h": 14400, "24h": 86400}
KINDS = ("ALERTA", "ENTRADA")
FINAL = ("SL", "TP2", "BE")

_signals: List[Dict[str, Any]] = []
_stats: Dict[str, Dict[str, List[float]]] = {k: {h: [] for h in HORIZONS} for k in KINDS}
_bands: Dict[str, Dict[str, List[float]]] = {}
_counters: Dict[str, int] = {}
_last_summary = time.time()


def _save() -> None:
    try:
        with open(TRACKER_FILE, "w") as f:
            json.dump({"signals": _signals, "stats": _stats, "bands": _bands,
                       "counters": _counters, "last_summary": _last_summary}, f)
    except Exception as e:
        logger.debug(f"No se pudo guardar tracker: {e}")


def load() -> None:
    global _signals, _stats, _bands, _counters, _last_summary
    try:
        if os.path.exists(TRACKER_FILE):
            with open(TRACKER_FILE) as f:
                d = json.load(f)
            _signals = d.get("signals", [])
            st = d.get("stats", {})
            _stats = {k: {h: st.get(k, {}).get(h, []) for h in HORIZONS} for k in KINDS}
            _bands = d.get("bands", {})
            _counters = d.get("counters", {})
            _last_summary = d.get("last_summary", time.time())
            logger.info(f"Tracker restaurado: {len(_signals)} señales activas")
    except Exception as e:
        logger.debug(f"No se pudo cargar tracker: {e}")


def count(key: str) -> None:
    _counters[key] = _counters.get(key, 0) + 1
    _save()


def add(r: Dict[str, Any], kind: str) -> None:
    _signals.append({
        "kind": kind, "symbol": r["symbol"], "side": r["side"], "entry": r["price"], "ts": time.time(),
        "sl": r["sl"], "tp1": r["tp1"], "tp2": r["tp2"], "score": r["score"],
        "mfe": 0.0, "mae": 0.0, "reported": [], "outcome": None,
    })
    _save()


def open_entries() -> int:
    now = time.time()
    return sum(1 for s in _signals if s["kind"] == "ENTRADA" and s["outcome"] not in FINAL
               and now - s["ts"] < MAX_HOLD_HOURS * 3600)


def has_open(symbol: str) -> bool:
    now = time.time()
    return any(s["kind"] == "ENTRADA" and s["symbol"] == symbol and s["outcome"] not in FINAL
               and now - s["ts"] < MAX_HOLD_HOURS * 3600 for s in _signals)


def sl_blocked(symbol: str) -> bool:
    """Sin revancha: la misma moneda tocó SL en las últimas 24h."""
    now = time.time()
    return any(s["kind"] == "ENTRADA" and s["symbol"] == symbol and s["outcome"] == "SL"
               and now - s["ts"] < 86400 for s in _signals)


def _band(score: float) -> str:
    return "85+" if score >= 85 else ("75-84" if score >= 75 else "65-74")


def _transition(s: Dict[str, Any], p: float) -> None:
    d = 1 if s["side"] == "LONG" else -1
    old = s["outcome"]
    if old is None:
        if d * (p - s["sl"]) <= 0:
            s["outcome"] = "SL"
        elif d * (p - s["tp2"]) >= 0:
            s["outcome"] = "TP2"
        elif d * (p - s["tp1"]) >= 0:
            s["outcome"] = "TP1"
            s["sl"] = s["entry"]            # SL a break-even
    elif old == "TP1":
        if d * (p - s["tp2"]) >= 0:
            s["outcome"] = "TP2"
        elif d * (p - s["entry"]) <= 0:
            s["outcome"] = "BE"
    if s["outcome"] != old and s["kind"] == "ENTRADA":
        base = s["symbol"].replace("-USDT", "")
        msg = {"SL": "🛑 SL tocado", "TP2": "🏁 TP2 alcanzado",
               "TP1": "🎯 TP1 alcanzado: cierra 50% y mueve SL a break-even", "BE": "↩️ Cerró en break-even"}[s["outcome"]]
        tg.send(f"{msg} — <b>{s['side']} {tg.esc(base)}</b>")


def update(prices: Dict[str, float]) -> None:
    global _last_summary
    now = time.time()
    keep = []
    for s in _signals:
        p = prices.get(s["symbol"])
        age = now - s["ts"]
        if p:
            d = 1 if s["side"] == "LONG" else -1
            pnl = d * (p / s["entry"] - 1) * 100
            s["mfe"] = max(s["mfe"], pnl)
            s["mae"] = min(s["mae"], pnl)
            _transition(s, p)
            for h, secs in HORIZONS.items():
                if age >= secs and h not in s["reported"]:
                    s["reported"].append(h)
                    _stats[s["kind"]][h].append(pnl)
                    if s["kind"] == "ENTRADA":
                        _bands.setdefault(_band(s["score"]), {}).setdefault(h, []).append(pnl)
                        icon = "✅" if pnl > 0 else "❌"
                        base = s["symbol"].replace("-USDT", "")
                        tg.send(f"{icon} <b>{s['side']} {tg.esc(base)}</b> a {h}: <b>{pnl:+.2f}%</b>\n"
                                f"MFE {s['mfe']:+.2f}% · MAE {s['mae']:+.2f}%"
                                f"{' · ' + s['outcome'] if s['outcome'] else ''}")
        if age < HORIZONS["24h"] + 600:
            keep.append(s)
    _signals[:] = keep

    if now - _last_summary >= SUMMARY_INTERVAL_HOURS * 3600:
        _last_summary = now
        lines = ["📊 <b>Resumen acumulado</b>"]
        a, c = _counters.get("alertas", 0), _counters.get("confirmadas", 0)
        if a:
            lines.append(f"Candidatos {a} → confirmadas {c} ({c / a * 100:.0f}%) · canceladas {_counters.get('canceladas', 0)} · "
                         f"expiradas {_counters.get('expiradas', 0)} · bloqueadas {_counters.get('bloqueadas', 0)}")
        for kind in KINDS:
            for h, arr in _stats[kind].items():
                if arr:
                    w = sum(1 for x in arr if x > 0)
                    lines.append(f"{kind} {h}: {len(arr)} · acierto {w / len(arr) * 100:.0f}% · media {sum(arr) / len(arr):+.2f}%")
        for b in ("65-74", "75-84", "85+"):
            for h in ("1h", "4h"):
                arr = _bands.get(b, {}).get(h, [])
                if arr:
                    w = sum(1 for x in arr if x > 0)
                    lines.append(f"ENTRADA score {b} {h}: {len(arr)} · acierto {w / len(arr) * 100:.0f}% · media {sum(arr) / len(arr):+.2f}%")
        if len(lines) > 1:
            tg.send("\n".join(lines))
    _save()
