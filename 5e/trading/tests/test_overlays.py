"""Step 5E tests: what the chart draws. Test-only price series (tests/helpers.py) are used to test the logic; the real-data
proof is detectcheck.py and chartcheck.py on the server."""
import asyncio, json, os, shutil, subprocess, unittest
from unittest import mock
from app import overlays, chart, candles as cd, chartpatterns as cpt
from tests.helpers import T0, walk, bars_from

STEP = 900_000
LISTS = ("candles", "shapes", "sweeps", "unicorns", "breakouts", "retests", "poles")

def now_for(bars, step=STEP):
    """A moment during the candle after the last one: every given candle is closed."""
    return bars[-1][0] + step + 1000

class BuildTests(unittest.TestCase):
    def test_answer_is_complete_and_json_safe(self):
        bars = walk(499, 2)
        out = overlays.build(bars, 15, now_for(bars))
        self.assertTrue(out["ok"])
        self.assertEqual(out["n"], 499)
        for key in ("series", "zones", "levels", "gaps", "blocks", "breakers", "sweeps", "unicorns", "golden", "structure", "candles",
                    "shapes", "breakouts", "retests", "poles", "counts"):
            self.assertIn(key, out)
        json.dumps(out, allow_nan=False)                       # the server cannot send NaN or infinity

    def test_series_have_one_value_per_candle(self):
        bars = walk(300, 3)
        s = overlays.build(bars, 15, now_for(bars))["series"]
        self.assertEqual(s["t"], [b[0] for b in bars])
        for name, values in s.items():
            self.assertEqual(len(values), len(bars), name)
        self.assertTrue(all(0 <= v <= 100 for v in s["kernel_rsi"] if v is not None))
        self.assertTrue(all(u > m > l for u, m, l in zip(s["atr_upper"], s["atr_mid"], s["atr_lower"]) if u is not None))
        self.assertTrue(all(d in (1, -1) for d in s["trend_dir"] if d is not None))

    def test_forming_candle_is_never_used(self):
        bars = walk(300, 4)
        out = overlays.build(bars, 15, bars[-1][0] + 1000)     # the last candle has only just opened
        self.assertEqual(out["last"], bars[-2][0])
        self.assertEqual(len(out["series"]["t"]), 299)

    def test_too_few_candles_draw_nothing(self):
        bars = walk(40, 5)
        out = overlays.build(bars, 15, now_for(bars))
        self.assertFalse(out["ok"]); self.assertEqual(out["n"], 40)

    def test_every_time_is_a_candle_time_and_prices_make_sense(self):
        for seed in (1, 2, 3):
            bars = walk(499, seed); times = {b[0] for b in bars}
            out = overlays.build(bars, 15, now_for(bars))
            for z in out["zones"]:
                self.assertTrue(z["low"] <= z["high"] and z["touches"] >= 2 and {z["t0"], z["t1"]} <= times)
            for g in out["gaps"]:
                self.assertTrue(g["low"] < g["high"] and {g["t0"], g["t"]} <= times and g["state"] in ("fresh", "touched"))
            for b in out["blocks"] + out["breakers"]:
                self.assertTrue(b["low"] <= b["high"] and {b["t0"], b["t"]} <= times)
            for s in out["shapes"]:
                self.assertTrue({s["t"], s["t0"]} <= times and all(q["t"] in times for q in s["points"]))
                for ln in s["lines"]: self.assertTrue(ln["a"][0] in times and ln["b"][0] in times)
            for key in LISTS:
                self.assertTrue(all(x["t"] in times for x in out[key]), key)
            for e in out["structure"]["events"]: self.assertTrue(e["t"] in times and e["t0"] in times and e["t0"] < e["t"])
            for p in out["candles"]: self.assertNotEqual(p["dir"], "neutral")
            for q in out["levels"]: self.assertTrue(q["t"] is None or q["t"] in times)

    def test_zones_are_only_the_nearest_few_on_each_side(self):
        bars = walk(499, 6)
        out = overlays.build(bars, 15, now_for(bars))
        self.assertLessEqual(sum(z["side"] == "support" for z in out["zones"]), overlays.NEAR_ZONES)
        self.assertLessEqual(sum(z["side"] == "resistance" for z in out["zones"]), overlays.NEAR_ZONES)
        close = bars[-1][4]
        self.assertTrue(all(z["high"] < close for z in out["zones"] if z["side"] == "support"))
        self.assertTrue(all(z["low"] > close for z in out["zones"] if z["side"] == "resistance"))

    def test_no_repaint_older_drawings_do_not_change(self):
        """Cut the newest 60 candles off: everything that was known at the cut must be exactly the same."""
        big = 10 ** 6
        with mock.patch.object(overlays, "KEEP", big), mock.patch.object(overlays, "KEEP_CANDLES", big), mock.patch.object(overlays, "KEEP_SWINGS", big):
            for seed in (1, 2, 3, 4):
                bars = walk(499, seed); cut = len(bars) - 60
                full, part = overlays.build(bars, 15, now_for(bars)), overlays.build(bars[:cut], 15, now_for(bars[:cut]))
                last = bars[cut - 1][0]
                for key in LISTS:
                    self.assertEqual([x for x in full[key] if x["t"] <= last], part[key], f"{key} changed (seed {seed})")
                self.assertEqual([e for e in full["structure"]["events"] if e["t"] <= last], part["structure"]["events"])
                self.assertEqual([s for s in full["structure"]["swings"] if s["tk"] <= last], part["structure"]["swings"])
                for name, values in full["series"].items():
                    self.assertEqual(values[:cut], part["series"][name], f"series {name} changed (seed {seed})")

    def test_no_pattern_key_is_shared_between_candles_and_chart_patterns(self):
        self.assertFalse(set(cd.KINDS) & set(cpt.KINDS))

    def test_planted_gap_is_drawn_open_then_removed_when_filled(self):
        rows = [(100 + 0.1 * i, 99 + 0.1 * i, 99.5 + 0.1 * i) for i in range(80)]
        rows += [(106, 104, 105.8), (112, 107, 111.5), (113, 111.2, 112.5)]       # candle 1 high 106, candle 3 low 111.2: a bullish gap 106 to 111.2
        rows += [(113.5, 112.0 + 0.1 * i, 113 + 0.05 * i) for i in range(10)]
        bars = bars_from(rows)
        out = overlays.build(bars, 15, now_for(bars))
        gap = [g for g in out["gaps"] if g["dir"] == "bull" and g["low"] == 106 and g["high"] == 111.2]
        self.assertEqual(len(gap), 1)
        self.assertEqual((gap[0]["t0"], gap[0]["t"]), (bars[80][0], bars[82][0]))
        rows.append((112, 100, 101))                                               # price falls through the whole gap
        bars = bars_from(rows)
        out = overlays.build(bars, 15, now_for(bars))
        self.assertFalse([g for g in out["gaps"] if g["low"] == 106 and g["high"] == 111.2])

    def test_block_ends_with_the_first_close_beyond_it(self):
        bars = bars_from([(11, 9, 10), (11, 9, 10), (11, 9, 8), (11, 9, 12)])
        self.assertEqual(overlays._end(bars, 0, 9.5, 10.5, "bull"), bars[2][0])    # closes at 8, below the low
        self.assertIsNone(overlays._end(bars, 0, 7, 20, "bull"))
        self.assertEqual(overlays._end(bars, 0, 9.5, 10.5, "bear"), bars[3][0])    # closes at 12, above the high
        self.assertIsNone(overlays._end(bars, 3, 9.5, 10.5, "bull"))               # nothing after the last candle

    def test_missing_numbers_become_none_not_nan(self):
        self.assertIsNone(overlays._r(float("nan"))); self.assertIsNone(overlays._r(float("inf"))); self.assertIsNone(overlays._r(None))
        self.assertEqual(overlays._r(1234.5678912345), 1234.567891)

class GetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        overlays._cache.clear(); overlays._busy.clear()
        self.bars = walk(499, 7); self.calls = []

    async def history(self, m, s, tf, end=None):
        self.calls.append(end)
        return self.bars if end is None else []

    async def test_answer_is_remembered_until_the_next_candle(self):
        now = now_for(self.bars)
        with mock.patch.object(chart, "history", self.history):
            a = await overlays.get(None, "BTCUSDT", "15m", 499, now)
            b = await overlays.get(None, "BTCUSDT", "15m", 499, now + 60_000)       # same candle, a minute later
            self.assertTrue(a["ok"]); self.assertIs(a, b); self.assertEqual(len(self.calls), 1)
            await overlays.get(None, "BTCUSDT", "15m", 499, now + STEP)             # next candle: built again
            self.assertEqual(len(self.calls), 2)

    async def test_two_requests_at_once_load_candles_once(self):
        now = now_for(self.bars)
        with mock.patch.object(chart, "history", self.history):
            a, b = await asyncio.gather(overlays.get(None, "BTCUSDT", "15m", 499, now), overlays.get(None, "BTCUSDT", "15m", 499, now))
        self.assertIs(a, b); self.assertEqual(len(self.calls), 1)

    async def test_longer_charts_load_more_pages_up_to_ten(self):
        now = now_for(self.bars)
        with mock.patch.object(chart, "history", self.history):
            await overlays.get(None, "BTCUSDT", "15m", 1000, now)
            self.assertEqual(len(self.calls), 2)                                    # newest page, then one older page that came back empty
            self.calls.clear()
            self.bars = walk(499, 7)
            async def many(m, s, tf, end=None):
                self.calls.append(end)
                return self.bars if end is None else [[self.bars[0][0] - STEP * (k + 1), 1, 1, 1, 1, 1] for k in range(1)]
            with mock.patch.object(chart, "history", many):
                await overlays.get(None, "ETHUSDT", "15m", 99999, now)
            self.assertEqual(len(self.calls), overlays.MAX_PAGES)

    async def test_answer_without_the_newest_candle_is_only_kept_briefly(self):
        late = now_for(self.bars) + STEP                                            # Binance has not published the newest closed candle yet
        with mock.patch.object(chart, "history", self.history):
            a = await overlays.get(None, "BTCUSDT", "15m", 499, late)
            self.assertNotEqual(a["last"], chart.period(late, "15m") - STEP)
            await overlays.get(None, "BTCUSDT", "15m", 499, late)
            self.assertEqual(len(self.calls), 1)                                    # kept for a few seconds
            with mock.patch.object(overlays, "RETRY", 0):
                overlays._cache.clear()
                await overlays.get(None, "BTCUSDT", "15m", 499, late)
                await overlays.get(None, "BTCUSDT", "15m", 499, late)
            self.assertEqual(len(self.calls), 3)                                    # with no waiting time it asks again

    async def test_binance_limit_is_passed_on(self):
        async def busy(*a, **k): raise chart.Busy()
        with mock.patch.object(chart, "history", busy):
            with self.assertRaises(chart.Busy):
                await overlays.get(None, "BTCUSDT", "15m", 499, now_for(self.bars))
        self.assertFalse(overlays._busy)                                            # no stuck lock

    async def test_no_candles_gives_not_ok(self):
        async def none(*a, **k): return []
        with mock.patch.object(chart, "history", none):
            out = await overlays.get(None, "BTCUSDT", "15m", 499, now_for(self.bars))
        self.assertFalse(out["ok"])

class EndpointTests(unittest.TestCase):
    """/api/overlays through the real FastAPI route (no server start, candles from a stand-in for Binance)."""
    def setUp(self):
        from fastapi.testclient import TestClient
        from app import main
        overlays._cache.clear(); overlays._busy.clear()
        self.main, self.bars = main, walk(499, 8)
        main.market = mock.Mock(coins={"BTCUSDT": {}}, removed={"OLDUSDT": "delisted"})
        self.client = TestClient(main.app)                      # not entered as a context: the real market and trader are not started

    def get(self, url, history=None):
        async def hist(m, s, tf, end=None): return self.bars if end is None else []
        with mock.patch.object(chart, "history", history or hist), mock.patch("time.time", return_value=(self.bars[-1][0] + STEP + 1000) / 1000):
            return self.client.get(url)

    def test_known_coin_gets_the_drawings(self):
        r = self.get("/api/overlays/BTCUSDT?tf=15m&bars=499")
        self.assertEqual(r.status_code, 200); j = r.json()
        self.assertTrue(j["ok"]); self.assertEqual(j["last"], self.bars[-1][0]); self.assertEqual(len(j["series"]["t"]), 499)

    def test_coin_that_left_the_list_still_has_history(self):
        self.assertEqual(self.get("/api/overlays/OLDUSDT?tf=15m").status_code, 200)

    def test_unknown_coin_or_timeframe_is_refused(self):
        self.assertEqual(self.get("/api/overlays/NOPEUSDT?tf=15m").status_code, 404)
        self.assertEqual(self.get("/api/overlays/BTCUSDT?tf=7m").status_code, 404)

    def test_binance_limit_and_failure_give_a_clear_message(self):
        async def busy(*a, **k): raise chart.Busy()
        async def down(*a, **k): raise RuntimeError("no network")
        r = self.get("/api/overlays/BTCUSDT?tf=15m", busy); self.assertEqual(r.status_code, 429); self.assertIn("limit", r.json()["error"])
        r = self.get("/api/overlays/BTCUSDT?tf=1h", down); self.assertEqual(r.status_code, 502); self.assertIn("unavailable", r.json()["error"])

    def test_page_and_script_are_served(self):
        page, js = self.client.get("/coin/BTCUSDT"), self.client.get("/static/overlays.js")
        self.assertEqual((page.status_code, js.status_code), (200, 200))
        self.assertIn("/static/overlays.js", page.text); self.assertIn("Indicators", page.text)

@unittest.skipUnless(shutil.which("node"), "node is not installed here; the drawing code test runs where it is")
class DrawingCodeTests(unittest.TestCase):
    """The page's drawing code (static/overlays.js) run in node on a real build() answer: every item it would draw has valid numbers."""
    SCRIPT = r"""
const O = require(process.argv[process.argv.length - 1]);
let raw = ""; process.stdin.on("data", d => raw += d).on("end", () => {
  const data = JSON.parse(raw), c = {up: "#08764a", down: "#bd2f26", accent: "#2757c4", dim: "#5b6877", ink: "#14202e", card: "#ffffff"};
  const all = new Set(O.KEYS.map(k => k.id)), r = O.layout(data, all, c, data.tf_min * 60000), bad = [];
  const num = v => typeof v === "number" && isFinite(v);
  for (const it of r.items) {
    if (it.k === "box" && !(num(it.lo) && num(it.hi) && (it.t0 == null || num(it.t0)) && (it.t1 == null || num(it.t1)))) bad.push(["box", it]);
    if (it.k === "seg" && !(num(it.p0) && (it.t0 == null || num(it.t0)) && (it.t1 == null || num(it.t1)) && (it.p1 == null || num(it.p1)))) bad.push(["seg", it]);
    if ((it.k === "dot" || it.k === "txt") && !(num(it.t) && num(it.p))) bad.push([it.k, it]);
  }
  const shapes = new Set(["arrowUp", "arrowDown", "circle", "square"]);
  for (const m of r.marks) if (!(num(m.t) && shapes.has(m.shape) && ["belowBar", "aboveBar"].includes(m.position) && typeof m.text === "string")) bad.push(["mark", m]);
  const none = O.layout(data, new Set(), c, 1);
  const bars = [[100, 1, 1, 1, 1, 1], [200, 1, 1, 1, 1, 1], [400, 1, 1, 1, 1, 1]];
  const pos = [O.find(bars, 100, 50), O.find(bars, 100, 100), O.find(bars, 100, 300), O.find(bars, 100, 500), O.find([], 100, 5)];
  console.log(JSON.stringify({items: r.items.length, marks: r.marks.length, notes: r.notes.size, bad: bad.length, first: bad[0] || null,
                              empty: none.items.length + none.marks.length, pos, has: [O.has(bars, 200), O.has(bars, 300)]}));
});
"""
    def run_node(self, data):
        js = os.path.join(os.path.dirname(__file__), "..", "app", "static", "overlays.js")
        res = subprocess.run(["node", "-e", self.SCRIPT, os.path.abspath(js)], input=json.dumps(data), capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_everything_it_draws_has_valid_numbers(self):
        for seed in (1, 2, 3):
            bars = walk(499, seed)
            out = self.run_node(overlays.build(bars, 15, now_for(bars)))
            self.assertEqual(out["bad"], 0, out["first"])
            self.assertGreater(out["items"], 0); self.assertGreater(out["marks"], 0)
            self.assertEqual(out["empty"], 0)                                       # no filter chosen: nothing is drawn

    def test_time_to_candle_position(self):
        out = self.run_node(overlays.build(walk(100, 1), 15, now_for(walk(100, 1))))
        self.assertEqual(out["pos"], [-0.5, 0, 1.5, 3, None])                       # before, on, between (a gap of two candles), after, no candles
        self.assertEqual(out["has"], [True, False])

if __name__ == "__main__":
    unittest.main()
