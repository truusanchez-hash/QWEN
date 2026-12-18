# Detector de pumps — MEXC y BingX

Revisa todos los pares USDT (spot y futuros perpetuos) de MEXC y BingX y avisa por Telegram de las subidas que vienen acompañadas de volumen y liquidez. Si el token también existe en un DEX, comprueba además su contrato con GoPlus y le pone un **Trust Score** de 0 a 100. Incluye un dashboard web con las señales y sus resultados reales. **Solo avisa: no opera y no necesita claves de los exchanges.**

## Cómo decide

1. Cada 2 minutos mira los precios. Son candidatas las que suben **+15% en 24h** o **+5% en 10 minutos**, con al menos 1 M$ de volumen diario (analiza las 25 más fuertes).
2. Para cada una lee velas de 5 min y 1 h, libro de órdenes y funding, y la puntúa de 0 a 100:

| Señal | Puntos |
|---|---|
| Volumen de la última hora frente a lo normal | 30 |
| Subida en 1 h | 15 |
| Presión compradora (velas de 5 min) | 15 |
| Subida en 15 min | 10 |
| Cerca del máximo de 24h | 10 |
| Más compras que ventas en el libro | 10 |
| Volumen en MEXC y BingX a la vez | 10 |

3. Si sale como PUMP o TRAMPA, busca el token en DexScreener y lo revisa en GoPlus (ver más abajo). Un riesgo grave del contrato convierte el PUMP en TRAMPA.

| Resultado | Cuándo | ¿Avisa? |
|---|---|---|
| 🚀 PUMP CONFIRMADO | 60 puntos o más, volumen ≥ 3x lo normal y subiendo en la última hora | Sí |
| ⚠️ POSIBLE TRAMPA | Libro fino, spread ancho, rechazo con volumen o riesgo grave en el contrato | Solo con `ALERT_TRAPS=true` |
| 📉 Agotado | Cae más del 12% desde el máximo | En el resumen |
| 👀 Sin confirmar | El resto | En el resumen |

Al arrancar y cada 4 horas envía un resumen de los pumps del día.

## Seguridad on-chain: Trust Score

Solo se consulta para señales PUMP o TRAMPA, y solo para tokens EVM (Ethereum, BSC, Polygon, Arbitrum, Base, Optimism, Avalanche). El token del DEX se acepta únicamente si el símbolo coincide **y** su precio se parece al del exchange (mismo símbolo no implica mismo token). Si no hay coincidencia, el bot sigue sin esa parte y no inventa datos.

El Trust Score solo puntúa lo que GoPlus sabe: un dato desconocido no cuenta como seguro.

| Factor | Puntos |
|---|---|
| Código abierto | +15 |
| No es proxy (+5 si lo es pero no puede recuperar el control) | +10 |
| No es mintable | +15 |
| Impuestos no modificables | +10 |
| Transferencias no pausables | +10 |
| Impuestos: menos de 5% / menos de 10% / más de 20% | +15 / +10 / −20 |
| Top 10 holders (sin contratos ni quema): menos de 30% / menos de 50% / más | +15 / +5 / −15 |
| Liquidez DEX bloqueada o quemada: más de 80% / más de 50% / nada | +15 / +10 / −30 |
| Más de 1000 holders / más de 100 | +5 / +3 |

Honeypot, imposibilidad de vender todo el saldo, estafa de airdrop o un dueño que puede modificar saldos dan **0** directamente.

**Riesgos graves (→ TRAMPA, riesgo CRÍTICO):** los cuatro anteriores, impuesto de venta superior a `MAX_TAX_PCT` (20%) y Trust Score por debajo de `MIN_TRUST_SCORE` (30).

**Avisos (no cambian el tipo):** impuestos altos, contrato sin verificar, mintable, proxy, impuestos modificables, transferencias pausables, lista negra, holders concentrados, liquidez sin bloquear, liquidez DEX baja o muy pequeña frente al market cap, par creado hace pocos días, y futuros moviendo más de `FUTURES_SPOT_RATIO` veces el volumen spot.

El **riesgo** de cada señal (LOW, MEDIUM, HIGH, CRITICAL) sale de todo lo anterior: CRITICAL si hay riesgo grave del contrato; HIGH si hay cualquier otro riesgo o el Trust Score es menor de 50; MEDIUM si hay 2 avisos o más, o el Trust Score es menor de 70; LOW en el resto.

El Trust Score mide el contrato, no la fuerza del pump: son dos números distintos y el bot no los mezcla.

## Dashboard

Una página con las últimas señales (filtrables por tipo y riesgo), el medidor de Trust Score de cada una, la tabla de resultados medidos y la de **resultado realista** (con retraso, costes y comparación con BTC). Se actualiza sola cada 30 segundos.

- En local: <http://localhost:8080> al ejecutar `python main.py`.
- En Railway: la URL que generes en Networking (paso 5 de abajo).
- Si la URL es pública, define `DASHBOARD_PASSWORD` (usuario `admin`, o el que pongas en `DASHBOARD_USER`).
- `ENABLE_DASHBOARD=false` lo desactiva. Si el dashboard fallara, el bot sigue funcionando.
- `/health` responde siempre, sin contraseña, por si quieres vigilarlo con un monitor externo.

## Instalación local (Python 3.10 o superior)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

En `.env` pon `TELEGRAM_BOT_TOKEN` (lo da @BotFather con `/newbot`) y `TELEGRAM_CHAT_ID` (escribe a tu bot y abre `https://api.telegram.org/bot<TOKEN>/getUpdates`). **No subas nunca `.env` a GitHub.**

```bash
python main.py --once    # un escaneo por pantalla, sin Telegram (para probar)
python main.py           # en marcha continua (con dashboard)
python main.py --stats   # qué habría pasado con las señales anteriores
python main.py --grid    # prueba otras combinaciones objetivo/stop con las señales guardadas (sin red)
python main.py --backfill  # completa los datos realistas de las señales antiguas
python -m unittest test_core          # pruebas, sin red
```

## Subir a GitHub

```bash
git init
git add .
git commit -m "Bot de pumps con Trust Score y dashboard"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/TU_REPO.git
git push -u origin main
```

`.gitignore` ya excluye `.env` y las bases de datos. Comprueba con `git status` que `.env` no aparece antes de hacer commit.

## Desplegar en Railway

1. Sube el proyecto a GitHub (paso anterior).
2. En Railway: **New Project → Deploy from GitHub repo** y elige el repositorio. Railway detecta el `Dockerfile` y lo construye solo.
3. En la pestaña **Variables** del servicio añade `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`. Recomendado: `DASHBOARD_PASSWORD`. El resto es opcional (todas las variables de `.env.example` valen).
4. **Crea un volumen** (clic derecho en el lienzo del proyecto → Volume, conéctalo al servicio) con ruta de montaje `/data`. El bot detecta el volumen y guarda ahí `bot_history.db`. Sin volumen, el historial se borra en cada despliegue y las estadísticas nunca llegan a acumularse.
5. En **Settings → Networking → Generate Domain** para abrir el dashboard desde el navegador (Railway le asigna el puerto).
6. Mira **Deployments → Logs**: debe aparecer `Base de datos lista: /data/bot_history.db` y, en Telegram, el mensaje «Bot de pumps MEXC/BingX iniciado».

Si Telegram falla al arrancar, el proceso termina con un mensaje claro en los logs; Railway lo reintenta hasta 10 veces. Si los logs muestran errores 403 o 451 de los exchanges, prueba a cambiar la región del servicio en Settings.

## Medición realista

La tabla «Resultados medidos» mira cada señal al precio exacto en que la detectó el bot y sin comisiones. Es optimista: tú entras minutos después de leer Telegram y operar cuesta dinero. Por eso, al medir cada señal (24 h después), el bot guarda además:

| Dato | Qué es |
|---|---|
| Entrada con retraso | Simula entrar en la apertura de la primera vela de 5 min que abre a partir de `ENTRY_DELAY_MINUTES` (5 por defecto; con velas de 5 min la entrada cae entre 5 y 10 min tras el aviso). Objetivo y stop se cuentan desde ese precio |
| Costes | `2 × (FEE_PCT + SLIPPAGE_PCT)`: 0,6 % por operación por defecto. Se descuentan al consultar, así que si los cambias se aplican a todo el historial |
| Margen de error | La «esperanza por operación» lleva un «±» (intervalo al 95 %). Si el rango incluye el 0, no hay ventaja demostrada |
| BTC | Retorno de BTC/USDT en la misma ventana (1 h, 4 h y 24 h) y el «exceso» de la moneda sobre BTC. Separa «el mercado cayó» de «la señal no funciona» |
| Tiempo hasta el máximo y el mínimo | Mediana de minutos desde el aviso. Un máximo a los pocos minutos significa que el bot llega tarde |
| Recorrido completo | Las velas de 5 min de las 24 h siguientes (apertura, máximo, mínimo y cierre en %), unos 8 KB por señal |

Con el recorrido guardado, `python main.py --grid` prueba objetivos de +5 % a +20 % y stops de -3 % a -10 % sin pedir nada a los exchanges, y te dice qué porcentaje de objetivos necesitas para no perder («equilibrio»). **Cuidado:** son 20 combinaciones sobre las mismas señales, y con pocas señales alguna saldrá bien por azar. Sirve para entender la forma del problema, no para elegir «la mejor»: si una combinación parece buena, compruébala con señales nuevas.

Las señales medidas antes de esta versión no tienen estos datos. Mientras el bot está en marcha va completando unas 10 cada 30 minutos (empezando por las más recientes), siempre que el exchange aún sirva velas de 5 min de esa fecha; `python main.py --backfill` lo hace de golpe. Las que el exchange ya no sirve se quedan solo con el método antiguo. Hasta que haya señales con datos realistas, esas tablas salen vacías.

## Afinar con datos reales

Los umbrales son un punto de partida, **no están validados**. El bot guarda cada señal (también las trampas no avisadas) y, 24 h después, comprueba con velas reales si el precio tocó antes +10% o -5%. Tras unos días mira `--stats` o las tablas del dashboard:

- Empieza por el **resultado realista**: si la esperanza por operación es negativa, o su «±» incluye el 0, la señal no tiene ventaja demostrada. Con menos de unas 300 señales medidas casi nunca se puede distinguir una ventaja pequeña del azar.
- Mira el «exceso vs BTC»: si la moneda cae menos que el mercado pero sigue cayendo, el problema no es el mercado.
- Si PUMP no sale claramente mejor que TRAMPA, o el stop salta más que el objetivo, sube `MIN_SCORE` / `MIN_RVOL` o no te fíes de la señal. Cambia **un** umbral cada vez y espera a tener muestra antes de tocar otro.
- Lo mismo vale para el Trust Score: no hay evidencia de que prediga nada hasta que lo midas aquí.

## Archivos

- `main.py`: bucle, comandos y arranque del dashboard
- `exchanges.py`: datos de MEXC, BingX y CoinGecko
- `detectors.py`: candidatas, indicadores, puntuación y riesgo
- `onchain.py`: DexScreener, GoPlus y Trust Score
- `alerts.py`: mensajes de Telegram
- `database.py`: historial, resultados y consultas del dashboard
- `dashboard.py`, `index.html`, `style.css`, `script.js`: dashboard web
- `config.py`: ajustes (todos se cambian en `.env` o en las variables de Railway)
- `Dockerfile`, `railway.json`: despliegue
- `test_core.py`: pruebas sin red

Todo está en una sola carpeta, sin subcarpetas. Los archivos que empiezan por punto (`.gitignore`, `.env.example`, `.dockerignore`) están ocultos en algunos sistemas: actívalos en el explorador si no los ves.

## Limitaciones

- Necesita estar en marcha para cazar arrancadas (los primeros minutos no tiene referencia).
- La seguridad on-chain solo cubre tokens EVM con par en un DEX. Para Solana y para monedas que solo existen en el exchange no hay Trust Score (se muestra «Sin datos on-chain»).
- GoPlus y DexScreener son APIs gratuitas con límites no garantizados. Las respuestas se guardan en memoria (10 min y 6 h) para no repetir consultas; si fallan, el bot sigue sin esos datos.
- Las acciones y divisas tokenizadas se filtran por nombre y etiquetas; alguna podría colarse.
- El volumen de los exchanges puede estar inflado; el bot solo lo advierte cuando es desproporcionado frente al libro de órdenes.
- Los costes de la medición realista (comisión y deslizamiento) son supuestos y no incluyen el funding de los futuros. La entrada simulada usa velas de 5 min, así que su resolución es de unos 5 min.
- En la simulación, si objetivo y stop caen en la misma vela de 5 min se cuenta el stop, y la salida se supone exactamente en el nivel (sin saltos de precio).
- Las señales deslistadas (sin datos) quedan fuera de todas las estadísticas, y suelen ser las peores: los resultados reales pueden ser algo peores.
- El recorrido guardado ocupa unos 8 KB por señal: la base de datos crece unos pocos MB al mes.
- Si un exchange cambia su API, actualiza `ccxt` (`pip install -U ccxt`).

## Aviso

Herramienta informativa, no es asesoramiento financiero. Muchos pumps se desploman en minutos.
