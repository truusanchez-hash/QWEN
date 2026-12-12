"""Puntuación pre-pump (0-100): volumen relativo, compresión, ruptura, OI, funding y fuerza relativa vs BTC."""
import logging
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

from config import (
    MAX_MOVE_1H_PERCENT, MIN_REL_VOL, OI_LOOKBACK_MIN, OI_MIN_HISTORY_MIN,
    SL_ATR_MULT, TP1_R, TP2_R,
)
from indicators import clip, mean, median, pct_rank, rolling_mean, true_ranges

logger = logging.getLogger(__name__)

# Historial propio de Open Interest (BingX solo da el valor actual)
OI_HISTORY: Dict[str, Deque[Tuple[float, float]]] = {}

# Pesos máximos
W_VOL, W_COMP, W_BREAK, W_OI, W_FUND, W_RS, W_EARLY = 25, 15, 10, 25, 10, 10, 5


def record_oi(symbol: str, ts: float, oi: Optional[float]) -> None:
    if oi:
        OI_HISTORY.setdefault(symbol, deque(maxlen=500)).append((ts, oi))


def oi_change(symbol: str, now: float) -> Optional[Tuple[float, float]]:
    """(% cambio, edad en min) frente al punto más antiguo dentro de la ventana."""
    hist = OI_HISTORY.get(symbol)
    if not hist or len(hist) < 2:
        return None
    target = now - OI_LOOKBACK_MIN * 60
    ref = next(((t, v) for t, v in hist if t >= target), None)
    if ref is None:
        return None
    age_min = (now - ref[0]) / 60
    if age_min < OI_MIN_HISTORY_MIN or ref[1] <= 0:
        return None
    return (hist[-1][1] / ref[1] - 1) * 100, age_min


def _ret(closes: List[float], n: int) -> float:
    return closes[-1] / closes[-1 - n] - 1 if len(closes) > n and closes[-1 - n] > 0 else 0.0


def analyze(symbol: str, kl: List[Dict[str, float]], btc_kl: List[Dict[str, float]],
            funding: Optional[float], now: float) -> Optional[Dict[str, Any]]:
    if len(kl) < 120:
        return None
    closes = [k["c"] for k in kl]
    highs = [k["h"] for k in kl]
    lows = [k["l"] for k in kl]
    vols = [k["v"] for k in kl]
    price = closes[-1]
    if price <= 0:
        return None

    # --- Volumen relativo: media de las 3 últimas velas / mediana de ~24h previas ---
    base = median(vols[-291:-3])
    rv = mean(vols[-3:]) / base if base > 0 else 0.0
    if rv < MIN_REL_VOL:
        return None  # puerta dura: sin volumen no hay señal

    ret_1h = _ret(closes, 12)
    ret_4h = _ret(closes, 48)
    btc_c = [k["c"] for k in btc_kl] if btc_kl else []
    btc_1h = _ret(btc_c, 12) if btc_c else 0.0

    # --- Compresión previa: percentil de ATR(14) justo antes del pico de volumen ---
    trs = true_ranges(highs, lows, closes)
    atr_series = rolling_mean(trs, 14)
    atr_now = atr_series[-1]
    window = atr_series[-288:]
    prev_atr = atr_series[-4]
    atr_pct = pct_rank(window, prev_atr)      # bajo = comprimido

    # --- Ruptura del rango de las ~3h previas (excluye las 3 últimas velas) ---
    rng_hi = max(highs[-39:-3])
    rng_lo = min(lows[-39:-3])
    broke_up = price > rng_hi
    broke_down = price < rng_lo
    if broke_up:
        side = "LONG"
    elif broke_down:
        side = "SHORT"
    else:
        side = "LONG" if closes[-1] >= closes[-4] else "SHORT"
    d = 1 if side == "LONG" else -1

    dist_edge = (rng_hi - price) / price if side == "LONG" else (price - rng_lo) / price
    broke = broke_up if side == "LONG" else broke_down

    # --- Componentes ---
    earned = 0.0
    avail = 0.0
    notes: List[str] = []

    s_vol = W_VOL * clip((rv - 1.5) / 3.5)
    earned += s_vol; avail += W_VOL

    s_comp = W_COMP * clip((50 - atr_pct) / 50)
    earned += s_comp; avail += W_COMP
    if atr_pct <= 25:
        notes.append(f"🗜️ Venía comprimida (ATR p{atr_pct:.0f})")

    s_break = W_BREAK if broke else (W_BREAK * 0.4 if 0 <= dist_edge < 0.004 else 0)
    earned += s_break; avail += W_BREAK
    if broke:
        notes.append("💥 Ruptura del rango 3h")
    elif s_break:
        notes.append("🎯 Pegada al borde del rango")

    oi = oi_change(symbol, now)
    oi_chg = None
    if oi is not None:
        oi_chg, oi_age = oi
        s_oi = W_OI * clip((oi_chg - 2) / 8)
        earned += s_oi; avail += W_OI
        if oi_chg >= 3:
            tag = "acumulación (precio plano)" if abs(ret_1h) < 0.02 else "posiciones nuevas"
            notes.append(f"📈 OI +{oi_chg:.1f}% en {oi_age:.0f}m — {tag}")

    if funding is not None:
        f = funding * d  # LONG: mejor funding negativo (shorts pagan); SHORT: mejor positivo
        s_f = W_FUND * clip((0.0005 - f) / 0.0007)
        earned += s_f; avail += W_FUND
        if f <= -0.0002:
            notes.append(f"⛽ Funding {funding * 100:+.3f}% — combustible de squeeze")
        elif f >= 0.0005:
            notes.append(f"⚠️ Funding {funding * 100:+.3f}% — lado saturado")

    rs = (ret_1h - btc_1h) * d
    s_rs = W_RS * clip(rs / 0.03)
    earned += s_rs; avail += W_RS
    if rs >= 0.02:
        notes.append(f"💪 Fuerza vs BTC {rs * 100:+.1f}% (1h)")

    s_early = W_EARLY if abs(ret_1h) < 0.03 else 0
    earned += s_early; avail += W_EARLY

    score = 100.0 * earned / avail if avail else 0.0

    # --- Penalización "tarde" ---
    late = abs(ret_1h) * 100 > MAX_MOVE_1H_PERCENT or abs(ret_4h) * 100 > 15
    if late:
        score *= 0.6
        notes.append(f"⏰ Ya extendida (1h {ret_1h * 100:+.1f}%, 4h {ret_4h * 100:+.1f}%)")

    # --- Niveles sugeridos (ATR 5m) ---
    risk = atr_now * SL_ATR_MULT
    sl = price - d * risk
    tp1 = price + d * risk * TP1_R
    tp2 = price + d * risk * TP2_R

    return {
        "symbol": symbol, "side": side, "score": round(score, 1), "price": price,
        "rel_vol": rv, "atr_pct": atr_pct, "ret_1h": ret_1h * 100, "ret_4h": ret_4h * 100,
        "oi_change": oi_chg, "funding": funding, "rs_btc": rs * 100,
        "sl": sl, "tp1": tp1, "tp2": tp2, "risk_pct": risk / price * 100,
        "late": late, "notes": notes,
        # contexto para el módulo de confirmación
        "alert_t": kl[-1]["t"], "alert_high": highs[-1], "alert_low": lows[-1],
        "alert_close": price, "rng_hi": rng_hi, "rng_lo": rng_lo, "broke": broke,
        "atr": atr_now, "base_vol": base,
    }
