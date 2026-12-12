# Pre-Pump Scanner BingX v2.1

Flujo en 2 pasos sobre perpetuos USDT de BingX (API pública, sin API key):

1. **👀 CANDIDATO** — score 0-100 (volumen relativo, OI, compresión, ruptura, funding, fuerza vs BTC). Aún no es entrada.
2. **✅ ENTRADA CONFIRMADA** — en las siguientes 6 velas de 5m (30 min) espera:
   - **Pullback:** toca el borde roto / EMA20, mantiene y cierra con rechazo a favor.
   - **Continuación:** cierre más allá de la vela de alerta, con volumen ≥ 1.5x y sin perseguir (> 2 ATR).
   - **Cancela:** cierre bajo el nivel de invalidación o volumen que se seca. **Expira** a los 30 min.
   - **Aplaza:** BTC 15m en contra (> 0.3%) o ±5 min alrededor del funding (00/08/16 UTC).
   - **Bloquea:** máx. 3 entradas abiertas, sin revancha tras SL (24h), sin duplicar posición.

Cada entrada incluye SL estructural (mín. 1 ATR), TP1 1.5R (cierra 50% + BE), TP2 3R y nocional sugerido
por riesgo fijo (`RISK_PER_TRADE_PERCENT`), reducido según el tramo del score y a la mitad si el stop supera `MAX_RISK_PERCENT`.

Seguimiento a 1h/4h/24h (PnL, MFE, MAE, SL/TP1/TP2/BE) y resumen diario con tasa de confirmación y acierto por tramo de score.
El seguimiento usa precios de cada ciclo (5 min): es una aproximación, no el tick a tick.

## Railway
1. Sube estos archivos a la raíz de un repo de GitHub.
2. Railway → Deploy from GitHub repo.
3. Variables: `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` (resto opcional, ver `.env.example`).
4. Opcional: Volume en `/data` + `TRACKER_FILE=/data/tracker.json` + `PENDING_FILE=/data/pending.json`.
5. El OI necesita ~15 min de historial tras cada arranque.

Señales informativas; el bot no ejecuta órdenes.
