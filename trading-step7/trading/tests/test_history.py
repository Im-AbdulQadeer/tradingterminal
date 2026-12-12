import io, unittest, zipfile
from datetime import datetime, timezone
from app import history as hx

def ms(y, m, d, h=0, mi=0):
    return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp() * 1000)

def zip_of(lines, name="x.csv"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z: z.writestr(name, "\n".join(lines))
    return buf.getvalue()

def kline_line(t, o=1, h=2, l=0.5, c=1.5, v=10):
    return f"{t},{o},{h},{l},{c},{v},{t + 299999},15,3,5,7,0"

class ParseTests(unittest.TestCase):
    def test_klines_with_header_and_microseconds(self):
        blob = zip_of(["open_time,open,high,low,close,volume,close_time,quote_volume,count,x,y,ignore", kline_line(1_700_000_000_000), kline_line(1_700_000_300_000_000)])
        rows = hx.parse_klines(blob)
        self.assertEqual([r[0] for r in rows], [1_700_000_000_000, 1_700_000_300_000])
        self.assertEqual(rows[0][1:], [1.0, 2.0, 0.5, 1.5, 10.0])

    def test_funding(self):
        blob = zip_of(["calc_time,funding_interval_hours,last_funding_rate", "1700000000000,8,0.0001", "1700028800000,8,-0.00005"])
        self.assertEqual(hx.parse_funding(blob), [(1_700_000_000_000, 0.0001), (1_700_028_800_000, -0.00005)])

    def test_urls(self):
        self.assertTrue(hx.kline_url("BTCUSDT", "5m", 2026, 3).endswith("/monthly/klines/BTCUSDT/5m/BTCUSDT-5m-2026-03.zip"))
        self.assertTrue(hx.kline_url("BTCUSDT", "5m", 2026, 3, 9).endswith("/daily/klines/BTCUSDT/5m/BTCUSDT-5m-2026-03-09.zip"))
        self.assertTrue(hx.funding_url("ETHUSDT", 2026, 12).endswith("/monthly/fundingRate/ETHUSDT/ETHUSDT-fundingRate-2026-12.zip"))
        self.assertTrue(hx.BASE.startswith("https://data.binance.vision/"))

    def test_month_list_crosses_years(self):
        self.assertEqual(hx.month_list(ms(2025, 11, 20), ms(2026, 2, 3)), [(2025, 11), (2025, 12), (2026, 1), (2026, 2)])

class LoadTests(unittest.TestCase):
    def make_fetch(self, served):
        asked = []
        def fetch(url):
            asked.append(url)
            return served.get(url)
        fetch.asked = asked
        return fetch

    def test_full_months_then_daily_files_for_the_running_month(self):
        end = ms(2026, 3, 3, 12)
        served = {
            hx.kline_url("X", "5m", 2026, 1): zip_of([kline_line(ms(2026, 1, 31, 23, 55))]),
            hx.kline_url("X", "5m", 2026, 2): zip_of([kline_line(ms(2026, 2, 1)), kline_line(ms(2026, 2, 28, 23, 55))]),
            hx.kline_url("X", "5m", 2026, 3, 1): zip_of([kline_line(ms(2026, 3, 1))]),
            hx.kline_url("X", "5m", 2026, 3, 2): zip_of([kline_line(ms(2026, 3, 2)), kline_line(ms(2026, 3, 2))]),   # a repeated line is kept once
        }
        f = self.make_fetch(served)
        bars = hx.load_klines("X", "5m", ms(2026, 1, 31), end, f)
        self.assertEqual([b[0] for b in bars], [ms(2026, 1, 31, 23, 55), ms(2026, 2, 1), ms(2026, 2, 28, 23, 55), ms(2026, 3, 1), ms(2026, 3, 2)])
        self.assertNotIn(hx.kline_url("X", "5m", 2026, 3), f.asked)           # the running month has no monthly file
        self.assertIn(hx.kline_url("X", "5m", 2026, 3, 3), f.asked)           # today's daily file is asked for, missing is fine

    def test_bars_outside_the_range_are_cut_and_nothing_found_raises(self):
        served = {hx.kline_url("X", "5m", 2026, 2): zip_of([kline_line(ms(2026, 2, 1)), kline_line(ms(2026, 2, 10)), kline_line(ms(2026, 2, 20))])}
        bars = hx.load_klines("X", "5m", ms(2026, 2, 5), ms(2026, 3, 2), self.make_fetch(served))
        self.assertEqual([b[0] for b in bars], [ms(2026, 2, 10), ms(2026, 2, 20)])
        with self.assertRaises(ValueError): hx.load_klines("Y", "5m", ms(2026, 2, 5), ms(2026, 3, 2), self.make_fetch({}))

    def test_funding_loaded_by_month(self):
        served = {hx.funding_url("X", 2026, 2): zip_of(["calc_time,funding_interval_hours,last_funding_rate", f"{ms(2026, 2, 10)},8,0.0002"])}
        self.assertEqual(hx.load_funding("X", ms(2026, 2, 5), ms(2026, 2, 15), self.make_fetch(served)), [(ms(2026, 2, 10), 0.0002)])
        self.assertEqual(hx.load_funding("X", ms(2026, 2, 5), ms(2026, 2, 15), self.make_fetch({})), [])

class ShapeTests(unittest.TestCase):
    def test_gaps_are_reported_not_filled(self):
        bars = [[0, 1, 1, 1, 1, 1], [300_000, 1, 1, 1, 1, 1], [1_200_000, 1, 1, 1, 1, 1]]
        self.assertEqual(hx.gaps(bars, 300_000), [(600_000, 2)])

    def test_aggregate_builds_aligned_complete_bars_only(self):
        t0 = ms(2026, 1, 1)
        bars = [[t0 + i * 300_000, 10 + i, 20 + i, 5 + i, 11 + i, 1.0] for i in range(7)]      # 7 five minute bars = two 15m bars, one incomplete
        out = hx.aggregate(bars, 300_000, 900_000)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0], [t0, 10, 22, 5, 13, 3.0])          # open of the first, high max, low min, close of the last, volume sum
        self.assertEqual(out[1][0], t0 + 900_000)
        bars.pop(4)                                                  # a hole inside the second bucket: that bucket is dropped
        self.assertEqual(len(hx.aggregate(bars, 300_000, 900_000)), 1)

    def test_aggregate_to_4h_aligns_to_utc(self):
        t0 = ms(2026, 1, 1, 3, 0)                                     # starts at 03:00: the first 4h bucket (00:00) is incomplete
        bars = [[t0 + i * 3_600_000, 1, 2, 0, 1, 1.0] for i in range(10)]
        out = hx.aggregate(bars, 3_600_000, 4 * 3_600_000)
        self.assertEqual([b[0] for b in out], [ms(2026, 1, 1, 4), ms(2026, 1, 1, 8)])

if __name__ == "__main__":
    unittest.main()
