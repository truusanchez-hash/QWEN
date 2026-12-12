"""Bot Detector de Trampas de Liquidez - Crypto Market Scanner."""
import logging
import time
from typing import Dict

from alerts import send_startup_message, send_telegram_alert
from config import (
    ALERT_COOLDOWN_SECONDS, LOG_LEVEL, MIN_GAIN_PERCENT, MIN_MARKET_CAP,
    SCAN_INTERVAL_SECONDS,
)
from detectors import analyze_coin, get_top_gainers

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

_last_alert: Dict[str, float] = {}


def scan_market() -> None:
    logger.info("🔄 Iniciando escaneo del mercado...")
    coins = get_top_gainers()
    if not coins:
        logger.warning("No se pudieron obtener datos de CoinGecko.")
        return
    logger.info(f"📊 Analizando {len(coins)} monedas candidatas...")
    sent = 0
    now = time.time()
    for coin in coins:
        symbol = (coin.get("symbol") or "???").upper()
        try:
            if now - _last_alert.get(symbol, 0) < ALERT_COOLDOWN_SECONDS:
                continue
            result = analyze_coin(coin)
            if result and result.get("alert"):
                if send_telegram_alert(result):
                    _last_alert[symbol] = time.time()
                    sent += 1
                time.sleep(2)
        except Exception as e:
            logger.error(f"Error analizando {symbol}: {e}")
    logger.info(f"✅ Escaneo completado. {sent} alertas enviadas.")


def main() -> None:
    logger.info("🚀 Bot Detector de Trampas de Liquidez iniciado")
    logger.info(f"⏱️ Intervalo: {SCAN_INTERVAL_SECONDS}s | Subida mín: {MIN_GAIN_PERCENT}% | MC mín: ${MIN_MARKET_CAP:,.0f}")
    send_startup_message()
    while True:
        try:
            scan_market()
        except KeyboardInterrupt:
            logger.info("⏹️ Bot detenido.")
            break
        except Exception as e:
            logger.exception(f"Error crítico: {e}")
        time.sleep(SCAN_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
