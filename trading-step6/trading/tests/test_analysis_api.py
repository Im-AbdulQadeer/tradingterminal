import unittest
from fastapi.testclient import TestClient
from app import analysis, main
from tests.helpers import walk
from tests.test_runner import RunnerBase, S, RES

class AnalysisTests(unittest.TestCase):
    def test_facts_have_everything_the_strategies_read(self):
        f = analysis.facts(walk(300, 3, step=900_000), 15)
        self.assertTrue(f["ok"])
        for k in ("close", "atr", "atr_pct", "vol_ratio", "trend", "closes", "event", "swing_lows", "swing_highs", "recent_low", "recent_high", "ema20",
                  "ema50", "ema200", "rsi", "adx", "macd_hist", "hull_slope", "vwap", "candles", "zones", "levels", "fvgs", "sweeps", "blocks",
                  "breakers", "unicorns", "golden", "shapes", "retests", "breakouts"):
            self.assertIn(k, f)
        self.assertEqual(len(f["closes"]), 6); self.assertTrue(0 <= f["atr_pct"] <= 1)

    def test_too_few_candles_is_not_ok(self):
        self.assertFalse(analysis.facts(walk(40, 3), 15)["ok"])

    def test_light_facts_skip_the_heavy_detectors(self):
        f = analysis.facts(walk(120, 3, step=60_000), 1, light=True)
        self.assertTrue(f["ok"]); self.assertEqual((f["zones"], f["fvgs"], f["shapes"], f["unicorns"]), ([], [], [], []))

    def test_nothing_repaints_a_finding_stays_when_newer_candles_arrive(self):
        found = 0
        for seed in (3, 7):
            bars = walk(300, seed, step=900_000)
            for i in range(120, 290, 6):
                a, b = analysis.facts(bars[:i], 15), analysis.facts(bars[:i + 2], 15)
                for p in a["candles"]:
                    if p["ago"] == 0:
                        found += 1
                        self.assertTrue(any(q["key"] == p["key"] and q["ago"] == 2 for q in b["candles"]), p)
                for s in [s for s in a["sweeps"] if s["ago"] + 2 <= analysis.SWEEP_AGO]:
                    found += 1
                    self.assertTrue(any(q["dir"] == s["dir"] and q["level"] == s["level"] and q["ago"] == s["ago"] + 2 for q in b["sweeps"]), s)
                for u in a["unicorns"] + a["shapes"] + a["retests"]:
                    found += 1
                    self.assertTrue(any(q["entry"] == u["entry"] and q["ago"] == u["ago"] + 2 for q in b["unicorns"] + b["shapes"] + b["retests"]) or u["ago"] + 2 > analysis.RECENT - 1, u)
        self.assertGreater(found, 20)                      # the test really looked at patterns

    def test_market_condition_rules(self):
        c = lambda adx, pct: analysis.condition({"ok": True, "adx": adx, "atr_pct": pct})
        self.assertEqual(c(30, 0.5), "trend"); self.assertEqual(c(15, 0.5), "range"); self.assertEqual(c(22, 0.5), "mixed")
        self.assertEqual(c(30, 0.85), "wild"); self.assertEqual(c(15, 0.8), "wild"); self.assertEqual(c(30, 0.79), "trend")
        self.assertEqual(c(25, 0.5), "mixed"); self.assertEqual(c(20, 0.5), "mixed")
        self.assertIsNone(analysis.condition(None)); self.assertIsNone(analysis.condition({"ok": False}))

    def test_percentile(self):
        self.assertEqual(analysis.percentile([1, 2, 3, 4, None], 3), 0.75)
        self.assertIsNone(analysis.percentile([None], 1))

class ApiTests(RunnerBase):
    def setUp(self):
        super().setUp()
        self.old = (main.market, main.broker, main.signals)
        main.market, main.broker, main.signals = self.m, self.broker, self.e
        self.c = TestClient(main.app)            # no "with": the live data tasks are not started

    def tearDown(self):
        main.market, main.broker, main.signals = self.old

    async def test_cards_detail_upcoming_research_and_pages(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())
        r = self.c.get("/api/signals?account=A"); self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertAlmostEqual(j["now"], self.clock(), delta=60_000)
        self.assertEqual(j["cards"][S]["w"], "HOLD"); self.assertEqual((j["ready"], j["total"]), (1, 1))
        d = self.c.get(f"/api/signal/{S}?account=A").json()
        self.assertEqual(d["signal"]["word"], "BUY"); self.assertEqual(d["signal"]["leverage"], {"A": 3, "B": 6})
        self.assertIn("estimate", d["signal"]["expected_text"]); self.assertIn("server_now", d)
        self.assertEqual(d["trade"]["strategy"], "S1"); self.assertTrue(d["analysis"])
        self.assertEqual(d["sides"]["long"]["score"], 80)
        self.assertEqual(self.c.get("/api/upcoming").status_code, 200)
        rs = self.c.get("/api/research").json()
        self.assertEqual((rs["coins"], rs["ready"]), (1, 1)); self.assertTrue(rs["events"]); self.assertTrue(rs["macro"])
        for page in ("/upcoming", "/research"): self.assertEqual(self.c.get(page).status_code, 200)

    async def test_unknown_coin_and_account(self):
        self.assertEqual(self.c.get("/api/signal/NOPEUSDT").status_code, 404)
        self.assertEqual(self.c.get("/api/signals?account=Z").status_code, 404)
        self.assertEqual(self.c.get(f"/api/signal/{S}?account=Z").status_code, 404)

    async def test_the_new_pages_and_data_need_the_password_from_outside(self):
        for path in ("/api/signals", "/api/research", f"/api/signal/{S}", "/api/upcoming"):
            self.assertEqual(self.c.get(path, headers={"x-forwarded-for": "1.2.3.4"}).status_code, 401, path)
        r = self.c.get("/upcoming", headers={"x-forwarded-for": "1.2.3.4"}, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/login"))

if __name__ == "__main__":
    unittest.main()
