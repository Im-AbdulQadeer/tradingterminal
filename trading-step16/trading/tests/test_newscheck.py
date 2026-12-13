import time, types, unittest
from fastapi.testclient import TestClient
import newscheck as nc
from app import livenews as ln, main
from tests.test_livenews import NOW, MIN, rss, store

FEEDS = {n: rss((f"Bitcoin story {n}", f"https://{n}/1", NOW - (i + 1) * MIN), (f"Solana story {n}", f"https://{n}/2", NOW - (i + 5) * MIN)) for i, n in enumerate("ABCD")}

class NewsCheckTests(unittest.TestCase):
    def setUp(self):
        coins = {"BTCUSDT": {}, "SOLUSDT": {}, "ETHUSDT": {}}
        self.old = (main.market, main.live_news)
        main.market = types.SimpleNamespace(coins=coins, removed={}, status=lambda: {"coins": coins})
        main.live_news = store(FEEDS)
        main.live_news.refresh({"BTC", "SOL", "ETH"})
        self.client = TestClient(main.app)                       # no forwarded address: the server itself, like the check script
        self.old_ours, self.old_wait = nc.ours, nc.wait_first_read
        nc.ours = self.get = lambda path: self.client.get(path).json()
        nc.wait_first_read = lambda patience=90: self.get("/api/news/breaking?limit=100")

    def tearDown(self):
        nc.ours, nc.wait_first_read = self.old_ours, self.old_wait
        main.market, main.live_news = self.old

    def run_check(self):
        problems, lines = [], []
        nc.run(problems, lines.append)
        return problems, lines

    def test_a_healthy_service_passes(self):
        problems, lines = self.run_check()
        self.assertEqual(problems, [])
        self.assertTrue(any(l.startswith("breaking feed: 8 headlines from 4 of 4 feeds") for l in lines), lines)
        self.assertTrue(any(l.startswith("coin news: 8 headlines for 3 coins") for l in lines), lines)

    def test_too_few_readable_feeds_is_a_problem(self):
        main.live_news = store({**FEEDS, "A": RuntimeError("x"), "B": RuntimeError("y"), "C": RuntimeError("z")})
        main.live_news.refresh({"BTC", "SOL", "ETH"})
        problems, _ = self.run_check()
        self.assertTrue(any("only 1 of 4 news feeds" in p for p in problems), problems)

    def test_nothing_read_yet_is_a_problem(self):
        main.live_news = ln.Store({"A": "https://a"}, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
        main.live_news.refresh({"BTC"})
        problems, _ = self.run_check()
        self.assertEqual(problems, ["no news feed was read yet (waited 90 seconds)"])

    def test_no_bitcoin_news_is_a_problem(self):
        main.live_news = store({n: rss((f"Solana story {n}", f"https://{n}/2", NOW - MIN)) for n in "ABCD"})
        main.live_news.refresh({"BTC", "SOL", "ETH"})
        problems, _ = self.run_check()
        self.assertTrue(any("no news about BTC" in p for p in problems), problems)

    def test_a_wrong_order_wrong_time_or_wrong_coin_is_found(self):
        real = self.get
        def twisted(path):
            d = real(path)
            if path.startswith("/api/news/breaking"): d["items"].reverse()
            elif path.startswith("/api/news/coin/SOL"): d["items"][0]["title"] = "Bitcoin only"; d["items"][0]["pkt"] = "14 Dec 2026, 10:00:00 PKT"
            return d
        nc.ours = twisted
        nc.wait_first_read = lambda patience=90: twisted("/api/news/breaking?limit=100")
        problems, _ = self.run_check()
        self.assertTrue(any(p.startswith("breaking feed: not newest first") for p in problems), problems)
        self.assertTrue(any("is not the headline time" in p for p in problems), problems)
        self.assertTrue(any("does not name the coin" in p for p in problems), problems)

    def test_the_check_is_wired_into_check_sh(self):
        with open("check.sh") as f: text = f.read()
        self.assertIn(".venv/bin/python newscheck.py || rc=1", text)

if __name__ == "__main__":
    unittest.main()
