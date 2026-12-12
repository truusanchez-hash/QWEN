"""Configuración centralizada (todo por variables de entorno)."""
import os

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "")

MIN_GAIN_PERCENT = float(os.getenv("MIN_GAIN_PERCENT", "15.0"))
MIN_MARKET_CAP = float(os.getenv("MIN_MARKET_CAP", "5000000"))
MAX_LIQUIDITY_USD = float(os.getenv("MAX_LIQUIDITY_USD", "500000"))
MAX_LIQUIDITY_RATIO = float(os.getenv("MAX_LIQUIDITY_RATIO", "0.05"))
FUTURES_SPOT_RATIO_THRESHOLD = float(os.getenv("FUTURES_SPOT_RATIO_THRESHOLD", "3.0"))
MAX_SELL_TAX_PERCENT = float(os.getenv("MAX_SELL_TAX_PERCENT", "10.0"))

SCAN_INTERVAL_SECONDS = int(os.getenv("SCAN_INTERVAL_SECONDS", "900"))
TOP_GAINERS_COUNT = int(os.getenv("TOP_GAINERS_COUNT", "30"))
CANDIDATE_POOL = int(os.getenv("CANDIDATE_POOL", "250"))
ALERT_COOLDOWN_SECONDS = int(os.getenv("ALERT_COOLDOWN_SECONDS", "21600"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

COINGECKO_BASE_URL = "https://api.coingecko.com/api/v3"
DEXSCREENER_BASE_URL = "https://api.dexscreener.com/latest/dex"
