"""Pre-Pump Scanner BingX v2 — detecta acumulación antes de la ruptura y avisa por Telegram."""
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

import bingx_client as bx
import scanner
import telegram_notifier as tg
import tracker
from config import (
    ALERT_COOLDOWN_SECONDS, EXCLUDE_SYMBOLS, KLINE_INTERVAL, KLINE_LIMIT, LOG_LEVEL,
    MAX_24H_CHANGE_PERCENT, MAX_ALERTS_PER_SCAN, MIN_QUOTE_VOLUME_USD, MIN_SCORE,
    SCAN_INTERVAL_SECONDS, TOP_SYMBOLS, WORKERS,
)

logging.basicConfig(level=getattr(logging, LOG_LEVEL.upper(), logging.INFO),
                    format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
logger = logging.getLogger("main")

_last_alert: Dict[str, float] = {}


def build_universe(tickers: List[Dict[str, Any]]) -> List[str]:
    rows = []
    for t in tickers:
        sym = t.get("symbol", "")
        if not sym.endswith("-USDT") or sym.upper() in EXCLUDE_SYMBOLS:
            continue
        qv = bx._f(t.get("quoteVolume"))
        chg = abs(bx._f(t.get("priceChangePercent")))
        if qv < MIN_QUOTE_VOLUME_USD or chg > MAX_24H_CHANGE_PERCENT:
            continue
        rows.append((qv, sym))
    rows.sort(reverse=True)
    return [s for _, s in rows[:TOP_SYMBOLS]]


def scan_once() -> None:
    t0 = time.time()
    tickers = bx.get_tickers()
    if not tickers:
        logger.warning("Sin tickers de BingX; reintento en el próximo ciclo")
        return
    prices = {t["symbol"]: bx._f(t.get("lastPrice")) for t in tickers if t.get("symbol")}
    tracker.update(prices)

    universe = build_universe(tickers)
    funding = bx.get_funding_all()
    btc_kl = bx.get_klines("BTC-USDT", KLINE_INTERVAL, KLINE_LIMIT)
    logger.info(f"🔄 Escaneando {len(universe)} perpetuos...")

    def fetch(sym: str):
        return sym, bx.get_klines(sym, KLINE_INTERVAL, KLINE_LIMIT), bx.get_open_interest(sym)

    now = time.time()
    results: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for sym, kl, oi in ex.map(fetch, universe):
            try:
                scanner.record_oi(sym, now, oi)
                r = scanner.analyze(sym, kl, btc_kl, funding.get(sym), now)
                if r:
                    results.append(r)
            except Exception as e:
                logger.error(f"Error analizando {sym}: {e}")

    results.sort(key=lambda r: r["score"], reverse=True)
    top = ", ".join(f"{r['symbol'].replace('-USDT', '')}:{r['score']:.0f}" for r in results[:5]) or "—"
    logger.info(f"📊 {len(results)} con volumen anómalo | top: {top}")

    sent = 0
    for r in results:
        if sent >= MAX_ALERTS_PER_SCAN or r["score"] < MIN_SCORE:
            break
        if now - _last_alert.get(r["symbol"], 0) < ALERT_COOLDOWN_SECONDS:
            continue
        if tg.send_signal(r):
            _last_alert[r["symbol"]] = time.time()
            tracker.add(r)
            sent += 1
            time.sleep(1)
    logger.info(f"✅ Ciclo en {time.time() - t0:.0f}s · {sent} señales enviadas")


def main() -> None:
    tracker.load()
    tg.send_startup(f"Universo {TOP_SYMBOLS} perpetuos · ciclo {SCAN_INTERVAL_SECONDS}s · score mín {MIN_SCORE:.0f} · "
                    "el OI necesita ~15 min de historial tras cada arranque")
    while True:
        t = time.time()
        try:
            scan_once()
        except KeyboardInterrupt:
            break
        except Exception as e:
            logger.exception(f"Error crítico: {e}")
        time.sleep(max(5, SCAN_INTERVAL_SECONDS - (time.time() - t)))


if __name__ == "__main__":
    main()
