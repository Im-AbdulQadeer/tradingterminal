import unittest
from datetime import datetime, timezone
import detectcheck as dc
from tests.helpers import T0, walk

def rows(bars, step=900_000):                      # bars as Binance kline rows (strings, like the real answer)
    return [[b[0], *(str(x) for x in b[1:6]), b[0] + step - 1] for b in bars]

class DetectCheckTests(unittest.TestCase):
    def test_good_data_passes_and_forming_candle_is_dropped(self):
        bars = walk(499, 2); now = bars[-1][0] + 300_000          # the last candle is still forming
        ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", now)
        self.assertTrue(ok, line); self.assertIn("498 closed candles", line)
        self.assertIn("candle patterns", line)                    # step 5B: the candlestick detectors ran on the same data
        self.assertIn("chart patterns", line)                     # step 5C: the chart pattern detectors ran on the same data

    def test_too_little_data_fails(self):
        bars = walk(100, 2)
        ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", bars[-1][0] + 900_000)
        self.assertFalse(ok); self.assertIn("FAIL", line)

    def test_broken_candle_is_caught(self):
        bars = walk(499, 2)
        bars[300][3] = bars[300][2] + 5                              # low above high: not a real candle
        ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", bars[-1][0] + 900_000)
        self.assertFalse(ok); self.assertIn("invalid candles", line)

    def test_missing_candle_is_caught_unless_allowed(self):
        bars = walk(499, 2); del bars[250]
        now = bars[-1][0] + 900_000
        ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", now)
        self.assertFalse(ok); self.assertIn("1 missing candles", line)
        self.assertTrue(dc.check(lambda s, tf: rows(bars), "XAUUSDT", "15m", now, gaps_ok=True)[0])

if __name__ == "__main__":
    unittest.main()
