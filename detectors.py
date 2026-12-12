"""Detección de monedas con subidas sospechosas (liquidez, futuros, honeypot)."""
import logging
from typing import Any, Dict, List, Optional

import requests

from config import (
    CANDIDATE_POOL, COINGECKO_API_KEY, COINGECKO_BASE_URL, DEXSCREENER_BASE_URL,
    FUTURES_SPOT_RATIO_THRESHOLD, MAX_LIQUIDITY_RATIO, MAX_LIQUIDITY_USD,
    MAX_SELL_TAX_PERCENT, MIN_GAIN_PERCENT, MIN_MARKET_CAP, TOP_GAINERS_COUNT,
)

logger = logging.getLogger(__name__)

EMPTY_DEX = {"liquidity_usd": 0.0, "volume_24h": 0.0, "top_pair_url": None,
             "chain": None, "contract_address": None}


def _cg_headers() -> Dict[str, str]:
    headers = {"Accept": "application/json"}
    if COINGECKO_API_KEY:
        headers["x-cg-demo-api-key"] = COINGECKO_API_KEY
    return headers


def get_top_gainers() -> List[Dict[str, Any]]:
    """CoinGecko no permite ordenar por % de cambio: se piden las top N por
    volumen y se ordenan localmente por subida 24h."""
    url = f"{COINGECKO_BASE_URL}/coins/markets"
    params = {
        "vs_currency": "usd",
        "order": "volume_desc",
        "per_page": min(CANDIDATE_POOL, 250),
        "page": 1,
        "sparkline": "false",
        "price_change_percentage": "24h",
    }
    try:
        r = requests.get(url, params=params, headers=_cg_headers(), timeout=20)
        r.raise_for_status()
        coins = r.json()
        coins = [c for c in coins if (c.get("price_change_percentage_24h") or 0) > 0]
        coins.sort(key=lambda c: c.get("price_change_percentage_24h") or 0, reverse=True)
        return coins[:TOP_GAINERS_COUNT]
    except Exception as e:
        logger.error(f"Error CoinGecko: {e}")
        return []


def get_dex_liquidity(symbol: str) -> Dict[str, Any]:
    url = f"{DEXSCREENER_BASE_URL}/search?q={symbol}"
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        pairs = r.json().get("pairs") or []
        pairs = [
            p for p in pairs
            if (p.get("baseToken") or {}).get("symbol", "").upper() == symbol
            and (p.get("liquidity") or {}).get("usd")
        ]
        if not pairs:
            return dict(EMPTY_DEX)
        pairs.sort(key=lambda p: p["liquidity"]["usd"], reverse=True)
        top5 = pairs[:5]
        top = top5[0]
        return {
            "liquidity_usd": sum(p["liquidity"]["usd"] for p in top5),
            "volume_24h": sum((p.get("volume") or {}).get("h24", 0) or 0 for p in top5),
            "top_pair_url": top.get("url"),
            "chain": top.get("chainId"),
            "contract_address": (top.get("baseToken") or {}).get("address"),
        }
    except Exception as e:
        logger.error(f"Error DexScreener para {symbol}: {e}")
        return dict(EMPTY_DEX)


def check_honeypot(contract_address: Optional[str], chain: Optional[str]) -> Dict[str, Any]:
    if not contract_address or not chain:
        return {"is_honeypot": None, "sell_tax": 0.0, "buy_tax": 0.0}
    chain_ids = {"ethereum": 1, "bsc": 56, "base": 8453, "arbitrum": 42161, "polygon": 137}
    chain_id = chain_ids.get(chain.lower())
    if not chain_id:
        return {"is_honeypot": None, "sell_tax": 0.0, "buy_tax": 0.0}
    url = f"https://api.honeypot.is/v2/IsHoneypot?address={contract_address}&chainID={chain_id}"
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        data = r.json()
        sim = data.get("simulationResult") or {}
        return {
            "is_honeypot": (data.get("honeypotResult") or {}).get("isHoneypot"),
            "buy_tax": float(sim.get("buyTax") or 0),    # en %
            "sell_tax": float(sim.get("sellTax") or 0),  # en %
        }
    except Exception as e:
        logger.error(f"Error honeypot check: {e}")
        return {"is_honeypot": None, "sell_tax": 0.0, "buy_tax": 0.0}


def get_futures_volume(symbol: str) -> float:
    url = f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={symbol}USDT"
    try:
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            return 0.0
        return float(r.json().get("quoteVolume", 0))
    except Exception:
        return 0.0


def analyze_coin(coin: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    symbol = (coin.get("symbol") or "").upper()
    name = coin.get("name", "")
    price_change = coin.get("price_change_percentage_24h") or 0
    market_cap = coin.get("market_cap") or 0
    if price_change < MIN_GAIN_PERCENT or market_cap < MIN_MARKET_CAP:
        return None

    logger.info(f"🔍 Analizando {symbol} (+{price_change:.1f}%, MC ${market_cap:,.0f})")
    dex = get_dex_liquidity(symbol)
    liquidity = dex["liquidity_usd"]
    has_dex = liquidity > 0
    ratio = liquidity / market_cap if market_cap > 0 else 0

    futures_vol = get_futures_volume(symbol)
    spot_vol = dex["volume_24h"] or (coin.get("total_volume") or 0)
    futures_ratio = futures_vol / spot_vol if spot_vol > 0 else 0

    hp = check_honeypot(dex["contract_address"], dex["chain"])

    flags: List[str] = []
    severity = "LOW"
    rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}

    def bump(level: str):
        nonlocal severity
        if rank[level] > rank[severity]:
            severity = level

    if has_dex and liquidity <= MAX_LIQUIDITY_USD:
        flags.append(f"💧 Liquidez baja: ${liquidity:,.0f}")
        bump("HIGH")
    if has_dex and ratio <= MAX_LIQUIDITY_RATIO:
        flags.append(f"⚠️ Ratio Liq/MC: {ratio * 100:.2f}%")
        bump("HIGH" if ratio < 0.02 else "MEDIUM")
    if futures_ratio > FUTURES_SPOT_RATIO_THRESHOLD:
        flags.append(f"📊 Futuros {futures_ratio:.1f}x mayor que spot")
        bump("HIGH")
    if hp.get("is_honeypot"):
        flags.append("🍯 ¡HONEYPOT DETECTADO!")
        bump("CRITICAL")
    if hp.get("sell_tax", 0) > MAX_SELL_TAX_PERCENT:
        flags.append(f"💸 Impuesto venta: {hp['sell_tax']:.1f}%")
        bump("HIGH")

    if not flags:
        logger.info(f"✅ {symbol} pasa los filtros.")
        return None

    return {
        "alert": True, "severity": severity, "symbol": symbol, "name": name,
        "price_change": price_change, "market_cap": market_cap,
        "liquidity_usd": liquidity, "liquidity_ratio": ratio,
        "futures_volume": futures_vol, "spot_volume": spot_vol,
        "futures_ratio": futures_ratio, "honeypot": hp,
        "chain": dex["chain"], "contract": dex["contract_address"],
        "pair_url": dex["top_pair_url"], "flags": flags,
    }
