"""Selección de candidatas, indicadores y puntuación de pumps."""
import time
from collections import defaultdict, deque
from statistics import median

import exchanges
import onchain
from config import (FUTURES_SPOT_RATIO, MAX_CANDIDATES, MAX_DROP_FROM_HIGH_PCT, MAX_SPREAD_PCT,
                    MIN_CHANGE_24H, MIN_CHANGE_SHORT, MIN_DEPTH_USD, MIN_RVOL, MIN_SCORE,
                    MIN_VOLUME_USD, ONCHAIN_ENABLED, SHORT_WINDOW_MINUTES)

class PriceHistory:
    """Recuerda precios recientes para cazar arrancadas antes de que el cambio 24h sea grande."""

    def __init__(self):
        self._data = defaultdict(deque)

    def move(self, t, now: float) -> float:
        q = self._data[(t.exchange, t.market, t.symbol)]
        q.append((now, t.price))
        while now - q[0][0] > SHORT_WINDOW_MINUTES * 60:
            q.popleft()
        return (t.price / q[0][1] - 1) * 100

def select_candidates(tickers: list, history: PriceHistory, now: float = None) -> list:
    """Devuelve (base, mercado principal, mercados del mismo token, movimiento corto %)."""
    now = now or time.time()
    groups, moves = defaultdict(list), {}
    for t in tickers:
        moves[id(t)] = history.move(t, now)
        groups[t.base].append(t)
    found = []
    for base, group in groups.items():
        main = max(group, key=lambda t: t.volume_usd)
        move = moves[id(main)]
        if main.volume_usd >= MIN_VOLUME_USD and (main.change_24h >= MIN_CHANGE_24H or move >= MIN_CHANGE_SHORT):
            same = [t for t in group if abs(t.price / main.price - 1) < 0.05]  # descarta homónimos
            found.append((base, main, same, move))
    found.sort(key=lambda c: max(c[1].change_24h, c[3] * 4), reverse=True)
    return found[:MAX_CANDIDATES]

def indicators(m5: list, h1: list) -> dict:
    """m5: velas de 5 min (3 h). h1: velas de 1 h (hasta 200)."""
    last = m5[-1][4]
    usd = lambda c: c[5] * c[4]
    recent = m5[-12:]
    baseline = median(usd(c) for c in h1[:-1]) if len(h1) >= 25 else 0

    flow = volume = 0.0
    for _, _, high, low, close, vol in recent:
        if high > low:
            flow += ((close - low) - (high - close)) / (high - low) * vol
            volume += vol
    _, o, h, l, c, _ = max(recent, key=lambda k: k[5])  # vela con más volumen
    total = sum(k[5] for k in m5)
    vwap = sum((k[2] + k[3] + k[4]) / 3 * k[5] for k in m5) / total if total else last
    top = max(k[2] for k in h1[-24:] + recent)
    window = h1[-15:]
    ranges = [max(k[2] - k[3], abs(k[2] - p[4]), abs(k[3] - p[4])) for p, k in zip(window, window[1:])]
    return {
        "price": last,
        "chg_15m": (last / m5[-4][4] - 1) * 100,
        "chg_1h": (last / m5[-13][4] - 1) * 100,
        "rvol": sum(map(usd, recent)) / baseline if baseline else None,  # volumen 1h vs normal
        "from_high": (last / top - 1) * 100,
        "vs_vwap": (last / vwap - 1) * 100,
        "cmf": flow / volume if volume else 0.0,  # >0 compras, <0 ventas
        "rejection": h > l and (h - max(o, c)) / (h - l) > 0.6,
        "atr_pct": sum(ranges) / len(ranges) / last * 100 if ranges else None,
        "new_listing": len(h1) < 168,
    }

def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))

def evaluate(ind: dict, book: dict, change_24h: float, volume_usd: float, funding, confirmed: bool):
    """Devuelve (puntuación 0-100, tipo, riesgos graves, avisos)."""
    depth = min(book["bid_usd"], book["ask_usd"])
    both = book["bid_usd"] + book["ask_usd"]
    buy_share = book["bid_usd"] / both if both else 0
    rvol = ind["rvol"] or 0
    score = round(
        30 * _clamp(rvol / 8)
        + 15 * _clamp(ind["chg_1h"] / 8)
        + 10 * _clamp(ind["chg_15m"] / 3)
        + (10 if ind["from_high"] > -3 else 5 if ind["from_high"] > -7 else 0)
        + 15 * _clamp(ind["cmf"] / 0.3)
        + 10 * _clamp((buy_share - 0.5) / 0.15)
        + (10 if confirmed else 0))

    risks = []
    if depth < MIN_DEPTH_USD:
        risks.append(f"Libro muy fino: ${depth:,.0f} a ±2%")
    if book["spread_pct"] > MAX_SPREAD_PCT:
        risks.append(f"Spread ancho: {book['spread_pct']:.2f}%")
    if ind["rejection"] and ind["cmf"] < 0:
        risks.append("Rechazo con volumen (mecha superior larga)")
    faded = ind["from_high"] < -MAX_DROP_FROM_HIGH_PCT

    warnings = []
    if faded:
        warnings.append(f"Ya cae {-ind['from_high']:.0f}% desde el máximo")
    if change_24h > 100:
        warnings.append("Muy extendido: más de 100% en 24h")
    if funding and funding > 0.001:
        warnings.append(f"Longs saturados: funding {funding * 100:.2f}%")
    if ind["new_listing"]:
        warnings.append("Listada hace menos de 7 días")
    if ind["cmf"] < 0:
        warnings.append("Presión vendedora en la última hora")
    if depth and volume_usd / depth > 500:
        warnings.append("Volumen 24h desproporcionado al libro: posible volumen inflado")

    if risks:
        kind = "TRAMPA"
    elif faded:
        kind = "AGOTADO"
    elif score >= MIN_SCORE and rvol >= MIN_RVOL and ind["chg_1h"] > 0:
        kind = "PUMP"
    else:
        kind = "DEBIL"
    return score, kind, risks, warnings

def apply_onchain(sig: dict):
    """Añade liquidez DEX y seguridad del contrato. Un riesgo grave convierte el PUMP en TRAMPA."""
    oc = onchain.lookup(sig["base"], sig["main"].price, sig["market_cap"])
    sig["onchain"] = oc
    if not oc:
        return
    sig["trust_score"] = oc["trust_score"]
    risks, warnings, sig["critical"] = onchain.assess(oc)
    sig["risks"] += risks
    sig["warnings"] += warnings
    if risks:
        sig["kind"] = "TRAMPA"

def severity(sig: dict) -> str:
    """LOW / MEDIUM / HIGH / CRITICAL según riesgos, avisos y Trust Score."""
    trust = sig.get("trust_score")
    if sig.get("critical"):
        return "CRITICAL"
    if sig["risks"] or (trust is not None and trust < 50):
        return "HIGH"
    if len(sig["warnings"]) >= 2 or (trust is not None and trust < 70):
        return "MEDIUM"
    return "LOW"

def analyze(clients: dict, candidate: tuple, market_cap=None):
    base, main, same, move = candidate
    client = clients[main.exchange]
    m5 = exchanges.candles(client, main.symbol, "5m", 36)
    h1 = exchanges.candles(client, main.symbol, "1h", 200)
    if len(m5) < 13 or len(h1) < 2:
        return None
    book = exchanges.order_book(client, main.symbol)
    if not book:
        return None
    swap = main if main.market == "swap" else next((t for t in same if t.market == "swap"), None)
    funding = exchanges.funding_rate(clients[swap.exchange], swap.symbol) if swap else None
    ind = indicators(m5, h1)
    confirmed = len({t.exchange for t in same if t.volume_usd >= MIN_VOLUME_USD / 4}) > 1
    score, kind, risks, warnings = evaluate(ind, book, main.change_24h, main.volume_usd, funding, confirmed)
    spot_vol = sum(t.volume_usd for t in same if t.market == "spot")
    swap_vol = sum(t.volume_usd for t in same if t.market == "swap")
    fut_ratio = swap_vol / spot_vol if spot_vol and swap_vol else None
    if fut_ratio and fut_ratio > FUTURES_SPOT_RATIO:
        warnings.append(f"Futuros mueven {fut_ratio:.0f}x el volumen spot: subida muy apalancada")
    sig = {**ind, **book, "base": base, "main": main, "markets": same, "move": move,
           "change_24h": main.change_24h, "volume_usd": main.volume_usd, "funding": funding,
           "market_cap": market_cap, "confirmed": confirmed, "score": score, "kind": kind,
           "risks": risks, "warnings": warnings, "fut_ratio": fut_ratio,
           "onchain": None, "trust_score": None, "critical": False}
    if ONCHAIN_ENABLED and kind in ("PUMP", "TRAMPA"):  # solo las que pueden generar aviso
        apply_onchain(sig)
    sig["severity"] = severity(sig)
    return sig
