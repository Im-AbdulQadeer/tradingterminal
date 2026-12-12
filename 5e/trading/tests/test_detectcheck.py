import unittest
from unittest import mock
from datetime import datetime, timezone
import detectcheck as dc
from app import overlays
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
        for word in ("zones", "breakouts", "retests", "flagpoles", "sweeps", "order blocks", "unicorns", "golden zone"):
            self.assertIn(word, line)                             # step 5D: price action and ICT ran on the same data

    def test_good_data_passes_on_several_charts(self):
        for seed in (1, 3, 4, 5):
            bars = walk(499, seed)
            ok, line = dc.check(lambda s, tf: rows(bars), "ETHUSDT", "15m", bars[-1][0] + 900_000)
            self.assertTrue(ok, line)

    def test_a_wrong_zone_is_caught(self):
        from app import priceaction as pa
        real = pa.zones
        pa.zones = lambda *a, **k: [dict(z, high=z["low"] - 1) for z in real(*a, **k)]     # zones whose top is below their bottom
        try:
            bars = walk(499, 2)
            ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", bars[-1][0] + 900_000)
        finally:
            pa.zones = real
        self.assertFalse(ok); self.assertIn("a zone is not valid", line)

    def test_a_repainting_sweep_detector_is_caught(self):
        from app import ict
        real = ict.sweeps
        def bad(bars):
            out = real(bars)
            return out[1:] if len(bars) < 480 and out else out           # gives a different answer on the shorter chart
        ict.sweeps = bad
        try:
            bars = walk(499, 2)
            ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", bars[-1][0] + 900_000)
        finally:
            ict.sweeps = real
        self.assertFalse(ok); self.assertIn("a sweep changed when newer candles were removed", line)

    def test_chart_overlays_are_reported_on_a_good_chart(self):             # step 5E
        bars = walk(499, 2); now = bars[-1][0] + 900_000
        ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", now)
        self.assertTrue(ok, line); self.assertIn("chart overlays", line); self.assertIn("drawings", line)

    def test_a_repainting_overlay_is_caught(self):
        bars = walk(499, 2); real = overlays.build
        def repaint(b, tfm, now=None):                                       # an overlay that changes an old pattern when newer candles exist
            out = real(b, tfm, now)
            if out["ok"] and len(b) == 499 and out["sweeps"]: out["sweeps"][0] = dict(out["sweeps"][0], level=out["sweeps"][0]["level"] + 1)
            return out
        with mock.patch.object(overlays, "build", repaint):
            ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", bars[-1][0] + 900_000)
        self.assertFalse(ok); self.assertIn("overlay sweeps changed when newer candles were removed", line)

    def test_an_overlay_that_is_not_finite_is_caught(self):
        bars = walk(499, 2); real = overlays.build
        def broken(b, tfm, now=None):
            out = real(b, tfm, now)
            if out["ok"]: out["series"]["hull"][-1] = float("nan")
            return out
        with mock.patch.object(overlays, "build", broken):
            ok, line = dc.check(lambda s, tf: rows(bars), "BTCUSDT", "15m", bars[-1][0] + 900_000)
        self.assertFalse(ok); self.assertIn("not finite", line)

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
