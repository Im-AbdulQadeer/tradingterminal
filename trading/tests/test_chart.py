import asyncio, sqlite3, time, unittest
from datetime import datetime, timezone
from unittest import mock
from app import chart
from app.market import Market

MIN = 60_000
def ms(*a): return int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)
def candle(t, i): return (t, 100.0 + i, 102.0 + i, 99.0 + i, 101.0 + i, 1.0 + i % 3)   # t, o, h, l, c, v

def database(first, count, skip=()):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE candles(s TEXT,t INTEGER,o REAL,h REAL,l REAL,c REAL,v REAL,PRIMARY KEY(s,t))")
    for i in range(count):
        if i not in skip: db.execute("INSERT INTO candles VALUES('X',?,?,?,?,?,?)", candle(first + i * MIN, i))
    return db

def expected(first, i0, i1):
    rows = [candle(first + i * MIN, i) for i in range(i0, i1 + 1)]
    return [rows[0][0], rows[0][1], max(r[2] for r in rows), min(r[3] for r in rows), rows[-1][4], sum(r[5] for r in rows)]

class ChartTests(unittest.TestCase):
    def test_periods_match_binance(self):
        t = ms(2026, 12, 12, 13, 37)                          # a Saturday
        self.assertEqual(chart.period(t, "15m"), ms(2026, 12, 12, 13, 30))
        self.assertEqual(chart.period(t, "4h"), ms(2026, 12, 12, 12, 0))
        self.assertEqual(chart.period(t, "1d"), ms(2026, 12, 12, 0, 0))
        self.assertEqual(chart.period(t, "1w"), ms(2026, 12, 7, 0, 0))   # Monday
        self.assertEqual(chart.period(ms(2026, 12, 7, 0, 0), "1w"), ms(2026, 12, 7, 0, 0))
        self.assertEqual(chart.period(ms(2026, 12, 6, 23, 59), "1w"), ms(2026, 11, 30, 0, 0))

    def test_bars_built_from_1m_candles(self):
        h = ms(2026, 12, 12, 11, 0)
        db = database(h - 60 * MIN, 65)                        # 10:00 to 11:04 stored
        k = candle(h + 5 * MIN, 65)                            # forming minute 11:05 is not stored yet
        prev, cur = chart.recent(db, "X", k, "1h")
        self.assertEqual(prev, [h - 60 * MIN, *expected(h - 60 * MIN, 0, 59)[1:]])
        want = expected(h - 60 * MIN, 60, 65)
        self.assertEqual(cur[0], h); self.assertEqual(cur[1:5], want[1:5])
        self.assertAlmostEqual(cur[5], want[5])
        db.execute("INSERT INTO candles VALUES('X',?,?,?,?,?,?)", k)   # same minute after it closed: same answer
        self.assertEqual(chart.recent(db, "X", k, "1h")[1], cur)
        self.assertEqual(chart.recent(db, "X", k, "1m")[1], [k[0], *k[1:]])

    def test_missing_minute_means_no_built_bar(self):
        h = ms(2026, 12, 12, 11, 0)
        k = candle(h + 5 * MIN, 65)
        self.assertIsNone(chart.recent(database(h - 60 * MIN, 65, skip={30}), "X", k, "1h"))    # hole in the previous hour
        self.assertIsNone(chart.recent(database(h - 20 * MIN, 25), "X", k, "1h"))               # history starts too late
        self.assertIsNone(chart.recent(database(h - 60 * MIN, 65, skip={62}), "X", k, "1h"))    # hole in this hour

    def test_rest_snapshot_gets_newest_candle(self):
        rows = [[0, "10", "12", "9", "11", "5", 0], [3_600_000, "11", "12", "10", "11.5", "7", 0]]
        k = (3_600_000 + 5 * MIN, 11.5, 13.0, 8.0, 12.5, 1.0)
        out = chart.from_rest(rows, k, "1h")
        self.assertEqual(out[0], [0, 10.0, 12.0, 9.0, 11.0, 5.0])
        self.assertEqual(out[1], [3_600_000, 11.0, 13.0, 8.0, 12.5, 7.0])

    def test_live_and_history_use_binance_only_when_needed(self):
        h = ms(2026, 12, 12, 11, 0)
        m = Market(":memory:")
        m.db = database(h - 60 * MIN, 65, skip={30})           # hole: must fall back to Binance
        m.k = {"X": candle(h + 5 * MIN, 65)}
        rows = [[h - 3_600_000, "1", "2", "0.5", "1.5", "4", 0], [h, "1.5", "2", "1", "1.7", "3", 0]]
        calls = []
        def fake(path): calls.append(path); return rows
        with mock.patch.object(chart, "get", fake):
            chart.snap.clear()
            bars, source = asyncio.run(chart.live(m, "X", "1h"))
            self.assertEqual(source, "binance"); self.assertEqual(len(bars), 2)
            asyncio.run(chart.live(m, "X", "1h"))
            self.assertEqual(len(calls), 1)                    # cached for 2 seconds
            m.db = database(h - 60 * MIN, 65)                  # no hole now
            bars, source = asyncio.run(chart.live(m, "X", "1h"))
            self.assertEqual(source, "1m")
            got = asyncio.run(chart.history(m, "X", "1h"))
            self.assertEqual([b[0] for b in got], [h - 3_600_000, h]); self.assertEqual(got[1], bars[1])
            self.assertIn("endTime=5", (asyncio.run(chart.history(m, "X", "1h", 5)), calls[-1])[1])
        m.db.close()

    def test_request_limit_guard(self):
        with mock.patch.dict(chart.weight, {"used": 1600, "limit": 2400, "at": time.time()}):
            with self.assertRaises(chart.Busy): chart.check_weight()
        with mock.patch.dict(chart.weight, {"used": 1600, "limit": 2400, "at": time.time() - 61}):
            chart.check_weight()                               # old reading: ignored
