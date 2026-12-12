import unittest
from app import structure as st
from tests.helpers import bars_from, walk

# (high, low, close). With n = 1 a swing needs one lower high (higher low) on each side.
UP_THEN_BREAK = [(10, 8, 9), (12, 9, 11), (11, 8, 9), (13, 9, 12.5), (12, 10, 10.5), (14, 11, 13.5),
                 (13, 9.5, 10), (12, 9.6, 11.5), (11.5, 9, 9.2), (15, 9, 10)]

class SwingTests(unittest.TestCase):
    def test_swing_needs_n_candles_on_both_sides(self):
        b = bars_from([(10, 8, 9), (12, 9, 11), (11, 9, 10), (10, 9, 9.5), (9, 8, 8.5)])
        s = st.swings(b, 3)
        self.assertEqual([(x["i"], x["kind"], x["price"], x["known"]) for x in s if x["kind"] == "high"], [])   # only 2 candles after
        b = bars_from([(10, 8, 9), (10.5, 8, 9), (11, 8, 9), (12, 9, 11), (11, 9, 10), (10, 9, 9.5), (9, 9, 9)])
        highs = [x for x in st.swings(b, 3) if x["kind"] == "high"]
        self.assertEqual([(x["i"], x["price"], x["known"]) for x in highs], [(3, 12, 6)])    # known at the 3rd candle after it

    def test_equal_high_is_not_a_swing(self):
        b = bars_from([(10, 8, 9), (12, 9, 11), (12, 9, 11), (10, 8, 9)])
        self.assertEqual([x for x in st.swings(b, 1) if x["kind"] == "high"], [])

    def test_labels(self):
        b = bars_from([(5, 4, 4.5), (8, 5, 7), (6, 4.5, 5), (9, 6, 8), (7, 5, 6), (8.5, 6.5, 7), (6, 4, 5), (7, 5, 6), (5, 3, 4), (6, 4, 5)])
        s = st.swings(b, 1)
        self.assertEqual([(x["kind"], x["price"], x["label"]) for x in s if x["kind"] == "high"],
                         [("high", 8, None), ("high", 9, "HH"), ("high", 8.5, "LH"), ("high", 7, "LH")])
        self.assertEqual([x["label"] for x in s if x["kind"] == "low"], [None, "HL", "LL", "LL"])   # lows 4.5, 5, 4, 3

class StructureTests(unittest.TestCase):
    def test_bos_then_choch_and_wick_is_ignored(self):
        events, sw, trend = st.structure(bars_from(UP_THEN_BREAK), 1)
        got = [(e["i"], e["type"], e["dir"], e["level"], e["swing"]) for e in events]
        self.assertEqual(got, [(3, "BOS", "up", 12, 1),          # first close above the swing high 12 starts the trend
                               (5, "BOS", "up", 13, 3),          # next higher swing high 13 broken with the trend
                               (8, "CHoCH", "down", 9.5, 6)])    # close under the last swing low 9.5 goes against the up trend
        self.assertEqual(trend, "down")
        # last candle wicks to 15, above the swing high 14, but closes at 10: no event
        self.assertTrue(all(e["i"] != 9 for e in events))

    def test_a_swing_is_broken_only_once(self):
        b = bars_from([(10, 8, 9), (12, 9, 11), (11, 8, 9), (13, 9, 12.5), (14, 10, 13), (15, 11, 14), (16, 12, 15)])
        events, _, _ = st.structure(b, 1)
        self.assertEqual([(e["i"], e["level"]) for e in events], [(3, 12)])    # 13, 14, 15 are not swings (no lower high after)

    def test_no_event_without_a_close_beyond(self):
        events, _, trend = st.structure(bars_from([(10, 8, 9), (12, 9, 11), (11, 8, 9), (13, 9, 11.9), (12, 10, 11)]), 1)
        self.assertEqual((events, trend), ([], None))

    def test_event_comes_after_the_swing_is_known(self):
        b = walk(400, 11, vol=0.01)
        events, sw, _ = st.structure(b, 3)
        known = {(x["i"], x["kind"]): x["known"] for x in sw}
        self.assertGreater(len(events), 5)
        for e in events:
            self.assertGreater(e["i"], known[(e["swing"], "high" if e["dir"] == "up" else "low")])

    def test_no_repaint(self):
        """Removing the newest candles must not change what was already found."""
        b = walk(400, 11, vol=0.01)
        events, sw, trend = st.structure(b, 3)
        self.assertGreater(len(events), 5); self.assertGreater(len(sw), 20)
        for k in (50, 120, 250, 399):
            e2, s2, _ = st.structure(b[:k], 3)
            self.assertEqual(e2, [e for e in events if e["i"] < k])
            self.assertEqual(s2, [s for s in sw if s["known"] < k])

if __name__ == "__main__":
    unittest.main()
