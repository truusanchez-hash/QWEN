"""Módulo de confirmación: tras una alerta espera pullback o continuación en 5m y emite ENTRADA CONFIRMADA."""
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from config import (
    BTC_BLOCK_PERCENT, CONFIRM_MAX_WAIT_CANDLES, CONFIRM_STALE_CANDLES, CONT_MIN_REL_VOL,
    FUNDING_BLACKOUT_MIN, GOOD_SCORE, MAX_CHASE_ATR, MAX_RISK_PERCENT, PENDING_FILE,
    PULLBACK_TOL_ATR, RISK_PER_TRADE_PERCENT, STRONG_SCORE, TP1_R, TP2_R,
)
from indicators import ema_series, mean, rolling_mean, true_ranges

logger = logging.getLogger(__name__)

PENDING: Dict[str, Dict[str, Any]] = {}

KEYS = ("symbol", "side", "score", "alert_t", "alert_high", "alert_low", "alert_close",
        "rng_hi", "rng_lo", "broke", "atr", "base_vol", "notes", "rel_vol", "ts")


def _save() -> None:
    try:
        with open(PENDING_FILE, "w") as f:
            json.dump(PENDING, f)
    except Exception as e:
        logger.debug(f"No se pudo guardar pendientes: {e}")


def load() -> None:
    try:
        if os.path.exists(PENDING_FILE):
            with open(PENDING_FILE) as f:
                PENDING.update(json.load(f))
            logger.info(f"Pendientes restaurados: {len(PENDING)}")
    except Exception as e:
        logger.debug(f"No se pudo cargar pendientes: {e}")


def add_pending(r: Dict[str, Any]) -> None:
    PENDING[r["symbol"]] = {k: r.get(k) for k in KEYS if k != "ts"} | {"ts": time.time()}
    _save()


def drop(symbol: str) -> None:
    PENDING.pop(symbol, None)
    _save()


def band(score: float) -> Tuple[str, float]:
    """(etiqueta, factor de tamaño)."""
    if score >= STRONG_SCORE:
        return "FUERTE", 1.0
    if score >= GOOD_SCORE:
        return "BUENA", 0.75
    return "MEDIA", 0.5


def in_funding_blackout(now_ts: float) -> bool:
    t = datetime.fromtimestamp(now_ts, tz=timezone.utc)
    m = t.hour * 60 + t.minute
    return any(min(abs(m - f), 1440 - abs(m - f)) <= FUNDING_BLACKOUT_MIN for f in (0, 480, 960))


def _btc_15m(btc_kl: List[Dict[str, float]]) -> float:
    if len(btc_kl) < 4 or btc_kl[-4]["c"] <= 0:
        return 0.0
    return (btc_kl[-1]["c"] / btc_kl[-4]["c"] - 1) * 100


def _candle_signal(p: Dict[str, Any], d: int, k: Dict[str, float], ema_i: float, atr_i: float,
                   base: float) -> Optional[str]:
    h, l, o, c, v = k["h"], k["l"], k["o"], k["c"], k["v"]
    rng = h - l
    if rng <= 0:
        return None
    pos = (c - l) / rng if d == 1 else (h - c) / rng      # cierre cerca del extremo favorable
    broke = p["broke"]
    edge = p["rng_hi"] if d == 1 else p["rng_lo"]

    # 1) PULLBACK: toca borde roto / EMA20, mantiene, y cierra con rechazo a favor
    refs = [ema_i] + ([edge] if broke else [])
    against = l if d == 1 else h
    tol = PULLBACK_TOL_ATR * atr_i
    touched = any(d * (ref - against) >= -tol for ref in refs)
    held = all(d * (c - ref) > 0 for ref in refs)
    if touched and held and d * (c - o) > 0 and pos >= 0.5:
        return "PULLBACK"

    # 2) CONTINUACIÓN: cierre más allá del extremo de la vela de alerta, con volumen y sin perseguir
    level = p["alert_high"] if d == 1 else p["alert_low"]
    if not broke:
        level = max(level, p["rng_hi"]) if d == 1 else min(level, p["rng_lo"])
    vol_ok = base > 0 and v / base >= CONT_MIN_REL_VOL
    chase_ok = d * (c - p["alert_close"]) <= MAX_CHASE_ATR * atr_i
    if d * (c - level) > 0 and vol_ok and pos >= 0.6 and chase_ok:
        return "CONTINUACION"
    return None


def check(p: Dict[str, Any], kl: List[Dict[str, float]], btc_kl: List[Dict[str, float]],
          now_ts: float) -> Tuple[str, Dict[str, Any]]:
    """Devuelve (estado, info): wait | confirmed | cancel | expire."""
    if len(kl) < 60:
        return "wait", {"reason": "sin datos"}
    d = 1 if p["side"] == "LONG" else -1
    closes = [k["c"] for k in kl]
    highs = [k["h"] for k in kl]
    lows = [k["l"] for k in kl]
    vols = [k["v"] for k in kl]
    ema20 = ema_series(closes, 20)
    atr_s = rolling_mean(true_ranges(highs, lows, closes), 14)
    off = len(kl) - len(atr_s)

    def atr_at(i: int) -> float:
        return atr_s[i - off] if i >= off else p["atr"]

    new_idx = [i for i, k in enumerate(kl) if k["t"] > p["alert_t"]]
    if not new_idx:
        return "wait", {"reason": "sin velas nuevas"}

    atr0 = p["atr"]
    edge = p["rng_hi"] if d == 1 else p["rng_lo"]
    if p["broke"]:
        inv = edge - d * 0.5 * atr0
    else:
        inv = (p["alert_low"] - 0.5 * atr0) if d == 1 else (p["alert_high"] + 0.5 * atr0)

    last = len(kl) - 1
    base = p["base_vol"] or 0.0
    deferred: List[str] = []
    for n, i in enumerate(new_idx, start=1):
        k = kl[i]
        if d * (k["c"] - inv) < 0:
            return "cancel", {"reason": "cerró fuera del nivel de invalidación"}
        if n >= 3 and base > 0 and mean(vols[i - 2:i + 1]) / base < 1.0:
            return "cancel", {"reason": "el volumen se secó"}
        if i < last - CONFIRM_STALE_CANDLES:
            continue
        kind = _candle_signal(p, d, k, ema20[i], atr_at(i), base)
        if not kind:
            continue
        # filtros de contexto: aplazan (no cancelan)
        btc = _btc_15m(btc_kl)
        if d * btc <= -BTC_BLOCK_PERCENT:
            deferred.append(f"BTC 15m {btc:+.2f}% en contra")
            continue
        if in_funding_blackout(now_ts):
            deferred.append("ventana de funding")
            continue
        return "confirmed", {"kind": kind, "candle": k, "atr": atr_at(i), "inv": inv, "btc_15m": btc}

    if len(new_idx) >= CONFIRM_MAX_WAIT_CANDLES:
        return "expire", {"reason": f"sin confirmación en {CONFIRM_MAX_WAIT_CANDLES} velas"
                                   + (f" ({'; '.join(deferred)})" if deferred else "")}
    return "wait", {"reason": "; ".join(deferred) or "esperando confirmación"}


def build_entry(p: Dict[str, Any], info: Dict[str, Any], price: Optional[float]) -> Dict[str, Any]:
    d = 1 if p["side"] == "LONG" else -1
    k, atr, inv = info["candle"], info["atr"], info["inv"]
    entry = price if price and price > 0 else k["c"]
    sl = min(k["l"] - 0.2 * atr, inv) if d == 1 else max(k["h"] + 0.2 * atr, inv)
    risk = abs(entry - sl)
    if risk < atr:                                   # suelo: al menos 1 ATR
        risk = atr
        sl = entry - d * risk
    risk_pct = risk / entry * 100
    label, factor = band(p["score"])
    wide = risk_pct > MAX_RISK_PERCENT
    if wide:
        factor *= 0.5
    notional = RISK_PER_TRADE_PERCENT * factor / risk_pct * 100   # % de la cuenta en nocional
    return {
        "symbol": p["symbol"], "side": p["side"], "kind": info["kind"], "score": p["score"],
        "band": label, "price": entry, "sl": sl, "tp1": entry + d * risk * TP1_R,
        "tp2": entry + d * risk * TP2_R, "risk_pct": risk_pct, "notional_pct": notional,
        "wide": wide, "btc_15m": info["btc_15m"], "notes": p.get("notes") or [],
    }
