# Bot Detector de Trampas de Liquidez

Escanea cada 15 min las monedas con mayor subida 24h y envía alertas a Telegram si detecta liquidez frágil, ratio Liq/MC bajo, volumen de futuros anómalo, honeypot o impuesto de venta abusivo.

## Railway
1. Sube estos archivos a la raíz de un repo GitHub.
2. Railway → New Project → Deploy from GitHub repo.
3. Variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (resto opcional, ver `.env.example`).
4. Se ejecuta como worker: `python main.py`.
