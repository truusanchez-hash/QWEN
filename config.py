"""Configuración: se lee del archivo .env o de las variables de entorno (todo tiene valor por defecto)."""
import os

from dotenv import load_dotenv

load_dotenv()

def _s(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default

def _f(name: str, default: float) -> float:
    return float(_s(name, str(default)))

def _b(name: str, default: bool) -> bool:
    return _s(name, str(default)).lower() in ("1", "true", "yes", "si", "sí")

TELEGRAM_BOT_TOKEN = _s("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _s("TELEGRAM_CHAT_ID")
COINGECKO_API_KEY = _s("COINGECKO_API_KEY")  # opcional, solo para mostrar market cap
EXCHANGES = [e.strip() for e in _s("EXCHANGES", "mexc,bingx").lower().split(",") if e.strip()]

# Qué monedas se analizan
SCAN_INTERVAL_SECONDS = _f("SCAN_INTERVAL_SECONDS", 120)
MIN_CHANGE_24H = _f("MIN_CHANGE_24H", 15)
MIN_CHANGE_SHORT = _f("MIN_CHANGE_SHORT", 5)      # arrancada en pocos minutos
SHORT_WINDOW_MINUTES = _f("SHORT_WINDOW_MINUTES", 10)
MIN_VOLUME_USD = _f("MIN_VOLUME_USD", 1_000_000)
MAX_CANDIDATES = int(_f("MAX_CANDIDATES", 25))

# Cuándo es un pump confirmado o una trampa
MIN_SCORE = _f("MIN_SCORE", 60)
MIN_RVOL = _f("MIN_RVOL", 3)
MIN_DEPTH_USD = _f("MIN_DEPTH_USD", 20_000)
MAX_SPREAD_PCT = _f("MAX_SPREAD_PCT", 0.8)
MAX_DROP_FROM_HIGH_PCT = _f("MAX_DROP_FROM_HIGH_PCT", 12)
FUTURES_SPOT_RATIO = _f("FUTURES_SPOT_RATIO", 10)  # volumen futuros / spot a partir del cual se avisa

# Seguridad on-chain (DexScreener + GoPlus). Solo aplica a tokens que existen en un DEX EVM
ONCHAIN_ENABLED = _b("ONCHAIN_ENABLED", True)
DEX_PRICE_TOLERANCE_PCT = _f("DEX_PRICE_TOLERANCE_PCT", 25)  # el precio DEX debe parecerse al del exchange
MIN_TRUST_SCORE = _f("MIN_TRUST_SCORE", 30)       # por debajo es TRAMPA (0 = desactivado)
MAX_TAX_PCT = _f("MAX_TAX_PCT", 20)               # impuesto de venta a partir del cual es TRAMPA
MIN_DEX_LIQUIDITY_USD = _f("MIN_DEX_LIQUIDITY_USD", 50_000)
MIN_LIQ_MC_RATIO_PCT = _f("MIN_LIQ_MC_RATIO_PCT", 1)
MAX_TOKEN_AGE_DAYS = _f("MAX_TOKEN_AGE_DAYS", 3)

# Avisos
ALERT_TRAPS = _b("ALERT_TRAPS", False)
COOLDOWN_HOURS = _f("COOLDOWN_HOURS", 6)
REALERT_GAIN_PCT = _f("REALERT_GAIN_PCT", 15)
SUMMARY_HOURS = _f("SUMMARY_HOURS", 4)

# Medición de resultados
TAKE_PROFIT_PCT = _f("TAKE_PROFIT_PCT", 10)
STOP_LOSS_PCT = _f("STOP_LOSS_PCT", 5)
# Medición realista: entras tarde (lees el aviso) y operar cuesta dinero. Son supuestos: ajústalos a tu caso.
ENTRY_DELAY_MINUTES = _f("ENTRY_DELAY_MINUTES", 5)   # lo que tardas en ver el aviso y entrar
FEE_PCT = _f("FEE_PCT", 0.1)                         # comisión por cada lado (compra y venta)
SLIPPAGE_PCT = _f("SLIPPAGE_PCT", 0.2)               # deslizamiento por cada lado (libros finos)
ROUND_TRIP_COST_PCT = round(2 * (FEE_PCT + SLIPPAGE_PCT), 6)   # coste total de entrar y salir
LOG_LEVEL = _s("LOG_LEVEL", "INFO").upper()

# Dashboard web (Railway pone PORT automáticamente)
ENABLE_DASHBOARD = _b("ENABLE_DASHBOARD", True)
HOST = _s("HOST", "0.0.0.0")
PORT = int(_f("PORT", 8080))
DASHBOARD_USER = _s("DASHBOARD_USER", "admin")
DASHBOARD_PASSWORD = _s("DASHBOARD_PASSWORD")     # vacío = sin contraseña
DASHBOARD_ROWS = int(_f("DASHBOARD_ROWS", 100))

# Base de datos: en Railway se guarda en el volumen si existe (si no, se pierde en cada despliegue)
_volume = _s("RAILWAY_VOLUME_MOUNT_PATH")
DB_PATH = _s("DB_PATH") or (os.path.join(_volume, "bot_history.db") if _volume else "bot_history.db")
