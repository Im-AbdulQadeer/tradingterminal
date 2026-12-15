import json, os, re, time, unittest
from decimal import Decimal as D
from unittest import mock
from fastapi.testclient import TestClient
from app import admin, auth, chat, engine as e, learndb, main, reports, tradelog as tl, viewers
from tests.test_history_api import Step8Base, MIN
from tests.test_runner import S, RES, candidate
from tests.test_viewers import FORM, WIN, tomorrow
from tests.test_runner import RunnerBase

LEARN = {"versions": [{"id": 3}], "active": {"id": 3, "created": 1_700_000_000_000, "rules": {"approved": [{"k": 1}, {"k": 2}]}},
         "job": {"state": "done", "done": 5, "total": 5, "finished": 1_700_000_100_000, "message": "finished"}}

class ChatBase(Step8Base):
    def term(self, **k):
        k.setdefault("learning", lambda: {"versions": [], "active": None, "job": None})
        k.setdefault("health", lambda: {"uptime": 3700, "lag_ms": 4, "delayed": 0.0, "open_a": 0, "open_b": 0, "book_signals": 0})
        return chat.Terminal(self.m, self.broker, self.e, main.report_store, 278, self.now, **k)

    def ask(self, question, state=None, **k):
        out = chat.ask(question, self.term(**k), state)
        self.assertTrue(out["ok"]); return out

    def quote(self, bid, ask):
        self.broker.quotes[S] = (D(str(bid)), D(str(ask)), self.now)

    async def open_both(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())

    def row_of(self, answer, label, nth=0):
        return [r[1] for b in answer["blocks"] if b["t"] == "kv" for r in b["rows"] if r[0] == label][nth]

class QuestionRulesTests(ChatBase):
    def topic(self, q, state=None): return self.ask(q, state)["topic"]

    def test_the_example_questions_reach_their_topic(self):
        for q, topic in (("What are my open trades?", "open"), ("How is account A doing today?", "performance"), ("What is my balance?", "balance"),
                         ("Show my last 5 trades", "history"), ("Tell me about BTC", "coin"), ("Which signals are active now?", "signals"),
                         ("Show the daily report", "reports"), ("Is the learning ready?", "learning"), ("Which mistakes cost me the most?", "mistakes"),
                         ("Is everything running well?", "health"), ("What is forming?", "upcoming"), ("Who are the biggest movers?", "movers"),
                         ("Which strategy works best?", "strategies"), ("What is the daily loss limit?", "limits"), ("any news today?", "market"),
                         ("Give me an overview", "overview"), ("help", "help"), ("hello", "hello"), ("trade #12", "trade"), ("asdf qwer", "unknown")):
            self.assertEqual(self.topic(q), topic, q)

    def test_a_word_that_is_also_a_coin_is_not_a_coin_unless_it_is_written_as_a_ticker(self):
        self.m.coins.update({"ONEUSDT": dict(self.m.coins[S]), "ETHUSDT": dict(self.m.coins[S]), "1000PEPEUSDT": dict(self.m.coins[S])})
        found = lambda q: chat.find_coin(q, self.term())
        self.assertEqual(found("show me all trades in one account"), None)
        self.assertEqual(found("how is ONE doing"), "ONEUSDT")
        self.assertEqual(found("what about eth"), "ETHUSDT")
        self.assertEqual(found("ethereum price"), "ETHUSDT")
        self.assertEqual(found("is pepe pumping"), "1000PEPEUSDT")
        self.assertEqual(found("BTCUSDT"), S)
        self.assertEqual(found("how much did I make in total"), None)

    def test_accounts_periods_and_numbers_of_trades_are_read_from_the_words(self):
        self.assertEqual(chat.find_accounts("balance of account b"), ("B",))
        self.assertEqual(chat.find_accounts("for a and b"), ("A", "B"))
        self.assertEqual(chat.find_accounts("positions in a trade"), ())
        self.assertEqual(chat.find_accounts("results for b?"), ("B",))
        self.assertEqual(chat.find_period("profit today"), (1, None))
        self.assertEqual(chat.find_period("last 7 days"), (7, None))
        self.assertEqual(chat.find_period("last 12 trades"), (None, 12))
        self.assertEqual(chat.find_period("last 500 trades"), (None, 20))
        self.assertEqual(chat.find_period("yesterday"), ("yesterday", None))
        self.assertEqual(chat.find_period("all time"), (0, None))

    def test_a_follow_up_keeps_the_topic_and_the_coin(self):
        self.finished(); self.finished(account="B")
        first = self.ask("what is my balance of account A?")
        second = self.ask("and for B?", first["state"])
        self.assertEqual((second["topic"], second["state"]["accounts"]), ("balance", ["B"]))
        self.assertIn("Account B", second["text"]); self.assertNotIn("Account A", second["text"])
        coin = self.ask("tell me about BTC")
        hist = self.ask("and its history?", coin["state"])
        self.assertEqual((hist["topic"], hist["state"]["coin"]), ("history", S))
        self.assertEqual(self.ask("and for B?")["topic"], "unknown")            # nothing to continue without a state

    def test_a_forged_state_is_ignored(self):
        for bad in ({"topic": "drop table", "accounts": ["Z"], "coin": "../../etc", "order": "x"}, "text", 5, None, {"coin": "NOPEUSDT"}, {"accounts": "AB"}):
            out = self.ask("and for B?", bad)
            self.assertEqual(out["topic"], "unknown")

    def test_pkr_is_added_only_when_asked_and_with_the_servers_rate(self):
        self.finished()
        plain = self.ask("what is my balance")["text"]
        self.assertNotIn("PKR", plain)
        s = self.broker.summary("A", self.now)
        want = f"about PKR {float(s['balance']) * 278:,.0f}"
        self.assertIn(want, self.ask("what is my balance in PKR")["text"])

    def test_empty_and_long_questions(self):
        self.assertIsNone(chat.ask("   ", self.term()))
        self.assertIsNone(chat.ask(None, self.term()))
        out = chat.ask("balance " + "x" * 5000, self.term())
        self.assertEqual(out["topic"], "balance")

class NumbersComeFromTheServerTests(ChatBase):
    def test_balance_equals_the_broker(self):
        self.finished(); self.finished(side="short", exit_bid=102.2, exit_ask=102.3, why="stop"); self.finished(account="B")
        out = self.ask("what is my balance?")
        for a in ("A", "B"):
            s = self.broker.summary(a, self.now)
            self.assertIn(f"{float(s['balance']):,.2f} USDT", out["text"])
            self.assertIn(f"{float(s['today_pnl']):+,.2f} USDT", out["text"])
        self.assertEqual(self.row_of(out, "Open trades"), "0 of 30")      # step 21: max open 30 on A

    async def test_open_trades_with_a_live_quote(self):
        await self.open_both()
        self.quote(103.0, 103.1)
        out = self.ask("what are my open trades?")
        a = next(t for t in self.broker.live if t["account"] == "A")
        want = e.close_trade(a, "now", D("103.0"), D("103.1"), a["tick"])
        row = next(r for b in out["blocks"] if b["t"] == "table" for r in b["rows"] if r[0] == "A")
        self.assertEqual(row[5]["x"], f"{float(want['net']):+,.2f} USDT")
        self.assertEqual(row[5]["tone"], "up")
        self.assertIn(f"{float(a['entry']):.2f}", row[3]); self.assertEqual(row[2], "LONG")
        self.assertIn("2 open trades", out["text"])
        self.assertEqual(len(self.ask("open trades of account B")["blocks"][2]["rows"]), 1)
        self.m.coins["ETHUSDT"] = dict(self.m.coins[S])
        self.assertIn("2 open trades on BTC", self.ask("open trades on BTC")["text"])
        self.assertIn("no open trade on ETH", self.ask("open trades on ETH")["text"])

    async def test_open_trades_without_a_live_quote_say_so_and_show_no_profit(self):
        await self.open_both()
        self.broker.quotes.clear()
        out = self.ask("what are my open trades?")
        self.assertIn("no live price", out["text"]); self.assertNotIn("P/L now: +", out["text"])
        self.assertIn("floating", self.ask("balance")["text"].lower())
        self.assertIn("a live price is missing", self.ask("balance")["text"])

    def test_no_open_trade_is_said_in_words(self):
        out = self.ask("what are my open trades?")
        self.assertIn("There is no open trade", out["text"]); self.assertEqual([b["t"] for b in out["blocks"]], ["p", "p"])

    def test_results_equal_the_trade_log_statistics(self):
        self.finished(); self.finished(side="short", exit_bid=102.2, exit_ask=102.3, why="stop"); self.finished(opened_ago=3 * 86_400_000)
        rows = tl.closed_rows(self.broker.all, "A")
        st = tl.stats(rows, 1000.0)
        out = self.ask("profit of account A all time")
        self.assertEqual(self.row_of(out, "Trades"), f"{st['n']} ({st['wins']} won, {st['losses']} lost)")
        self.assertEqual(self.row_of(out, "Net result"), f"{st['net']:+,.2f} USDT")
        self.assertEqual(self.row_of(out, "Win rate"), f"{st['win_rate'] * 100:.0f}%")
        table = next(b for b in self.ask("how much did I make on account A?")["blocks"] if b["t"] == "table")
        self.assertEqual([r[0] for r in table["rows"]], ["Today", "Last 7 days", "Last 30 days", "All time"])
        self.assertEqual(table["rows"][-1][1], 3)
        self.assertEqual(table["rows"][0][1], tl.stats(tl.pick(rows, self.now, days=1), 1000.0)["n"])

    def test_history_orders_filters_and_counts(self):
        a = self.finished(); b = self.finished(side="short", exit_bid=102.2, exit_ask=102.3, why="stop"); c = self.finished(account="B")
        out = self.ask("show my last 2 trades")
        table = next(x for x in out["blocks"] if x["t"] == "table")
        self.assertEqual(len(table["rows"]), 2); self.assertIn("3 matching trades", out["text"])
        worst = next(x for x in self.ask("show my worst trade")["blocks"] if x["t"] == "table")["rows"][0]
        self.assertEqual(worst[0], f"#{b['id']}")
        best = next(x for x in self.ask("best trades of account A")["blocks"] if x["t"] == "table")["rows"][0]
        self.assertEqual(best[0], f"#{a['id']}")
        losing = self.ask("show my losing trades")
        self.assertIn("1 matching trade (losing trades)", losing["text"])
        if tl.pkt_day(a["closed"]) == tl.pkt_day(self.now):   # near midnight the seeded trades closed yesterday
            self.assertIn("No winning trades found", self.ask("show winning trades yesterday")["text"])
            self.assertIn("No finished trades found", self.ask("show trades yesterday")["text"])
        else:
            self.assertIn("matching trades (winning trades)", self.ask("show winning trades yesterday")["text"])

    def test_one_trade_in_full(self):
        t = self.finished(why="stop", exit_bid=97.9, exit_ask=98.0)
        out = self.ask(f"explain trade #{t['id']}")
        self.assertEqual(out["topic"], "trade")
        self.assertEqual(self.row_of(out, "Net result").split(" ")[0], f"{float(t['net']):+,.2f}")
        self.assertEqual(self.row_of(out, "Exit"), f"{float(t['exit']):.2f}")
        self.assertEqual(self.row_of(out, "Exit reason"), "Stop loss hit")
        self.assertIn("Mistake tags", out["text"])
        self.assertIn("no trade with the number 999", self.ask("trade 999")["text"])

    async def test_an_open_trade_by_number(self):
        await self.open_both()
        t = self.broker.live[0]
        out = self.ask(f"trade number {t['id']}")
        self.assertEqual(self.row_of(out, "Status"), "open"); self.assertEqual(self.row_of(out, "Entry"), f"{float(t['entry']):.2f}")

    def test_a_coin_answer_has_the_market_numbers_and_the_history_of_the_coin(self):
        self.finished(); self.finished(side="short", exit_bid=102.2, exit_ask=102.3, why="stop")
        out = self.ask("tell me about bitcoin")
        self.assertEqual(out["topic"], "coin")
        self.assertEqual(self.row_of(out, "Price"), "100.00 (live)")
        self.assertEqual(self.row_of(out, "24 hour change"), "+1.00%")
        self.assertEqual(self.row_of(out, "Funding rate"), "0.0100%")
        table = next(b for b in out["blocks"] if b["t"] == "table")["rows"]
        self.assertEqual((table[0][0], table[0][1], table[0][2]), ("A", 2, 1))
        self.m.coins[S]["mark_ts"] = time.time() - 60
        self.assertIn("delayed", self.ask("BTC")["text"])
        self.m.removed = {"LUNAUSDT": "delisted"}
        self.assertIn("removed (delisted)", self.ask("LUNAUSDT")["text"])

    async def test_a_signal_and_why_an_account_did_not_take_it(self):
        self.run_with(self.fresh(), dict(RES, total=65))
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())
        out = self.ask("which signals are active now?")
        row = next(r for b in out["blocks"] if b["t"] == "table" for r in b["rows"])
        self.assertEqual((row[0], row[2], row[3], row[5]), ("BTC", "LONG", "PRACTICE", 65))
        self.assertIn("Account B did not take it", out["text"])
        self.assertIn("Account B did not take it", self.ask("why did BTC not trade?")["text"])
        self.assertIn("Practice floor today", out["text"])

    def test_no_active_signal_is_said_in_words(self):
        self.assertIn("No signal is active", self.ask("any signals?")["text"])

    async def test_forming_setups(self):
        self.run_with(candidate(triggered=False, need="a close above 101", t=self.clock()))
        await self.e.evaluate(S, self.clock())
        out = self.ask("what is forming?")
        row = next(r for b in out["blocks"] if b["t"] == "table" for r in b["rows"])
        self.assertEqual((row[0], row[1], row[4]), ("BTC", "LONG", "a close above 101"))

    def test_reports_live_and_stored(self):
        t = self.finished()
        out = self.ask("show the daily report for account A")
        want = "1 (1 won, 0 lost)" if tl.pkt_day(t["closed"]) == tl.pkt_day(self.now) else "0 (0 won, 0 lost)"   # near midnight it closed yesterday
        self.assertEqual(self.row_of(out, "Trades", 0), want)
        self.assertIn("no finished daily report has been written yet", out["text"])
        day = tl.pkt_day(self.now)
        rep = reports.build(tl.closed_rows(self.broker.all, "A"), [], "A", "daily", day, self.now)
        main.report_store.put(rep)
        out = self.ask("daily report account A")
        self.assertIn(rep["label"], out["text"]); self.assertNotIn("no finished daily report", out["text"])
        self.assertEqual(self.ask("weekly report")["title"], "Weekly report")
        self.assertIn("no stored daily report for yesterday", self.ask("yesterday's report")["text"])

    def test_learning_status_and_the_active_version(self):
        self.finished()
        out = self.ask("is the learning ready?", learning=lambda: LEARN)
        self.assertIn("Account A: LEARNING", out["text"]); self.assertIn("#3", out["text"]); self.assertIn("2 rule(s) approved", out["text"])
        self.assertIn("done, finished", out["text"])
        self.assertIn("none has been run yet", self.ask("is the learning ready?")["text"])

    def test_limits_mistakes_strategies_market_movers_health(self):
        self.finished(why="stop", exit_bid=97.9, exit_ask=98.0); self.finished(why="stop", exit_bid=97.9, exit_ask=98.0)
        lim = self.ask("limits")
        s = self.broker.summary("A", self.now)
        self.assertIn(f"{max(0.0, -float(s['today_pnl'])):.2f} USDT of {0.03 * float(s['balance']):.2f} USDT", lim["text"])   # step 21: 3% of the balance
        self.assertIn("Practice floor today", lim["text"])
        mis = self.ask("which mistakes cost me most?")
        self.assertIn("Stop loss hit", mis["text"])
        strat = next(b for b in self.ask("which strategy is best?")["blocks"] if b["t"] == "table")["rows"][0]
        self.assertEqual((strat[0], strat[1], strat[2]), ("S1", 2, 0))
        mv = self.ask("top gainers")
        self.assertIn("1 coins", mv["text"]); self.assertIn("+1.00%", mv["text"])
        h = self.ask("is everything running well?")
        self.assertEqual(self.row_of(h, "Coins loaded"), "1"); self.assertEqual(self.row_of(h, "Service running for"), "62 min")
        self.assertIn("News: not loaded yet", h["text"])
        mk = self.ask("what is the market news?")
        self.assertIn("No news is loaded yet", mk["text"]); self.assertIn("Fear and greed index: not loaded yet", mk["text"])

    def test_every_answer_has_the_same_shape(self):
        self.finished()
        for q in list(chat.EXAMPLES) + list(chat.SELFTEST) + ["BTC", "trade 1", "overview", "help", "gibberish"]:
            out = self.ask(q)
            self.assertEqual(set(out), {"ok", "topic", "title", "blocks", "text", "follow", "state", "now", "stamp"}, q)
            self.assertTrue(out["text"].strip() and out["title"] and out["stamp"].startswith("Live data from the server, "), q)
            self.assertLessEqual(len(out["follow"]), 4)
            json.dumps(out)
            for b in out["blocks"]:
                self.assertIn(b["t"], ("p", "kv", "ul", "table"))
                if b["t"] == "table": self.assertTrue(all(len(r) == len(b["head"]) for r in b["rows"]), (q, b["head"]))

class NothingIsInventedTests(ChatBase):
    def test_with_no_data_every_answer_says_so_instead_of_showing_numbers(self):
        self.assertIn("no finished trade yet", self.ask("how much did I make?")["text"])
        self.assertIn("No finished trades found", self.ask("show my last 5 trades")["text"])
        self.assertIn("no finished trade yet", self.ask("which mistakes cost me most?")["text"])
        self.assertIn("no finished trade yet", self.ask("which strategy is best?")["text"])
        bal = self.ask("what is my balance?")
        self.assertEqual(self.row_of(bal, "Balance", 0), "1,000.00 USDT"); self.assertEqual(self.row_of(bal, "Balance", 1), "10.00 USDT")
        self.assertNotIn("Net result", self.ask("profit today")["text"])

    def test_the_chat_never_changes_anything(self):
        self.finished(); self.finished(account="B")
        snap = lambda: (json.dumps(self.broker.all, default=str, sort_keys=True), len(self.broker.live), len(self.e.book.signals), len(self.e.book.shadows),
                        len(self.e.book.events), dict(self.broker.quotes), self.broker.db.execute("SELECT COUNT(*), MAX(id) FROM trades").fetchone(),
                        main.report_store.db.execute("SELECT COUNT(*) FROM reports").fetchone())
        before = snap()
        for q in list(chat.EXAMPLES) + list(chat.SELFTEST) + ["BTC", "trade 1", "overview", "reset my balance", "close all trades", "delete everything", "buy BTC now"]:
            self.ask(q)
        self.assertEqual(snap(), before)

    def test_the_module_has_no_network_no_file_and_no_writing_calls(self):
        with open("app/chat.py", encoding="utf-8") as f: src = f.read()
        for word in ("urllib", "requests", "httpx", "socket", "subprocess", "openai", "anthropic", "websockets", "os.system", "eval(", "exec("):
            self.assertNotIn(word, src, word)
        for call in (".save(", ".open(", ".close_now(", ".on_price(", ".put(", ".update_job(", ".activate(", ".rollback(", ".reset_balances(", ".execute(", " open(", "write("):
            self.assertNotIn(call, src, call)

    def test_trading_files_are_not_touched_by_this_step(self):
        for name in ("broker.py", "engine.py", "runner.py", "signals.py", "strategies.py", "score.py", "learn.py", "learndb.py", "backup.py", "reports.py"):
            with open("app/" + name, encoding="utf-8") as f: self.assertNotIn("chat", f.read().lower().replace("chart", ""), name)

class WebBase(RunnerBase):
    """The real application, owner and viewer files in a temporary folder (the same set up as the viewer tests)."""
    def setUp(self):
        super().setUp()
        self.old = (main.market, main.broker, main.signals, main.report_store, viewers.PATH, admin.PATH, auth.PATH, dict(main.fails))
        main.market, main.broker, main.signals, main.report_store = self.m, self.broker, self.e, reports.Store(os.path.join(self.dir, "r.db"))
        viewers.PATH, admin.PATH, auth.PATH = (os.path.join(self.dir, n) for n in ("viewers.db", "admin.db", "auth.json"))
        self.learning = mock.patch.object(learndb, "PATH", os.path.join(self.dir, "l.db")); self.learning.start()
        main.fails.clear(); auth.create("owner-password-1")

    def tearDown(self):
        self.learning.stop()
        main.market, main.broker, main.signals, main.report_store, viewers.PATH, admin.PATH, auth.PATH = self.old[:7]
        main.fails.clear(); main.fails.update(self.old[7])

    def client(self, ip="203.0.113.7"):
        return TestClient(main.app, base_url="https://testserver", headers={"x-forwarded-for": ip, "user-agent": WIN})

    def owner(self):
        c = self.client()
        self.assertEqual(c.post("/login", content="p=owner-password-1", headers=FORM, follow_redirects=False).status_code, 303)
        return c

    def viewer(self, visibility="AB"):
        viewers.create("fan@example.com", "viewer-pass-1", visibility, tomorrow())
        c = self.client("203.0.113.9")
        r = c.post("/login", content="e=fan@example.com&p=viewer-pass-1&v=1", headers=FORM, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/"), r.text)
        return c

class OwnerOnlyTests(WebBase):
    async def test_the_owner_opens_the_chat_page_and_asks(self):
        c = self.owner()
        r = c.get("/chat")
        self.assertEqual(r.status_code, 200)
        self.assertIn('<body class="p-chat">', r.text); self.assertIn("AI Chat", r.text)
        self.assertLess(r.text.index("</style>"), r.text.index("/static/theme.css"))
        self.assertLess(r.text.index("/static/ui.js"), r.text.index("/static/notify.js")); self.assertLess(r.text.index("/static/notify.js"), r.text.index("/static/chatnav.js"))
        self.assertIn('rel="manifest"', r.text)
        self.assertEqual(c.get("/static/chatnav.js").status_code, 200)
        a = c.post("/api/chat", json={"question": "what is my balance?"})
        self.assertEqual(a.status_code, 200); j = a.json()
        self.assertEqual((j["ok"], j["topic"]), (True, "balance")); self.assertIn("1,000.00 USDT", j["text"])
        b = c.post("/api/chat", json={"question": "and for B?", "state": j["state"]}).json()
        self.assertEqual((b["topic"], b["state"]["accounts"]), ("balance", ["B"]))
        for bad in ({}, {"question": ""}, {"question": 5}, []):
            self.assertEqual(c.post("/api/chat", json=bad).status_code, 400, bad)
        self.assertEqual(c.post("/api/chat", content="no json", headers={"content-type": "application/json"}).status_code, 400)

    async def test_a_question_that_breaks_is_an_answer_not_a_crash(self):
        c = self.owner()
        real = chat.HANDLERS["balance"]
        chat.HANDLERS["balance"] = lambda *a: 1 / 0
        try: r = c.post("/api/chat", json={"question": "balance"})
        finally: chat.HANDLERS["balance"] = real
        self.assertEqual(r.status_code, 500); self.assertIn("could not read", r.json()["error"])
        self.assertEqual(c.post("/api/chat", json={"question": "balance"}).status_code, 200)

    async def test_a_visitor_without_a_login_gets_nothing(self):
        c = self.client()
        r = c.get("/chat", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/login"))
        self.assertEqual(c.post("/api/chat", json={"question": "balance"}).status_code, 401)
        self.assertEqual(c.get("/api/chat/selftest").status_code, 401)
        self.assertEqual(c.get("/static/chatnav.js").status_code, 401)
        local = TestClient(main.app, base_url="https://testserver")           # the server itself (no forwarded address): the page and the questions are still closed
        self.assertEqual(local.get("/chat", follow_redirects=False).status_code, 303)
        self.assertEqual(local.post("/api/chat", json={"question": "balance"}).status_code, 401)
        self.assertEqual(local.get("/api/chat", follow_redirects=False).status_code, 401)
        self.assertEqual(local.get("/api/chat/selftest").status_code, 200)    # the fixed check questions for chatcheck.py, like the other check data

    async def test_a_viewer_never_gets_the_chat_page_the_link_or_any_chat_data(self):
        c = self.viewer()
        self.assertEqual(c.get("/chat", follow_redirects=False).status_code, 403)
        self.assertEqual(c.get("/api/chat").status_code, 403)
        self.assertEqual(c.post("/api/chat", json={"question": "what is my balance?"}).status_code, 403)
        self.assertEqual(c.get("/api/chat/selftest").status_code, 403)
        for path in ("/static/chatnav.js", "/static/chat.html"): self.assertEqual(c.get(path).status_code, 403, path)
        self.assertNotEqual(c.get("/static/chat.js").status_code, 200)
        for path in ("/", "/upcoming", "/history", "/reports", "/research", "/coin/BTCUSDT", "/about"):
            text = c.get(path).text.lower()
            for word in ("/chat", "chatnav", "ai chat", "api/chat"): self.assertNotIn(word, text, (path, word))
        for path in ("/static/viewer.js", "/static/theme.css"):
            self.assertNotIn("chat", c.get(path).text.lower().replace("chart", ""), path)
        self.assertNotIn("chat", c.get("/static/ui.js").text.lower())

    async def test_an_account_b_only_viewer_gets_nothing_either_and_an_expired_one_is_out(self):
        c = self.viewer("B")
        self.assertEqual(c.post("/api/chat", json={"question": "balance of account A"}).status_code, 403)
        viewers.expire(1)
        self.assertIn(c.post("/api/chat", json={"question": "balance"}).status_code, (401, 403))       # the session is over: no chat, no data

    async def test_the_public_files_do_not_mention_the_chat(self):
        for name in ("ui.js", "viewer.js", "theme.css", "sw.js", "notify.js"):
            with open("app/static/" + name, encoding="utf-8") as f: self.assertNotIn("/chat", f.read(), name)
        self.assertNotIn("/chat", main.page("about", {"accounts": ("A", "B")}).body.decode())
        self.assertIn('/static/chatnav.js', main.page("home").body.decode())
        self.assertNotIn("chatnav", main.page("home", {"accounts": ("A", "B")}).body.decode())
        self.assertIn("chatnav.js", viewers.STATIC_NO)

    async def test_the_owner_menu_gets_the_chat_link_from_chatnav(self):
        with open("app/static/chatnav.js", encoding="utf-8") as f: js = f.read()
        self.assertIn("href = '/chat'", js); self.assertIn("a[href=\"/history\"]", js); self.assertIn("aria-current", js)

class PageDesignTests(unittest.TestCase):
    def html(self):
        with open("app/static/chat.html", encoding="utf-8") as f: return f.read()

    def test_the_chat_page_uses_the_same_shell_as_the_other_pages(self):
        html = main.page("chat").body.decode()
        for part in ('<body class="p-chat">', "/static/theme.css?v=29", "/static/ui.js", "<header>", "<main>", 'name="viewport"', "Manrope"):
            self.assertIn(part, html)
        self.assertIn('?"light":"dark"', html)                              # the theme is chosen before the page paints

    def test_both_themes_work_because_the_page_uses_only_theme_colours(self):
        html = self.html()
        style = html[html.index("<style>"):html.index("</style>")]
        self.assertNotRegex(style.replace("#fff", ""), r"#[0-9a-fA-F]{3,8}\b")             # white text on the blue buttons is the only fixed colour (the other pages do the same)
        for var in ("--card", "--line", "--dim", "--accent", "--grad1"): self.assertIn(f"var({var}", html)
        with open("app/static/theme.css", encoding="utf-8") as f: css = f.read()
        for var in ("--card:", "--line:", "--dim:", "--accent:", "--up:", "--down:", "--grad1:"): self.assertGreaterEqual(css.count(var), 2, var)   # a dark and a light value
        self.assertIn(".up{color:var(--up)}", css); self.assertIn(".down{color:var(--down)}", css)           # the colours of gains and losses in answers

    def test_the_composer_stays_above_the_bottom_menu_and_nothing_is_written_as_html(self):
        html = self.html()
        self.assertIn("position:sticky;bottom:calc(96px", html)
        self.assertNotIn("innerHTML", html); self.assertNotIn("insertAdjacentHTML", html); self.assertNotIn("document.write", html)
        for part in ('id="q"', 'id="send"', 'id="log"', "/api/chat", "sessionStorage"): self.assertIn(part, html)
        self.assertNotIn("localStorage.setItem(\"chat", html)

if __name__ == "__main__":
    unittest.main()
