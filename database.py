"""Historial de señales y medición de sus resultados reales (SQLite)."""
import json
import logging
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from math import sqrt
from statistics import mean, median, stdev

import exchanges
from config import (DB_PATH, ENTRY_DELAY_MINUTES, ROUND_TRIP_COST_PCT, STOP_LOSS_PCT,
                    TAKE_PROFIT_PCT)

logger = logging.getLogger(__name__)

# Columnas añadidas después de la primera versión: se crean solas en bases de datos antiguas
NEW_COLUMNS = {"severity": "TEXT", "trust_score": "INTEGER", "chain": "TEXT", "contract": "TEXT",
               "liquidity_usd": "REAL", "flags": "TEXT",
               # medición realista: minutos hasta el máximo/mínimo, entrada con retraso, BTC y recorrido
               "t_max_min": "REAL", "t_min_min": "REAL", "entry_price": "REAL", "outcome_d": "TEXT",
               "pnl_gross": "REAL", "btc_ret_1h": "REAL", "btc_ret_4h": "REAL", "btc_ret_24h": "REAL",
               "path": "TEXT"}
RESULT_COLUMNS = ("outcome", "ret_1h", "ret_4h", "ret_24h", "max_up", "max_down")
GRID_TARGETS = (5, 8, 10, 15, 20)  # objetivos (%) que prueba --grid
GRID_STOPS = (3, 5, 8, 10)         # stops (%) que prueba --grid

def _connect():
    return sqlite3.connect(DB_PATH, timeout=15)

def _run(sql: str, params=()) -> list:
    with closing(_connect()) as conn, conn:
        return conn.execute(sql, params).fetchall()

def _query(sql: str, params=()) -> list:
    """Como _run, pero devuelve diccionarios (para el dashboard)."""
    with closing(_connect()) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(sql, params).fetchall()]

def _store(signal_id: int, fields: dict):
    """UPDATE de las columnas dadas. Los nombres salen siempre del código, nunca de datos externos."""
    columns = ", ".join(f"{name}=?" for name in fields)
    _run(f"UPDATE signals SET {columns} WHERE id=?", (*fields.values(), signal_id))

def init_db():
    _run("""CREATE TABLE IF NOT EXISTS signals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, base TEXT, exchange TEXT, symbol TEXT,
        kind TEXT, score INTEGER, price REAL, done INTEGER DEFAULT 0,
        outcome TEXT, ret_1h REAL, ret_4h REAL, ret_24h REAL, max_up REAL, max_down REAL)""")
    existing = {row[1] for row in _run("PRAGMA table_info(signals)")}
    for name, kind in NEW_COLUMNS.items():
        if name not in existing:
            _run(f"ALTER TABLE signals ADD COLUMN {name} {kind}")
    _run("PRAGMA journal_mode=WAL")  # el dashboard lee mientras el bot escribe
    logger.info(f"Base de datos lista: {DB_PATH}")

def last_signal(base: str, kind: str):
    rows = _run("SELECT ts, price FROM signals WHERE base=? AND kind=? ORDER BY ts DESC LIMIT 1", (base, kind))
    return rows[0] if rows else None

def save_signal(s: dict):
    oc = s.get("onchain") or {}
    _run("INSERT INTO signals (ts, base, exchange, symbol, kind, score, price, severity, trust_score, "
         "chain, contract, liquidity_usd, flags) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (time.time(), s["base"], s["main"].exchange, s["main"].symbol, s["kind"], s["score"], s["price"],
          s.get("severity"), s.get("trust_score"), oc.get("chain"), oc.get("contract"),
          oc.get("liquidity_usd"), " | ".join(s["risks"] + s["warnings"])))

# ---------- Medición ----------

def _window(candles: list, ts: float):
    """Velas de las 24 h siguientes a la señal, o None si no cubren el día completo."""
    after = [c for c in candles if ts * 1000 <= c[0] < (ts + 86400) * 1000]
    return after if after and after[-1][0] >= (ts + 82800) * 1000 else None

def _ret_at(candles: list, ts: float, base: float, hours: float) -> float:
    """Retorno % hasta `hours` h después: cierre de la última vela anterior a ese momento."""
    closes = [c[4] for c in candles if c[0] < (ts + hours * 3600) * 1000]
    return ((closes[-1] if closes else base) / base - 1) * 100

def measure(candles: list, ts: float, price: float):
    """Recorrido en las 24 h siguientes desde el precio de detección. Si TP y SL caen en la misma vela, cuenta SL."""
    after = _window(candles, ts)
    if not after:  # faltan datos
        return None
    outcome = "NINGUNO"
    for _, _, high, low, _, _ in after:
        if low <= price * (1 - STOP_LOSS_PCT / 100):
            outcome = "SL"
            break
        if high >= price * (1 + TAKE_PROFIT_PCT / 100):
            outcome = "TP"
            break
    pct = lambda value: (value / price - 1) * 100
    return (outcome, *(_ret_at(after, ts, price, h) for h in (1, 4, 24)),
            pct(max(c[2] for c in after)), pct(min(c[3] for c in after)))

def to_path(candles: list, ts: float, price: float) -> list:
    """Recorrido guardable: [minuto desde la señal, apertura, máximo, mínimo, cierre] en % sobre el precio de detección."""
    pct = lambda value: round((value / price - 1) * 100, 2)
    return [[round((c[0] / 1000 - ts) / 60), pct(c[1]), pct(c[2]), pct(c[3]), pct(c[4])] for c in candles]

def simulate(path: list, take_profit: float, stop_loss: float, delay_min: float = 0):
    """Operación simulada: entra en la apertura de la primera vela que abre a partir de `delay_min` y sale en
    objetivo, en stop o al final de las 24 h. Si TP y SL caen en la misma vela, cuenta SL.
    Devuelve (resultado, ganancia bruta %, minuto de salida, entrada % sobre el precio de detección) o None."""
    rows = [c for c in path if c[0] >= delay_min]
    if not rows:
        return None
    entry_pct = rows[0][1]
    entry = 1 + entry_pct / 100
    stop, target = entry * (1 - stop_loss / 100), entry * (1 + take_profit / 100)
    for minute, _, high, low, _ in rows:
        if 1 + low / 100 <= stop:
            return "SL", -stop_loss, minute, entry_pct
        if 1 + high / 100 >= target:
            return "TP", take_profit, minute, entry_pct
    return "NINGUNO", ((1 + rows[-1][4] / 100) / entry - 1) * 100, rows[-1][0], entry_pct

def extras(candles: list, btc, ts: float, price: float):
    """Datos de la medición realista: recorrido guardado, minutos hasta el máximo y el mínimo, operación con
    retraso (sin costes: se descuentan al consultar, así puedes cambiarlos) y retorno de BTC en la misma ventana."""
    after = _window(candles, ts)
    if not after:
        return None
    path = to_path(after, ts, price)
    fields = {"t_max_min": max(path, key=lambda c: c[2])[0], "t_min_min": min(path, key=lambda c: c[3])[0],
              "path": json.dumps(path, separators=(",", ":")), "entry_price": None, "outcome_d": None,
              "pnl_gross": None, "btc_ret_1h": None, "btc_ret_4h": None, "btc_ret_24h": None}
    trade = simulate(path, TAKE_PROFIT_PCT, STOP_LOSS_PCT, ENTRY_DELAY_MINUTES)
    if trade:
        outcome, pnl, _, entry_pct = trade
        fields.update(entry_price=price * (1 + entry_pct / 100), outcome_d=outcome, pnl_gross=pnl)
    btc_after = _window(btc or [], ts)
    if btc_after:  # BTC es opcional: si falla, el resto se guarda igual
        base = btc_after[0][1]
        for hours in (1, 4, 24):
            fields[f"btc_ret_{hours}h"] = _ret_at(btc_after, ts, base, hours)
    return fields

def _btc_candles(clients: dict, ts: float):
    """Velas de 5 min de BTC/USDT desde la señal, para comparar con el mercado. None si ningún exchange responde."""
    for name, client in clients.items():
        try:
            return exchanges.candles(client, "BTC/USDT", "5m", 288, int(ts * 1000))
        except Exception as e:
            logger.debug(f"Sin velas de BTC en {name}: {type(e).__name__}")
    return None

def evaluate_pending(clients: dict):
    now = time.time()
    pending = _run("SELECT id, ts, exchange, symbol, price FROM signals WHERE done=0 AND ts<?", (now - 86400,))
    for signal_id, ts, exchange, symbol, price in pending:
        if exchange not in clients:
            continue
        try:
            data = exchanges.candles(clients[exchange], symbol, "5m", 288, int(ts * 1000))
            result = measure(data, ts, price)
            fields = extras(data, _btc_candles(clients, ts), ts, price) if result else None
        except Exception as e:
            logger.warning(f"No se pudo evaluar {symbol}: {type(e).__name__}")
            result = fields = None
        if result:
            _store(signal_id, {"done": 1, **dict(zip(RESULT_COLUMNS, result)), **(fields or {})})
        elif now - ts > 7 * 86400:
            _run("UPDATE signals SET done=2 WHERE id=?", (signal_id,))  # sin datos (deslistada)

_backfill_tried: set = set()  # ids ya intentados en esta ejecución: si el exchange no da esas velas, no se insiste

def backfill(clients: dict, limit: int = 10) -> int:
    """Rellena los datos realistas de señales medidas con el método antiguo (empezando por las más recientes).
    Depende de que el exchange aún sirva esas velas de 5 min. Devuelve cuántas rellenó."""
    rows = _run("SELECT id, ts, exchange, symbol, price FROM signals WHERE done=1 AND path IS NULL ORDER BY id DESC")
    attempts = filled = 0
    for signal_id, ts, exchange, symbol, price in rows:
        if signal_id in _backfill_tried or exchange not in clients:
            continue
        if attempts >= limit:
            break
        attempts += 1
        _backfill_tried.add(signal_id)
        try:
            data = exchanges.candles(clients[exchange], symbol, "5m", 288, int(ts * 1000))
            fields = extras(data, _btc_candles(clients, ts), ts, price)
        except Exception as e:
            logger.warning(f"No se pudo completar {symbol}: {type(e).__name__}")
            continue
        if fields:
            _store(signal_id, fields)
            filled += 1
    if filled:
        logger.info(f"Datos realistas completados en {filled} señales antiguas")
    return filled

# ---------- Resultados ----------

def results_by_kind() -> list:
    """Resultados medidos de las señales con 24 h de recorrido, agrupados por tipo (entrada al precio exacto de detección)."""
    return _query("""SELECT kind, COUNT(*) AS n, SUM(outcome='TP') AS tp, SUM(outcome='SL') AS sl,
                     AVG(max_up) AS max_up, AVG(max_down) AS max_down, AVG(ret_1h) AS ret_1h,
                     AVG(ret_4h) AS ret_4h, AVG(ret_24h) AS ret_24h
                     FROM signals WHERE done=1 GROUP BY kind""")

def _median(values):
    values = [v for v in values if v is not None]
    return median(values) if values else None

def realistic_by_kind() -> list:
    """Lo mismo, pero entrando ENTRY_DELAY_MINUTES tarde y descontando costes, con margen de error y comparado con BTC."""
    rows = _query("SELECT kind, outcome_d, pnl_gross, ret_24h, btc_ret_24h, t_max_min, t_min_min "
                  "FROM signals WHERE done=1 AND pnl_gross IS NOT NULL")
    groups = defaultdict(list)
    for r in rows:
        groups[r["kind"]].append(r)
    result = []
    for kind, items in sorted(groups.items()):
        n = len(items)
        pnl = [r["pnl_gross"] - ROUND_TRIP_COST_PCT for r in items]
        with_btc = [r for r in items if r["btc_ret_24h"] is not None and r["ret_24h"] is not None]
        coin = [r["ret_24h"] for r in with_btc]
        btc = [r["btc_ret_24h"] for r in with_btc]
        result.append({
            "kind": kind, "n": n,
            "tp": sum(r["outcome_d"] == "TP" for r in items) * 100 / n,
            "sl": sum(r["outcome_d"] == "SL" for r in items) * 100 / n,
            "pnl": mean(pnl), "pnl_ci": 1.96 * stdev(pnl) / sqrt(n) if n > 1 else None,  # margen de error al 95%
            "btc_n": len(with_btc),  # solo las que tienen BTC: moneda y BTC se comparan sobre las mismas señales
            "ret_24h": mean(coin) if coin else None, "btc_24h": mean(btc) if btc else None,
            "alpha_24h": mean(c - b for c, b in zip(coin, btc)) if coin else None,
            "t_max_min": _median(r["t_max_min"] for r in items), "t_min_min": _median(r["t_min_min"] for r in items),
        })
    return result

def _minutes(m) -> str:
    return "–" if m is None else f"{m:.0f} min" if m < 90 else f"{m / 60:.1f} h"

def format_realistic(rows: list) -> list:
    """Líneas de Telegram con el resultado realista de cada tipo."""
    lines = [f"🎯 <b>Realista</b> (entrada {ENTRY_DELAY_MINUTES:g} min tarde, costes {ROUND_TRIP_COST_PCT:g}% ida y vuelta; "
             "«±» = margen de error al 95%)"]
    for r in rows:
        ci = f" ± {r['pnl_ci']:.1f}" if r["pnl_ci"] is not None else ""
        lines.append(f"<b>{r['kind']}</b>: {r['n']} señales · objetivo {r['tp']:.0f}% · stop {r['sl']:.0f}% · "
                     f"esperanza {r['pnl']:+.1f}%{ci} por operación")
        market = (f"24h {r['ret_24h']:+.1f}% vs BTC {r['btc_24h']:+.1f}% (exceso {r['alpha_24h']:+.1f}%) · "
                  if r["alpha_24h"] is not None else "")
        lines.append(f"   {market}máximo a los {_minutes(r['t_max_min'])} · mínimo a los {_minutes(r['t_min_min'])}")
    if not rows:
        lines.append("Aún sin señales medidas con este método (llegan 24 h después de cada aviso).")
    return lines

def stats() -> str:
    rows = results_by_kind()
    if not rows:
        return "📊 Aún no hay señales con 24h de recorrido para medir."
    lines = [f"📊 <b>Resultados reales</b> (¿+{TAKE_PROFIT_PCT:g}% antes que -{STOP_LOSS_PCT:g}%?)"]
    for r in rows:
        n = r["n"]
        lines.append(f"<b>{r['kind']}</b>: {n} señales · objetivo {r['tp'] * 100 / n:.0f}% · stop {r['sl'] * 100 / n:.0f}%\n"
                     f"   media 1h {r['ret_1h']:+.1f}% · 4h {r['ret_4h']:+.1f}% · 24h {r['ret_24h']:+.1f}% · "
                     f"máx {r['max_up']:+.1f}% · mín {r['max_down']:+.1f}%")
    return "\n".join(lines + [""] + format_realistic(realistic_by_kind()))

# ---------- Otras combinaciones de objetivo y stop ----------

def grid(kind: str = "PUMP", delay=None, targets=GRID_TARGETS, stops=GRID_STOPS) -> list:
    """Repite la simulación con el recorrido guardado de cada señal para varias combinaciones objetivo/stop."""
    delay = ENTRY_DELAY_MINUTES if delay is None else delay
    paths = [json.loads(row[0]) for row in _run(
        "SELECT path FROM signals WHERE done=1 AND kind=? AND path IS NOT NULL", (kind,))]
    result = []
    for tp in targets:
        for sl in stops:
            trades = [t for t in (simulate(p, tp, sl, delay) for p in paths) if t]
            if not trades:
                continue
            n = len(trades)
            pnl = [t[1] - ROUND_TRIP_COST_PCT for t in trades]
            result.append({"tp": tp, "sl": sl, "n": n,
                           "hit": sum(t[0] == "TP" for t in trades) * 100 / n,
                           "stop": sum(t[0] == "SL" for t in trades) * 100 / n,
                           "breakeven": (sl + ROUND_TRIP_COST_PCT) / (tp + sl) * 100,  # % de aciertos para no perder
                           "pnl": mean(pnl), "ci": 1.96 * stdev(pnl) / sqrt(n) if n > 1 else None})
    return sorted(result, key=lambda r: r["pnl"], reverse=True)

def grid_report(kind: str = "PUMP") -> str:
    rows = grid(kind)
    if not rows:
        return (f"{kind}: aún no hay señales con el recorrido guardado (se guarda al medirlas, 24 h después de "
                "cada aviso; con --backfill se completan las antiguas).")
    lines = [f"{kind}: {rows[0]['n']} señales · entrada {ENTRY_DELAY_MINUTES:g} min tarde · "
             f"costes {ROUND_TRIP_COST_PCT:g}% ida y vuelta",
             f"{'objetivo':>9} {'stop':>6} {'objetivo%':>10} {'stop%':>7} {'equilibrio':>11}  esperanza por operación"]
    for r in rows:
        ci = f" ± {r['ci']:.2f}" if r["ci"] is not None else ""
        lines.append(f"{'+' + format(r['tp'], 'g'):>9} {'-' + format(r['sl'], 'g'):>6} {r['hit']:>9.0f}% "
                     f"{r['stop']:>6.0f}% {r['breakeven']:>10.0f}%  {r['pnl']:+.2f}%{ci}")
    lines += ["", "«equilibrio» = % de objetivos que necesitas para no perder. Ordenado de mejor a peor.",
              f"Cuidado: son {len(rows)} combinaciones sobre las mismas señales. Con pocas señales siempre habrá una "
              "que parezca buena por azar: no la elijas sin comprobarla con señales nuevas."]
    return "\n".join(lines)

# ---------- Consultas del dashboard ----------

def recent_signals(limit: int = 100, severity: str = None, kind: str = None) -> list:
    where, params = [], []
    if severity:
        where.append("severity=?")
        params.append(severity)
    if kind:
        where.append("kind=?")
        params.append(kind)
    sql = ("SELECT id, ts, base, exchange, kind, score, price, severity, trust_score, chain, contract, "
           "liquidity_usd, flags, done, outcome, ret_24h, max_up, max_down FROM signals"
           + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ts DESC LIMIT ?")
    return _query(sql, (*params, max(1, min(limit, 500))))

def dashboard_stats() -> dict:
    day = time.time() - 86400
    total = _query("""SELECT COUNT(*) AS total, SUM(ts>=?) AS last_24h,
                      SUM(ts>=? AND severity='CRITICAL') AS critical_24h, AVG(trust_score) AS avg_trust
                      FROM signals""", (day, day))[0]
    pumps = _query("""SELECT COUNT(*) AS n, SUM(outcome='TP') AS tp, SUM(outcome='SL') AS sl
                      FROM signals WHERE kind='PUMP' AND done=1""")[0]
    return {
        "total": total["total"] or 0, "last_24h": total["last_24h"] or 0,
        "critical_24h": total["critical_24h"] or 0,
        "avg_trust": round(total["avg_trust"], 1) if total["avg_trust"] is not None else None,
        "pump_evaluated": pumps["n"] or 0,
        "pump_hit_pct": round(pumps["tp"] * 100 / pumps["n"], 1) if pumps["n"] else None,
        "pump_stop_pct": round(pumps["sl"] * 100 / pumps["n"], 1) if pumps["n"] else None,
        "take_profit_pct": TAKE_PROFIT_PCT, "stop_loss_pct": STOP_LOSS_PCT,
        "entry_delay_min": ENTRY_DELAY_MINUTES, "round_trip_cost_pct": ROUND_TRIP_COST_PCT,
        "results": results_by_kind(), "realistic": realistic_by_kind(),
    }
