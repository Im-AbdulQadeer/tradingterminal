import datetime as dt, json, os, tempfile, unittest
from app import macro, news

def ms(*a): return int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp() * 1000)

class MacroTests(unittest.TestCase):
    def test_new_york_clock_changes(self):
        self.assertEqual(macro.ny_offset_hours(2026, 3, 7), -5)     # before the second Sunday of March (8th)
        self.assertEqual(macro.ny_offset_hours(2026, 3, 8), -4)
        self.assertEqual(macro.ny_offset_hours(2026, 10, 31), -4)
        self.assertEqual(macro.ny_offset_hours(2026, 11, 1), -5)    # first Sunday of November
        self.assertEqual(macro.ny_offset_hours(2027, 3, 14), -4)

    def test_fomc_decision_is_2pm_new_york(self):
        ev = [e for e in macro.builtin([2026]) if "Federal Reserve" in e["name"]]
        self.assertEqual(len(ev), 8)
        dec = next(e for e in ev if e["t"] == ms(2026, 12, 9, 19, 0))            # 14:00 EST = 19:00 UTC
        self.assertFalse(dec["estimate"])
        self.assertIn(ms(2026, 6, 17, 18, 0), [e["t"] for e in ev])              # 14:00 EDT = 18:00 UTC
        self.assertEqual(len([e for e in macro.builtin([2027]) if "Federal Reserve" in e["name"]]), 7)

    def test_jobs_report_is_the_first_friday_and_marked_estimate(self):
        jobs = [e for e in macro.builtin([2026]) if "jobs" in e["name"]]
        self.assertEqual(len(jobs), 12)
        self.assertTrue(all(e["estimate"] for e in jobs))
        self.assertIn(ms(2026, 12, 4, 13, 30), [e["t"] for e in jobs])           # first Friday of Dec 2026, 08:30 EST
        for e in jobs: self.assertEqual(dt.datetime.fromtimestamp(e["t"] / 1000, dt.timezone.utc).weekday(), 4)

    def test_block_window_is_15_minutes_before_and_3_after(self):
        t = ms(2026, 12, 9, 19, 0)
        none = os.path.join(tempfile.mkdtemp(), "missing.json")
        self.assertIsNone(macro.blocking(t - 16 * 60_000, none))
        self.assertIsNotNone(macro.blocking(t - 14 * 60_000, none))
        self.assertIsNotNone(macro.blocking(t + 2 * 60_000, none))
        self.assertIsNone(macro.blocking(t + 4 * 60_000, none))

    def test_owner_file_adds_dates_and_bad_rows_are_skipped(self):
        path = os.path.join(tempfile.mkdtemp(), "events.json")
        with open(path, "w") as f:
            json.dump([{"name": "US CPI inflation", "time": "2027-01-13T13:30:00Z"}, {"name": "bad"}, {"time": "x", "name": "bad2"}], f)
        rows = macro.from_file(path)
        self.assertEqual([(r["name"], r["t"]) for r in rows], [("US CPI inflation", ms(2027, 1, 13, 13, 30))])
        self.assertEqual(macro.blocking(ms(2027, 1, 13, 13, 20), path)["name"], "US CPI inflation")
        self.assertEqual(macro.from_file(os.path.join(tempfile.mkdtemp(), "nope.json")), [])

    def test_upcoming_is_sorted_and_in_the_future(self):
        now = ms(2026, 12, 12, 8, 0)
        rows = macro.upcoming(now, 3, os.path.join(tempfile.mkdtemp(), "x.json"))
        self.assertEqual(len(rows), 3)
        self.assertEqual([r["t"] for r in rows], sorted(r["t"] for r in rows))
        self.assertTrue(all(r["t"] >= now - macro.AFTER_MS for r in rows))

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Bitcoin ETF sees record inflow as SOL rallies</title><link>https://x.test/1</link><pubDate>Fri, 11 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Exchange hack drains ETH from hot wallet</title><link>https://x.test/2</link><pubDate>Fri, 11 Dec 2026 11:00:00 +0000</pubDate></item>
<item><title>No date here</title><link>https://x.test/3</link></item>
<item><link>https://x.test/4</link><pubDate>Fri, 11 Dec 2026 11:00:00 +0000</pubDate></item></channel></rss>"""
NOW = ms(2026, 12, 11, 12, 0)
BASES = {"BTC", "ETH", "SOL", "DOGE"}

class NewsTests(unittest.TestCase):
    def test_rss_items_without_title_or_date_are_skipped(self):
        items = news.parse_rss(RSS, "Test")
        self.assertEqual([i["link"] for i in items], ["https://x.test/1", "https://x.test/2"])
        self.assertEqual(items[0]["t"], ms(2026, 12, 11, 10, 0))
        self.assertEqual(news.parse_rss("not xml at all", "Test"), [])

    def test_tags(self):
        a, b = (news.tag(i, BASES) for i in news.parse_rss(RSS, "Test"))
        self.assertEqual(a["coins"], ["BTC", "SOL"]); self.assertEqual(a["tone"], "positive")
        self.assertEqual(b["coins"], ["ETH"]); self.assertEqual(b["tone"], "negative"); self.assertEqual(b["importance"], 3)

    def test_binance_announcements_and_delisting(self):
        data = {"data": {"catalogs": [{"articles": [{"code": "abc", "title": "Binance Will Delist DOGE, XYZ on 2026-12-22", "releaseDate": NOW - 1000}]}]}}
        items = [news.tag(i, BASES) for i in news.parse_binance(data, "delisting")]
        self.assertEqual(items[0]["link"], "https://www.binance.com/en/support/announcement/abc")
        self.assertEqual(items[0]["coins"], ["DOGE"]); self.assertEqual(items[0]["importance"], 3); self.assertEqual(items[0]["tone"], "negative")
        self.assertIsNotNone(news.delisting(items, "DOGE", NOW)); self.assertIsNone(news.delisting(items, "BTC", NOW))
        self.assertIsNone(news.delisting(items, "DOGE", NOW + 20 * 86_400_000))
        self.assertEqual(news.parse_binance({"oops": 1}, "x"), [])

    def test_base_of(self):
        self.assertEqual(news.base_of("BTCUSDT"), "BTC"); self.assertEqual(news.base_of("1000SHIBUSDT"), "SHIB"); self.assertEqual(news.base_of("1000000MOGUSDT"), "MOG")

    def test_verdict_is_side_aware_and_old_news_is_ignored(self):
        items = news.merge([], news.parse_rss(RSS, "Test"), BASES, NOW)
        eth_long, eth_short = news.verdict(items, "ETH", "long", NOW), news.verdict(items, "ETH", "short", NOW)
        self.assertTrue(eth_long["bad"]); self.assertFalse(eth_long["good"])
        self.assertTrue(eth_short["good"]); self.assertFalse(eth_short["bad"])
        self.assertTrue(news.verdict(items, "SOL", "long", NOW)["good"])
        self.assertFalse(news.verdict(items, "ETH", "long", NOW + 7 * 3_600_000)["bad"])       # older than 6 hours
        self.assertFalse(news.verdict(items, "DOGE", "long", NOW)["bad"])

    def test_news_shock_only_counts_after_the_trade_opened(self):
        items = news.merge([], news.parse_rss(RSS, "Test"), BASES, NOW)
        self.assertIsNotNone(news.shock(items, "ETH", "long", ms(2026, 12, 11, 10, 30), NOW))
        self.assertIsNone(news.shock(items, "ETH", "long", ms(2026, 12, 11, 11, 30), NOW))
        self.assertIsNone(news.shock(items, "ETH", "short", ms(2026, 12, 11, 10, 30), NOW))

    def test_merge_removes_duplicates_and_future_items(self):
        once = news.merge([], news.parse_rss(RSS, "Test"), BASES, NOW)
        twice = news.merge(once, news.parse_rss(RSS, "Test"), BASES, NOW)
        self.assertEqual(len(once), len(twice))
        self.assertEqual(news.merge([], news.parse_rss(RSS, "Test"), BASES, ms(2026, 12, 1)), [])

    def test_fear_and_greed(self):
        self.assertEqual(news.parse_fng({"data": [{"value": "7", "value_classification": "Extreme Fear", "timestamp": "1797033600"}]})["label"], "Extreme Fear")
        self.assertIsNone(news.parse_fng({"data": []}))

if __name__ == "__main__":
    unittest.main()
