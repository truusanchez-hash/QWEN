# Pre-Pump Scanner BingX v2

Escanea cada 5 min los perpetuos USDT de BingX (API pública, sin API key) y avisa por Telegram de monedas con **acumulación antes de la ruptura**.

## Score 0-100
Volumen relativo (25) · Compresión ATR previa (15) · Ruptura rango 3h (10) · Open Interest (25) · Funding (10) · Fuerza vs BTC (10) · No extendida (5).
Puerta dura: volumen relativo ≥ `MIN_REL_VOL`. Penaliza x0.6 si ya subió/bajó mucho. Si falta OI/funding, se reescala.

## Seguimiento
Cada señal se sigue a 1h / 4h / 24h (PnL, MFE, MAE, SL/TP tocado) y se envía resumen de acierto cada 24h.

## Railway
1. Sube estos archivos a la raíz de un repo de GitHub.
2. Railway → Deploy from GitHub repo.
3. Variables: `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` (resto opcional, ver `.env.example`).
4. El OI necesita ~15 min de historial tras cada arranque.

Señales informativas; el bot no ejecuta órdenes.
