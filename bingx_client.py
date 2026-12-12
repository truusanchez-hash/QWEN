"""Cliente mínimo de la API pública de BingX (perpetuos USDT-M). Sin API key."""
import logging
import threading
import time
from typing import Any, Dict, List, Optional

import requests

from config import MAX_RPS

logger = logging.getLogger(__name__)
BASE = "https://open-api.bingx.com"


class RateLimiter:
    def __init__(self, rps: float):
        self.interval = 1.0 / max(rps, 0.5)
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = max(0.0, self._next - now)
            self._next = max(now, self._next) + self.interval
        if delay:
            time.sleep(delay)


_limiter = RateLimiter(MAX_RPS)
_local = threading.local()


def _session() -> requests.Session:
    s = getattr(_local, "s", None)
    if s is None:
        s = requests.Session()
        s.headers.update({"Accept": "application/json", "User-Agent": "prepump-scanner/2.0"})
        _local.s = s
    return s


def _get(path: str, params: Optional[Dict[str, Any]] = None) -> Any:
    for attempt in range(3):
        _limiter.wait()
        try:
            r = _session().get(BASE + path, params=params or {}, timeout=10)
            if r.status_code == 429:
                time.sleep(2 * (attempt + 1))
                continue
            r.raise_for_status()
            j = r.json()
            if j.get("code", 0) != 0:
                logger.debug(f"BingX {path} code={j.get('code')} msg={j.get('msg')}")
                if j.get("code") in (100410, 100413):  # rate limit
                    time.sleep(2 * (attempt + 1))
                    continue
                return None
            return j.get("data")
        except Exception as e:
            logger.debug(f"BingX {path} intento {attempt + 1}: {e}")
            time.sleep(1 + attempt)
    return None


def _f(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def get_tickers() -> List[Dict[str, Any]]:
    data = _get("/openApi/swap/v2/quote/ticker")
    return data if isinstance(data, list) else []


def get_funding_all() -> Dict[str, float]:
    data = _get("/openApi/swap/v2/quote/premiumIndex")
    if isinstance(data, dict):
        data = [data]
    out: Dict[str, float] = {}
    for d in data or []:
        sym = d.get("symbol")
        if sym and d.get("lastFundingRate") not in (None, ""):
            out[sym] = _f(d.get("lastFundingRate"))
    return out


def get_klines(symbol: str, interval: str, limit: int) -> List[Dict[str, float]]:
    """Devuelve velas ascendentes por tiempo, SOLO cerradas (descarta la última en curso)."""
    data = _get("/openApi/swap/v3/quote/klines", {"symbol": symbol, "interval": interval, "limit": limit})
    if not isinstance(data, list) or len(data) < 3:
        return []
    rows = []
    for k in data:
        if isinstance(k, dict):
            rows.append({"t": int(_f(k.get("time"))), "o": _f(k.get("open")), "h": _f(k.get("high")),
                         "l": _f(k.get("low")), "c": _f(k.get("close")), "v": _f(k.get("volume"))})
    rows.sort(key=lambda x: x["t"])
    return rows[:-1]


def get_open_interest(symbol: str) -> Optional[float]:
    data = _get("/openApi/swap/v2/quote/openInterest", {"symbol": symbol})
    if isinstance(data, dict) and data.get("openInterest") not in (None, ""):
        v = _f(data.get("openInterest"))
        return v if v > 0 else None
    return None
