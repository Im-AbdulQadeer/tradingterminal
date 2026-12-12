import math, unittest
from app import indicators as ind
from tests.helpers import T0, walk

DAY = 86_400_000
def near(t, a, b, places=9):
    t.assertEqual(len(a), len(b))
    for i, (x, y) in enumerate(zip(a, b)):
        if y is None: t.assertIsNone(x, i)
        else: t.assertAlmostEqual(x, y, places, f"index {i}")

class AverageTests(unittest.TestCase):
    def test_sma(self):
        near(self, ind.sma([1, 2, 3, 4, 5], 3), [None, None, 2, 3, 4])

    def test_ema_starts_with_sma_then_k(self):
        near(self, ind.ema([1, 2, 3, 4, 5, 6], 3), [None, None, 2, 3, 4, 5])   # ramp: EMA(3) lags by exactly 1
        near(self, ind.ema([2, 4, 8], 2), [None, 3, 3 + 2 / 3 * (8 - 3)])        # k = 2/3

    def test_ema_skips_leading_none(self):
        near(self, ind.ema([None, None, 1, 2, 3, 4], 3), [None, None, None, None, 2, 3])

    def test_wma(self):
        near(self, ind.wma([1, 2, 3, 4], 3), [None, None, 14 / 6, 20 / 6])

    def test_hma_on_a_ramp(self):
        # A WMA of a ramp lags by (n - 1) / 3. So HMA(21) of 0, 1, 2, ... equals i + 2/3 - 4/3 = i - 2/3.
        out = ind.hma([float(i) for i in range(60)], 21)
        first = next(i for i, v in enumerate(out) if v is not None)
        self.assertEqual(first, 20 + 4)                                        # 21 candles, then 5 more for the last WMA
        for i in range(first, 60): self.assertAlmostEqual(out[i], i - 2 / 3, 9)

class MomentumTests(unittest.TestCase):
    def test_rsi_by_hand(self):
        # n = 2, changes +1 -1 +2. First: gain 0.5, loss 0.5 -> 50. Next: gain (0.5 + 2) / 2, loss (0.5 + 0) / 2 -> 100 x 1.25 / 1.5
        near(self, ind.rsi([10, 11, 10, 12], 2), [None, None, 50, 100 * 1.25 / 1.5])

    def test_rsi_extremes(self):
        self.assertEqual(ind.rsi([float(i) for i in range(30)])[-1], 100)
        self.assertEqual(ind.rsi([float(-i) for i in range(30)])[-1], 0)
        self.assertEqual(ind.rsi([5.0] * 30)[-1], 50)

    def test_macd_on_a_ramp(self):
        line, sig, hist = ind.macd([float(i) for i in range(80)])
        self.assertIsNone(line[24]); self.assertAlmostEqual(line[25], 7, 9)    # (26 - 12) / 2
        self.assertIsNone(sig[32]); self.assertAlmostEqual(sig[33], 7, 9)
        self.assertAlmostEqual(hist[79], 0, 9)

    def test_kernel_weights(self):
        w1 = math.exp(-0.5)
        near(self, ind.kernel([1.0, 3.0, 5.0], h=1.0, lookback=2), [None, (3 + w1 * 1) / (1 + w1), (5 + w1 * 3) / (1 + w1)])
        near(self, ind.kernel([None, 4.0, 4.0, 4.0], h=2.0, lookback=2), [None, None, 4, 4])

    def test_kernel_rsi_smooths_and_stays_in_range(self):
        c = [b[4] for b in walk(300)]
        raw, smooth = ind.rsi(c), ind.kernel_rsi(c)
        pairs = [(a, b) for a, b in zip(raw, smooth) if b is not None]
        self.assertGreater(len(pairs), 200)
        self.assertTrue(all(0 <= b <= 100 for _, b in pairs))
        spread = lambda v: sum(abs(v[i] - v[i - 1]) for i in range(1, len(v)))
        self.assertLess(spread([b for _, b in pairs]), 0.5 * spread([a for a, _ in pairs]))

class VolatilityTests(unittest.TestCase):
    def test_atr_by_hand(self):
        h, l, c = [10, 11, 12, 11], [8, 9, 9, 8], [9, 10, 11, 9]
        self.assertEqual(ind.true_range(h, l, c), [None, 2, 3, 3])
        near(self, ind.atr(h, l, c, 2), [None, None, 2.5, 2.75])

    def test_bollinger_by_hand(self):
        up, mid, lo = ind.bbands([2, 4, 4, 4, 5, 5, 7, 9], 8, 2)               # mean 5, standard deviation 2
        self.assertEqual((up[7], mid[7], lo[7]), (9, 5, 1))
        self.assertTrue(all(v is None for v in up[:7]))

    def test_atr_bands_and_extension(self):
        b = walk(120, 3); t, o, h, l, c, v = ind.cols(b)
        up, mid, lo, ext = ind.atr_bands(h, l, c, 14, 2.0, 20)
        a = ind.atr(h, l, c, 14)
        for i in (30, 60, 119):
            self.assertAlmostEqual(up[i] - mid[i], 2 * a[i], 9); self.assertAlmostEqual(mid[i] - lo[i], 2 * a[i], 9)
            self.assertAlmostEqual(ext[i], (c[i] - mid[i]) / a[i], 9)

    def test_supertrend_follows_then_flips(self):
        up = [(100 + i + 1, 100 + i - 1, 100 + i + 0.5) for i in range(30)]       # steady rise
        down = [(129 - 4 * i + 1, 129 - 4 * i - 1, 129 - 4 * i - 0.5) for i in range(1, 15)]  # sharp fall
        h, l, c = zip(*(up + down))
        line, way = ind.supertrend(list(h), list(l), list(c))
        self.assertIsNone(way[9]); self.assertEqual(way[10], 1)                      # ATR 10 needs 11 candles
        self.assertTrue(all(way[i] == 1 and line[i] < l[i] for i in range(10, 30)))  # rising: line under the candles
        self.assertTrue(all(line[i] >= line[i - 1] for i in range(11, 30)))          # and never moves down
        flip = next(i for i in range(30, 44) if way[i] == -1)
        self.assertTrue(c[flip] < line[flip - 1])                                    # flips only after a close under the line
        self.assertGreater(line[flip], h[flip])                                      # now the line sits above price

class TrendTests(unittest.TestCase):
    def test_adx_on_a_clean_trend_and_on_noise(self):
        h = [float(i + 1) for i in range(60)]; l = [float(i) for i in range(60)]; c = [i + 0.5 for i in range(60)]
        pdi, mdi, a = ind.dmi(h, l, c)
        self.assertIsNone(a[26]); self.assertAlmostEqual(a[27], 100, 9)
        self.assertAlmostEqual(mdi[40], 0, 9); self.assertGreater(pdi[40], 50)
        z = [10.0 + (i % 2) for i in range(60)]                                    # up, down, up, down
        self.assertLess(ind.adx([v + 0.5 for v in z], [v - 0.5 for v in z], z)[-1], 15)

    def test_vwap_restarts_at_midnight_utc(self):
        d = (T0 // DAY + 1) * DAY - 2 * 900_000                                    # two bars before midnight
        bars = [[d, 1, 12, 8, 10, 2], [d + 900_000, 1, 14, 10, 12, 1], [d + 1_800_000, 1, 21, 19, 20, 5], [d + 2_700_000, 1, 1, 1, 1, 0]]
        near(self, ind.vwap(bars), [10, (10 * 2 + 12 * 1) / 3, 20, 20 * 5 / 5])
        self.assertIsNone(ind.vwap([[d, 1, 1, 1, 1, 0]])[0])

class SafetyTests(unittest.TestCase):
    def test_closed_drops_the_forming_bar(self):
        bars = [[0, 1, 1, 1, 1, 1], [900_000, 1, 1, 1, 1, 1], [1_800_000, 1, 1, 1, 1, 1]]
        self.assertEqual(len(ind.closed(bars, 900_000, 1_800_000)), 2)             # third bar opens exactly now
        self.assertEqual(len(ind.closed(bars, 900_000, 2_699_999)), 2)
        self.assertEqual(len(ind.closed(bars, 900_000, 2_700_000)), 3)

    def test_no_repaint_every_indicator(self):
        """Cutting the newest candles off must not change any older value: no indicator reads the future."""
        bars = walk(400, 7); full = ind.snapshot(bars)
        t, o, h, l, c, v = ind.cols(bars)
        wide = {"sma": ind.sma(c, 20), "ema": ind.ema(c, 50), "wma": ind.wma(c, 21), "hma": ind.hma(c), "rsi": ind.rsi(c),
                "macd": ind.macd(c)[2], "atr": ind.atr(h, l, c), "bb": ind.bbands(c)[0], "adx": ind.adx(h, l, c),
                "vwap": ind.vwap(bars), "kernel": ind.kernel_rsi(c), "hull": ind.hull_osc(h, l, c)[1],
                "bands": ind.atr_bands(h, l, c)[3], "trend": ind.supertrend(h, l, c)[0], "dir": ind.supertrend(h, l, c)[1]}
        for k in (60, 150, 399):
            tt, oo, hh, ll, cc, vv = ind.cols(bars[:k])
            part = {"sma": ind.sma(cc, 20), "ema": ind.ema(cc, 50), "wma": ind.wma(cc, 21), "hma": ind.hma(cc), "rsi": ind.rsi(cc),
                    "macd": ind.macd(cc)[2], "atr": ind.atr(hh, ll, cc), "bb": ind.bbands(cc)[0], "adx": ind.adx(hh, ll, cc),
                    "vwap": ind.vwap(bars[:k]), "kernel": ind.kernel_rsi(cc), "hull": ind.hull_osc(hh, ll, cc)[1],
                    "bands": ind.atr_bands(hh, ll, cc)[3], "trend": ind.supertrend(hh, ll, cc)[0], "dir": ind.supertrend(hh, ll, cc)[1]}
            for name in wide: self.assertEqual(part[name], wide[name][:k], f"{name} changed when candles after {k} were removed")
        self.assertEqual(set(full), set(ind.snapshot(bars[:300])))

    def test_snapshot_needs_enough_candles(self):
        short = ind.snapshot(walk(20))
        self.assertIsNone(short["ema200"]); self.assertIsNone(short["adx"]); self.assertIsNotNone(short["rsi"])
        full = ind.snapshot(walk(400))
        self.assertTrue(all(v is not None for v in full.values()))
        self.assertTrue(0 <= full["rsi"] <= 100 and 0 <= full["kernel_rsi"] <= 100 and 0 <= full["adx"] <= 100)
        self.assertTrue(full["bb_lower"] < full["bb_mid"] < full["bb_upper"] and full["atr_lower"] < full["atr_upper"])
