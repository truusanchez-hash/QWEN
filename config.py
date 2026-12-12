"""Configuración centralizada (todo por variables de entorno)."""
import os


def _f(name, default):
    return float(os.getenv(name, str(default)))


def _i(name, default):
    return int(float(os.getenv(name, str(default))))


def _l(name, default):
    return [s.strip().upper() for s in os.getenv(name, default).split(",") if s.strip()]


# --- Telegram ---
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# --- Universo ---
TOP_SYMBOLS = _i("TOP_SYMBOLS", 150)                 # nº de perpetuos a escanear (por volumen 24h)
MIN_QUOTE_VOLUME_USD = _f("MIN_QUOTE_VOLUME_USD", 3_000_000)
EXCLUDE_SYMBOLS = _l("EXCLUDE_SYMBOLS", "BTC-USDT,ETH-USDT,USDC-USDT")
MAX_24H_CHANGE_PERCENT = _f("MAX_24H_CHANGE_PERCENT", 40)  # ignora lo que ya explotó

# --- Escaneo ---
SCAN_INTERVAL_SECONDS = _i("SCAN_INTERVAL_SECONDS", 300)
KLINE_INTERVAL = os.getenv("KLINE_INTERVAL", "5m")
KLINE_LIMIT = _i("KLINE_LIMIT", 330)
MAX_RPS = _f("MAX_RPS", 8)                           # límite de peticiones/seg a BingX
WORKERS = _i("WORKERS", 6)

# --- Puntuación / filtros ---
MIN_SCORE = _f("MIN_SCORE", 65)
MIN_REL_VOL = _f("MIN_REL_VOL", 2.0)                 # volumen reciente / mediana 24h (puerta dura)
OI_LOOKBACK_MIN = _i("OI_LOOKBACK_MIN", 60)
OI_MIN_HISTORY_MIN = _i("OI_MIN_HISTORY_MIN", 15)
MAX_MOVE_1H_PERCENT = _f("MAX_MOVE_1H_PERCENT", 6)   # más que esto = "tarde", penaliza
MAX_ALERTS_PER_SCAN = _i("MAX_ALERTS_PER_SCAN", 5)
ALERT_COOLDOWN_SECONDS = _i("ALERT_COOLDOWN_SECONDS", 14400)

# --- Niveles sugeridos ---
SL_ATR_MULT = _f("SL_ATR_MULT", 3.0)
TP1_R = _f("TP1_R", 1.5)
TP2_R = _f("TP2_R", 3.0)

# --- Seguimiento ---
TRACKER_FILE = os.getenv("TRACKER_FILE", "/tmp/tracker.json")
SUMMARY_INTERVAL_HOURS = _f("SUMMARY_INTERVAL_HOURS", 24)

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
