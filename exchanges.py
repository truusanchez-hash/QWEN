"""Datos públicos de MEXC y BingX (spot y futuros USDT) con ccxt. No usa claves ni opera."""
import logging
import re
import time
from dataclasses import dataclass

import ccxt
import requests

from config import COINGECKO_API_KEY, EXCHANGES

logger = logging.getLogger(__name__)

STABLES = {"USDC", "FDUSD", "TUSD", "DAI", "USDE", "USD1", "PYUSD", "USDD", "BUSD", "USDP",
           "USDG", "USDS", "RLUSD", "EUR", "EURC", "GBP"}
# Tokens apalancados (3L/3S) y productos no cripto: acciones de MEXC y TradFi de BingX
NOT_CRYPTO = re.compile(r"\d[LS]$|STOCK$|^NC[A-Z]{2}.+2USD$")
NAMES = {"mexc": "MEXC", "bingx": "BingX"}
URLS = {
    ("mexc", "spot"): "https://www.mexc.com/exchange/{}_USDT",
    ("mexc", "swap"): "https://www.mexc.com/futures/{}_USDT",
    ("bingx", "spot"): "https://bingx.com/en/spot/{}USDT",
    ("bingx", "swap"): "https://bingx.com/en/perpetual/{}-USDT",
}

@dataclass
class Ticker:
    exchange: str
    market: str       # "spot" o "swap" (futuros perpetuos)
    symbol: str       # símbolo de ccxt
    base: str
    base_id: str      # código que usa el exchange en sus URLs
    price: float
    change_24h: float
    volume_usd: float

    @property
    def label(self) -> str:
        return f"{NAMES.get(self.exchange, self.exchange)} {'spot' if self.market == 'spot' else 'futuros'}"

    @property
    def url(self) -> str:
        return URLS.get((self.exchange, self.market), "").format(self.base_id)

def create_clients() -> dict:
    return {n: getattr(ccxt, n)({"enableRateLimit": True, "timeout": 20000}) for n in EXCHANGES}

def _is_tradfi(info: dict) -> bool:
    plates = str(info.get("conceptPlate", "")).lower()
    return str(info.get("typeLabel")) in ("1", "2") or any(
        word in plates for word in ("stock", "tradfi", "forex", "commodit"))

def fetch_tickers(clients: dict) -> list:
    result = []
    for name, client in clients.items():
        for kind, suffix in (("spot", "/USDT"), ("swap", "/USDT:USDT")):
            try:
                data = client.fetch_tickers(params={"type": kind})
            except Exception as e:  # si falla un mercado se sigue con el resto
                logger.error(f"{name} {kind}: {type(e).__name__}: {str(e)[:150]}")
                continue
            for symbol, t in data.items():
                if not symbol.endswith(suffix):
                    continue
                market = (client.markets or {}).get(symbol) or {}
                base = symbol.split("/")[0]
                price, change, volume = t.get("last"), t.get("percentage"), t.get("quoteVolume")
                if (not price or change is None or not volume or base in STABLES
                        or NOT_CRYPTO.search(base) or _is_tradfi(market.get("info") or {})):
                    continue
                result.append(Ticker(name, kind, symbol, base, market.get("baseId") or base,
                                     price, change, volume))
    return result

def candles(client, symbol: str, timeframe: str, limit: int, since_ms: int = None) -> list:
    """Velas [ts, open, high, low, close, volumen]. Sin since_ms devuelve las más recientes."""
    step = client.parse_timeframe(timeframe) * 1000
    since = since_ms or int(time.time() * 1000) - limit * step
    params = {"until": since + limit * step} if client.id == "bingx" else {}  # BingX necesita el final
    return client.fetch_ohlcv(symbol, timeframe, since=since, limit=limit, params=params)

def order_book(client, symbol: str, pct: float = 2.0):
    """Profundidad en USD a ±pct % y spread. None si el libro está vacío."""
    book = client.fetch_order_book(symbol, limit=100)
    if not book["bids"] or not book["asks"]:
        return None
    size = client.market(symbol).get("contractSize") or 1  # en futuros puede venir en contratos
    bid, ask = book["bids"][0][0], book["asks"][0][0]
    mid = (bid + ask) / 2
    return {
        "bid_usd": sum(p * q * size for p, q, *_ in book["bids"] if p >= mid * (1 - pct / 100)),
        "ask_usd": sum(p * q * size for p, q, *_ in book["asks"] if p <= mid * (1 + pct / 100)),
        "spread_pct": (ask - bid) / mid * 100,
    }

def funding_rate(client, symbol: str):
    try:
        return client.fetch_funding_rate(symbol).get("fundingRate")
    except Exception as e:
        logger.debug(f"Sin funding para {symbol}: {type(e).__name__}")
        return None

def market_caps(prices: dict) -> dict:
    """Market cap de CoinGecko solo si el precio coincide: mismo símbolo no implica mismo token."""
    if not prices:
        return {}
    headers = {"x-cg-demo-api-key": COINGECKO_API_KEY} if COINGECKO_API_KEY else {}
    try:
        r = requests.get("https://api.coingecko.com/api/v3/coins/markets", headers=headers, timeout=15,
                         params={"vs_currency": "usd", "per_page": 250,
                                 "symbols": ",".join(b.lower() for b in prices)})
        r.raise_for_status()
        caps = {}
        for coin in r.json():
            base, price = coin.get("symbol", "").upper(), coin.get("current_price")
            if base in prices and price and coin.get("market_cap") and abs(price / prices[base] - 1) < 0.2:
                caps[base] = coin["market_cap"]
        return caps
    except Exception as e:
        logger.warning(f"CoinGecko no disponible (sin market cap): {type(e).__name__}")
        return {}
