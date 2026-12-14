import unittest
from app import strategies as st
from tests.facts_helpers import F, T, candle, ctx, fl, mirror_ctx

def zone(low, high, side="support"): return {"low": low, "high": high, "side": side, "touches": 3, "strength": 3}

def long_cases():
    """One setup for every strategy, written for the long side. Each returns (ctx, strategy function)."""
    pull = ctx(f1=F(close=105, ema200=100, trend="up"), f15=F(close=100, ema20=100.5, ema50=99.5, swing_lows=[98.0], swing_highs=[104.0, 106.0]),
               f5=F(close=100.2, atr=0.3, candles=[candle()]))
    retest = ctx(f15=F(retests=[{"dir": "bull", "level": 100.0, "entry": 101.0, "stop": 99.5, "target": None, "rr": None, "vol_ok": True, "ago": 1}]))
    waiting = ctx(f15=F(breakouts=[{"dir": "bull", "level": 100.0, "vol_ok": True, "vol": 2.0, "ago": 4}]), price=100.3)
    rng = ctx(f15=F(adx=15.0, zones=[zone(98.0, 99.5), zone(104.0, 105.0, "resistance")]), f5=F(close=99.7, atr=0.3, candles=[candle("hammer")]), price=99.6)
    sweep = ctx(f5=F(close=100.5, swing_highs=[103.0, 106.0], sweeps=[{"dir": "bull", "level": 99.0, "wick": 98.5, "ago": 5}],
                     event={"type": "CHoCH", "dir": "up", "ago": 3, "level": 99.5},
                     fvgs=[{"dir": "bull", "low": 100.0, "high": 101.0, "state": "fresh", "ago": 2}]), price=100.6)
    uni = ctx(f15=F(unicorns=[{"dir": "bull", "entry": 100.0, "stop": 98.0, "target": 104.0, "rr": 2.0, "ago": 0}]))
    flag = ctx(f15=F(shapes=[{"key": "bull_flag", "name": "Bull Flag", "dir": "bull", "role": "continuation", "entry": 100.0, "stop": 98.0,
                              "target": 106.0, "rr": 3.0, "vol_ok": True, "low": 97.0, "high": 101.0, "at_zone": None, "ago": 1}]))
    rev = ctx(f1=F(zones=[zone(99.0, 100.5)]), price=100.2,
              f15=F(shapes=[{"key": "double_bottom", "name": "Double Bottom", "dir": "bull", "role": "reversal", "entry": 100.2, "stop": 98.0,
                             "target": 104.0, "rr": 1.7, "vol_ok": True, "low": 98.0, "high": 101.0, "at_zone": True, "ago": 0}]))
    scalp = ctx(f1m=F(tf=1, close=100.4, atr=0.2, vwap=100.0, vol_ratio=2.0, closes=[99.8, 99.9, 99.7, 99.9, 100.1, 100.4], swing_lows=[99.5], swing_highs=[101.0]),
                f5=F(tf=5, close=100.5, vwap=100.0, closes=[99.9, 99.8, 99.9, 100.2, 100.3, 100.5]), price=100.4)
    return {"S1": (pull, st.s1), "S2": (retest, st.s2), "S2w": (waiting, st.s2), "S3": (rng, st.s3), "S4": (sweep, st.s4), "S5": (uni, st.s5),
            "S6": (flag, st.s6), "S7": (rev, st.s7), "S8": (scalp, st.s8)}

class StrategyTests(unittest.TestCase):
    def test_every_strategy_finds_its_long_setup(self):
        for name, (c, fn) in long_cases().items():
            r = fn(c, 1)
            self.assertIsNotNone(r, name)
            self.assertEqual(r["side"], "long", name)
            self.assertLess(r["stop"], r["entry"], name); self.assertGreater(r["target"], r["entry"], name)
            self.assertEqual(r["triggered"], name != "S2w", name)

    def test_every_short_rule_is_the_exact_mirror_of_the_long_rule(self):
        for name, (c, fn) in long_cases().items():
            a, b = fn(c, 1), fn(mirror_ctx(c), -1)
            self.assertIsNotNone(b, name)
            self.assertEqual(b["side"], "short", name)
            for k in ("entry", "stop", "target", "key_price"):
                self.assertAlmostEqual(b[k], fl(a[k]), 9, f"{name} {k}")
            for k in ("triggered", "strategy", "tf", "t", "practice_only"): self.assertEqual(a[k], b[k], f"{name} {k}")
            self.assertAlmostEqual(a["rr"], b["rr"], 9, name); self.assertAlmostEqual(a["rr_net"], b["rr_net"], 2, name)

    def test_nothing_is_found_when_the_long_setup_is_the_wrong_way_round(self):
        for name, (c, fn) in long_cases().items(): self.assertIsNone(fn(c, -1), name + " should not fire short on a long chart")

    def test_s1_numbers(self):
        r = st.s1(long_cases()["S1"][0], 1)
        self.assertAlmostEqual(r["entry"], 100.2); self.assertAlmostEqual(r["stop"], 97.75)         # swing low 98 minus 0.25 ATR
        self.assertAlmostEqual(r["target"], 104.0)                                                 # previous high, between 1.5R and 2R
        self.assertEqual(r["tf"], "5m")

    def test_s1_needs_the_trend_and_the_pullback(self):
        c = long_cases()["S1"][0]
        c["f"]["1h"]["trend"] = None
        self.assertIsNone(st.s1(c, 1))
        c = long_cases()["S1"][0]; c["price"] = 106.0                                           # far above the EMA band: not a pullback
        self.assertIsNone(st.s1(c, 1))

    def test_s1_without_a_trigger_candle_is_forming_not_triggered(self):
        c = long_cases()["S1"][0]; c["f"]["5m"]["candles"] = []
        r = st.s1(c, 1)
        self.assertFalse(r["triggered"]); self.assertIsNone(r["trigger"]); self.assertIn("engulfing", r["need"])

    def test_s1_old_candle_is_not_a_trigger(self):
        c = long_cases()["S1"][0]; c["f"]["5m"]["candles"] = [candle(ago=1)]
        self.assertFalse(st.s1(c, 1)["triggered"])

    def test_s2_retest_gets_at_least_1_5r(self):
        r = st.s2(long_cases()["S2"][0], 1)
        self.assertAlmostEqual(r["stop"], 99.4); self.assertGreaterEqual(r["rr"], 1.5 - 1e-9)
        self.assertEqual(r["t"], T - 15 * 60_000)             # the trigger candle was 1 candle ago

    def test_s3_only_in_a_range_market(self):
        c = long_cases()["S3"][0]; c["f"]["15m"]["adx"] = 30.0
        self.assertIsNone(st.s3(c, 1))

    def test_s3_target_is_the_top_when_the_middle_is_too_close(self):
        r = st.s3(long_cases()["S3"][0], 1)
        self.assertAlmostEqual(r["stop"], 97.75); self.assertAlmostEqual(r["target"], 104.0)

    def test_s4_needs_the_shift_after_the_sweep(self):
        c = long_cases()["S4"][0]; c["f"]["5m"]["event"]["ago"] = 8       # the shift came before the sweep
        self.assertIsNone(st.s4(c, 1))

    def test_s4_waits_outside_the_gap(self):
        c = long_cases()["S4"][0]; c["f"]["5m"]["close"] = 102.0; c["price"] = 102.0
        r = st.s4(c, 1)
        self.assertFalse(r["triggered"]); self.assertAlmostEqual(r["entry"], 101.0)

    def test_s7_needs_a_big_level(self):
        c = long_cases()["S7"][0]; c["f"]["1h"]["zones"] = []
        self.assertIsNone(st.s7(c, 1))

    def test_s8_is_practice_only_and_needs_volume_to_trigger(self):
        c = long_cases()["S8"][0]
        r = st.s8(c, 1)
        self.assertTrue(r["practice_only"]); self.assertAlmostEqual(r["target"], r["entry"] + 1.5 * (r["entry"] - r["stop"]))
        c["f"]["1m"]["vol_ratio"] = 1.0
        self.assertFalse(st.s8(c, 1)["triggered"])

    def test_missing_charts_give_nothing(self):
        c = long_cases()["S1"][0]; del c["f"]["1h"]
        self.assertEqual([x for x in st.run(c) if x["strategy"] == "S1"], [])
        self.assertEqual(st.run({"f": {}, "price": 1.0}), [])

    def test_plan_rejects_a_stop_on_the_wrong_side_and_fixes_a_bad_target(self):
        self.assertIsNone(st.plan(1, 100, 101, 105))
        self.assertEqual(st.plan(1, 100, 98, None), (98, 104.0))
        self.assertEqual(st.plan(-1, 100, 102, 101), (102, 96.0))          # target on the wrong side of a short is replaced by 2R
        self.assertEqual(st.plan(1, 100, 98, 101, 1.5), (98, 103.0))       # too near: 1.5R

    def test_net_reward_to_risk_counts_fees_and_slippage(self):
        gross = 3.0
        net = st.net_rr(1, 100.0, 99.0, 103.0)
        self.assertLess(net, gross)
        self.assertAlmostEqual(net, (3.0 - 0.14) / (1.0 + 0.14), 6)          # round trip: 2 x (0.05% fee + 0.02% slippage) = 0.14% of 100
        self.assertIsNone(st.net_rr(1, 100.0, 101.0, 103.0))

    def test_only_s1_to_s7_and_s10_are_approved_for_strong_signals(self):   # step 21: S10 Trend Momentum (6T) is live
        self.assertEqual(st.APPROVED, {"S1", "S2", "S3", "S4", "S5", "S6", "S7", "S10"})
        self.assertTrue(st.s8(long_cases()["S8"][0], 1)["practice_only"])

if __name__ == "__main__":
    unittest.main()
