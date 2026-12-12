"""Compares our indicators with TA-Lib on a repeatable test series. TA-Lib is not needed on the server:
this test is skipped there. It runs where TA-Lib is installed (pip install TA-Lib numpy)."""
import unittest
from app import indicators as ind
from tests.helpers import walk
try:
    import numpy as np, talib
except ImportError:
    talib = None

def same(t, ours, theirs, tol=1e-7, from_index=0):
    checked = 0
    for i, (a, b) in enumerate(zip(ours, theirs)):
        if i < from_index: continue
        if b != b:                                    # TA-Lib uses NaN where it has no value
            t.assertIsNone(a, f"index {i}") if i >= 40 else None
            continue
        t.assertIsNotNone(a, f"index {i}"); t.assertAlmostEqual(a / b, 1.0, delta=tol, msg=f"index {i}: {a} vs {b}"); checked += 1
    return checked

@unittest.skipUnless(talib, "TA-Lib is not installed here")
class TaLibMatch(unittest.TestCase):
    def setUp(self):
        self.t, self.o, self.h, self.l, self.c, self.v = ind.cols(walk(600, 5, vol=0.006))
        self.H, self.L, self.C = (np.array(x) for x in (self.h, self.l, self.c))

    def test_sma_ema_wma(self):
        for n in (20, 50, 200):
            self.assertGreater(same(self, ind.sma(self.c, n), talib.SMA(self.C, n)), 300)
            self.assertGreater(same(self, ind.ema(self.c, n), talib.EMA(self.C, n)), 300)
        self.assertGreater(same(self, ind.wma(self.c, 21), talib.WMA(self.C, 21)), 500)

    def test_rsi(self):
        self.assertEqual(same(self, ind.rsi(self.c), talib.RSI(self.C, 14)), 600 - 14)

    def test_atr(self):
        self.assertEqual(same(self, ind.atr(self.h, self.l, self.c), talib.ATR(self.H, self.L, self.C, 14)), 600 - 14)

    def test_bollinger(self):
        u, m, l = talib.BBANDS(self.C, 20, 2, 2)
        for ours, theirs in zip(ind.bbands(self.c), (u, m, l)): same(self, ours, theirs)

    def test_adx_and_di(self):
        # We seed like Wilder, StockCharts and TradingView (sum of the first 14 values). TA-Lib seeds with 13, so the
        # first values differ (up to about 0.7% on this series) and the two merge: 0.02% after 100 candles, 0.0002% after 200 and below 0.00001% after 300.
        pdi, mdi, a = ind.dmi(self.h, self.l, self.c)
        ta = talib.ADX(self.H, self.L, self.C, 14)
        self.assertLess(max(abs(x / y - 1) for x, y in zip(a[27:], ta[27:])), 0.01)       # never more than 1% apart
        self.assertGreaterEqual(same(self, a, ta, 1e-7, 300), 299)
        same(self, pdi, talib.PLUS_DI(self.H, self.L, self.C, 14), 1e-7, 300); same(self, mdi, talib.MINUS_DI(self.H, self.L, self.C, 14), 1e-7, 300)

    def test_macd(self):
        # TA-Lib starts its fast EMA at a different candle, so the first values differ a little and then merge.
        line, sig, hist = ind.macd(self.c)
        m, s, h = talib.MACD(self.C, 12, 26, 9)
        same(self, line, m, 1e-6, 200); same(self, sig, s, 1e-6, 200); same(self, hist, h, 1e-5, 200)

if __name__ == "__main__":
    unittest.main()
