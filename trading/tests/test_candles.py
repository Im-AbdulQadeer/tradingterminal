import unittest
from app import candles as cd
from tests.helpers import T0, walk

STEP = 900_000

def lead(kind, n=25):
    """25 candles that fall (-2 each), rise (+2 each) or stand still. ATR is 3 (1 when still). The last close is 150, 250 or 200."""
    rows, p = [], 200.0
    for _ in range(n):
        if kind == "down":
            o, c = p, p - 2
            h, l = o + .5, c - .5
        elif kind == "up":
            o, c = p, p + 2
            h, l = c + .5, o - .5
        else:
            o = c = p
            h, l = p + .5, p - .5
        rows.append((o, h, l, c, 1.0))
        p = c
    return rows, p

def build(kind, rows, vol=1.0):
    """Lead-in candles, then the pattern candles. Pattern rows are (open, high, low, close) as offsets from the last lead-in close."""
    base, p = lead(kind)
    rows = base + [(p + o, p + h, p + l, p + c, 1.0) for o, h, l, c in rows]
    rows[-1] = rows[-1][:4] + (vol,)
    return [[T0 + i * STEP, o, h, l, c, v] for i, (o, h, l, c, v) in enumerate(rows)]

def keys(bars):
    return [p["key"] for p in cd.latest(bars)]

# key: (market before the pattern, candles as (open, high, low, close) offsets). Each case checks the newest candle.
CASES = {
    "doji": ("flat", [(0, 1.0, -3.0, .25)]),
    "long_legged_doji": ("flat", [(0, 2.25, -1.75, .25)]),
    "dragonfly_doji": ("flat", [(0, .25, -3.75, .25)]),
    "gravestone_doji": ("flat", [(0, 4.0, 0, .25)]),
    "bullish_marubozu": ("flat", [(0, 4, 0, 4)]),
    "bearish_marubozu": ("flat", [(4, 4, 0, 0)]),
    "hammer": ("down", [(.25, 1.0, -3.0, .75)]),
    "hanging_man": ("up", [(.25, 1.0, -3.0, .75)]),
    "inverted_hammer": ("down", [(-.75, 3.0, -1.0, -.25)]),
    "shooting_star": ("up", [(-.75, 3.0, -1.0, -.25)]),
    "bullish_pin_bar": ("flat", [(.25, 1.0, -3.0, .75)]),
    "bearish_pin_bar": ("flat", [(-.75, 3.0, -1.0, -.25)]),
    "spinning_top": ("flat", [(0, 2.5, -1.5, 1)]),
    "bullish_engulfing": ("down", [(0, .25, -1.25, -1), (-1.25, .75, -1.5, .5)]),
    "bearish_engulfing": ("up", [(0, 1.25, -.25, 1), (1.25, 1.5, -.75, -.5)]),
    "bullish_harami": ("down", [(3, 3.25, -.25, 0), (1, 2.25, .75, 2)]),
    "bearish_harami": ("up", [(0, 3.25, -.25, 3), (2, 2.25, .75, 1)]),
    "bullish_harami_cross": ("down", [(3, 3.25, -.25, 0), (1.5, 3.0, .25, 1.75)]),
    "bearish_harami_cross": ("up", [(0, 3.25, -.25, 3), (1.75, 3.0, .25, 1.5)]),
    "piercing_line": ("down", [(3, 3.25, -.25, 0), (-.5, 2.25, -.75, 2)]),
    "dark_cloud_cover": ("up", [(0, 3.25, -.25, 3), (3.5, 3.75, .75, 1)]),
    "tweezer_bottom": ("down", [(0, .25, -3.0, -2.5), (-2.5, .5, -3.0, 0)]),
    "tweezer_top": ("up", [(0, 3.0, -.25, 2.5), (2.5, 3.0, -.5, 0)]),
    "inside_bar": ("flat", [(0, 2, -2, 1), (.25, 1.5, -1, .5)]),
    "outside_bar": ("flat", [(0, 2, -2, 1), (0, 2.5, -2.5, 1)]),
    "bullish_kicking": ("down", [(0, 0, -3, -3), (1, 4, 1, 4)]),
    "bearish_kicking": ("up", [(0, 3, 0, 3), (-1, -1, -4, -4)]),
    "morning_star": ("down", [(3, 3.25, -.25, 0), (-.25, .5, -.5, .25), (.25, 2.25, 0, 2)]),
    "evening_star": ("up", [(0, 3.25, -.25, 3), (3, 3.75, 2.75, 3.5), (3, 3.25, .75, 1)]),
    "three_white_soldiers": ("down", [(0, 2.25, -.25, 2), (1, 3.25, .75, 3), (2, 4.25, 1.75, 4)]),
    "three_black_crows": ("up", [(0, .25, -2.25, -2), (-1, -.75, -3.25, -3), (-2, -1.75, -4.25, -4)]),
    "three_inside_up": ("down", [(3, 3.25, -.25, 0), (1, 2.25, .75, 2), (2, 3.75, 1.75, 3.5)]),
    "three_inside_down": ("up", [(0, 3.25, -.25, 3), (2, 2.25, .75, 1), (1, 1.25, -.75, -.5)]),
    "three_outside_up": ("down", [(1, 1.25, -.25, 0), (-.25, 1.75, -.5, 1.5), (1.5, 2.75, 1.25, 2.5)]),
    "three_outside_down": ("up", [(0, 1.25, -.25, 1), (1.25, 1.5, -.75, -.5), (-.5, -.25, -1.75, -1.5)]),
    "bullish_abandoned_baby": ("down", [(3, 3.25, -.25, 0), (-1, -.5, -3.5, -1.25), (0, 2.25, 0, 2)]),
    "bearish_abandoned_baby": ("up", [(0, 3.25, -.25, 3), (4.5, 6.5, 3.5, 4.75), (3.25, 3.25, .75, 1)]),
    "rising_three_methods": ("up", [(0, 4.25, -.25, 4), (3.5, 3.75, 2.75, 3), (3, 3.25, 2.25, 2.5), (2.5, 2.75, 2, 2.25), (2.5, 5, 2.25, 4.75)]),
    "falling_three_methods": ("down", [(4, 4.25, -.25, 0), (.5, 1.25, .25, 1), (1, 1.75, .75, 1.5), (1.5, 2, 1.25, 1.75), (1.75, 2, -.75, -.5)]),
}

class EveryPatternTests(unittest.TestCase):
    def test_every_pattern_has_a_test_case(self):
        self.assertEqual(set(CASES), set(cd.KINDS))

    def test_each_pattern_is_found_on_its_last_candle(self):
        for key, (kind, rows) in CASES.items():
            bars = build(kind, rows)
            found = [p for p in cd.latest(bars) if p["key"] == key]
            self.assertEqual(len(found), 1, f"{key} not found")
            p = found[0]
            name, way, n, role = cd.KINDS[key]
            self.assertEqual((p["i"], p["name"], p["dir"], p["n"]), (len(bars) - 1, name, way, n), key)
            self.assertEqual(p["t"], bars[-1][0], key)

    def test_table_is_consistent(self):
        for key, (name, way, n, role) in cd.KINDS.items():
            self.assertIn(way, ("bull", "bear", "neutral"), key)
            self.assertIn(n, (1, 2, 3, 5), key)
            self.assertIn(role, ("rev", "cont", "none"), key)
            self.assertEqual(len(CASES[key][1]), n, key)      # the test case uses exactly the pattern's candle count

class MeaningTests(unittest.TestCase):
    def test_hammer_needs_a_fall_and_the_same_shape_after_a_rise_is_a_hanging_man(self):
        shape = [(.25, 1.0, -3.0, .75)]
        self.assertIn("hammer", keys(build("down", shape)))
        self.assertNotIn("hanging_man", keys(build("down", shape)))
        self.assertIn("hanging_man", keys(build("up", shape)))
        self.assertNotIn("hammer", keys(build("up", shape)))
        for k in ("hammer", "hanging_man"):
            self.assertNotIn(k, keys(build("flat", shape)))          # no trend before it: not named

    def test_star_and_inverted_hammer_follow_the_trend(self):
        shape = [(-.75, 3.0, -1.0, -.25)]
        self.assertIn("shooting_star", keys(build("up", shape)))
        self.assertIn("inverted_hammer", keys(build("down", shape)))
        self.assertNotIn("shooting_star", keys(build("down", shape)))

    def test_engulfing_needs_a_bigger_body(self):
        small = [(0, .25, -1.25, -1), (-1.25, .25, -1.5, -.25)]       # second body does not reach the first open (0)
        self.assertNotIn("bullish_engulfing", keys(build("down", small)))

    def test_evening_star_needs_the_close_below_the_middle(self):
        rows = [(0, 3.25, -.25, 3), (3, 3.75, 2.75, 3.5), (3, 3.25, 1.75, 2)]    # third close 2 is above the middle 1.5
        self.assertNotIn("evening_star", keys(build("up", rows)))

    def test_stars_and_piercing_need_no_gap(self):
        # In CASES the second candle of the morning star and the open of the piercing line sit inside the previous candle: no gap.
        self.assertIn("morning_star", keys(build(*CASES["morning_star"])))
        self.assertIn("piercing_line", keys(build(*CASES["piercing_line"])))

    def test_a_candle_with_no_range_is_ignored(self):
        flat = [(0, 0, 0, 0)]
        self.assertEqual(keys(build("down", flat)), [])
        self.assertEqual(keys(build("down", [(0, 2, -2, 1), (0, 0, 0, 0)])), [])

class ContextTests(unittest.TestCase):
    def test_trend_fits_and_volume(self):
        bars = build("down", CASES["bullish_engulfing"][1], vol=3.0)
        p = [q for q in cd.latest(bars) if q["key"] == "bullish_engulfing"][0]
        self.assertEqual((p["trend"], p["fits"]), ("down", True))
        self.assertAlmostEqual(p["vol"], 3.0, 9)                         # 3.0 against an average of 1.0
        self.assertEqual((p["low"], p["high"]), (148.5, 150.75))          # lowest low and highest high of both candles (150 + offsets)

    def test_same_pattern_in_the_wrong_trend_does_not_fit(self):
        p = [q for q in cd.latest(build("up", CASES["bullish_engulfing"][1])) if q["key"] == "bullish_engulfing"][0]
        self.assertEqual((p["trend"], p["fits"]), ("up", False))

    def test_continuation_pattern_fits_the_same_trend(self):
        p = cd.latest(build("up", CASES["rising_three_methods"][1]))
        p = [q for q in p if q["key"] == "rising_three_methods"][0]
        self.assertEqual((p["trend"], p["fits"], p["n"]), ("up", True, 5))

    def test_neutral_patterns_have_no_fit(self):
        p = [q for q in cd.latest(build("up", CASES["inside_bar"][1])) if q["key"] == "inside_bar"][0]
        self.assertIsNone(p["fits"])

    def test_too_little_history_gives_unknown_trend_and_no_crash(self):
        bars = [[T0, 100, 101, 99, 99.5, 1.0], [T0 + STEP, 99, 101.5, 98.5, 101, 1.0]]      # bullish engulfing, nothing before it
        found = cd.latest(bars)
        self.assertEqual([p["key"] for p in found if p["key"] == "bullish_engulfing"], ["bullish_engulfing"])
        p = [q for q in found if q["key"] == "bullish_engulfing"][0]
        self.assertEqual((p["trend"], p["fits"], p["vol"]), (None, None, None))
        self.assertEqual(cd.scan([]), [])
        self.assertEqual(cd.latest([[T0, 1, 1, 1, 1, 1]]), [])

class SafetyTests(unittest.TestCase):
    def test_no_repaint(self):
        """Cutting the newest candles off must not change a pattern that was already found."""
        b = walk(400, 5, vol=0.01)
        every = cd.scan(b)
        self.assertGreater(len(every), 30)
        self.assertGreater(len({p["key"] for p in every}), 3)
        for k in (30, 100, 250, 399):
            self.assertEqual(cd.scan(b[:k]), [p for p in every if p["i"] < k])
        self.assertEqual(cd.latest(b), [p for p in every if p["i"] == 399])

    def test_patterns_come_oldest_first_and_inside_the_data(self):
        b = walk(300, 8, vol=0.01)
        every = cd.scan(b)
        self.assertEqual([p["i"] for p in every], sorted(p["i"] for p in every))
        self.assertTrue(all(0 <= p["i"] < 300 and p["t"] == b[p["i"]][0] for p in every))
        self.assertTrue(all(p["low"] <= p["high"] for p in every))

if __name__ == "__main__":
    unittest.main()
