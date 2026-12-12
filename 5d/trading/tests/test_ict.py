import unittest
from app import ict, structure as st
from tests.helpers import T0, walk
from tests.test_chartpatterns import zig, mirror, STEP

AXIS = 400.0

def add(bars, o, h, l, c, v=1.0):
    """Test-only: append one hand-made candle."""
    bars.append([T0 + len(bars) * STEP, o, h, l, c, v])

def rows(*cs):
    """Test-only: [(o, h, l, c), ...] as bars."""
    return [[T0 + i * STEP, o, h, l, c, 1.0] for i, (o, h, l, c) in enumerate(cs)]

def unicorn_chart():
    """A bearish Unicorn built by hand (every price is made up; it only tests the rules):
    a fall, a bullish order block (candle 26: the last down candle before the move that breaks 105.2), a run up to 114.2,
    a sweep of that high (wick to 116, close 112.5), a drop that closes through the order block (97.8 to 99.4) and
    leaves a bearish gap (98.9 to 99.3) inside it, then a bounce into the overlap that closes bearish."""
    bars = zig([(120, 0), (100, 16), (105, 5), (98, 5), (108, 4), (114, 4), (108, 4), (112, 4)])
    add(bars, 112.0, 116, 111, 112.5)         # 43: sweep of the 114.2 swing high
    add(bars, 112.5, 112.6, 99.3, 99.5)       # 44: breaks the swing low (shift), candle 1 of the gap
    add(bars, 99.5, 99.6, 97.0, 97.2)         # 45: closes below the order block: breaker
    add(bars, 97.2, 98.9, 96.0, 96.5)         # 46: candle 3 of the gap
    add(bars, 96.5, 98.5, 96.3, 98.4)         # 47: bounce that does not reach the overlap
    add(bars, 98.4, 99.1, 97.0, 97.6)         # 48: retest: reaches 98.9, closes below it, bearish
    return bars

GAP = [(100, 0), (101, 1), (103, 1), (104, 1)]

class Fvg(unittest.TestCase):
    def test_bullish_gap(self):
        b = rows((10, 10.5, 9.5, 10.2), (10.2, 12.5, 10.1, 12.4), (12.4, 13.5, 12.0, 13.2))   # candle 1 high 10.5 < candle 3 low 12.0
        g = ict.fvgs(b)
        self.assertEqual(len(g), 1)
        self.assertEqual((g[0]["dir"], g[0]["low"], g[0]["high"], g[0]["i"], g[0]["start"], g[0]["size"]), ("bull", 10.5, 12.0, 2, 0, 1.5))

    def test_bearish_gap(self):
        b = rows((13, 13.5, 12.0, 12.2), (12.2, 12.3, 9.8, 9.9), (9.9, 10.5, 9.5, 10.0))      # candle 1 low 12.0 > candle 3 high 10.5
        g = ict.fvgs(b)
        self.assertEqual([(q["dir"], q["low"], q["high"]) for q in g], [("bear", 10.5, 12.0)])

    def test_touching_or_overlapping_is_no_gap(self):
        self.assertEqual(ict.fvgs(rows((10, 11, 9, 10.5), (10.5, 12, 10, 11.8), (11.8, 13, 11, 12.5))), [])     # candle 1 high == candle 3 low
        self.assertEqual(ict.fvgs(rows((10, 11, 9, 10.5), (10.5, 12, 10, 11.8), (11.8, 13, 10.5, 12.5))), [])    # overlap

    def test_state_fresh_touched_filled(self):
        base = rows((10, 10.5, 9.5, 10.2), (10.2, 12.5, 10.1, 12.4), (12.4, 13.5, 12.0, 13.2))
        self.assertEqual(ict.open_fvgs(base, min_atr=0)[0]["state"], "fresh")
        touched = base + rows((13, 13.2, 11.5, 12.5))[:1]
        touched[-1][0] = base[-1][0] + STEP
        o = ict.open_fvgs(touched, min_atr=0)
        self.assertEqual((o[0]["state"], o[0]["touched"]), ("touched", 3))
        filled = touched + [[touched[-1][0] + STEP, 12, 12.1, 10.4, 10.6, 1.0]]               # trades through 10.5
        self.assertEqual(ict.open_fvgs(filled, min_atr=0), [])
        self.assertEqual(ict.fvg_state(filled, ict.fvgs(filled)[0], 4), ("filled", 3, 4))
        self.assertEqual(ict.fvg_state(filled, ict.fvgs(filled)[0], 3)[0], "touched")          # as of the earlier candle it was not filled yet

    def test_bearish_state_is_the_mirror(self):
        base = rows((10, 10.5, 9.5, 10.2), (10.2, 12.5, 10.1, 12.4), (12.4, 13.5, 12.0, 13.2), (13, 13.2, 11.5, 12.5), (12, 12.1, 10.4, 10.6))
        up = ict.fvg_state(base, ict.fvgs(base)[0], 4)
        dn_bars = mirror(base, AXIS)
        dn = ict.fvg_state(dn_bars, ict.fvgs(dn_bars)[0], 4)
        self.assertEqual(up, dn)
        self.assertEqual(ict.fvgs(dn_bars)[0]["dir"], "bear")

    def test_small_gaps_are_ignored_by_open_fvgs(self):
        b = rows((10, 10.5, 9.5, 10.2), (10.2, 12.5, 10.1, 12.4), (12.4, 13.5, 10.51, 13.2))      # gap of 0.01
        self.assertEqual(len(ict.fvgs(b)), 1)
        walkbars = walk(80, 1)
        for g in ict.open_fvgs(walkbars):
            self.assertTrue(g["size_atr"] is None or g["size_atr"] >= ict.FVG_MIN_ATR)     # None only while ATR is unknown

    def test_open_fvgs_are_as_of_a_candle(self):
        bars = walk(500, 2)
        for at in (150, 300, 450):
            self.assertEqual(ict.open_fvgs(bars, at=at), ict.open_fvgs(bars[:at + 1]))

    def test_no_repaint(self):
        bars = walk(600, 3)
        full = ict.fvgs(bars)
        self.assertEqual(ict.fvgs(bars[:400]), [g for g in full if g["i"] < 400])

class Sweeps(unittest.TestCase):
    def chart(self, last):
        bars = zig([(110, 0), (100, 5), (112, 6), (108, 4)])                       # one swing low, 99.8 at candle 5 (known at 8)
        for c in last: add(bars, *c)
        return bars

    def test_wick_below_a_swing_low_that_closes_back_inside(self):
        bars = self.chart([(107, 108, 99.0, 106.5)])
        s = ict.sweeps(bars)
        self.assertEqual(len(s), 1)
        s = s[0]
        self.assertEqual((s["dir"], s["level"], s["wick"], s["swing"], s["i"], s["count"]), ("bull", 99.8, 99.0, 5, len(bars) - 1, 1))
        self.assertGreater(s["depth_atr"], 0)

    def test_a_close_beyond_is_a_break_not_a_sweep(self):
        bars = self.chart([(107, 108, 99.0, 99.5)])
        self.assertEqual(ict.sweeps(bars), [])

    def test_a_swing_is_swept_once(self):
        bars = self.chart([(107, 108, 99.0, 106.5), (106.5, 108, 98.5, 107)])
        self.assertEqual(len(ict.sweeps(bars)), 1)

    def test_a_broken_swing_is_not_swept_later(self):
        bars = self.chart([(107, 108, 99.0, 99.5), (99.5, 108, 99.3, 107)])        # first closes below (broken), then wicks and returns
        self.assertEqual(ict.sweeps(bars), [])

    def test_wick_that_stops_short_is_nothing(self):
        self.assertEqual(ict.sweeps(self.chart([(107, 108, 100.5, 106.5)])), [])

    def test_two_swings_taken_by_one_candle(self):
        bars = zig([(110, 0), (100, 5), (112, 6), (102, 5), (112, 5), (108, 3)])    # lows 99.8 and 101.8
        add(bars, 108, 109, 98.0, 107)
        s = ict.sweeps(bars)
        self.assertEqual(len(s), 1)
        self.assertEqual((s[0]["count"], s[0]["level"]), (2, 101.8))                 # the newest swing is the level

    def test_bearish_sweep_is_the_mirror(self):
        bars = self.chart([(107, 108, 99.0, 106.5)])
        up, dn = ict.sweeps(bars)[0], ict.sweeps(mirror(bars, AXIS))[0]
        self.assertEqual(dn["dir"], "bear")
        self.assertEqual((dn["i"], dn["swing"], dn["count"]), (up["i"], up["swing"], up["count"]))
        for k in ("level", "wick", "close"):
            self.assertAlmostEqual(dn[k], AXIS - up[k])
        self.assertAlmostEqual(dn["high"], AXIS - up["low"]); self.assertAlmostEqual(dn["low"], AXIS - up["high"])
        self.assertAlmostEqual(dn["depth_atr"], up["depth_atr"])

    def test_no_repaint(self):
        for seed in (1, 2, 3):
            bars = walk(900, seed)
            full = ict.sweeps(bars)
            for cut in (300, 600):
                self.assertEqual(ict.sweeps(bars[:cut]), [q for q in full if q["i"] < cut])

    def test_sweep_happens_on_the_reported_candle(self):
        for q in ict.sweeps(walk(900, 4)):
            b = _bars = walk(900, 4)[q["i"]]
            if q["dir"] == "bull": self.assertTrue(b[3] < q["level"] <= b[4])
            else: self.assertTrue(b[4] <= q["level"] < b[2])

class OrderBlocks(unittest.TestCase):
    def test_bullish_order_block_is_the_last_down_candle_before_the_break(self):
        obs = [q for q in ict.order_blocks(unicorn_chart()) if q["dir"] == "bull"]
        self.assertEqual(len(obs), 1)
        o = obs[0]
        self.assertEqual((o["ob"], o["low"], o["high"], o["type"], o["level"]), (26, 97.8, 99.4, "CHoCH", 105.2))
        self.assertEqual(o["i"], 29)                                                 # the candle that closes above 105.2
        self.assertGreaterEqual(o["disp_atr"], 2.0)

    def test_weak_move_is_not_an_order_block(self):
        noisy = [(100, 0)] + [(100 + (4 if k % 2 else -4), 1) for k in range(1, 21)]      # ATR about 8: no swings, no breaks
        weak = zig(noisy + [(100, 2), (105, 5), (98, 5), (108, 4)])                       # breaks 105.2 but only about 1.2 ATR up from the low
        self.assertEqual([q for q in ict.order_blocks(weak) if q["dir"] == "bull"], [])
        strong = zig([(120, 0), (100, 16), (105, 5), (98, 5), (108, 4)])                  # the same shape with a calm lead is 4 ATR
        self.assertEqual(len([q for q in ict.order_blocks(strong) if q["dir"] == "bull"]), 1)

    def test_mirror_gives_a_bearish_block(self):
        up = [q for q in ict.order_blocks(unicorn_chart()) if q["dir"] == "bull"][0]
        dn = [q for q in ict.order_blocks(mirror(unicorn_chart(), AXIS)) if q["ob"] == up["ob"] and q["i"] == up["i"]]
        self.assertEqual(len(dn), 1)
        dn = dn[0]
        self.assertEqual(dn["dir"], "bear")
        self.assertAlmostEqual(dn["low"], AXIS - up["high"]); self.assertAlmostEqual(dn["high"], AXIS - up["low"])
        self.assertAlmostEqual(dn["level"], AXIS - up["level"])

    def test_order_block_candle_is_opposite_to_the_move(self):
        bars = walk(900, 5)
        for q in ict.order_blocks(bars):
            b = bars[q["ob"]]
            self.assertTrue(q["ob"] < q["i"])
            self.assertTrue((b[4] < b[1]) if q["dir"] == "bull" else (b[4] > b[1]))
            self.assertEqual((q["low"], q["high"]), (b[3], b[2]))

    def test_no_repaint(self):
        for seed in (1, 2, 3):
            bars = walk(900, seed)
            full = ict.order_blocks(bars)
            for cut in (300, 600):
                self.assertEqual(ict.order_blocks(bars[:cut]), [q for q in full if q["i"] < cut])

class Breakers(unittest.TestCase):
    def test_failed_order_block_after_a_sweep(self):
        b = [q for q in ict.breakers(unicorn_chart()) if q["dir"] == "bear"]
        self.assertEqual(len(b), 1)
        b = b[0]
        self.assertEqual((b["i"], b["ob"], b["e"], b["sweep"], b["low"], b["high"], b["sweep_level"]), (45, 26, 29, 43, 97.8, 99.4, 114.2))

    def test_without_a_sweep_it_is_only_a_failed_order_block(self):
        bars = zig([(120, 0), (100, 16), (105, 5), (98, 5), (108, 4), (112, 4), (96, 6), (97, 3)])   # no swing high wicked and closed back
        self.assertEqual(ict.breakers(bars), [])

    def test_order_block_that_holds_is_no_breaker(self):
        bars = zig([(120, 0), (100, 16), (105, 5), (98, 5), (108, 4), (114, 4), (108, 4), (112, 4)])
        add(bars, 112.0, 116, 111, 112.5)                                           # the sweep happens, but price never closes below the block
        add(bars, 112.5, 112.6, 104, 105)
        self.assertEqual(ict.breakers(bars), [])

    def test_mirror(self):
        up = ict.breakers(unicorn_chart())[0]
        dn = [q for q in ict.breakers(mirror(unicorn_chart(), AXIS)) if q["dir"] == "bull"]
        self.assertEqual(len(dn), 1)
        dn = dn[0]
        self.assertEqual((dn["i"], dn["ob"], dn["e"], dn["sweep"]), (up["i"], up["ob"], up["e"], up["sweep"]))
        self.assertAlmostEqual(dn["low"], AXIS - up["high"]); self.assertAlmostEqual(dn["high"], AXIS - up["low"])
        self.assertAlmostEqual(dn["sweep_level"], AXIS - up["sweep_level"])

    def test_no_repaint(self):
        for seed in (1, 2, 3):
            bars = walk(1200, seed)
            full = ict.breakers(bars)
            for cut in (400, 800):
                self.assertEqual(ict.breakers(bars[:cut]), [q for q in full if q["i"] < cut])

class Unicorns(unittest.TestCase):
    def test_sweep_shift_gap_and_retest(self):
        u = [q for q in ict.unicorns(unicorn_chart()) if q["dir"] == "bear"]
        self.assertEqual(len(u), 1)
        u = u[0]
        self.assertEqual((u["i"], u["sweep"], u["shift"], u["fvg"], u["breaker"], u["breaker_i"]), (48, 43, 44, 46, 26, 45))
        self.assertEqual((u["zone_low"], u["zone_high"]), (98.9, 99.3))              # the overlap of breaker (97.8 to 99.4) and gap (98.9 to 99.3)
        self.assertEqual((u["entry"], u["stop"]), (97.6, 99.4))
        self.assertAlmostEqual(u["target"], 97.6 - 2 * (99.4 - 97.6))                # 2R (B9 S5)
        self.assertEqual(u["rr"], 2.0)

    def test_mirror_is_a_bullish_unicorn(self):
        up = ict.unicorns(unicorn_chart())[0]
        dn = [q for q in ict.unicorns(mirror(unicorn_chart(), AXIS)) if q["dir"] == "bull"]
        self.assertEqual(len(dn), 1)
        dn = dn[0]
        self.assertEqual((dn["i"], dn["sweep"], dn["shift"], dn["fvg"]), (up["i"], up["sweep"], up["shift"], up["fvg"]))
        for k in ("entry", "stop", "target"):
            self.assertAlmostEqual(dn[k], AXIS - up[k])
        self.assertAlmostEqual(dn["zone_low"], AXIS - up["zone_high"]); self.assertAlmostEqual(dn["zone_high"], AXIS - up["zone_low"])
        self.assertTrue(dn["stop"] < dn["entry"] < dn["target"])

    def test_no_retest_no_unicorn(self):
        self.assertEqual(ict.unicorns(unicorn_chart()[:-1]), [])                    # without the retest candle
        self.assertEqual(ict.unicorns(unicorn_chart()[:-2]), [])

    def test_retest_must_close_bearish_inside_the_overlap(self):
        bars = unicorn_chart()[:-1]
        add(bars, 98.4, 99.1, 97.0, 98.9)                                           # bullish close: no rejection
        self.assertEqual(ict.unicorns(bars), [])

    def test_close_above_the_breaker_cancels(self):
        bars = unicorn_chart()[:-2]
        add(bars, 96.5, 100.5, 96.3, 99.9)                                          # closes above the whole breaker (high 99.4)
        add(bars, 98.4, 99.1, 97.0, 97.6)
        self.assertEqual(ict.unicorns(bars), [])

    def test_gap_must_overlap_the_breaker(self):
        bars = zig([(120, 0), (100, 16), (105, 5), (98, 5), (108, 4), (114, 4), (108, 4), (112, 4)])
        add(bars, 112.0, 116, 111, 112.5)
        add(bars, 112.5, 112.6, 106.3, 106.5)                                      # gap far above the breaker: candles 1 and 3 do not overlap it
        add(bars, 106.5, 106.6, 97.0, 97.2)
        add(bars, 97.2, 105.0, 96.0, 96.5)
        add(bars, 96.5, 98.5, 96.3, 98.4)
        add(bars, 98.4, 99.1, 97.0, 97.6)
        self.assertEqual(ict.unicorns(bars), [])

    def test_no_repaint(self):
        bars = unicorn_chart()
        for cut in (46, 48, 49):
            self.assertEqual(ict.unicorns(bars[:cut]), [u for u in ict.unicorns(bars) if u["i"] < cut])
        for seed in (1, 2, 3, 4):
            w = walk(1200, seed)
            full = ict.unicorns(w)
            for cut in (500, 900):
                self.assertEqual(ict.unicorns(w[:cut]), [u for u in full if u["i"] < cut])

    def test_choice_of_gap_does_not_look_ahead(self):
        """Regression: the first version chose the gap by looking at later candles. Real ETH 1h candles showed it (the Unicorn
        changed when newer candles were removed). These charts and cuts failed with that version."""
        for seed, cut in ((4, 511), (17, 622), (50, 400), (57, 474), (1, 1399)):
            w = walk(1500, seed)
            self.assertEqual(ict.unicorns(w[:cut]), [u for u in ict.unicorns(w) if u["i"] < cut], (seed, cut))

    def test_no_repaint_at_many_cuts(self):
        for seed in (5, 6, 7):
            w = walk(1200, seed)
            full = ict.unicorns(w)
            for cut in range(350, 1200, 61):
                self.assertEqual(ict.unicorns(w[:cut]), [u for u in full if u["i"] < cut], (seed, cut))

    def test_levels_make_sense_on_random_walks(self):
        for seed in (1, 2, 3):
            w = walk(1200, seed)
            for u in ict.unicorns(w):
                self.assertEqual(u["entry"], w[u["i"]][4])
                if u["dir"] == "bear": self.assertTrue(u["target"] < u["entry"] < u["stop"])
                else: self.assertTrue(u["target"] > u["entry"] > u["stop"])
                self.assertTrue(u["zone_low"] < u["zone_high"] and u["low"] <= u["zone_low"] and u["zone_high"] <= u["high"])
                self.assertTrue(u["sweep"] <= u["shift"] and u["sweep"] < u["i"] and u["breaker_i"] < u["i"])

class GoldenZone(unittest.TestCase):
    RISE = [(110, 0), (100, 5), (130, 10), (113, 6)]                                 # swing low 99.8, swing high 130.2, pullback to 113

    def test_zone_after_a_rise(self):
        bars = zig(self.RISE)
        g = ict.golden_zone(bars)
        size = 130.2 - 99.8
        self.assertEqual(g["dir"], "bull")
        self.assertAlmostEqual(g["start"], 99.8); self.assertAlmostEqual(g["end"], 130.2)
        self.assertAlmostEqual(g["low"], 130.2 - 0.618 * size); self.assertAlmostEqual(g["high"], 130.2 - 0.5 * size)
        self.assertTrue(g["in_zone"])                                               # the close is 113.0, the zone is 111.4 to 115.0
        self.assertAlmostEqual(g["retrace"], (130.2 - 113) / size)
        self.assertIsNotNone(g["touched"])

    def test_zone_after_a_fall_is_the_mirror(self):
        bars = zig(self.RISE)
        up, dn = ict.golden_zone(bars), ict.golden_zone(mirror(bars, AXIS))
        self.assertEqual(dn["dir"], "bear")
        self.assertAlmostEqual(dn["low"], AXIS - up["high"]); self.assertAlmostEqual(dn["high"], AXIS - up["low"])
        self.assertAlmostEqual(dn["retrace"], up["retrace"]); self.assertEqual(dn["in_zone"], up["in_zone"])
        self.assertAlmostEqual(dn["start"], AXIS - up["start"]); self.assertAlmostEqual(dn["end"], AXIS - up["end"])

    def test_not_yet_in_the_zone(self):
        g = ict.golden_zone(zig([(110, 0), (100, 5), (130, 10), (122, 6)]))
        self.assertFalse(g["in_zone"])
        self.assertIsNone(g["touched"])
        self.assertLess(g["retrace"], 0.5)

    def test_a_small_move_is_not_an_impulse(self):
        self.assertIsNone(ict.golden_zone(zig([(110, 0), (100, 12), (100.4, 5), (100, 5), (100.4, 5), (100.2, 4)])))

    def test_closing_beyond_the_start_kills_the_move(self):
        self.assertIsNone(ict.golden_zone(zig(self.RISE + [(97, 6)])))

    def test_a_new_high_means_the_move_is_still_running(self):
        bars = zig(self.RISE)
        add(bars, 113, 133, 112.5, 132)                                              # closes above the 130.2 swing high, no new swing yet
        self.assertIsNone(ict.golden_zone(bars))

    def test_newest_swing_decides_the_move(self):
        bars = zig([(110, 0), (100, 5), (130, 10), (113, 8), (123, 6), (117, 5)])    # newer swing low 112.8, then a bounce to a swing high 123.2
        g = ict.golden_zone(bars)
        self.assertEqual(g["dir"], "bull")
        self.assertAlmostEqual(g["start"], 112.8); self.assertAlmostEqual(g["end"], 123.2)     # the newest rise, not the 99.8 to 130.2 one

    def test_golden_zones_are_events_and_match_the_state_on_that_candle(self):
        bars = zig(self.RISE)
        ev = ict.golden_zones(bars)
        self.assertEqual(len(ev), 1)
        e = ev[0]
        state = ict.golden_zone(bars[:e["i"] + 1])
        self.assertEqual({k: v for k, v in e.items() if k not in ("i", "t")}, state)

    def test_an_already_passed_zone_is_no_event(self):
        bars = zig([(110, 0), (100, 5), (130, 10)])
        add(bars, 129, 129.2, 105.0, 105.5)                                          # falls through the whole zone in one candle
        for _ in range(4): add(bars, 105.5, 106, 105, 105.5)
        self.assertEqual([e for e in ict.golden_zones(bars) if e["dir"] == "bull"], [])

    def test_state_is_as_of_the_candle(self):
        for seed in (1, 2):
            bars = walk(700, seed)
            for at in (250, 400, 600):
                self.assertEqual(ict.golden_zone(bars, at=at), ict.golden_zone(bars[:at + 1]))

    def test_no_repaint_of_events(self):
        for seed in (1, 2, 3):
            bars = walk(900, seed)
            full = ict.golden_zones(bars)
            for cut in (400, 700):
                self.assertEqual(ict.golden_zones(bars[:cut]), [e for e in full if e["i"] < cut])

class Everything(unittest.TestCase):
    def test_scan(self):
        r = ict.scan(unicorn_chart())
        self.assertEqual(set(r), {"sweeps", "fvgs", "open_fvgs", "order_blocks", "breakers", "unicorns", "golden_zones", "golden_zone"})
        self.assertEqual(len(r["unicorns"]), 1)

    def test_short_input(self):
        for n in (0, 1, 2, 5, 20):
            r = ict.scan(walk(n, 1))
            self.assertEqual(r["unicorns"], [])
        self.assertIsNone(ict.golden_zone([]))

    def test_structure_is_still_the_5a_definition(self):
        ev, _, _ = st.structure(unicorn_chart())
        self.assertEqual([(e["type"], e["dir"]) for e in ev], [("BOS", "down"), ("CHoCH", "up"), ("CHoCH", "down")])

if __name__ == "__main__":
    unittest.main()
