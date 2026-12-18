"""Pruebas sin red. Ejecutar:  python -m unittest test_core -v"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")

import alerts  # noqa: E402
import dashboard  # noqa: E402
import database  # noqa: E402
import detectors  # noqa: E402
import onchain  # noqa: E402
from exchanges import Ticker  # noqa: E402

def goplus(**overrides) -> dict:
    """Respuesta de GoPlus de un token sano; cada prueba cambia lo que necesita."""
    data = {"is_honeypot": "0", "cannot_sell_all": "0", "is_airdrop_scam": "0", "owner_change_balance": "0",
            "is_open_source": "1", "is_proxy": "0", "is_mintable": "0", "slippage_modifiable": "0",
            "transfer_pausable": "0", "can_take_back_ownership": "0", "is_blacklisted": "0",
            "buy_tax": "0.01", "sell_tax": "0.01", "holder_count": "5231",
            "holders": [{"address": f"0x{i:040x}", "is_contract": "0", "percent": "0.01"} for i in range(1, 11)],
            "lp_holders": [{"address": "0xlp", "is_locked": 1, "percent": "0.95"}]}
    data.update(overrides)
    return data

class TrustScore(unittest.TestCase):
    def test_token_sano_tiene_100(self):
        self.assertEqual(onchain.trust_score(onchain.parse_security(goplus())), 100)

    def test_honeypot_y_similares_son_cero(self):
        for field in ("is_honeypot", "cannot_sell_all", "is_airdrop_scam", "owner_change_balance"):
            self.assertEqual(onchain.trust_score(onchain.parse_security(goplus(**{field: "1"}))), 0, field)

    def test_datos_desconocidos_no_cuentan_como_seguros(self):
        # Respuesta casi vacía: GoPlus no sabe nada del token. No debe salir una nota alta.
        sec = onchain.parse_security({"is_honeypot": "0", "holder_count": "12"})
        self.assertLess(onchain.trust_score(sec), 15)

    def test_respuesta_vacia_es_none(self):
        self.assertIsNone(onchain.parse_security({}))
        self.assertIsNone(onchain.parse_security({"is_honeypot": "", "is_open_source": ""}))

    def test_concentracion_ignora_contratos_y_quema(self):
        holders = [{"address": "0x000000000000000000000000000000000000dead", "is_contract": "0", "percent": "0.60"},
                   {"address": "0xpool", "is_contract": "1", "percent": "0.30"},
                   {"address": "0xabc", "is_contract": "0", "percent": "0.02"}]
        self.assertAlmostEqual(onchain.parse_security(goplus(holders=holders))["top10_pct"], 0.02)

    def test_liquidez_sin_bloquear_resta(self):
        locked = onchain.trust_score(onchain.parse_security(goplus()))
        free = onchain.trust_score(onchain.parse_security(goplus(lp_holders=[{"is_locked": 0, "percent": "1"}])))
        self.assertLess(free, locked)

class Dex(unittest.TestCase):
    def pair(self, chain, address, price, liquidity, symbol="ABC", created=None):
        return {"chainId": chain, "baseToken": {"address": address, "symbol": symbol}, "priceUsd": str(price),
                "liquidity": {"usd": liquidity}, "volume": {"h24": 1000}, "url": f"https://dexscreener.com/{chain}/{address}",
                "pairCreatedAt": created}

    def setUp(self):
        onchain._cache.clear()

    def test_descarta_homonimos_por_precio_y_simbolo(self):
        pairs = [self.pair("bsc", "0xfalso", 9.0, 5_000_000),             # mismo símbolo, otro token
                 self.pair("ethereum", "0xotro", 1.02, 9_000_000, "XYZ"),  # otro símbolo
                 self.pair("base", "0xbueno", 1.05, 200_000),
                 self.pair("base", "0xBUENO", 1.04, 100_000)]
        with mock.patch.object(onchain, "_fetch_pairs", return_value=pairs):
            token = onchain.find_token("ABC", 1.0)
        self.assertEqual((token["chain"], token["contract"]), ("base", "0xbueno"))
        self.assertAlmostEqual(token["liquidity_usd"], 300_000)

    def test_sin_coincidencia_devuelve_none(self):
        with mock.patch.object(onchain, "_fetch_pairs", return_value=[self.pair("bsc", "0x1", 50, 1e6)]):
            self.assertIsNone(onchain.find_token("ABC", 1.0))

    def test_edad_del_par(self):
        created = (time.time() - 2 * 86400) * 1000
        with mock.patch.object(onchain, "_fetch_pairs", return_value=[self.pair("base", "0x1", 1, 1e5, created=created)]):
            self.assertAlmostEqual(onchain.find_token("ABC", 1.0)["age_days"], 2, delta=0.01)

    def test_solana_no_llama_a_goplus(self):
        pairs = [self.pair("solana", "So1", 1.0, 1e6)]
        with mock.patch.object(onchain, "_fetch_pairs", return_value=pairs), \
                mock.patch.object(onchain, "_fetch_security") as goplus_call:
            oc = onchain.lookup("ABC", 1.0, 10e6)
        goplus_call.assert_not_called()
        self.assertIsNone(oc["trust_score"])

class Assess(unittest.TestCase):
    def oc(self, **sec):
        security = onchain.parse_security(goplus(**sec))
        return {"security": security, "trust_score": onchain.trust_score(security),
                "liquidity_usd": 500_000, "liq_ratio": 0.05, "age_days": 30}

    def test_token_sano_sin_avisos(self):
        self.assertEqual(onchain.assess(self.oc()), ([], [], False))

    def test_honeypot_es_riesgo_critico(self):
        risks, _, critical = onchain.assess(self.oc(is_honeypot="1"))
        self.assertTrue(critical)
        self.assertTrue(any("Honeypot" in r for r in risks))

    def test_impuesto_de_venta_abusivo(self):
        risks, _, critical = onchain.assess(self.oc(sell_tax="0.35"))
        self.assertTrue(critical and any("35%" in r for r in risks))

    def test_avisos_no_convierten_en_trampa(self):
        oc = self.oc(is_mintable="1", is_proxy="1")
        oc.update(liquidity_usd=10_000, age_days=1)
        risks, warnings, critical = onchain.assess(oc)
        self.assertEqual(risks, [])
        self.assertFalse(critical)
        self.assertGreaterEqual(len(warnings), 4)

    def test_sin_goplus_solo_avisos_de_liquidez(self):
        risks, warnings, critical = onchain.assess({"security": None, "trust_score": None,
                                                     "liquidity_usd": 1000, "liq_ratio": None, "age_days": None})
        self.assertEqual((risks, critical), ([], False))
        self.assertEqual(len(warnings), 1)

def fake_signal(**extra) -> dict:
    main = Ticker("mexc", "spot", "ABC/USDT", "ABC", "ABC", 1.0, 40.0, 5e6)
    sig = {"base": "ABC", "main": main, "markets": [main], "kind": "PUMP", "score": 80, "price": 1.0,
           "rvol": 5.0, "change_24h": 40.0, "chg_1h": 6.0, "chg_15m": 2.0, "volume_usd": 5e6,
           "bid_usd": 90_000, "ask_usd": 60_000, "spread_pct": 0.2, "from_high": -1.0, "vs_vwap": 3.0,
           "market_cap": 20e6, "funding": None, "atr_pct": 2.0, "confirmed": False,
           "risks": [], "warnings": [], "onchain": None, "trust_score": None, "critical": False, "severity": "LOW"}
    sig.update(extra)
    return sig

class Classification(unittest.TestCase):
    def test_riesgo_on_chain_convierte_pump_en_trampa(self):
        sig = fake_signal()
        oc = {"chain": "bsc", "contract": "0xabc", "liquidity_usd": 9e5, "liq_ratio": 0.05, "age_days": 20,
              "pair_url": None, "security": onchain.parse_security(goplus(is_honeypot="1")), "trust_score": 0}
        with mock.patch.object(onchain, "lookup", return_value=oc):
            detectors.apply_onchain(sig)
        self.assertEqual(sig["kind"], "TRAMPA")
        self.assertEqual(detectors.severity(sig), "CRITICAL")

    def test_sin_token_on_chain_no_cambia_nada(self):
        sig = fake_signal()
        with mock.patch.object(onchain, "lookup", return_value=None):
            detectors.apply_onchain(sig)
        self.assertEqual((sig["kind"], sig["trust_score"]), ("PUMP", None))

    def test_severidad(self):
        self.assertEqual(detectors.severity(fake_signal()), "LOW")
        self.assertEqual(detectors.severity(fake_signal(warnings=["a", "b"])), "MEDIUM")
        self.assertEqual(detectors.severity(fake_signal(risks=["x"])), "HIGH")
        self.assertEqual(detectors.severity(fake_signal(trust_score=45)), "HIGH")

class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        database.init_db()

    def test_migra_una_base_antigua(self):
        old = os.path.join(tempfile.mkdtemp(), "old.db")
        with mock.patch.object(database, "DB_PATH", old):
            database._run("CREATE TABLE signals (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, base TEXT, "
                          "exchange TEXT, symbol TEXT, kind TEXT, score INTEGER, price REAL, done INTEGER DEFAULT 0, "
                          "outcome TEXT, ret_1h REAL, ret_4h REAL, ret_24h REAL, max_up REAL, max_down REAL)")
            database._run("INSERT INTO signals (ts, base, kind, score, price) VALUES (1, 'OLD', 'PUMP', 70, 1)")
            database.init_db()
            columns = {row[1] for row in database._run("PRAGMA table_info(signals)")}
            self.assertTrue(set(database.NEW_COLUMNS) <= columns)
            self.assertEqual(database.recent_signals()[0]["base"], "OLD")

    def test_guardar_y_leer_con_datos_on_chain(self):
        oc = {"chain": "base", "contract": "0xabc", "liquidity_usd": 123_000.0}
        database.save_signal(fake_signal(base="SAVED", onchain=oc, trust_score=77, severity="MEDIUM",
                                         warnings=["Liquidez DEX baja"]))
        row = next(r for r in database.recent_signals(500) if r["base"] == "SAVED")
        self.assertEqual((row["trust_score"], row["severity"], row["chain"]), (77, "MEDIUM", "base"))
        self.assertIn("Liquidez DEX baja", row["flags"])
        self.assertEqual([r["base"] for r in database.recent_signals(500, severity="MEDIUM") if r["base"] == "SAVED"], ["SAVED"])

    def test_estadisticas_del_dashboard(self):
        database.save_signal(fake_signal(base="STATS", severity="CRITICAL", trust_score=10))
        stats = database.dashboard_stats()
        self.assertGreaterEqual(stats["total"], 1)
        self.assertGreaterEqual(stats["critical_24h"], 1)
        self.assertIn("results", stats)

    def test_measure_toma_stop_si_coinciden(self):
        ts = 1_000_000.0
        candles = [[(ts + i * 300) * 1000, 1, 1.0, 1.0, 1.0, 1] for i in range(288)]
        candles[10] = [(ts + 10 * 300) * 1000, 1, 1.12, 0.90, 1.0, 1]  # toca TP y SL en la misma vela
        self.assertEqual(database.measure(candles, ts, 1.0)[0], "SL")

def flat_candles(ts: float, price: float = 1.0, n: int = 288) -> list:
    """Velas de 5 min [ts_ms, open, high, low, close, volumen] sin movimiento."""
    return [[(ts + i * 300) * 1000, price, price, price, price, 1] for i in range(n)]

class Realistic(unittest.TestCase):
    """Medición con retraso, costes, BTC y recorrido guardado."""

    def setUp(self):
        database._backfill_tried.clear()
        for name, value in (("ENTRY_DELAY_MINUTES", 5), ("ROUND_TRIP_COST_PCT", 0.5)):
            patcher = mock.patch.object(database, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def insert(**values) -> int:
        if values.get("done") == 1:  # una señal medida siempre trae sus resultados
            for name, default in (("outcome", "NINGUNO"), ("ret_1h", 0.0), ("ret_4h", 0.0), ("ret_24h", 0.0),
                                  ("max_up", 0.0), ("max_down", 0.0)):
                values.setdefault(name, default)
        columns = ", ".join(values)
        database._run(f"INSERT INTO signals ({columns}) VALUES ({', '.join('?' * len(values))})", tuple(values.values()))
        return database._run("SELECT MAX(id) FROM signals")[0][0]

    @staticmethod
    def row(base: str) -> dict:
        return database._query("SELECT * FROM signals WHERE base=?", (base,))[0]

    def test_entrar_tarde_pierde_el_objetivo_de_la_primera_vela(self):
        ts = 1_000_000.0
        candles = flat_candles(ts)
        candles[0] = [ts * 1000, 1.0, 1.12, 1.0, 1.0, 1]  # llega al +12% justo al avisar
        path = database.to_path(candles, ts, 1.0)
        self.assertEqual(database.simulate(path, 10, 5, delay_min=0)[:2], ("TP", 10))
        self.assertEqual(database.simulate(path, 10, 5, delay_min=5)[0], "NINGUNO")

    def test_entrada_mas_cara_cambia_el_resultado(self):
        ts = 1_000_000.0
        candles = flat_candles(ts)
        for i in range(1, 288):
            candles[i] = [(ts + i * 300) * 1000, 1.03, 1.03, 1.03, 1.03, 1]  # el precio salta antes de que entres
        candles[2] = [(ts + 600) * 1000, 1.03, 1.12, 1.03, 1.03, 1]
        self.assertEqual(database.measure(candles, ts, 1.0)[0], "TP")  # desde el precio de detección parecía ganadora
        outcome, pnl, _, entry = database.simulate(database.to_path(candles, ts, 1.0), 10, 5, delay_min=5)
        self.assertEqual((outcome, entry), ("NINGUNO", 3.0))  # entrando a 1.03 el objetivo era 1.133
        self.assertAlmostEqual(pnl, 0.0)

    def test_simulate_toma_stop_si_coinciden(self):
        ts = 1_000_000.0
        candles = flat_candles(ts)
        candles[3] = [(ts + 900) * 1000, 1.0, 1.12, 0.90, 1.0, 1]
        outcome, pnl, minute, _ = database.simulate(database.to_path(candles, ts, 1.0), 10, 5, delay_min=5)
        self.assertEqual((outcome, pnl, minute), ("SL", -5, 15))

    def test_extras_guarda_recorrido_tiempos_y_btc(self):
        ts = 1_000_000.0
        coin, btc = flat_candles(ts), flat_candles(ts, 100.0)
        coin[6] = [(ts + 1800) * 1000, 1.0, 1.04, 1.0, 1.0, 1]     # máximo a los 30 min
        coin[40] = [(ts + 12000) * 1000, 1.0, 1.0, 0.97, 1.0, 1]   # mínimo a los 200 min
        btc[287] = [(ts + 287 * 300) * 1000, 100.0, 102.0, 100.0, 102.0, 1]
        fields = database.extras(coin, btc, ts, 1.0)
        self.assertEqual((fields["t_max_min"], fields["t_min_min"]), (30, 200))
        self.assertEqual(fields["outcome_d"], "NINGUNO")
        self.assertAlmostEqual(fields["btc_ret_1h"], 0.0)
        self.assertAlmostEqual(fields["btc_ret_24h"], 2.0)
        self.assertEqual(len(json.loads(fields["path"])), 288)
        sin_btc = database.extras(coin, None, ts, 1.0)
        self.assertIsNone(sin_btc["btc_ret_24h"])
        self.assertEqual(sin_btc["t_max_min"], 30)
        self.assertIsNone(database.extras(coin[:100], btc, ts, 1.0))  # no cubre las 24 h

    def evaluate(self, base: str, btc_fails: bool = False):
        ts = time.time() - 3 * 86400
        coin, btc = flat_candles(ts), flat_candles(ts, 100.0)
        coin[2] = [(ts + 600) * 1000, 1.0, 1.12, 1.0, 1.0, 1]       # +12% a los 10 min
        coin[287] = [(ts + 287 * 300) * 1000, 1.0, 1.05, 1.0, 1.05, 1]
        btc[287] = [(ts + 287 * 300) * 1000, 100.0, 102.0, 100.0, 102.0, 1]
        symbol = f"{base}/USDT"
        self.insert(ts=ts, base=base, exchange="mexc", symbol=symbol, kind="PUMP", score=70, price=1.0)

        def fake(client, sym, timeframe, limit, since_ms=None):
            if sym == "BTC/USDT":
                if btc_fails:
                    raise RuntimeError("sin BTC")
                return btc
            return coin
        with mock.patch.object(database.exchanges, "candles", side_effect=fake):
            database.evaluate_pending({"mexc": object()})
        return self.row(base)

    def test_evaluate_pending_guarda_todo(self):
        row = self.evaluate("EVAL")
        self.assertEqual((row["done"], row["outcome"], row["outcome_d"], row["pnl_gross"]), (1, "TP", "TP", 10.0))
        self.assertAlmostEqual(row["btc_ret_24h"], 2.0)
        self.assertEqual(row["t_max_min"], 10)
        self.assertTrue(json.loads(row["path"]))

    def test_evaluate_pending_sin_btc_guarda_el_resto(self):
        row = self.evaluate("NOBTC", btc_fails=True)
        self.assertEqual((row["done"], row["outcome_d"]), (1, "TP"))
        self.assertIsNone(row["btc_ret_24h"])

    def test_backfill_completa_una_senal_antigua_y_no_insiste(self):
        ts = time.time() - 5 * 86400
        coin, btc = flat_candles(ts), flat_candles(ts, 100.0)
        self.insert(ts=ts, base="BACK", exchange="mexc", symbol="BACK/USDT", kind="PUMP", score=70, price=1.0,
                    done=1, outcome="NINGUNO", ret_24h=0.0)
        calls = []

        def fake(client, sym, *args):
            calls.append(sym)
            return btc if sym == "BTC/USDT" else coin
        with mock.patch.object(database.exchanges, "candles", side_effect=fake):
            self.assertGreaterEqual(database.backfill({"mexc": object()}, limit=100), 1)
            self.assertIsNotNone(self.row("BACK")["path"])
            database._run("UPDATE signals SET path=NULL WHERE base='BACK'")
            database.backfill({"mexc": object()}, limit=100)
        self.assertEqual(calls.count("BACK/USDT"), 1)  # el segundo intento se salta

    def test_resultado_realista_descuenta_costes_y_compara_con_btc(self):
        for outcome, pnl, ret, btc, t_max, t_min in (("TP", 10.0, 5.0, 1.0, 10, 100), ("SL", -5.0, -6.0, 1.0, 5, 60),
                                                     ("SL", -5.0, -4.0, None, 0, 30), ("TP", 10.0, 8.0, 3.0, 20, 200)):
            self.insert(base="R", kind="TESTK", done=1, outcome_d=outcome, pnl_gross=pnl, ret_24h=ret,
                        btc_ret_24h=btc, t_max_min=t_max, t_min_min=t_min)
        r = next(r for r in database.realistic_by_kind() if r["kind"] == "TESTK")
        self.assertEqual((r["n"], r["tp"], r["sl"], r["btc_n"]), (4, 50.0, 50.0, 3))
        self.assertAlmostEqual(r["pnl"], 2.0)  # (10 - 5 - 5 + 10) / 4 = 2.5, menos 0.5 de costes
        self.assertGreater(r["pnl_ci"], 0)
        self.assertAlmostEqual(r["alpha_24h"], (4 - 7 + 5) / 3)
        self.assertAlmostEqual(r["btc_24h"], 5 / 3)
        self.assertEqual((r["t_max_min"], r["t_min_min"]), (7.5, 80))

    def test_cuadricula_con_recorrido_guardado(self):
        winner, loser = [[0, 0, 12, -1, 5]], [[0, 0, 1, -6, -5]]
        for path in (winner, loser):
            self.insert(base="G", kind="TESTG", done=1, path=json.dumps(path))
        (r,) = database.grid("TESTG", delay=0, targets=(10,), stops=(5,))
        self.assertEqual((r["n"], r["hit"], r["stop"]), (2, 50.0, 50.0))
        self.assertAlmostEqual(r["pnl"], 2.0)  # (10 - 5) / 2 = 2.5, menos 0.5 de costes
        self.assertAlmostEqual(r["breakeven"], 5.5 / 15 * 100)
        self.assertEqual(database.grid("TESTG", delay=5, targets=(10,), stops=(5,)), [])  # el recorrido termina antes
        with mock.patch.object(database, "ENTRY_DELAY_MINUTES", 0):
            self.assertIn("TESTG: 2 señales", database.grid_report("TESTG"))
        self.assertIn("aún no hay", database.grid_report("NOEXISTE"))

    def test_mensaje_realista(self):
        row = {"kind": "PUMP", "n": 40, "tp": 22.0, "sl": 70.0, "pnl": -1.9, "pnl_ci": 2.3, "btc_n": 40,
               "ret_24h": -4.1, "btc_24h": 0.3, "alpha_24h": -4.4, "t_max_min": 45, "t_min_min": 200}
        text = "\n".join(database.format_realistic([row]))
        for expected in ("PUMP", "-1.9% ± 2.3", "vs BTC +0.3%", "máximo a los 45 min", "mínimo a los 3.3 h"):
            self.assertIn(expected, text)
        self.assertNotIn("BTC", "\n".join(database.format_realistic([{**row, "alpha_24h": None}])).split("\n", 1)[1])
        self.assertIn("Aún sin señales", "\n".join(database.format_realistic([])))

    def test_stats_incluye_el_bloque_realista(self):
        self.insert(base="S", kind="PUMP", done=1, outcome="TP", ret_1h=1.0, ret_4h=1.0, ret_24h=1.0, max_up=2.0,
                    max_down=-1.0, outcome_d="TP", pnl_gross=10.0, t_max_min=5, t_min_min=50)
        text = database.stats()
        self.assertIn("Realista", text)
        self.assertLess(len(text), 4096)

class Web(unittest.TestCase):
    def setUp(self):
        self.client = dashboard.app.test_client()

    def test_paginas_y_api(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"/script.js", page.data)
        for asset in ("/style.css", "/script.js"):
            with self.client.get(asset) as response:
                self.assertEqual(response.status_code, 200, asset)
        for private in ("/dashboard.py", "/.env", "/config.py", "/static/config.py", "/bot_history.db"):
            self.assertEqual(self.client.get(private).status_code, 404, private)
        self.assertIsInstance(self.client.get("/api/signals?severity=nope&kind=pump").get_json(), list)
        stats = self.client.get("/api/stats").get_json()
        self.assertIn("pump_hit_pct", stats)
        self.assertIsInstance(stats["realistic"], list)
        self.assertIn("entry_delay_min", stats)

    def test_contrasena(self):
        import base64
        with mock.patch.object(dashboard, "DASHBOARD_PASSWORD", "secreto"):
            self.assertEqual(self.client.get("/api/stats").status_code, 401)
            self.assertEqual(self.client.get("/health").status_code, 200)
            good = {"Authorization": "Basic " + base64.b64encode(f"{dashboard.DASHBOARD_USER}:secreto".encode()).decode()}
            bad = {"Authorization": "Basic " + base64.b64encode(b"admin:mal").decode()}
            self.assertEqual(self.client.get("/api/stats", headers=good).status_code, 200)
            self.assertEqual(self.client.get("/api/stats", headers=bad).status_code, 401)

class Messages(unittest.TestCase):
    def test_mensaje_con_seguridad_on_chain(self):
        oc = {"chain": "bsc", "contract": "0x" + "ab" * 20, "liquidity_usd": 250_000.0, "liq_ratio": 0.0123,
              "age_days": 3.2, "pair_url": "https://dexscreener.com/bsc/0xpair?a=1&b=2",
              "security": onchain.parse_security(goplus())}
        text = alerts.format_signal(fake_signal(base="A<B>", onchain=oc, trust_score=88, severity="LOW"))
        self.assertIn("A&lt;B&gt;", text)
        self.assertIn("Trust Score 🟢 88/100", text)
        self.assertIn("<code>0x" + "ab" * 20 + "</code>", text)
        self.assertIn("a=1&amp;b=2", text)
        self.assertIn("1.2% del MC", text)
        self.assertLess(len(text), 4096)

    def test_mensaje_sin_token_on_chain(self):
        text = alerts.format_signal(fake_signal())
        self.assertIn("Riesgo LOW", text)
        self.assertNotIn("Trust Score", text)

if __name__ == "__main__":
    unittest.main()
