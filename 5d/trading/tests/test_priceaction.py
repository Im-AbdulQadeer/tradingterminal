import unittest
from app import priceaction as pa, chartpatterns as cpt, candles as cd
from tests.helpers import T0, walk
from tests.test_chartpatterns import zig, from_closes, mirror, CASES, STEP

AXIS = 400.0

def add(bars, o, h, l, c, v=1.0):
    """Test-only: append one hand-made candle."""
    bars.append([T0 + len(bars) * STEP, o, h, l, c, v])

# Two equal tops at 110.2 (a resistance zone), two equal bottoms at 99.8 (a support zone).
BOX = [(100, 0), (110, 5), (100, 5), (110, 5), (100, 5), (104, 5)]

def breakout_chart(volume=3.0, retest=True):
    """Box, then a close above 110.2 on `volume`, then (optionally) a dip back to the level with a rejection candle."""
    bars = zig(BOX)
    add(bars, 104, 108, 103.8, 107)
    add(bars, 107, 113.5, 106.8, 113, volume)       # first close above the top of the zone
    if retest:
        add(bars, 113, 113.2, 111.5, 111.8)         # dips toward the level, closes above it, no touch yet
        add(bars, 111.0, 112.5, 109.9, 112.0)       # touches the zone, long lower wick, closes above the edge: rejection
    return bars

class Zones(unittest.TestCase):
    def test_equal_tops_and_bottoms_make_zones(self):
        z = pa.zones(zig(BOX))
        top = next(q for q in z if q["highs"] == 2)
        low = next(q for q in z if q["lows"] == 2)
        self.assertEqual((top["low"], top["high"], top["touches"], top["side"]), (110.2, 110.2, 2, "resistance"))
        self.assertEqual((low["low"], low["high"], low["touches"], low["side"]), (99.8, 99.8, 2, "support"))

    def test_one_swing_is_no_zone_and_far_swings_do_not_join(self):
        self.assertEqual(pa.zones(zig([(100, 0), (110, 5), (100, 5), (125, 5), (100, 5), (104, 5)]))[0]["touches"], 2)   # only the lows pair up
        z = pa.zones(zig([(100, 0), (110, 5), (100, 5), (125, 5), (104, 5), (106, 5)]))
        self.assertTrue(all(q["lows"] != 1 or q["touches"] > 1 for q in z))
        self.assertFalse([q for q in z if q["highs"] and q["lows"] == 0])     # 110.2 and 125.2 are far apart: no zone of highs

    def test_group_is_limited_to_half_an_atr(self):
        near = pa.zones(zig([(100, 0), (110, 5), (100, 5), (110.5, 5), (100, 5), (104, 5)]))
        self.assertTrue(any(q["highs"] == 2 for q in near))                    # 110.2 and 110.7 are within 0.5 ATR
        far = pa.zones(zig([(100, 0), (110, 5), (100, 5), (113, 5), (100, 5), (104, 5)]))
        self.assertFalse(any(q["highs"] for q in far))                         # 110.2 and 113.2 are not

    def test_ranking_uses_touches_and_timeframe(self):
        a, b = pa.zones(zig(BOX), tf_min=15)[0], pa.zones(zig(BOX), tf_min=60)[0]
        self.assertAlmostEqual(b["strength"] / a["strength"], 2.0)
        mixed = pa.rank([dict(a, strength=2.0, last_i=5), dict(a, strength=6.0, last_i=1), dict(a, strength=2.0, last_i=9)])
        self.assertEqual([z["strength"] for z in mixed], [6.0, 2.0, 2.0])
        self.assertEqual([z["last_i"] for z in mixed], [1, 9, 5])

    def test_zones_do_not_repaint(self):
        for seed in (1, 2, 3):
            bars = walk(700, seed)
            for at in (200, 333, 500, 650):
                self.assertEqual(pa.zones(bars, at=at), pa.zones(bars[:at + 1]))

    def test_empty_and_short_input(self):
        self.assertEqual(pa.zones([]), [])
        self.assertEqual(pa.zones(walk(10)), [])

class KeyLevels(unittest.TestCase):
    def test_previous_day_and_week(self):
        bars = walk(14 * 24, seed=4, step=3_600_000)                          # 14 days of 1h candles from Thu 2026-01-01
        day = lambda d: [b for b in bars if b[0] // 86_400_000 == (T0 // 86_400_000) + d]
        lv = {q["kind"]: q["price"] for q in pa.key_levels(bars, tf_min=60)}  # newest candle: Wed 2026-01-14
        self.assertEqual(lv["prev_day_high"], max(b[2] for b in day(12)))     # Tue 13th
        self.assertEqual(lv["prev_day_low"], min(b[3] for b in day(12)))
        week = [b for d in range(4, 11) for b in day(d)]                      # Mon 5th to Sun 11th
        self.assertEqual(lv["prev_week_high"], max(b[2] for b in week))
        self.assertEqual(lv["prev_week_low"], min(b[3] for b in week))

    def test_data_that_starts_inside_the_period_is_not_used(self):
        bars = walk(3 * 24, seed=5, step=3_600_000)                           # Thu 1st to Sat 3rd
        kinds = {q["kind"] for q in pa.key_levels(bars, tf_min=60)}
        self.assertIn("prev_day_high", kinds)                                  # Fri 2nd is complete
        self.assertNotIn("prev_week_high", kinds)                              # the week before started on Mon 29 Dec: not covered
        self.assertNotIn("prev_day_high", {q["kind"] for q in pa.key_levels(bars[:20], tf_min=60)})   # still on the first day

    def test_levels_are_as_of_a_candle(self):
        bars = walk(14 * 24, seed=6, step=3_600_000)
        for at in (100, 200, 300):
            self.assertEqual(pa.key_levels(bars, at=at, tf_min=60), pa.key_levels(bars[:at + 1], tf_min=60))

    def test_major_swings(self):
        bars = zig([(120, 0), (100, 25), (140, 25), (110, 25), (125, 25)])    # swings with 20+ candles on each side
        lv = {q["kind"]: q for q in pa.key_levels(bars, tf_min=15)}
        self.assertEqual(lv["major_high"]["price"], 140.2)       # the newest major swings
        self.assertEqual(lv["major_low"]["price"], 109.8)

    def test_round_numbers(self):
        self.assertEqual(pa.round_numbers(65432.0), (65000, 66000))
        self.assertEqual(pa.round_numbers(65000.0), (64000, 66000))
        self.assertEqual(pa.round_numbers(0.0234), (0.023, 0.024))
        self.assertEqual(pa.round_numbers(2.35), (2.3, 2.4))
        self.assertEqual(pa.round_numbers(0), (None, None))

class Breakouts(unittest.TestCase):
    def test_breakout_with_volume(self):
        b = pa.breakouts(breakout_chart())
        up = [q for q in b if q["dir"] == "bull"]
        self.assertEqual(len(up), 1)
        self.assertEqual((up[0]["level"], up[0]["close"], up[0]["i"]), (110.2, 113, len(breakout_chart(retest=False)) - 1))
        self.assertTrue(up[0]["vol_ok"])
        self.assertAlmostEqual(up[0]["vol"], 3.0)

    def test_weak_volume_is_reported_but_flagged(self):
        up = [q for q in pa.breakouts(breakout_chart(volume=1.0)) if q["dir"] == "bull"]
        self.assertEqual(len(up), 1)
        self.assertFalse(up[0]["vol_ok"])

    def test_a_wick_beyond_the_zone_is_not_a_breakout(self):
        bars = zig(BOX)
        add(bars, 104, 108, 103.8, 107)
        add(bars, 107, 113.5, 106.8, 109.5, 3.0)        # wick through the zone, close below its top
        self.assertEqual([q for q in pa.breakouts(bars) if q["dir"] == "bull"], [])

    def test_a_zone_is_reported_once(self):
        bars = breakout_chart()
        add(bars, 112, 112.5, 109.0, 110.2)             # closes back on the zone's edge (not below the zone)
        add(bars, 110, 114.0, 109.9, 113.0, 3.0)        # closes above again: same zone, not a new breakout
        self.assertEqual(len([q for q in pa.breakouts(bars) if q["dir"] == "bull" and q["level"] == 110.2]), 1)

    def test_retest_with_rejection(self):
        bars = breakout_chart()
        r = [q for q in pa.retests(bars) if q["dir"] == "bull"]
        self.assertEqual(len(r), 1)
        r = r[0]
        self.assertEqual((r["i"], r["break_i"], r["entry"], r["level"]), (len(bars) - 1, len(bars) - 3, 112.0, 110.2))
        self.assertEqual(r["stop"], 109.9)                                  # below the retest low
        self.assertTrue(r["vol_ok"])
        self.assertTrue(r["stop"] < r["entry"])

    def test_no_retest_without_a_return(self):
        self.assertEqual(pa.retests(breakout_chart(retest=False)), [])

    def test_closing_back_through_the_zone_cancels_the_retest(self):
        bars = breakout_chart(retest=False)
        add(bars, 113, 113.1, 99.0, 99.5)                                   # closes below the whole zone: failed breakout
        add(bars, 99.5, 112.5, 99.4, 112.0)                                 # a later rejection-looking candle must not count
        self.assertEqual([q for q in pa.retests(bars) if q["dir"] == "bull" and q["level"] == 110.2], [])

    def test_a_candle_without_a_rejection_wick_is_not_a_retest(self):
        bars = breakout_chart(retest=False)
        add(bars, 113, 113.2, 111.5, 111.8)
        add(bars, 111.2, 112.5, 111.1, 112.2)                               # bullish but the lower wick is shorter than the body
        self.assertEqual(pa.retests(bars), [])

    def test_target_is_the_next_zone(self):
        bars = zig([(100, 0), (125, 6), (104, 6), (125.4, 6), (100, 6)] + BOX[1:])      # tops at 125.2 and 125.6 first, then the box
        add(bars, 104, 108, 103.8, 107)
        add(bars, 107, 113.5, 106.8, 113, 3.0)
        add(bars, 113, 113.2, 111.5, 111.8)
        add(bars, 111.0, 112.5, 109.9, 112.0)
        r = [q for q in pa.retests(bars) if q["dir"] == "bull" and q["level"] == 110.2]
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["target"], 125.2)                             # near edge of the zone formed by the two big tops
        self.assertAlmostEqual(r[0]["rr"], (125.2 - 112.0) / (112.0 - 109.9))

    def test_bearish_side_is_the_exact_mirror(self):
        bars = breakout_chart()
        up, dn = pa.retests(bars), pa.retests(mirror(bars, AXIS))
        a = next(q for q in up if q["dir"] == "bull")
        b = next(q for q in dn if q["dir"] == "bear" and q["i"] == a["i"])
        self.assertEqual((b["entry"], b["stop"], b["level"]), (AXIS - a["entry"], AXIS - a["stop"], AXIS - a["level"]))
        self.assertEqual((b["break_i"], b["vol_ok"]), (a["break_i"], a["vol_ok"]))
        ub, db = pa.breakouts(bars), pa.breakouts(mirror(bars, AXIS))
        self.assertEqual([(q["i"], q["dir"]) for q in ub], [(q["i"], "bear" if q["dir"] == "bull" else "bull") for q in db])

    def test_no_repaint(self):
        for seed in (1, 2, 3):
            bars = walk(900, seed)
            full_b, full_r = pa.breakouts(bars), pa.retests(bars)
            for cut in (400, 650, 800):
                self.assertEqual(pa.breakouts(bars[:cut]), [q for q in full_b if q["i"] < cut])
                self.assertEqual(pa.retests(bars[:cut]), [q for q in full_r if q["i"] < cut])

    def test_results_make_sense_on_random_walks(self):
        for seed in (1, 2):
            bars = walk(900, seed)
            for r in pa.retests(bars):
                self.assertTrue(r["i"] > r["break_i"])
                self.assertEqual(r["entry"], bars[r["i"]][4])
                if r["dir"] == "bull":
                    self.assertTrue(r["stop"] < r["entry"] and (r["target"] is None or r["target"] > r["entry"]))
                else:
                    self.assertTrue(r["stop"] > r["entry"] and (r["target"] is None or r["target"] < r["entry"]))

class Flagpoles(unittest.TestCase):
    CALM = [(100, 0)] + [(100 + (1 if k % 2 else -1), 1) for k in range(1, 25)] + [(98, 2)]
    POLE = CALM + [(140, 8), (132, 4), (133, 4), (131, 4), (132, 3)]

    def test_rise_then_pause(self):
        up = [q for q in pa.flagpoles(zig(self.POLE)) if q["dir"] == "bull"]
        self.assertEqual(len(up), 1)
        self.assertEqual((up[0]["start_price"], up[0]["end_price"], up[0]["candles"]), (97.8, 140.2, 8))
        self.assertGreaterEqual(up[0]["size_atr"], 3.0)
        self.assertEqual(up[0]["i"], up[0]["end"] + 3)                      # known 3 candles after its end

    def test_fall_is_the_mirror(self):
        bars = zig(self.POLE)
        up = pa.flagpoles(bars)[0]
        d = next(q for q in pa.flagpoles(mirror(bars, AXIS)) if q["dir"] == "bear")
        self.assertEqual((d["i"], d["start"], d["end"], d["candles"]), (up["i"], up["start"], up["end"], up["candles"]))
        self.assertAlmostEqual(d["end_price"], AXIS - up["end_price"])
        self.assertAlmostEqual(d["start_price"], AXIS - up["start_price"])

    def test_small_moves_are_not_poles(self):
        self.assertEqual([q for q in pa.flagpoles(zig(self.CALM + [(99.5, 8), (98.5, 4), (99, 4), (98.5, 4), (99, 3)])) if q["end"] > 30], [])

    def test_no_repaint(self):
        for seed in (1, 2):
            bars = walk(900, seed)
            full = pa.flagpoles(bars)
            for cut in (400, 700):
                self.assertEqual(pa.flagpoles(bars[:cut]), [q for q in full if q["i"] < cut])

class Neckline(unittest.TestCase):
    def test_reversal_patterns_have_a_neckline(self):
        for key in ("double_top", "triple_top", "head_and_shoulders"):
            p = next(q for q in cpt.scan(zig(CASES[key])) if q["key"] == key)
            n = pa.neckline(p)
            self.assertIsNotNone(n, key)
            self.assertAlmostEqual(n["price"], p["level"], places=9)
            self.assertAlmostEqual(n["a"][1] + n["slope"] * (n["b"][0] - n["a"][0]), n["b"][1])

    def test_bullish_necklines_and_no_neckline_for_a_wedge(self):
        p = next(q for q in cpt.scan(mirror(zig(CASES["double_top"]))) if q["key"] == "double_bottom")
        self.assertAlmostEqual(pa.neckline(p)["price"], p["level"])
        w = next(q for q in cpt.scan(zig(CASES["rising_wedge"])) if q["key"] == "rising_wedge")
        self.assertIsNone(pa.neckline(w))

class Location(unittest.TestCase):
    def setUp(self):
        self.bars = zig([(100, 0), (120, 8), (100, 8), (120, 8), (100, 8), (120, 8), (100, 8), (110, 4)])   # zones at 120.2 and 99.8
        self.i = len(self.bars) - 1

    def pat(self, d, low, high):
        return {"i": self.i, "dir": d, "low": low, "high": high, "n": 1}

    def test_bull_at_support_and_bear_at_resistance(self):
        a, b, c, d = pa.locate(self.bars, [self.pat("bull", 100.0, 110.0), self.pat("bear", 100.0, 110.0),
                                           self.pat("bear", 118.0, 120.0), self.pat("bull", 118.0, 120.0)])
        self.assertTrue(a["fits_location"]); self.assertIsNotNone(a["at_support"]); self.assertIsNone(a["at_resistance"])
        self.assertFalse(b["fits_location"])
        self.assertTrue(c["fits_location"]); self.assertIsNotNone(c["at_resistance"])
        self.assertFalse(d["fits_location"])
        self.assertEqual(a["at_support"]["touches"], 3)

    def test_in_between_and_neutral(self):
        mid, neutral = pa.locate(self.bars, [self.pat("bull", 108.0, 112.0), self.pat("neutral", 100.0, 110.0)])
        self.assertIsNone(mid["at_support"]); self.assertIsNone(mid["at_resistance"]); self.assertFalse(mid["fits_location"])
        self.assertIsNone(neutral["fits_location"])
        self.assertIsNotNone(neutral["at_support"])

    def test_tolerance_is_a_quarter_atr(self):
        near = pa.locate(self.bars, [self.pat("bull", 100.3, 110.0)])[0]          # ATR is about 2.7: 0.3 above the zone is inside 0.25 ATR
        far = pa.locate(self.bars, [self.pat("bull", 101.5, 110.0)])[0]
        self.assertIsNotNone(near["at_support"]); self.assertIsNone(far["at_support"])

    def test_inputs_are_not_changed_and_keys_are_added(self):
        p = self.pat("bull", 100.0, 110.0)
        out = pa.locate(self.bars, [p])[0]
        self.assertNotIn("at_support", p)
        self.assertTrue(all(k in out for k in ("at_support", "at_resistance", "fits_location", "low", "high")))

    def test_chart_pattern_does_not_sit_on_its_own_swings(self):
        bars = mirror(zig(CASES["double_top"]))
        p = next(q for q in cpt.scan(bars) if q["key"] == "double_bottom")
        self.assertIsNone(pa.locate(bars, [p])[0]["at_support"])                   # its two bottoms are the pattern, not older support

    def test_chart_pattern_at_older_support(self):
        pre = [(100, 0), (140, 12), (100, 12), (140, 12)]                           # support at 99.8 formed before the pattern
        bars = zig(pre + [(99.9, 12), (125, 8), (100.1, 8), (110, 4)] + [(125, 6), (128, 4)])
        p = {"i": len(bars) - 1, "start": 52, "dir": "bull", "low": 99.8, "high": 128.0, "n": 20}
        out = pa.locate(bars, [p])[0]
        self.assertIsNotNone(out["at_support"])

    def test_real_pattern_lists_keep_their_order_and_fields(self):
        bars = walk(900, 2)
        pats = cd.scan(bars) + cpt.scan(bars)
        out = pa.locate(bars, pats)
        self.assertEqual([(p["i"], p["key"]) for p in out], [(p["i"], p["key"]) for p in pats])
        for p in out:
            self.assertIn(p["fits_location"], (True, False, None))
            if p["dir"] == "neutral": self.assertIsNone(p["fits_location"])
            if p["at_support"]: self.assertLess(p["at_support"]["high"], bars[p["i"]][4])
            if p["at_resistance"]: self.assertGreater(p["at_resistance"]["low"], bars[p["i"]][4])

    def test_location_does_not_repaint(self):
        bars = walk(900, 3)
        pats = cd.scan(bars)
        full = pa.locate(bars, pats)
        cut = 600
        part = pa.locate(bars[:cut], [p for p in pats if p["i"] < cut])
        self.assertEqual(part, [p for p in full if p["i"] < cut])

class Scan(unittest.TestCase):
    def test_scan_collects_everything(self):
        r = pa.scan(walk(600, 1))
        self.assertEqual(set(r), {"zones", "levels", "breakouts", "retests", "flagpoles"})

if __name__ == "__main__":
    unittest.main()
