"""Pre-Pump Scanner BingX v2.1 — candidato -> confirmación 5m -> ENTRADA CONFIRMADA (Telegram)."""
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

import bingx_client as bx
import confirm
import scanner
import telegram_notifier as tg
import tracker
from config import (
    ALERT_COOLDOWN_SECONDS, ALIGN_DELAY_SECONDS, ALIGN_TO_CANDLE, CONFIRM_MAX_WAIT_CANDLES,
    EXCLUDE_SYMBOLS, KLINE_INTERVAL, KLINE_LIMIT, LOG_LEVEL, MAX_24H_CHANGE_PERCENT,
    MAX_ALERTS_PER_SCAN, MAX_OPEN_ENTRIES, MIN_QUOTE_VOLUME_USD, MIN_SCORE,
    SCAN_INTERVAL_SECONDS, SEND_CANCEL_MESSAGES, TOP_SYMBOLS, WORKERS,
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


def process_pending(btc_kl: List[Dict[str, float]], prices: Dict[str, float]) -> None:
    """Evalúa cada candidato pendiente con las velas cerradas posteriores a la alerta."""
    for sym, p in list(confirm.PENDING.items()):
        try:
            kl = bx.get_klines(sym, KLINE_INTERVAL, KLINE_LIMIT)
            status, info = confirm.check(p, kl, btc_kl, time.time())
            if status == "wait":
                continue
            confirm.drop(sym)
            if status == "confirmed":
                if tracker.sl_blocked(sym) or tracker.has_open(sym) or tracker.open_entries() >= MAX_OPEN_ENTRIES:
                    tracker.count("bloqueadas")
                    logger.info(f"⛔ {sym} confirmada pero bloqueada (revancha/posición abierta/máx. abiertas)")
                    continue
                entry = confirm.build_entry(p, info, prices.get(sym))
                if tg.send_entry(entry):
                    tracker.add(entry, "ENTRADA")
                    tracker.count("confirmadas")
                    logger.info(f"✅ ENTRADA {entry['side']} {sym} ({entry['kind']})")
            else:
                tracker.count("canceladas" if status == "cancel" else "expiradas")
                logger.info(f"{status.upper()} {sym}: {info['reason']}")
                if SEND_CANCEL_MESSAGES:
                    tg.send_cancel(sym, p["side"], status, info["reason"])
        except Exception as e:
            logger.error(f"Error en pendiente {sym}: {e}")


def scan_once() -> None:
    t0 = time.time()
    tickers = bx.get_tickers()
    if not tickers:
        logger.warning("Sin tickers de BingX; reintento en el próximo ciclo")
        return
    prices = {t["symbol"]: bx._f(t.get("lastPrice")) for t in tickers if t.get("symbol")}
    tracker.update(prices)

    btc_kl = bx.get_klines("BTC-USDT", KLINE_INTERVAL, KLINE_LIMIT)
    process_pending(btc_kl, prices)

    universe = build_universe(tickers)
    funding = bx.get_funding_all()
    logger.info(f"🔄 Escaneando {len(universe)} perpetuos · {len(confirm.PENDING)} candidatos pendientes")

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
        sym = r["symbol"]
        if sym in confirm.PENDING or tracker.has_open(sym) or tracker.sl_blocked(sym):
            continue
        if now - _last_alert.get(sym, 0) < ALERT_COOLDOWN_SECONDS:
            continue
        if tg.send_candidate(r, CONFIRM_MAX_WAIT_CANDLES):
            _last_alert[sym] = time.time()
            confirm.add_pending(r)
            tracker.add(r, "ALERTA")
            tracker.count("alertas")
            sent += 1
            time.sleep(1)
    logger.info(f"✅ Ciclo en {time.time() - t0:.0f}s · {sent} candidatos nuevos")


def main() -> None:
    tracker.load()
    confirm.load()
    tg.send_startup(f"Universo {TOP_SYMBOLS} perpetuos · ciclo {SCAN_INTERVAL_SECONDS}s · score mín {MIN_SCORE:.0f} · "
                    f"confirmación {CONFIRM_MAX_WAIT_CANDLES * 5} min · el OI necesita ~15 min de historial tras cada arranque")
    while True:
        t = time.time()
        try:
            scan_once()
        except KeyboardInterrupt:
            break
        except Exception as e:
            logger.exception(f"Error crítico: {e}")
        if ALIGN_TO_CANDLE:   # despierta justo tras el cierre de la vela de 5m
            wait = SCAN_INTERVAL_SECONDS - (time.time() % SCAN_INTERVAL_SECONDS) + ALIGN_DELAY_SECONDS
        else:
            wait = SCAN_INTERVAL_SECONDS - (time.time() - t)
        time.sleep(max(5, wait))


if __name__ == "__main__":
    main()
