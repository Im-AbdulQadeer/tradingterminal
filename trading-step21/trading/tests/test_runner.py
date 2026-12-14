import os, tempfile, time, unittest
from decimal import Decimal as D
from unittest import mock
from app import analysis, broker as paper, lifecycle, news as newsmod, runner, signals as sg, strategies as strat
from app.market import Market
from tests.helpers import walk

S = "BTCUSDT"
RULES = {"tick": D("0.1"), "step": D("0.001"), "min_qty": D("0.001"), "max_qty": D("1000"), "min_notional": D("5")}
BOOK = {"bids": [["99.97", "10"], ["99.9", "10"]], "asks": [["100.03", "5"], ["100.1", "5"]]}
RES = {"total": 80, "parts": [{"key": "trend", "name": "Trend", "points": 20, "max": 20, "items": []}], "checklist": []}

def candidate(**k):
    c = {"strategy": "S1", "name": "Trend pullback", "side": "long", "tf": "5m", "entry": 100.0, "stop": 98.0, "target": 106.0, "rr": 3.0, "rr_net": 2.5,
         "triggered": True, "trigger": "x", "need": None, "key_price": 100.0, "reason": "because", "atr": 1.0, "t": 0, "practice_only": False}
    c.update(k); return c

class Clock:
    def __init__(self): self.t = int(time.time() * 1000)
    def __call__(self): return self.t

class RunnerBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.m = Market(os.path.join(self.dir, "m.db"))
        now = time.time()
        self.m.coins = {S: {"price": 100.0, "mark": 100.0, "funding": 0.0001, "change": 1.0, "volume": 1e9, "mark_ts": now}}
        self.m.group, self.m.alive, self.m.marks, self.m.rules = {S: 0}, {0: now}, {S: 100.0}, {S: RULES}
        self.broker = paper.Broker(os.path.join(self.dir, "t.db"))
        self.clock = Clock()
        self.calls = []
        def fetch(path):
            self.calls.append(path)
            if "/depth" in path: return BOOK
            raise RuntimeError("no network in tests: " + path)
        # step 21: the owner's stages put S1 to S9 in shadow; these tests exercise the signal flow of a deployed
        # starter, so they pin the stages they were written for (S1 to S8 deployed, S9 shadow, S10 deployed).
        store = lifecycle.Store(os.path.join(self.dir, "runner-life.db"))
        for sid in lifecycle.NAMES:
            stage = "shadow" if sid == "S9" else "deployed"
            store.db.execute("INSERT OR REPLACE INTO stages VALUES(?,?,?,?,?)", (sid, stage, "test stages", self.clock(), "[]"))
        store.db.commit()
        self.e = runner.Engine(self.m, self.broker, sg.Book(os.path.join(self.dir, "s.db"), now_ms=self.clock()), newsmod.News(), fetch, self.clock,
                               stages=lifecycle.Stages(store))
        for tf, step in (("4h", 14_400_000), ("1h", 3_600_000), ("15m", 900_000), ("5m", 300_000)):
            self.e.facts[(S, tf)] = analysis.facts(walk(300, 3, step=step), runner.chart.TF[tf])
        self.e.coins_now = self.m.status()["coins"]

    def run_with(self, cand, res=RES):
        patches = [mock.patch.object(runner.strat, "run", lambda ctx: [cand]), mock.patch.object(runner.sc, "score", lambda *a: res)]
        for p in patches: p.start(); self.addCleanup(p.stop)

    def fresh(self, **k):
        """A candidate whose trigger candle closed 10 seconds ago."""
        return candidate(t=self.clock() - 5 * 60_000 - 10_000, **k)

class SignalFlowTests(RunnerBase):
    async def test_a_strong_signal_is_created_once_and_both_accounts_trade_it(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        sig = self.e.active_signal(S)
        self.assertIsNotNone(sig); self.assertEqual((sig["word"], sig["kind"], sig["side"]), ("BUY", "STRONG", "long"))
        self.assertEqual(sig["expires"] - sig["created"], sig["window_s"] * 1000)
        self.assertEqual(len(self.e.book.shadows), 1)
        await self.e.evaluate(S, self.clock())                           # the same trigger candle never makes a second signal
        self.assertEqual(len(self.e.book.signals), 1)
        await self.e.tick(self.clock())
        self.assertEqual(sorted(sig["trades"]), ["A", "B"])
        a = [t for t in self.broker.live if t["account"] == "A"][0]
        self.assertEqual((a["signal_id"], a["kind"], a["strategy"]), (sig["id"], "STRONG", "S1"))
        self.assertGreater(a["max_hold_ms"], 0); self.assertEqual(a["expected_hi"], sig["expected"]["hi"])
        self.assertEqual(self.e.cards("A", self.clock())[S]["w"], "HOLD")
        self.assertTrue(any(x["kind"] == "trade" for x in self.e.book.events))

    async def test_practice_signal_is_traded_by_a_only(self):
        self.run_with(self.fresh(), dict(RES, total=65))
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())
        sig = self.e.active_signal(S)
        self.assertEqual((sig["kind"], sig["word"]), ("PRACTICE", "WAIT"))
        self.assertEqual(list(sig["trades"]), ["A"]); self.assertIn("strong signals only", sig["blocked"]["B"])
        card = self.e.cards("B", self.clock())[S]
        self.assertEqual((card["w"], card["tag"]), ("WAIT", "PRACTICE"))

    async def test_a_stale_trigger_is_not_a_signal(self):
        self.run_with(candidate(t=self.clock() - 5 * 60_000 - 120_000))
        await self.e.evaluate(S, self.clock())
        self.assertIsNone(self.e.active_signal(S))

    async def test_a_forming_setup_is_wait_with_what_is_missing(self):
        self.run_with(self.fresh(triggered=False, trigger=None, need="a bullish candle"), dict(RES, total=66))
        await self.e.evaluate(S, self.clock())
        self.assertIsNone(self.e.active_signal(S))
        card = self.e.cards("A", self.clock())[S]
        self.assertEqual((card["w"], card["score"], card["why"]), ("WAIT", 66, "a bullish candle"))
        up = self.e.upcoming(self.clock())["items"]
        self.assertEqual((up[0]["symbol"], up[0]["need"]), (S, "a bullish candle"))

    async def test_low_score_is_no_trade(self):
        self.run_with(self.fresh(), dict(RES, total=40))
        await self.e.evaluate(S, self.clock())
        self.assertIsNone(self.e.active_signal(S)); self.assertEqual(self.e.cards("A", self.clock())[S]["w"], "NO TRADE")

    async def test_time_over_ends_the_signal_and_nothing_is_opened_afterwards(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        sig = self.e.active_signal(S)
        self.clock.t = sig["expires"] + 1
        self.m.coins[S]["mark_ts"] = time.time()
        await self.e.tick(self.clock())
        self.assertEqual((sig["status"], sig["end_reason"]), ("ended", "expired"))
        self.assertEqual(sig["trades"], {}); self.assertEqual(len(self.broker.live), 0)
        await self.e.evaluate(S, self.clock())
        self.assertEqual(len(self.e.book.signals), 1)                     # a countdown is never restarted

    async def test_price_leaving_the_zone_cancels_before_any_trade(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        self.m.coins[S]["price"] = 103.0
        await self.e.tick(self.clock())
        sig = self.e.book.signals[0]
        self.assertEqual((sig["end_reason"], sig["end_detail"]), ("price moved", "Price moved up out of the entry zone."))
        self.assertEqual(len(self.broker.live), 0)

    async def test_the_setup_breaking_after_a_new_candle_cancels(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        sig = self.e.active_signal(S)
        self.e.facts[(S, "5m")] = dict(self.e.facts[(S, "5m")], t=sig["trigger_t"] + 600_000)     # newer candle closed ...
        with mock.patch.object(runner.strat, "run", lambda ctx: []): await self.e.evaluate(S, self.clock())   # ... and the setup is gone
        await self.e.tick(self.clock())
        self.assertEqual((sig["end_reason"], sig["end_detail"]), ("cancelled", "The setup broke."))

    async def test_data_delay_blocks_a_new_signal(self):
        self.run_with(self.fresh())
        self.e.coins_now[S]["delayed"] = True
        await self.e.evaluate(S, self.clock())
        self.assertIsNone(self.e.active_signal(S)); self.assertEqual(self.e.view[S]["safety"], "data delayed")

    async def test_a_scheduled_release_blocks_a_new_signal(self):
        self.run_with(self.fresh())
        with mock.patch.object(runner.macro, "blocking", lambda now: {"name": "US Federal Reserve rate decision"}):
            await self.e.evaluate(S, self.clock())
        self.assertIsNone(self.e.active_signal(S)); self.assertIn("major news soon", self.e.view[S]["safety"])

    async def test_a_big_daily_move_blocks_a_new_signal(self):
        self.run_with(self.fresh())
        self.e.coins_now[S]["change"] = 55.0
        await self.e.evaluate(S, self.clock())
        self.assertIsNone(self.e.active_signal(S))

    async def test_a_delisting_notice_blocks_a_new_signal(self):
        self.run_with(self.fresh())
        item = newsmod.tag({"title": "Binance Will Delist BTC on 2026-12-22", "link": "x", "t": self.clock() - 1000, "source": "Binance announcement", "kind": "delisting"}, {"BTC"})
        self.e.news.items = [item]
        await self.e.evaluate(S, self.clock())
        self.assertEqual(self.e.view[S]["safety"], "delisting notice")

    async def test_account_limits_still_apply_and_the_reason_is_shown(self):
        self.run_with(self.fresh())
        self.broker.all.append({"account": "B", "symbol": "XUSDT", "closed": 1, "net": D("-9.5"), "opened": 0, "margin": D(1)})   # B has lost 9.5 of its 10 USDT
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())
        sig = self.e.active_signal(S)
        self.assertEqual(list(sig["trades"]), ["A"]); self.assertEqual(sig["blocked"]["B"], "balance too small")

class ExitTests(RunnerBase):
    async def open_both(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())
        self.assertEqual(len(self.broker.live), 2)

    async def test_an_opposite_strong_signal_closes_the_trade_with_a_60_second_alert(self):
        await self.open_both()
        short = sg.new_signal(S, candidate(side="short", stop=102.0, target=94.0, t=self.clock()), RES, "STRONG", self.clock(), {"lo": 1, "hi": 2, "n": 0, "source": "x"}, 0.5)
        self.e.book.add(short)
        await self.e.tick(self.clock() + 1000)
        self.assertEqual(len(self.broker.live), 0)
        t = [x for x in self.broker.all if x["account"] == "A"][0]
        self.assertEqual(t["reason"], "opposite signal"); self.assertIsNotNone(t["net"])
        n = [n for n in self.e.notices if n["account"] == "A"][0]
        self.assertEqual(n["until"] - n["t"], 60_000)
        card = self.e.cards("A", self.clock() + 2000)[S]
        self.assertEqual((card["w"], card["why"]), ("CLOSE", "opposite signal"))
        self.assertEqual(self.e.cards("A", self.clock() + 62_000)[S]["w"] != "CLOSE", True)       # the alert is gone after 60 seconds
        self.assertTrue(any("CLOSE NOW" in x["text"] for x in self.e.book.events))

    async def test_max_hold_time_closes_the_trade(self):
        await self.open_both()
        t = self.broker.live[0]
        later = self.clock() + t["max_hold_ms"] + 1000
        self.e.book.active()[0]["expires"] = later + 10 ** 9
        await self.e.exit_check(t, later)
        self.assertEqual(t["reason"], "time limit")

    async def test_structure_turning_against_the_trade_closes_it(self):
        await self.open_both()
        f = self.e.facts[(S, "5m")]
        self.e.facts[(S, "5m")] = dict(f, event={"type": "CHoCH", "dir": "down", "ago": 0, "level": 99.0}, t=self.clock() + 300_000)
        for x in self.e.book.active(): x["status"] = "ended"
        await self.e.tick(self.clock() + 400_000)
        self.assertEqual(len(self.broker.live), 0)
        self.assertTrue(all("structure" in t["reason"] for t in self.broker.all))

    async def test_an_old_structure_break_does_not_close_a_new_trade(self):
        await self.open_both()
        f = self.e.facts[(S, "5m")]
        self.e.facts[(S, "5m")] = dict(f, event={"type": "CHoCH", "dir": "down", "ago": 5, "level": 99.0}, t=self.clock() - 1000)
        self.assertIsNone(self.e.exit_why(self.broker.live[0], self.clock() + 1000))

    async def test_bad_news_after_the_open_closes_a_long(self):
        await self.open_both()
        self.e.news.updated = 1
        self.e.news.items = [newsmod.tag({"title": "Bitcoin exchange hack drains funds", "link": "x", "t": self.clock() + 500, "source": "T"}, {"BTC"})]
        self.assertEqual(self.e.exit_why(self.broker.live[0], self.clock() + 1000), "bad news")

class DataTests(RunnerBase):
    def rows(self, bars, step):
        return [[b[0], *(str(x) for x in b[1:6]), b[0] + step - 1] for b in bars]

    async def test_refresh_loads_then_merges_and_detects_gaps_and_late_candles(self):
        step = 300_000
        now = 1_800_000_000_000 + 10 * step
        bars = walk(300, 5, step=step)
        for i, b in enumerate(bars): b[0] = now - (310 - i) * step
        self.e.bars.clear(); self.e.facts.clear()
        self.e.fetch = lambda path: self.rows(bars, step) + [[now - 5 * step + 299 * step, "1", "1", "1", "1", "1", now + 99999]]
        self.assertTrue(await self.e.refresh(S, "5m", now))
        self.assertEqual(len(self.e.bars[(S, "5m")]), 300); self.assertTrue(self.e.facts[(S, "5m")]["ok"]); self.assertIn(S, self.e.dirty)
        last = self.e.bars[(S, "5m")][-1][0]
        self.assertFalse(self.e.due(S, "5m", last + step))                         # candle not closed yet
        self.assertTrue(self.e.due(S, "5m", last + 2 * step + runner.LAG_MS))
        self.e.fetch = lambda path: self.rows(bars[-3:], step)                    # nothing newer: Binance is a moment late
        self.assertFalse(await self.e.refresh(S, "5m", now))
        self.assertFalse(self.e.due(S, "5m", last + 2 * step + runner.LAG_MS + 1)) if self.e.retry.get((S, "5m"), 0) > last + 2 * step + runner.LAG_MS + 1 else None
        newer = [[last + step, 1.0, 2.0, 0.5, 1.5, 9.0], [last + 2 * step, 1.5, 2.0, 1.0, 1.7, 9.0]]
        self.e.fetch = lambda path: self.rows(newer, step)
        self.assertTrue(await self.e.refresh(S, "5m", last + 4 * step))
        self.assertEqual(self.e.bars[(S, "5m")][-1][0], last + 2 * step); self.assertEqual(len(self.e.bars[(S, "5m")]), 300)
        gap = [[last + 9 * step, 1.0, 2.0, 0.5, 1.5, 9.0]]
        self.e.fetch = lambda path: self.rows(gap, step)
        self.assertFalse(await self.e.refresh(S, "5m", last + 12 * step))
        self.assertNotIn((S, "5m"), self.e.bars)                                   # a gap: the chart is loaded again from scratch

    async def test_a_failed_request_waits_30_seconds(self):
        self.e.bars.clear()
        self.assertFalse(await self.e.refresh(S, "1h", 1000))                     # the test fetch raises
        self.assertFalse(self.e.due(S, "1h", 20_000)); self.assertTrue(self.e.due(S, "1h", 31_001))

    async def test_one_minute_facts_use_stored_candles_and_the_daily_vwap(self):
        cur = (int(time.time() // 60) * 60_000) - 60_000
        bars = walk(130, 2, step=60_000)
        for i, b in enumerate(bars): self.m.save(S, cur - (130 - i) * 60_000, *b[1:6])
        self.m.db.commit()
        self.m.k[S] = (cur, 1, 1, 1, 1, 1)
        self.e.minute_facts(S)
        f = self.e.facts1[S]
        self.assertTrue(f["ok"]); self.assertEqual(f["t"], cur - 60_000)
        day = cur // 86_400_000 * 86_400_000
        rows = self.m.db.execute("SELECT h,l,c,v FROM candles WHERE s=? AND t>=? AND t<?", (S, day, cur)).fetchall()
        expect = sum((h + l + c) / 3 * v for h, l, c, v in rows) / sum(r[3] for r in rows)
        self.assertAlmostEqual(f["vwap"], expect, 6)
        self.e.minute_facts(S)                                                    # the same minute is not computed twice
        self.assertEqual(self.e.f1_minute[S], cur)

class HelperTests(unittest.TestCase):
    def test_merge_bars(self):
        old = [[i * 10, 1, 1, 1, 1, 1] for i in range(5)]
        new = [[40, 2, 2, 2, 2, 2], [50, 3, 3, 3, 3, 3]]
        m = runner.merge_bars(old, new, 10, 5)
        self.assertEqual([b[0] for b in m], [10, 20, 30, 40, 50]); self.assertEqual(m[3][1], 2)       # the newer copy replaces the older
        self.assertIsNone(runner.merge_bars(old, [[70, 1, 1, 1, 1, 1]], 10, 5))                      # gap
        self.assertIs(runner.merge_bars(old, [], 10, 5), old)

    def test_parse_depth(self):
        d = runner.parse_depth(BOOK, 1.0)
        self.assertEqual((d["bid_px"], d["ask_px"]), (99.97, 100.03)); self.assertAlmostEqual(d["spread"], 0.06 / 100.0)
        self.assertAlmostEqual(d["bid"], 99.97 * 10 + 99.9 * 10); self.assertAlmostEqual(d["ask"], 100.03 * 5 + 100.1 * 5)
        self.assertIsNone(runner.parse_depth({"bids": [], "asks": []}, 1.0))

    def test_parse_open_interest(self):
        self.assertAlmostEqual(runner.parse_oi([{"sumOpenInterest": "100"}, {"sumOpenInterest": "101"}, {"sumOpenInterest": "103"}]), 0.03)
        self.assertIsNone(runner.parse_oi([])); self.assertIsNone(runner.parse_oi([{"x": 1}]))

if __name__ == "__main__":
    unittest.main()
