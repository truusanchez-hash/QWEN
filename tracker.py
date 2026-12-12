"""Seguimiento de señales: resultado a 1h / 4h / 24h, SL/TP tocados y resumen periódico."""
import json
import logging
import os
import time
from typing import Any, Dict, List

import telegram_notifier as tg
from config import SUMMARY_INTERVAL_HOURS, TRACKER_FILE

logger = logging.getLogger(__name__)
HORIZONS = {"1h": 3600, "4h": 14400, "24h": 86400}

_signals: List[Dict[str, Any]] = []
_stats: Dict[str, List[float]] = {h: [] for h in HORIZONS}
_last_summary = time.time()


def _save() -> None:
    try:
        with open(TRACKER_FILE, "w") as f:
            json.dump({"signals": _signals, "stats": _stats, "last_summary": _last_summary}, f)
    except Exception as e:
        logger.debug(f"No se pudo guardar tracker: {e}")


def load() -> None:
    global _signals, _stats, _last_summary
    try:
        if os.path.exists(TRACKER_FILE):
            with open(TRACKER_FILE) as f:
                d = json.load(f)
            _signals = d.get("signals", [])
            _stats = {h: d.get("stats", {}).get(h, []) for h in HORIZONS}
            _last_summary = d.get("last_summary", time.time())
            logger.info(f"Tracker restaurado: {len(_signals)} señales activas")
    except Exception as e:
        logger.debug(f"No se pudo cargar tracker: {e}")


def add(r: Dict[str, Any]) -> None:
    _signals.append({
        "symbol": r["symbol"], "side": r["side"], "entry": r["price"], "ts": time.time(),
        "sl": r["sl"], "tp1": r["tp1"], "tp2": r["tp2"], "score": r["score"],
        "mfe": 0.0, "mae": 0.0, "reported": [], "outcome": None,
    })
    _save()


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
            if s["outcome"] is None:
                if d * (p - s["sl"]) <= 0:
                    s["outcome"] = "SL"
                elif d * (p - s["tp2"]) >= 0:
                    s["outcome"] = "TP2"
                elif d * (p - s["tp1"]) >= 0:
                    s["outcome"] = "TP1"
            for h, secs in HORIZONS.items():
                if age >= secs and h not in s["reported"]:
                    s["reported"].append(h)
                    _stats[h].append(pnl)
                    base = s["symbol"].replace("-USDT", "")
                    icon = "✅" if pnl > 0 else "❌"
                    tg.send(f"{icon} <b>{s['side']} {tg.esc(base)}</b> a {h}: <b>{pnl:+.2f}%</b>\n"
                            f"Score {s['score']:.0f} · MFE {s['mfe']:+.2f}% · MAE {s['mae']:+.2f}%"
                            f"{' · ' + s['outcome'] if s['outcome'] else ''}")
        if age < HORIZONS["24h"] + 600:
            keep.append(s)
    _signals[:] = keep

    if now - _last_summary >= SUMMARY_INTERVAL_HOURS * 3600:
        _last_summary = now
        lines = ["📊 <b>Resumen de señales</b>"]
        for h, arr in _stats.items():
            if arr:
                wins = sum(1 for x in arr if x > 0)
                lines.append(f"{h}: {len(arr)} señales · acierto {wins / len(arr) * 100:.0f}% · media {sum(arr) / len(arr):+.2f}%")
        if len(lines) > 1:
            tg.send("\n".join(lines))
    _save()
