"""Detector de pumps en MEXC y BingX. Solo avisa: no opera ni necesita claves de los exchanges."""
import argparse
import logging
import os
import sys
import threading
import time

import alerts
import database
import detectors
import exchanges
from config import (ALERT_TRAPS, COOLDOWN_HOURS, ENABLE_DASHBOARD, LOG_LEVEL, PORT,
                    REALERT_GAIN_PCT, SCAN_INTERVAL_SECONDS, SUMMARY_HOURS)

logger = logging.getLogger("bot")

def in_cooldown(s: dict) -> bool:
    """No repite la misma moneda, salvo que haya seguido subiendo con fuerza."""
    last = database.last_signal(s["base"], s["kind"])
    if not last:
        return False
    ts, price = last
    return time.time() - ts < COOLDOWN_HOURS * 3600 and s["price"] < price * (1 + REALERT_GAIN_PCT / 100)

def scan(clients: dict, history, dry_run: bool = False) -> list:
    tickers = exchanges.fetch_tickers(clients)
    if not tickers:
        logger.error("Sin datos de MEXC ni BingX: revisa la conexión a internet.")
    candidates = detectors.select_candidates(tickers, history)
    logger.info(f"{len(tickers)} mercados revisados · {len(candidates)} candidatas")
    caps = exchanges.market_caps({base: main.price for base, main, _, _ in candidates})
    signals = []
    for candidate in candidates:
        try:
            signal = detectors.analyze(clients, candidate, caps.get(candidate[0]))
        except Exception as e:
            logger.warning(f"{candidate[0]}: {type(e).__name__}: {str(e)[:150]}")
            continue
        if signal:
            signals.append(signal)
    signals.sort(key=lambda s: s["score"], reverse=True)
    if dry_run:
        return signals
    for s in signals:
        if s["kind"] not in ("PUMP", "TRAMPA") or in_cooldown(s):
            continue
        if s["kind"] == "TRAMPA" and not ALERT_TRAPS:
            database.save_signal(s)  # no se avisa, pero se mide para comprobar el filtro
        elif alerts.send(alerts.format_signal(s)):
            database.save_signal(s)
            logger.info(f"Aviso enviado: {s['base']} ({s['kind']}, {s['score']})")
    return signals

def start_dashboard() -> str:
    """Arranca el dashboard en un hilo aparte. Si falla, el bot sigue funcionando. Devuelve su URL pública."""
    if not ENABLE_DASHBOARD:
        return ""
    try:
        import dashboard
        threading.Thread(target=dashboard.run, daemon=True, name="dashboard").start()
    except Exception:
        logger.exception("No se pudo arrancar el dashboard (el bot continúa sin él)")
        return ""
    domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()  # Railway la define al generar un dominio
    return f"https://{domain}" if domain else f"http://localhost:{PORT}"

def main():
    parser = argparse.ArgumentParser(description="Detector de pumps en MEXC y BingX")
    parser.add_argument("--once", action="store_true", help="un escaneo por pantalla, sin Telegram")
    parser.add_argument("--stats", action="store_true", help="resultados de las señales pasadas")
    parser.add_argument("--grid", action="store_true",
                        help="prueba otras combinaciones objetivo/stop con las señales guardadas (sin red)")
    parser.add_argument("--backfill", action="store_true",
                        help="completa los datos realistas de señales antiguas y muestra los resultados")
    args = parser.parse_args()
    logging.basicConfig(level=LOG_LEVEL, format="%(asctime)s [%(levelname)s] %(message)s",
                        stream=sys.stdout)  # Railway marca como error todo lo que sale por stderr

    database.init_db()
    clients = exchanges.create_clients()
    history = detectors.PriceHistory()

    if args.stats:
        database.evaluate_pending(clients)
        print(alerts.plain(database.stats()))
        return
    if args.grid:
        for kind in ("PUMP", "TRAMPA"):
            print(database.grid_report(kind), end="\n\n")
        return
    if args.backfill:
        print(f"{database.backfill(clients, limit=1000)} señales antiguas completadas")
        print(alerts.plain(database.stats()))
        return
    if args.once:
        signals = scan(clients, history, dry_run=True)
        for s in signals:
            print(alerts.plain(alerts.format_signal(s)), end="\n\n")
        if not signals:
            print("No hay candidatas ahora mismo.")
        return
    dashboard_url = start_dashboard()
    if not alerts.send(alerts.startup_message(dashboard_url)):
        raise SystemExit("Telegram no funciona: revisa TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID")

    next_eval = next_summary = 0
    while True:
        started = time.time()
        try:
            signals = scan(clients, history)
            if started >= next_eval:
                database.evaluate_pending(clients)
                database.backfill(clients)  # completa de a poco las señales medidas con el método antiguo
                next_eval = started + 1800
            if SUMMARY_HOURS and started >= next_summary:
                alerts.send(alerts.format_summary(signals, database.stats()))
                next_summary = started + SUMMARY_HOURS * 3600
        except Exception:
            logger.exception("Error en el escaneo")
        time.sleep(max(10, SCAN_INTERVAL_SECONDS - (time.time() - started)))

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Bot detenido.")
