"""Step 16: live news. Free RSS feeds only, coin news only about the coin, breaking feed newest first, Pakistan time, and the news never touches
a signal, a score or a trade (the trading code does not even import it)."""
import gzip, http.server, os, re, threading, time, types, unittest
from fastapi.testclient import TestClient
from app import livenews as ln, main, viewers

NOW = int(time.time() * 1000)
MIN = 60_000
BASES = {"BTC", "ETH", "SOL", "XRP", "DOGE", "AI", "TRUMP", "BCH", "ETC", "LINK", "NEAR", "ONE"}

def rss(*items):
    """items: (title, link, ms)"""
    body = "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>{time.strftime('%a, %d %b %Y %H:%M:%S +0000', time.gmtime(ms / 1000))}</pubDate></item>" for t, l, ms in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()

def feeder(table):
    """A fetch function that answers from a dict {url: bytes | Exception | 304}."""
    def fetch(url, etag=None, modified=None, timeout=15):
        v = table[url]
        if isinstance(v, Exception): raise v
        if v == 304: return 304, None, etag, modified
        return 200, v, "tag-" + str(len(v)), None
    return fetch

def store(table, feeds=None):
    return ln.Store(feeds or {n: "https://" + n for n in table}, feeder({"https://" + n: v for n, v in table.items()}))

class TimeTests(unittest.TestCase):
    def test_pakistan_time_is_utc_plus_five(self):
        self.assertEqual(ln.pkt(1_797_206_400_000), "14 Dec 2026, 05:00:00 PKT")          # 2026-12-14 00:00:00 UTC

    def test_the_day_changes_at_midnight_pakistan_time(self):
        utc_1930 = 1_797_206_400_000 + (19 * 60 + 30) * MIN                                # 14 Dec 19:30 UTC
        self.assertEqual(ln.pkt(utc_1930), "15 Dec 2026, 00:30:00 PKT")

    def test_age_words(self):
        self.assertEqual(ln.ago(NOW - 20_000, NOW), "just now")
        self.assertEqual(ln.ago(NOW - 5 * MIN, NOW), "5 min ago")
        self.assertEqual(ln.ago(NOW - 3 * 3_600_000, NOW), "3 h ago")
        self.assertEqual(ln.ago(NOW - 50 * 3_600_000, NOW), "2 d ago")
        self.assertEqual(ln.ago(NOW + 5 * MIN, NOW), "just now")

class ParseTests(unittest.TestCase):
    def test_items_of_a_feed(self):
        out = ln.parse_feed(rss(("Bitcoin rises", "https://a.example/1", NOW)), "Src")
        self.assertEqual([(x["title"], x["link"], x["source"]) for x in out], [("Bitcoin rises", "https://a.example/1", "Src")])
        self.assertAlmostEqual(out[0]["t"], NOW, delta=1000)

    def test_an_item_without_title_or_date_is_skipped_not_guessed(self):
        body = b'<rss><channel><item><title>No date</title></item><item><pubDate>Mon, 14 Dec 2026 10:00:00 +0000</pubDate></item><item><title>Bad</title><pubDate>soon</pubDate></item></channel></rss>'
        self.assertEqual(ln.parse_feed(body, "S"), [])

    def test_html_in_a_title_is_removed_and_entities_decoded(self):
        out = ln.parse_feed(rss(("&lt;b&gt;SOL&lt;/b&gt; &amp;amp; friends &lt;script&gt;x&lt;/script&gt;", "https://a.example/1", NOW)), "S")
        self.assertNotIn("<", out[0]["title"])
        self.assertEqual(out[0]["title"], "SOL & friends x")

    def test_tags_written_straight_into_a_title_do_not_empty_it(self):
        out = ln.parse_feed(rss(("<b>SOL</b> jumps", "https://a.example/1", NOW)), "S")
        self.assertEqual(out[0]["title"], "SOL jumps")

    def test_a_link_that_is_not_http_is_dropped(self):
        out = ln.parse_feed(rss(("A", "javascript:alert(1)", NOW), ("B", "https://ok.example/b", NOW)), "S")
        self.assertEqual([x["link"] for x in out], ["", "https://ok.example/b"])

    def test_a_document_with_entities_is_refused(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title><pubDate>Mon, 14 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>'
        self.assertEqual(ln.parse_feed(bomb, "S"), [])

    def test_broken_xml_gives_nothing(self):
        self.assertEqual(ln.parse_feed(b"<rss><channel><item>", "S"), [])
        self.assertEqual(ln.parse_feed(b"", "S"), [])

    def test_dc_date_is_understood(self):
        body = b'<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><item><title>T</title><dc:date>2026-12-14T10:00:00Z</dc:date></item></channel></rss>'
        self.assertEqual(ln.parse_feed(body, "S")[0]["t"], 1_797_242_400_000)

class CoinTests(unittest.TestCase):
    def of(self, title, bases=BASES): return ln.coins_in(title, bases)

    def test_names_and_tickers(self):
        self.assertEqual(self.of("Bitcoin ETF inflows hit a record"), {"BTC"})
        self.assertEqual(self.of("SOL jumps 8% as traders pile in"), {"SOL"})
        self.assertEqual(self.of("Solana network upgrade goes live"), {"SOL"})
        self.assertEqual(self.of("BTC/USD breaks 100k while $ETH lags"), {"BTC", "ETH"})
        self.assertEqual(self.of("Ripple wins another round"), {"XRP"})

    def test_only_followed_coins_are_returned(self):
        self.assertEqual(self.of("Cardano and Bitcoin rally", {"BTC"}), {"BTC"})

    def test_a_longer_name_wins(self):
        self.assertEqual(self.of("Bitcoin Cash halving nears"), {"BCH"})
        self.assertEqual(self.of("Ethereum Classic hit by attack"), {"ETC"})

    def test_part_of_another_word_is_not_a_coin(self):
        self.assertEqual(self.of("Together we stand: a note about bitcoiners"), set())
        self.assertEqual(self.of("The Federal Reserve and the SEC meet"), set())

    def test_everyday_words_need_a_cashtag_or_the_full_name(self):
        self.assertEqual(self.of("AI agents are taking over every ALL ONE market"), set())
        self.assertEqual(self.of("$AI tokens rally"), {"AI"})
        self.assertEqual(self.of("TRUMP announces new tariffs"), set())
        self.assertEqual(self.of("Trump coin falls 10%"), {"TRUMP"})

    def test_a_headline_in_capitals_is_read_by_names_only(self):
        self.assertEqual(self.of("SOL SURGES AFTER ETF NEWS"), set())
        self.assertEqual(self.of("SOLANA SURGES AFTER ETF NEWS"), {"SOL"})

    def test_the_us_doge_department_is_not_dogecoin(self):
        self.assertEqual(self.of("DOGE cuts federal spending again"), set())
        self.assertEqual(self.of("DOGE jumps as Dogecoin traders return"), {"DOGE"})
        self.assertEqual(self.of("DOGE rallies 12%"), {"DOGE"})

    def test_numbers_are_never_coins(self):
        self.assertEqual(self.of("2025 was a year of 100 records", {"2025", "100"}), set())

    def test_mentions(self):
        self.assertTrue(ln.mentions("Ethereum gas fees fall", "ETH"))
        self.assertFalse(ln.mentions("Ethereum gas fees fall", "BTC"))

class StoreTests(unittest.TestCase):
    def test_one_feed_failing_never_stops_the_others(self):
        s = store({"Good": rss(("Bitcoin up", "https://g/1", NOW - MIN)), "Bad": RuntimeError("boom"), "Junk": b"not xml"})
        self.assertEqual(s.refresh(BASES, NOW), 1)
        st = {x["name"]: x for x in s.sources()}
        self.assertTrue(st["Good"]["ok"]); self.assertFalse(st["Bad"]["ok"]); self.assertFalse(st["Junk"]["ok"])
        self.assertIn("boom", st["Bad"]["error"])
        self.assertEqual(s.updated, NOW)

    def test_nothing_is_marked_read_when_every_feed_fails(self):
        s = store({"A": RuntimeError("x"), "B": RuntimeError("y")})
        self.assertEqual(s.refresh(BASES, NOW), 0)
        self.assertEqual(s.updated, 0)

    def test_the_same_story_twice_is_kept_once(self):
        s = store({"A": rss(("Bitcoin up!", "https://a/1", NOW - MIN)), "B": rss(("Bitcoin up", "https://b/1", NOW - MIN), ("Other", "https://a/1", NOW - 2 * MIN))})
        s.refresh(BASES, NOW)
        self.assertEqual(sorted(x["title"] for x in s.items), ["Bitcoin up!"])
        s.refresh(BASES, NOW + MIN)
        self.assertEqual(len(s.items), 1)

    def test_a_date_in_the_future_and_a_very_old_item_are_skipped(self):
        s = store({"A": rss(("Future", "https://a/1", NOW + 3_600_000), ("Ancient", "https://a/2", NOW - 80 * 3_600_000), ("Fine", "https://a/3", NOW - MIN))})
        s.refresh(BASES, NOW)
        self.assertEqual([x["title"] for x in s.items], ["Fine"])

    def test_old_items_are_dropped_later(self):
        s = store({"A": rss(("Fine", "https://a/3", NOW - MIN))})
        s.refresh(BASES, NOW)
        self.assertEqual(len(s.items), 1)
        s.refresh(BASES, NOW + 73 * 3_600_000)
        self.assertEqual(s.items, [])

    def test_headlines_stay_when_a_feed_fails_later(self):
        table = {"A": rss(("Bitcoin up", "https://a/1", NOW - MIN))}
        s = store(table)
        s.refresh(BASES, NOW)
        s.fetcher = feeder({"https://A": RuntimeError("down")})
        s.refresh(BASES, NOW + MIN)
        self.assertEqual(len(s.items), 1)
        self.assertFalse(s.sources()[0]["ok"])

    def test_not_modified_counts_as_a_good_read(self):
        s = store({"A": rss(("Bitcoin up", "https://a/1", NOW - MIN))})
        s.refresh(BASES, NOW)
        s.fetcher = feeder({"https://A": 304})
        self.assertEqual(s.refresh(BASES, NOW + MIN), 0)
        self.assertTrue(s.sources()[0]["ok"])
        self.assertEqual(s.updated, NOW + MIN)
        self.assertEqual(len(s.items), 1)

    def test_the_memory_is_limited(self):
        items = [(f"Bitcoin story {i}", f"https://a/{i}", NOW - i * 1000) for i in range(ln.KEEP + 50)]
        s = store({"A": rss(*items)})
        s.refresh(BASES, NOW)
        self.assertEqual(len(s.items), ln.KEEP)
        self.assertEqual(s.items[0]["title"], "Bitcoin story 0")

class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.s = store({
            "A": rss(("Bitcoin ETF sees record inflows", "https://a/1", NOW - 10 * MIN), ("Solana outage halts network", "https://a/2", NOW - 40 * MIN),
                     ("US inflation report due; crypto market waits", "https://a/3", NOW - 5 * MIN)),
            "B": rss(("ETH gas fees fall", "https://b/1", NOW - 20 * MIN), ("Bitcoin slump deepens", "https://b/2", NOW - 2 * MIN),
                     ("Old Bitcoin story", "https://b/3", NOW - 80 * MIN))})
        self.s.refresh(BASES, NOW)

    def test_coin_news_is_only_about_that_coin_newest_first(self):
        got = self.s.coin("BTC", NOW)
        self.assertEqual([x["title"] for x in got], ["Bitcoin slump deepens", "Bitcoin ETF sees record inflows", "Old Bitcoin story"])
        self.assertEqual([x["title"] for x in self.s.coin("SOL", NOW)], ["Solana outage halts network"])
        self.assertEqual(self.s.coin("XRP", NOW), [])

    def test_market_wide_news_is_not_coin_news(self):
        for base in BASES: self.assertNotIn("US inflation report due; crypto market waits", [x["title"] for x in self.s.coin(base, NOW)])

    def test_coin_news_window_and_limit(self):
        self.assertEqual(len(self.s.coin("BTC", NOW, limit=2)), 2)
        self.assertEqual(len(self.s.coin("BTC", NOW, hours=1)), 2)

    def test_breaking_feed_is_newest_first_and_has_everything(self):
        got = self.s.breaking(NOW)
        self.assertEqual([x["t"] for x in got], sorted((x["t"] for x in got), reverse=True))
        self.assertEqual(got[0]["title"], "Bitcoin slump deepens")
        self.assertEqual(len(got), 6)
        self.assertEqual(len(self.s.breaking(NOW, 3)), 3)

    def test_every_shown_headline_has_pakistan_time_age_and_marks(self):
        x = self.s.breaking(NOW)[0]
        self.assertEqual(x["pkt"], ln.pkt(x["t"]))
        self.assertTrue(x["pkt"].endswith(" PKT"))
        self.assertEqual(x["ago"], "2 min ago")
        self.assertTrue(x["fresh"])
        self.assertEqual(x["tone"], "negative")
        self.assertEqual(x["coins"], ["BTC"])
        self.assertFalse(self.s.breaking(NOW)[-1]["fresh"])

    def test_tone_is_only_a_label(self):
        self.assertEqual(ln.tone("Bitcoin ETF approval brings inflows"), "positive")
        self.assertEqual(ln.tone("Exchange hack drains funds"), "negative")
        self.assertEqual(ln.tone("Bitcoin moves sideways"), "neutral")

    def test_equal_times_keep_a_stable_order(self):
        s = store({"B": rss(("Zeta", "https://b/1", NOW - MIN)), "A": rss(("Alpha", "https://a/1", NOW - MIN))})
        s.refresh(BASES, NOW)
        self.assertEqual([x["source"] for x in s.breaking(NOW)], ["A", "B"])

class FeedListTests(unittest.TestCase):
    def test_free_feeds_only(self):
        self.assertGreaterEqual(len(ln.FEEDS), 10)
        for name, url in ln.FEEDS.items():
            self.assertTrue(url.startswith("https://"), url)
            self.assertNotRegex(url.lower(), r"api[_-]?key|token=|apikey|secret|auth=", url)
        self.assertNotIn("CoinDesk", ln.FEEDS)

    def test_every_feed_is_read_on_its_own_name(self):
        self.assertEqual(len(set(ln.FEEDS)), len(ln.FEEDS))

class Handler(http.server.BaseHTTPRequestHandler):
    hits = []
    def log_message(self, *a): pass
    def do_GET(self):
        Handler.hits.append(dict(self.headers))
        if self.path == "/missing": self.send_response(404); self.end_headers(); return
        if self.headers.get("If-None-Match") == "abc": self.send_response(304); self.end_headers(); return
        body = rss(("Bitcoin up", "https://a/1", NOW))
        if self.path == "/gz": body = gzip.compress(body)
        self.send_response(200)
        self.send_header("ETag", "abc")
        if self.path == "/gz": self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls): cls.srv.shutdown(); cls.srv.server_close()

    def test_plain_gzip_and_not_modified(self):
        status, body, etag, _ = ln.fetch_feed(self.url + "/plain")
        self.assertEqual((status, etag), (200, "abc"))
        self.assertEqual(ln.parse_feed(body, "S")[0]["title"], "Bitcoin up")
        status, body, _, _ = ln.fetch_feed(self.url + "/gz")
        self.assertEqual(ln.parse_feed(body, "S")[0]["title"], "Bitcoin up")
        self.assertIn("gzip", Handler.hits[-1]["Accept-Encoding"])
        self.assertEqual(ln.fetch_feed(self.url + "/plain", etag="abc")[:2], (304, None))

    def test_an_error_answer_raises(self):
        with self.assertRaises(Exception): ln.fetch_feed(self.url + "/missing")

    def test_the_store_sends_no_key_and_only_asks_for_the_feed(self):
        s = ln.Store({"Local": self.url + "/plain"})
        Handler.hits.clear()
        self.assertEqual(s.refresh(BASES, NOW), 1)
        self.assertEqual(len(Handler.hits), 1)
        self.assertFalse({k.lower() for k in Handler.hits[0]} & {"authorization", "cookie", "x-api-key"})
        self.assertEqual(s.refresh(BASES, NOW + MIN), 0)                 # second read sends the ETag and gets 304
        self.assertEqual(Handler.hits[-1].get("If-None-Match"), "abc")

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.old = (main.market, main.live_news)
        main.market = types.SimpleNamespace(coins={"BTCUSDT": {}, "SOLUSDT": {}, "1000PEPEUSDT": {}}, removed={"OLDUSDT": {}})
        main.live_news = store({"A": rss(("Bitcoin up", "https://a/1", NOW - 3 * MIN), ("Solana down", "https://a/2", NOW - 2 * MIN), ("Market wide crypto news", "https://a/3", NOW - MIN),
                                         ("PEPE pumps", "https://a/4", NOW - 4 * MIN))})
        main.live_news.refresh({"BTC", "SOL", "PEPE"})
        self.c = TestClient(main.app)

    def tearDown(self): main.market, main.live_news = self.old

    def test_coin_news_answer(self):
        d = self.c.get("/api/news/coin/BTCUSDT").json()
        self.assertEqual((d["symbol"], d["base"]), ("BTCUSDT", "BTC"))
        self.assertEqual([x["title"] for x in d["items"]], ["Bitcoin up"])
        self.assertTrue(d["items"][0]["pkt"].endswith(" PKT"))
        self.assertTrue(d["updated_pkt"].endswith(" PKT"))
        self.assertEqual((d["sources_ok"], d["sources_total"]), (1, 1))

    def test_a_scaled_symbol_finds_its_coin(self):
        self.assertEqual([x["title"] for x in self.c.get("/api/news/coin/1000PEPEUSDT").json()["items"]], ["PEPE pumps"])

    def test_unknown_coin_is_404(self):
        self.assertEqual(self.c.get("/api/news/coin/NOPEUSDT").status_code, 404)

    def test_a_coin_with_no_news_says_so_with_an_empty_list(self):
        d = self.c.get("/api/news/coin/OLDUSDT").json()
        self.assertEqual(d["items"], [])

    def test_breaking_answer_is_newest_first(self):
        d = self.c.get("/api/news/breaking").json()
        self.assertEqual([x["title"] for x in d["items"]], ["Market wide crypto news", "Solana down", "Bitcoin up", "PEPE pumps"])
        self.assertTrue(d["pkt_now"].endswith(" PKT"))
        self.assertEqual(d["sources_ok"], 1)
        self.assertEqual(d["sources"][0]["name"], "A")

    def test_breaking_limit_is_clamped(self):
        self.assertEqual(len(self.c.get("/api/news/breaking?limit=2").json()["items"]), 2)
        self.assertEqual(len(self.c.get("/api/news/breaking?limit=0").json()["items"]), 1)
        self.assertEqual(len(self.c.get("/api/news/breaking?limit=100000").json()["items"]), 4)

    def test_before_the_first_read_the_answer_is_empty_not_invented(self):
        main.live_news = ln.Store({"A": "https://a"}, feeder({"https://a": RuntimeError("no")}))
        d = self.c.get("/api/news/breaking").json()
        self.assertEqual((d["items"], d["updated"], d["updated_pkt"]), ([], 0, 0))

    def test_the_news_needs_a_login_from_outside(self):
        far = {"x-forwarded-for": "203.0.113.9"}
        self.assertEqual(self.c.get("/api/news/breaking", headers=far).status_code, 401)
        self.assertEqual(self.c.get("/api/news/coin/BTCUSDT", headers=far).status_code, 401)

    def test_viewers_may_read_the_news_and_nothing_else_new(self):
        v = {"email": "v@example.com", "accounts": ["A"]}
        self.assertTrue(viewers.allowed(v, "GET", "/api/news/breaking", {}))
        self.assertTrue(viewers.allowed(v, "GET", "/api/news/coin/BTCUSDT", {}))
        self.assertFalse(viewers.allowed(v, "POST", "/api/news/breaking", {}))
        self.assertFalse(viewers.allowed(v, "GET", "/api/news/other", {}))

class IsolationTests(unittest.TestCase):
    """The news is for reading. Nothing that decides, scores, opens, closes, learns, reports or backs up may use it."""
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def source(self, name):
        with open(os.path.join(self.ROOT, "app", name), encoding="utf-8") as f: return f.read()

    def test_the_trading_code_never_uses_the_live_news(self):
        for name in ("runner.py", "signals.py", "score.py", "strategies.py", "broker.py", "engine.py", "analysis.py", "learn.py", "learndb.py", "learnlog.py",
                     "backtest.py", "btjob.py", "history.py", "mistakes.py", "plan.py", "reports.py", "tradelog.py", "backup.py", "push.py", "macro.py",
                     "news.py", "market.py", "ops.py", "knowledge.py", "chat.py", "viewers.py"):
            self.assertNotIn("livenews", self.source(name), name)
            self.assertNotIn("live_news", self.source(name), name)

    def test_the_live_news_does_not_use_the_trading_code(self):
        text = self.source("livenews.py")
        imports = re.findall(r"^(?:from|import) .*$", text, re.M)
        self.assertEqual([i for i in imports if re.search(r"runner|signals|score|strategies|broker|learn|reports|tradelog|backup|push", i)], [])

    def test_in_main_no_line_mixes_the_live_news_with_trading_objects(self):
        lines = [l for l in self.source("main.py").splitlines() if "live_news" in l or "livenews." in l]
        self.assertGreaterEqual(len(lines), 5)
        for l in lines: self.assertNotRegex(l, r"\b(signals|broker|report_store|notifier|learndb|learn)\.")

    def test_the_older_news_the_score_reads_has_its_own_store(self):
        self.assertNotIn("Store", self.source("news.py"))
        self.assertIn("class News", self.source("news.py"))

class PageTests(unittest.TestCase):
    ROOT = IsolationTests.ROOT

    def page(self, name):
        with open(os.path.join(self.ROOT, "app", "static", name), encoding="utf-8") as f: return f.read()

    def test_coin_news_sits_right_under_the_analysis(self):
        t = self.page("coin.html")
        a, n, p = t.index('id="analysis"'), t.index('id="liveNews"'), t.index('id="patterns"')
        self.assertLess(a, n)
        self.assertLess(n, p)
        self.assertEqual(t.count('id="newsBody"'), 1)
        self.assertIn("/api/news/coin/${S}", t)
        self.assertIn("n.pkt", t)

    def test_coin_page_no_longer_draws_the_old_news_list(self):
        self.assertNotIn("d.news.length", self.page("coin.html"))

    def test_research_page_has_the_breaking_feed(self):
        t = self.page("research.html")
        self.assertIn("Breaking market news", t)
        self.assertIn("/api/news/breaking", t)
        self.assertIn("n.pkt", t)
        self.assertIn("JUST IN", t)

    def test_headlines_are_written_as_text_not_html(self):
        for name in ("coin.html", "research.html"):
            t = self.page(name)
            start = t.index("function newsTick") if "function newsTick" in t else t.index("function breakingTick")
            self.assertNotIn("innerHTML", t[start:])

if __name__ == "__main__":
    unittest.main()
