import unittest
from app import chartpatterns as cp
from tests.helpers import T0, walk

STEP = 900_000

def zig(points, wick=0.2, vol=1.0, boost=None):
    """Test-only chart: straight legs between price points. points = [(price, candles to get there from the previous point)],
    the first point only sets the start. Every candle opens at the previous close; wicks are `wick` long.
    boost = {candle index: volume}. The vertex candles are the swing highs and lows."""
    closes = [points[0][0]]
    for (p0, _), (p1, m) in zip(points, points[1:]):
        closes += [p0 + (p1 - p0) * k / m for k in range(1, m + 1)]
    return from_closes(closes, wick, vol, boost)

def from_closes(closes, wick=0.2, vol=1.0, boost=None):
    out = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i else c
        h, l = (c + wick, o) if c > o else (o, c - wick) if c < o else (o + wick, o - wick)     # wick only beyond the close, so equal extremes never touch
        out.append([T0 + i * STEP, o, h, l, c, (boost or {}).get(i, vol)])
    return out

def mirror(bars, axis=400.0):
    """The same chart upside down: every price p becomes axis - p."""
    return [[b[0], axis - b[1], axis - b[3], axis - b[2], axis - b[4], b[5]] for b in bars]

def find(bars, key):
    return [p for p in cp.scan(bars) if p["key"] == key]

# Bearish charts, one per pattern. Each starts with a rise (or fall), the pattern, then the break.
LEAD = [(70, 0), (100, 15)]
SAW = [(100, 0)] + [(104 if k % 2 == 0 else 96, 1) for k in range(1, 31)] + [(100, 1)]     # noisy sideways lead: ATR about 8, no pole
CASES = {
    "double_top": LEAD + [(130, 8), (112, 8), (130, 8), (105, 8), (95, 4)],
    "triple_top": LEAD + [(130, 8), (112, 8), (130, 8), (112, 8), (130, 8), (105, 8), (95, 4)],
    "head_and_shoulders": LEAD + [(120, 8), (105, 6), (140, 8), (105, 8), (120, 8), (95, 10)],
    "rising_wedge": LEAD + [(120, 6), (106, 6), (124, 6), (114, 6), (127, 6), (100, 12)],
    "descending_triangle": [(60, 0), (100, 12), (130, 8), (100, 8), (124, 8), (100, 8), (118, 8), (85, 14)],
    "symmetrical_triangle": [(60, 0), (100, 12), (130, 8), (100, 8), (122, 8), (106, 8), (113, 8), (90, 14)],
    "rectangle": [(60, 0), (100, 12), (120, 8), (100, 8), (120, 8), (100, 8), (110, 4), (88, 10)],
    "bear_flag": [(60, 0), (100, 20), (70, 6), (78, 3), (74, 3), (80, 3), (76, 3), (82, 3), (78, 3), (55, 10)],
    "bear_pennant": [(60, 0), (100, 20), (70, 6), (83, 4), (74, 3), (80, 3), (75.5, 3), (78, 3), (55, 10)],
}

def dome(n=40, base=100.0, height=30.0):
    return [base + height * (1 - ((k - n / 2) / (n / 2)) ** 2) for k in range(n + 1)]

def cup_closes():
    lead = [60 + 50 * k / 20 for k in range(21)] + [110 - 10 * k / 6 for k in range(1, 7)]      # rise, then fall into the left rim at 100
    d = dome()[1:]
    handle = [100 + 8 * k / 4 for k in range(1, 5)] + [106, 107, 105, 106]                   # small bounce after the right rim
    fall = [105 - 20 * k / 8 for k in range(1, 9)]
    return lead + d + handle + fall

def bars_for(key):
    return from_closes(cup_closes()) if key == "inverse_cup_handle" else zig(CASES[key])

ALL = list(CASES) + ["inverse_cup_handle"]

class FoundTests(unittest.TestCase):
    def test_every_bearish_pattern_is_found_with_sane_levels(self):
        for key in ALL:
            with self.subTest(key=key):
                bars = bars_for(key)
                found = find(bars, key)
                self.assertTrue(found, f"{key} not found; found {[p['key'] for p in cp.scan(bars)]}")
                p = found[0]
                self.assertEqual(p["dir"], "bear")
                self.assertTrue(p["target"] < p["entry"] < p["stop"], p)
                self.assertEqual(p["entry"], bars[p["i"]][4])                 # entry = close of the confirming candle
                self.assertEqual(p["t"], bars[p["i"]][0])
                self.assertLess(bars[p["i"]][4], p["level"])                  # closed beyond the line it broke
                self.assertTrue(0 <= p["start"] < p["i"] and p["n"] == p["i"] - p["start"] + 1)
                self.assertTrue(p["points"] and p["lines"])
                self.assertTrue(all(0 <= q["i"] <= p["i"] for q in p["points"]))
                self.assertTrue(all(q["a"][0] <= q["b"][0] <= p["i"] for q in p["lines"]))
                self.assertAlmostEqual(p["rr"], (p["entry"] - p["target"]) / (p["stop"] - p["entry"]))

    def test_every_pattern_is_found_upside_down_as_the_bullish_twin(self):
        twin = {"double_top": "double_bottom", "triple_top": "triple_bottom", "head_and_shoulders": "inverse_head_and_shoulders",
                "rising_wedge": "falling_wedge", "descending_triangle": "ascending_triangle", "symmetrical_triangle": "symmetrical_triangle",
                "rectangle": "rectangle", "bear_flag": "bull_flag", "bear_pennant": "bull_pennant", "inverse_cup_handle": "cup_handle"}
        for key in ALL:
            with self.subTest(key=key):
                bars = bars_for(key)
                a, b = find(bars, key)[0], find(mirror(bars), twin[key])
                self.assertTrue(b, f"{twin[key]} not found; found {[p['key'] for p in cp.scan(mirror(bars))]}")
                b = b[0]
                self.assertEqual((b["i"], b["start"]), (a["i"], a["start"]))
                self.assertEqual(b["dir"], "bull")
                self.assertTrue(b["stop"] < b["entry"] < b["target"], b)
                for f in ("entry", "stop", "target", "level"):
                    self.assertAlmostEqual(b[f], 400 - a[f], places=6)
                self.assertAlmostEqual(b["height"], a["height"], places=6)
                self.assertAlmostEqual(b["rr"], a["rr"], places=6)
                self.assertEqual(b["role"], cp.KINDS[twin[key]][2])

    def test_catalogue_covers_everything_in_9_2(self):
        names = {v[0] for v in cp.KINDS.values()}
        for need in ("Double Top", "Double Bottom", "Triple Top", "Triple Bottom", "Head and Shoulders", "Inverse Head and Shoulders",
                     "Rising Wedge", "Falling Wedge", "Bull Flag", "Bear Flag", "Bull Pennant", "Bear Pennant", "Ascending Triangle",
                     "Descending Triangle", "Symmetrical Triangle", "Rectangle", "Cup and Handle", "Inverse Cup and Handle"):
            self.assertIn(need, names)
        self.assertEqual(set(cp.BULL) | set(cp.BULL.values()), set(cp.KINDS))

class MoneyLevelTests(unittest.TestCase):
    """B6: entry, stop and target, calculated by hand from the test chart."""
    def test_double_top_levels(self):
        bars = zig(CASES["double_top"])
        p = find(bars, "double_top")[0]
        top = 130.2                                   # both tops: close 130 plus the 0.2 wick
        neck = min(b[3] for b in bars[p["points"][0]["i"]:p["points"][1]["i"] + 1])
        self.assertAlmostEqual(neck, 111.8)
        self.assertAlmostEqual(p["level"], neck)
        self.assertAlmostEqual(p["stop"], top)                       # B6: stop beyond the last top
        self.assertAlmostEqual(p["height"], top - neck)
        self.assertAlmostEqual(p["target"], neck - (top - neck))     # B6: pattern height from the neckline
        self.assertEqual([q["i"] for q in p["points"]], [q["i"] for q in sorted(p["points"], key=lambda q: q["i"])])

    def test_double_bottom_levels_are_mirrored(self):
        bars = mirror(zig(CASES["double_top"]))
        p = find(bars, "double_bottom")[0]
        self.assertAlmostEqual(p["level"], 400 - 111.8)
        self.assertAlmostEqual(p["stop"], 400 - 130.2)
        self.assertAlmostEqual(p["target"], 400 - 111.8 + (130.2 - 111.8))

    def test_head_and_shoulders_target_is_head_to_neckline(self):
        bars = zig(CASES["head_and_shoulders"])
        p = find(bars, "head_and_shoulders")[0]
        names = [q["label"] for q in p["points"]]
        self.assertEqual(names, ["left shoulder", "head", "right shoulder"])
        head = p["points"][1]["price"]
        self.assertAlmostEqual(head, 140.2)
        self.assertAlmostEqual(p["stop"], p["points"][2]["price"])               # B6: stop at the right shoulder
        self.assertAlmostEqual(p["height"], head - 104.8)
        self.assertAlmostEqual(p["target"], p["level"] - p["height"])

    def test_flag_target_is_pole_length_from_the_break(self):
        bars = zig(CASES["bear_flag"])
        p = find(bars, "bear_flag")[0]
        pole_top = max(b[2] for b in bars[:p["points"][1]["i"] + 1])
        pole = pole_top - p["points"][1]["price"]
        self.assertAlmostEqual(p["height"], pole)
        self.assertAlmostEqual(p["target"], p["entry"] - pole)                    # B6: flagpole length
        self.assertGreater(p["stop"], max(b[2] for b in bars[p["points"][1]["i"] + 1:p["i"]]) - 1e-9)   # stop above the flag high

    def test_rising_wedge_target_is_start_of_wedge(self):
        bars = zig(CASES["rising_wedge"])
        p = find(bars, "rising_wedge")[0]
        self.assertAlmostEqual(p["target"], 105.8)                                  # the first low of the wedge (close 106 minus wick)

    def test_triangle_and_rectangle_target_is_widest_height(self):
        r = find(zig(CASES["rectangle"]), "rectangle")[0]
        self.assertAlmostEqual(r["height"], 120.2 - 99.8)
        self.assertAlmostEqual(r["target"], 99.8 - (120.2 - 99.8))
        self.assertEqual(r["dir"], "bear")
        d = find(zig(CASES["descending_triangle"]), "descending_triangle")[0]
        self.assertAlmostEqual(d["level"], 99.8)
        self.assertAlmostEqual(d["target"], d["level"] - d["height"])
        self.assertAlmostEqual(d["stop"], 118.2)                                    # the last swing high inside the triangle

class ConfirmationTests(unittest.TestCase):
    def test_wick_below_the_neckline_does_not_confirm_only_a_close_does(self):
        pts = LEAD + [(130, 8), (112, 8), (130, 8), (114, 8), (116, 8), (116, 4)]    # falls but stays above the neckline 111.8
        bars = zig(pts)
        bars[-3][3] = 100.0                                                           # one candle with a long wick far below the neckline
        self.assertEqual(find(bars, "double_top"), [])
        bars = zig(LEAD + [(130, 8), (112, 8), (130, 8), (105, 8)])
        self.assertTrue(find(bars, "double_top"))

    def test_pattern_cancelled_when_price_closes_above_the_tops_first(self):
        bars = zig(LEAD + [(130, 8), (112, 8), (130, 8), (118, 4), (140, 6), (95, 20)])
        self.assertEqual(find(bars, "double_top"), [])

    def test_reported_once_on_the_first_close_beyond_the_line(self):
        bars = zig(CASES["double_top"])
        self.assertEqual(len(find(bars, "double_top")), 1)
        first = find(bars, "double_top")[0]["i"]
        self.assertLess(bars[first][4], find(bars, "double_top")[0]["level"])
        self.assertGreaterEqual(bars[first - 1][4], find(bars, "double_top")[0]["level"])     # the candle before did not close beyond it

    def test_no_pattern_before_the_swing_is_known(self):
        bars = zig(CASES["double_top"])
        p = find(bars, "double_top")[0]
        self.assertGreaterEqual(p["i"], p["points"][-1]["i"] + 3)                  # a swing is known 3 candles after it

    def test_triple_top_hides_the_double_top_inside_it(self):
        bars = zig(CASES["triple_top"])
        self.assertTrue(find(bars, "triple_top"))
        i = find(bars, "triple_top")[0]["i"]
        self.assertFalse([p for p in find(bars, "double_top") if p["i"] == i])

    def test_flag_and_pennant_are_told_apart(self):
        self.assertTrue(find(zig(CASES["bear_flag"]), "bear_flag"))
        self.assertFalse(find(zig(CASES["bear_flag"]), "bear_pennant"))
        self.assertTrue(find(zig(CASES["bear_pennant"]), "bear_pennant"))
        self.assertFalse(find(zig(CASES["bear_pennant"]), "bear_flag"))

    def test_flag_needs_a_real_pole(self):
        pts = SAW + [(94, 6), (97, 3), (95, 3), (98, 3), (96, 3), (99, 3), (97, 3), (80, 10)]    # fall of only 6 (about 1.5 ATR), far under 3 ATR
        self.assertEqual([p for p in cp.scan(zig(pts)) if "flag" in p["key"] or "pennant" in p["key"]], [])
        pts = SAW + [(70, 6), (78, 3), (74, 3), (80, 3), (76, 3), (82, 3), (78, 3), (55, 10)]     # same flag after a real pole of 30
        self.assertTrue(find(zig(pts), "bear_flag"))

    def test_flag_that_gives_back_more_than_half_is_not_a_flag(self):
        pts = SAW + [(70, 6), (90, 6), (84, 3), (88, 3), (82, 3), (60, 10)]                       # bounce of 20 on a pole of 30
        self.assertEqual([p for p in cp.scan(zig(pts)) if "bear" in p["key"] and ("flag" in p["key"] or "pennant" in p["key"])], [])

    def test_cup_needs_to_be_round(self):
        v = [100 + 30 * abs(1 - k / 20) * 0 + (30 - 1.5 * abs(k - 20) * 1.0) for k in range(41)]    # a V shape, not a bowl
        v = [100 + 30 - 1.5 * abs(k - 20) for k in range(41)]
        lead = [60 + 50 * k / 20 for k in range(21)] + [110 - 10 * k / 6 for k in range(1, 7)]
        bars = from_closes(lead + [round(x, 4) for x in v[1:]] + [100 + 8 * k / 4 for k in range(1, 5)] + [106, 107, 105, 106] + [105 - 20 * k / 8 for k in range(1, 9)])
        self.assertEqual(find(bars, "inverse_cup_handle"), [])

    def test_straight_trend_has_no_pattern(self):
        self.assertEqual(cp.scan(zig([(50, 0), (200, 120)])), [])
        self.assertEqual(cp.scan(zig([(200, 0), (50, 120)])), [])

class VolumeTests(unittest.TestCase):
    def test_breakout_volume_is_compared_with_the_20_candle_average(self):
        bars = zig(CASES["double_top"])
        i = find(bars, "double_top")[0]["i"]
        self.assertFalse(find(bars, "double_top")[0]["vol_ok"])
        self.assertAlmostEqual(find(bars, "double_top")[0]["vol"], 1.0)
        bars = zig(CASES["double_top"], boost={i: 1.5})
        p = find(bars, "double_top")[0]
        self.assertAlmostEqual(p["vol"], 1.5); self.assertTrue(p["vol_ok"])                      # exactly 1.5 x counts (B6)
        bars = zig(CASES["double_top"], boost={i: 1.49})
        self.assertFalse(find(bars, "double_top")[0]["vol_ok"])

class NoRepaintTests(unittest.TestCase):
    def test_cutting_off_newer_candles_changes_nothing_older(self):
        series = [bars_for(k) for k in ALL] + [mirror(bars_for(k)) for k in ALL] + [walk(400, 3), walk(400, 7, vol=0.01)]
        for bars in series:
            full = cp.scan(bars)
            for cut in range(20, len(bars) + 1, 3):
                self.assertEqual(cp.scan(bars[:cut]), [p for p in full if p["i"] < cut], f"changed at cut {cut}")

    def test_changing_a_future_candle_does_not_change_the_past(self):
        bars = zig(CASES["head_and_shoulders"])
        p = find(bars, "head_and_shoulders")[0]
        other = [list(b) for b in bars]
        for b in other[p["i"] + 1:]:
            b[1:5] = [b[1] * 1.3, b[2] * 1.3, b[3] * 1.3, b[4] * 1.3]
        self.assertEqual([q for q in cp.scan(other) if q["i"] <= p["i"]], [q for q in cp.scan(bars) if q["i"] <= p["i"]])

class ScanApiTests(unittest.TestCase):
    def test_first_and_latest(self):
        bars = zig(CASES["double_top"])
        allp = cp.scan(bars)
        i = find(bars, "double_top")[0]["i"]
        self.assertTrue(all(p["i"] >= i for p in cp.scan(bars, first=i)))
        self.assertIn("double_top", [p["key"] for p in cp.scan(bars[:i + 1], first=i)])
        self.assertEqual(cp.latest(bars[:i + 1]), [p for p in allp if p["i"] == i])
        self.assertEqual(allp, sorted(allp, key=lambda p: (p["i"], p["key"])))

    def test_real_looking_data_gives_consistent_results(self):
        bars = walk(1500, 11)
        found = cp.scan(bars)
        for p in found:
            self.assertEqual(p["t"], bars[p["i"]][0])
            self.assertTrue(p["low"] <= p["entry"] <= p["high"], p)
            self.assertTrue(0 <= p["start"] < p["i"] < len(bars))
            self.assertIn(p["key"], cp.KINDS)
            if p["dir"] == "bear": self.assertTrue(p["target"] < p["entry"] < p["stop"], p)
            else: self.assertTrue(p["stop"] < p["entry"] < p["target"], p)
            self.assertGreater(p["rr"], 0)

if __name__ == "__main__":
    unittest.main()
