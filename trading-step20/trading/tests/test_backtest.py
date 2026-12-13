import unittest
from app import backtest as bt, engine as e
from tests.helpers import walk

T0 = 1_767_225_600_000
M = 300_000
SLIP, TAKER = float(e.SLIPPAGE), float(e.TAKER)

def candles(rows):
    """[(open, high, low, close)] as 5 minute bars."""
    return [[T0 + i * M, o, h, l, c, 1.0] for i, (o, h, l, c) in enumerate(rows)]

def sig(side="long", entry=100.0, stop=98.0, target=104.0, lo=99.5, hi=100.5, window_s=900, hold_ms=3_600_000):
    return {"side": side, "stop": stop, "target": target, "zone_lo": lo, "zone_hi": hi, "window_s": window_s, "max_hold_ms": hold_ms, "entry": entry}

class SimulateTests(unittest.TestCase):
    def test_long_target_pnl_matches_the_money_rules(self):
        bars = candles([(100, 100.2, 99.8, 100.1), (100.1, 104.5, 100, 104.2)])
        r = bt.simulate(sig(), bars, 0)
        self.assertEqual(r["status"], "done"); self.assertEqual(r["reason"], "target")
        entry, exit_ = 100 * (1 + SLIP), 104 * (1 - SLIP)
        qty = 30 / entry
        expected = (exit_ - entry) * qty - (entry + exit_) * qty * TAKER
        self.assertAlmostEqual(r["net"], expected, places=9)
        self.assertAlmostEqual(r["fees"], (entry + exit_) * qty * TAKER, places=9)
        self.assertAlmostEqual(r["r"], expected / ((entry - 98) * qty), places=9)
        self.assertEqual(r["entry_t"], T0); self.assertEqual(r["exit_t"], T0 + 2 * M)

    def test_short_stop_loses(self):
        bars = candles([(100, 100.1, 99.9, 100), (100, 102.5, 99.9, 102.2)])
        r = bt.simulate(sig("short", stop=102.0, target=96.0), bars, 0)
        self.assertEqual(r["reason"], "stop"); self.assertLess(r["net"], 0)
        entry, exit_ = 100 * (1 - SLIP), 102 * (1 + SLIP)
        qty = 30 / entry
        self.assertAlmostEqual(r["net"], (entry - exit_) * qty - (entry + exit_) * qty * TAKER, places=9)

    def test_stop_and_target_in_one_candle_counts_the_stop(self):
        bars = candles([(100, 100.1, 99.9, 100), (100, 105, 97, 101)])
        r = bt.simulate(sig(), bars, 0)
        self.assertEqual(r["reason"], "stop")

    def test_gap_through_the_stop_exits_at_the_open(self):
        bars = candles([(100, 100.1, 99.9, 100), (96, 97, 95, 96)])
        r = bt.simulate(sig(), bars, 0)
        self.assertEqual(r["reason"], "stop"); self.assertAlmostEqual(r["exit"], 96 * (1 - SLIP))

    def test_fill_candle_can_stop_out_at_once(self):
        r = bt.simulate(sig(), candles([(100, 100.2, 97.5, 98.5)]), 0)
        self.assertEqual(r["reason"], "stop")

    def test_entry_expires_and_cancels(self):
        up = candles([(103, 104, 102.8, 103.5)] * 4)                       # runs away above the zone and never comes back in 3 candles
        self.assertEqual(bt.simulate(sig(), up, 0)["status"], "expired")
        down = candles([(99, 99.2, 98.5, 98.8), (98.8, 99, 98.5, 98.9)])   # opens below the zone (price left it the wrong way)
        self.assertEqual(bt.simulate(sig(), down, 0)["status"], "cancelled")

    def test_price_that_ran_away_and_comes_back_fills_at_the_zone_edge(self):
        bars = candles([(103, 103.5, 100.2, 101), (101, 105, 100.8, 104.6)])
        r = bt.simulate(sig(), bars, 0)
        self.assertEqual(r["status"], "done")
        self.assertAlmostEqual(r["fill"], 100.5 * (1 + SLIP))

    def test_time_limit_exits_at_the_close(self):
        bars = candles([(100, 100.2, 99.8, 100.1)] + [(100.1, 100.4, 99.9, 100.2)] * 12)
        r = bt.simulate(sig(hold_ms=1_800_000), bars, 0)
        self.assertEqual(r["reason"], "time"); self.assertEqual(r["exit_t"] - r["entry_t"], 1_800_000)

    def test_history_ending_before_the_trade_closes_is_not_counted(self):
        self.assertEqual(bt.simulate(sig(), candles([(100, 100.2, 99.8, 100.1)] * 3), 0)["status"], "open")

    def test_funding_paid_by_longs_when_positive(self):
        bars = candles([(100, 100.2, 99.8, 100.1)] * 5 + [(100, 104.5, 100, 104.2)])
        rate_t = T0 + 3 * M + 1000
        plain = bt.simulate(sig(), bars, 0)
        paid = bt.simulate(sig(), bars, 0, [rate_t], [0.001])
        qty = 30 / (100 * (1 + SLIP))
        self.assertAlmostEqual(paid["funding"], 0.001 * qty * 100.1, places=9)           # close of the candle holding the funding time
        self.assertAlmostEqual(plain["net"] - paid["net"], paid["funding"], places=9)
        short = bt.simulate(sig("short", stop=102.0, target=96.0), candles([(100, 100.2, 99.8, 100.1)] * 5 + [(100, 100.1, 95, 95.5)]), 0, [rate_t], [0.001])
        self.assertLess(short["funding"], 0)                                              # shorts receive when the rate is positive

    def test_risk_rules_skip_bad_plans(self):
        wide = bt.simulate(sig(stop=80.0, target=130.0), candles([(100, 100.2, 99.8, 100.1)] * 3), 0)
        self.assertEqual(wide["status"], "skipped")                                       # loss at stop would be over 30% of margin
        wrong = bt.simulate(sig(stop=101.0), candles([(100, 100.2, 99.8, 100.1)] * 3), 0)
        self.assertEqual(wrong["status"], "skipped")

    def test_stop_in_noise_flag_when_target_comes_after_the_stop(self):
        bars = candles([(100, 100.1, 99.9, 100), (100, 100.1, 97.5, 98.5), (98.5, 104.5, 98.4, 104)])
        self.assertTrue(bt.simulate(sig(), bars, 0)["recovered"])
        bars = candles([(100, 100.1, 99.9, 100), (100, 100.1, 97.5, 98.5), (98.5, 99, 97, 98)])
        self.assertFalse(bt.simulate(sig(), bars, 0)["recovered"])

    def test_mfe_and_mae_in_risk_units(self):
        bars = candles([(100, 101.5, 99.5, 100.5), (100.5, 104.5, 100.4, 104.2)])
        r = bt.simulate(sig(), bars, 0)
        risk = 100 * (1 + SLIP) - 98
        self.assertAlmostEqual(r["mfe"], (104.5 - 100 * (1 + SLIP)) / risk, places=9)
        self.assertGreater(r["mae"], 0)

class SeriesTests(unittest.TestCase):
    def test_a_chart_only_uses_candles_that_had_closed(self):
        bars = walk(3000, 5, step=M, vol=0.002)
        s = bt.Series(bars)
        now = bars[1000][0] + M
        win, n = s.window("1h", now)
        self.assertTrue(all(b[0] + 3_600_000 <= now for b in win))
        self.assertTrue(all(b[0] + M <= now for b in s.window("5m", now)[0]))

    def test_facts_do_not_change_when_the_future_is_removed(self):
        bars = walk(3000, 5, step=M, vol=0.002)
        now = bars[2000][0] + M
        full, cut = bt.Series(bars), bt.Series(bars[:2001])
        for tf in ("5m", "15m", "1h"):
            a, b = full.facts(tf, now), cut.facts(tf, now)
            self.assertEqual(a["ok"], b["ok"])
            if a["ok"]: self.assertEqual((a["close"], a["atr"], a["trend"], a["rsi"]), (b["close"], b["atr"], b["trend"], b["rsi"]))

    def test_rate_at_gives_none_when_funding_is_old_or_missing(self):
        self.assertEqual(bt.rate_at([1000, 2000], [0.1, 0.2], 2500), 0.2)
        self.assertIsNone(bt.rate_at([1000], [0.1], 10 * 3_600_000))
        self.assertIsNone(bt.rate_at([], [], 5))

class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = walk(3300, 11, step=M, vol=0.004)
        cls.start = cls.bars[0][0] + 10.2 * 86_400_000
        cls.trades, cls.counts = bt.replay("TESTUSDT", cls.bars, [], "major", None, cls.start)

    def test_trades_are_complete_and_sensible(self):
        self.assertGreater(len(self.trades), 0)
        self.assertEqual(self.counts["entered"], len(self.trades))
        for t in self.trades:
            d = 1 if t["side"] == "long" else -1
            self.assertGreaterEqual(t["signal_t"], self.start)
            self.assertLess(t["signal_t"], t["entry_t"] + 1); self.assertLessEqual(t["entry_t"], t["exit_t"])
            self.assertGreater(d * (t["target"] - t["stop"]), 0)
            self.assertEqual(len(t["pf"]), 7)
            self.assertIn(t["reason"], ("target", "stop", "time", "liquidation"))
            self.assertIsInstance(t["tags"], list)
            self.assertTrue(55 <= t["score"] <= 100)
            self.assertEqual(t["group"], "major")
            if t["reason"] == "target": self.assertGreater(t["net"] + t["fees"], 0)

    def test_one_signal_at_a_time_and_never_twice_for_one_candle(self):
        keys = [(t["side"], t["strategy"], t["signal_t"]) for t in self.trades]
        self.assertEqual(len(keys), len(set(keys)))

    def test_same_input_same_output(self):
        again, _ = bt.replay("TESTUSDT", self.bars, [], "major", None, self.start)
        self.assertEqual([(t["signal_t"], t["strategy"], round(t["net"], 9)) for t in again], [(t["signal_t"], t["strategy"], round(t["net"], 9)) for t in self.trades])

    def test_replay_never_reads_candles_after_the_signal(self):
        """Cut the data right after a trade's signal candle: the same signal must still be found with the same plan."""
        inside = [t for t in self.trades if t["exit_t"] < t["signal_t"] + 12 * M]   # a trade that finishes inside the window: one still open at the cut is not entered at all, which says nothing about the signal
        self.assertTrue(inside)
        t = inside[len(inside) // 2]
        cut = [b for b in self.bars if b[0] < t["signal_t"] + 12 * M]
        again, _ = bt.replay("TESTUSDT", cut, [], "major", None, self.start)
        match = [x for x in again if x["signal_t"] == t["signal_t"] and x["strategy"] == t["strategy"] and x["side"] == t["side"]]
        self.assertTrue(match)
        self.assertEqual((match[0]["stop"], match[0]["target"], match[0]["score"]), (t["stop"], t["target"], t["score"]))

if __name__ == "__main__":
    unittest.main()
