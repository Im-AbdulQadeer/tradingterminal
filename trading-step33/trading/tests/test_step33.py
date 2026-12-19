"""Step 33: our techniques stay ours. Viewers and the public must not see strategy names and rules, how a score is made up, the entry reason
details, the Knowledge, Research, Time Machine and learning pages and data, the checklist details or the exit rules (profit lock, trailing
stop, time limit). They still see coin, price, chart, open and closed trades, profit and loss, balance, Buy / Sell / Hold and the score number.
The owner sees everything exactly as before. The hidden fields must also be missing from the viewer's API answers, not only from the pages.
Plain python only: nothing here needs node (the server has no node)."""
import json, os, re, unittest
from app import lifecycle, main, push, reports, viewers, vpages, vshield
from tests.test_runner import S
from tests.test_viewers import WebBase, tomorrow, FORM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()

# words that tell our techniques; none of them may be in a page a viewer or a visitor gets
SECRET_WORDS = ("strateg", "S10", "Trend Momentum", "checklist", "Kelly", "shadow tracking", "Setups nobody traded", "Mistake", "mistake", "Lessons", "Score breakdown", "Time Machine",
                "Knowledge", "Learning", "Research", "Profit lock", "profit lock", "Trailing stop", "trailing stop", "Practice", "practice", "PRACTICE",
                "B13", "Still needed", "Win chance", "Expected trade length", "Longest time in trade", "risk units", "Half sold", "ATR then", "Planned entry")
# key names that must never be in a viewer's answer, whatever the route
SECRET_KEYS = ("strategy", "strategies", "by_strategy", "parts", "checklist", "grand", "b13", "kelly", "sides", "need", "expected", "max_hold_ms", "tags", "mistake",
               "mistakes", "lessons", "partial", "trail", "lock_note", "best_r", "worst_r", "avg_r", "practice", "shadow", "learning", "analysis", "patterns",
               "reason_signal", "win_chance", "limit_at")

class Pure(unittest.TestCase):
    def test_every_page_change_still_matches_the_owner_pages(self):
        for name in vpages.PAGES:
            vpages.viewer(name, read("app", "static", name + ".html"))           # raises Stale when an owner page was edited and vpages was not

    def test_a_stale_change_is_loud(self):
        with self.assertRaises(vpages.Stale): vpages.sub("abc", "x", "y")
        with self.assertRaises(vpages.Stale): vpages.sub("aa", "a", "b")
        with self.assertRaises(vpages.Stale): vpages.cut("abc", "a", "z")

    def test_viewer_pages_have_none_of_our_words(self):
        for name in ("history", "reports", "coin", "upcoming", "about", "home", "vnotifications"):
            text = main.OWNER_LINKS.sub("", vpages.viewer(name, read("app", "static", name + ".html")))
            for word in SECRET_WORDS:
                self.assertNotIn(word, text, (name, word))

    def test_the_owner_pages_are_not_changed(self):
        coin = read("app", "static", "coin.html")
        for word in ("Score breakdown", "Checklists", "Research: patterns found now", "History by strategy", "Profit lock", "Kelly fraction"): self.assertIn(word, coin, word)
        self.assertIn("Mistake", read("app", "static", "history.html")); self.assertIn("Results by strategy", read("app", "static", "reports.html"))
        self.assertIn("Still needed", read("app", "static", "upcoming.html")); self.assertIn("How We Test Strategies", read("app", "static", "about.html"))
        for name in ("knowledge", "research", "learning", "strategies", "performance"): self.assertTrue(os.path.exists(os.path.join(ROOT, "app", "static", name + ".html")), name)

    def test_the_viewer_menu_has_no_research_or_performance(self):
        js = read("app", "static", "viewer.js")
        for word in ("Research", "Performance", "Knowledge", "Learning", "Strategies", "/research", "/performance"): self.assertNotIn(word, js, word)
        self.assertIn("'History'", js); self.assertIn("'Reports'", js)

    def test_ui_js_with_the_owner_menu_is_not_public_and_not_for_viewers(self):
        self.assertNotIn("/static/ui.js", main.PUBLIC)
        self.assertIn("ui.js", viewers.STATIC_NO)

    def test_close_words(self):
        want = {"target": "target", "stop": "stop", "trailing stop": "stop", "break-even": "stop", "liquidation": "liquidation", "time limit": "closed",
                "opposite signal": "closed", "bad news": "closed", "trend break": "closed", "setup broke: structure turned": "closed", "reset": "closed", None: "closed"}
        for raw, group in want.items(): self.assertEqual(vshield.close_group(raw), group, raw)
        for text, group in (("Take profit hit", "target"), ("Stop loss hit", "stop"), ("Trailing stop hit", "stop"), ("Stopped at the entry price (break-even)", "stop"),
                            ("Liquidated", "liquidation"), ("Closed: the trend broke (EMA 20 crossed EMA 50 against the trade)", "closed"), ("Time limit reached", "closed")):
            self.assertEqual(vshield.close_group_of_text(text), group, text)
        self.assertEqual(set(vshield.CLOSE_TEXT.values()), {"Take profit hit", "Stop loss hit", "Liquidated", "Closed"})

    def test_a_row_keeps_the_money_and_loses_the_technique(self):
        r = {"id": 5, "account": "A", "symbol": "BTCUSDT", "coin": "BTC", "side": "long", "kind": "STRONG", "strategy": "S10", "tf": "1h", "score": 71, "opened": 1, "closed": 2,
             "duration_s": 1.0, "entry": 100.0, "exit": 101.0, "stop": 98.0, "target": 106.0, "qty": 1.0, "margin": 10.0, "leverage": 3, "notional": 30.0, "liquidation": 70.0,
             "risk_usdt": 1.0, "gross": 1.2, "fees": 0.1, "funding": 0.0, "net": 1.1, "roe": 11.0, "r": 1.1, "result": "win", "reason": "trailing stop",
             "reason_text": "Trailing stop hit", "tags": ["late_entry"], "mistake": "", "best_r": 2.0, "worst_r": -0.1, "best": 103.0, "worst": 99.0, "has_snapshot": True,
             "partial": {"lock": True, "r": 1.0}, "lock_note": None, "trail": [{"old": 98, "new": 100}], "reset": False}
        out = vshield.row(r)
        for k in ("net", "fees", "entry", "exit", "stop", "target", "score", "roe", "result", "symbol", "side", "leverage", "best", "worst"): self.assertIn(k, out, k)
        self.assertEqual((out["reason"], out["reason_text"]), ("stop", "Stop loss hit"))
        for k in ("kind", "strategy", "tf", "r", "tags", "mistake", "best_r", "worst_r", "partial", "trail", "lock_note", "has_snapshot"): self.assertNotIn(k, out, k)
        self.assertEqual(vshield.leaks(vshield.shape("/api/history", {"rows": [r], "summary": {"avg_r": 1, "net": 3}, "mistakes": [1]})), [])
        self.assertEqual(vshield.shape("/api/history", {"rows": [r], "summary": {"avg_r": 1, "net": 3}, "mistakes": [1]})["summary"], {"net": 3})

    def test_a_report_keeps_the_balance_and_loses_the_split(self):
        rep = {"kind": "daily", "account": "A", "period": "2025-01-01", "label": "x", "start": 1, "end": 2, "created": 3, "final": True, "balance_start": 10.0, "balance_end": 11.0,
               "all": {"n": 2, "wins": 1, "losses": 1, "win_rate": .5, "pf": 2.0, "net": 1.0, "fees": .1, "funding": 0, "avg_s": 5, "avg_r": 1.0, "best": 2, "worst": -1, "max_dd": 1, "max_dd_pct": 1},
               "strong": {"n": 1}, "practice": {"n": 1}, "best_coin": None, "worst_coin": None, "by_coin": [], "by_strategy": [{"key": "S10", "n": 2}],
               "exits": [{"key": "Trailing stop hit", "n": 1, "wins": 1, "net": 2.0}, {"key": "Stop loss hit", "n": 1, "wins": 0, "net": -1.0},
                         {"key": "Time limit reached", "n": 1, "wins": 0, "net": -0.5}, {"key": "Closed: bad news", "n": 1, "wins": 0, "net": -0.2}],
               "days": [], "mistakes": [{"text": "x"}], "lessons": ["x"], "shadow": {}, "worst": [{"id": 1}], "daily_limit": 3.0, "limit_hit": False}
        out = vshield.shape("/api/report", {"rate": 278, "report": rep})["report"]
        self.assertEqual(out["balance_end"], 11.0); self.assertEqual(out["all"]["net"], 1.0); self.assertNotIn("avg_r", out["all"])
        for k in ("strong", "practice", "by_strategy", "mistakes", "lessons", "shadow", "worst"): self.assertNotIn(k, out, k)
        self.assertEqual([(x["key"], x["n"]) for x in out["exits"]], [("Take profit hit", 0)][:0] + [("Stop loss hit", 2), ("Closed", 2)])
        self.assertEqual(vshield.leaks(out), [])

    def test_a_signal_keeps_the_plan_and_the_score(self):
        sig = {"id": 1, "symbol": "BTCUSDT", "side": "long", "word": "BUY", "kind": "STRONG", "strategy": "S10", "name": "Trend Momentum", "tf": "1h", "score": 81, "fast": False,
               "created": 1, "expires": 2, "window_s": 300, "zone_lo": 99.0, "zone_hi": 101.0, "entry": 100.0, "stop": 98.0, "target": 106.0, "rr": 3.0, "rr_net": 2.5,
               "trigger": "t", "reason": "EMA 20 crossed EMA 50", "expected": {"lo": 1, "hi": 2}, "expected_text": "x", "max_hold_ms": 5, "max_hold_text": "48 hours", "parts": [1],
               "checklist": [1], "status": "active", "end_reason": None, "blocked": {"B": "balance"}, "practice_only": False, "kelly": {"f": .2}, "grand": [1], "b13": [1],
               "traded": {"A": True}, "leverage": {"A": 3, "B": 6}, "liquidation": {"A": 70.0}, "timers": {"state": "entry", "entry_at": 2, "limit_at": 99, "close_at": 7}}
        out = vshield.signal(sig)
        for k in ("score", "entry", "stop", "target", "zone_lo", "zone_hi", "leverage", "liquidation", "word", "side", "expires", "traded", "rr_net"): self.assertIn(k, out, k)
        self.assertEqual(out["margin"], {"A": 10, "B": 2})            # the plan box can still show the profit and loss
        self.assertEqual(vshield.margins({"score": 70, "strategy": "S1"}), {"A": 10, "B": 1})
        self.assertNotIn("limit_at", out["timers"]); self.assertEqual(out["timers"]["close_at"], 7)
        for k in ("kind", "strategy", "name", "tf", "reason", "trigger", "expected", "max_hold_ms", "parts", "checklist", "blocked", "kelly", "grand", "b13", "fast"): self.assertNotIn(k, out, k)
        self.assertEqual(vshield.leaks(vshield.shape("/api/signal/BTCUSDT", {"symbol": "BTCUSDT", "signal": sig, "ended": None, "forming": [], "sides": {}, "analysis": ["x"]})), [])
        self.assertEqual(vshield.signal({**sig, "word": "WAIT", "kind": "PRACTICE"})["word"], "WAIT")

    def test_the_second_lock_removes_a_hidden_field_anywhere(self):
        data = {"a": [{"b": {"strategy": "S1", "ok": 1, "deeper": [{"parts": [1], "net": 2}]}}], "mistakes": [], "score": 9}
        self.assertEqual(vshield.drop(data), {"a": [{"b": {"ok": 1, "deeper": [{"net": 2}]}}], "score": 9})
        self.assertEqual(len(vshield.leaks(data)), 3)
        for k in ("strategy", "parts", "checklist", "kelly", "tags", "partial", "trail", "mistakes", "lessons", "learning", "analysis", "patterns"): self.assertIn(k, vshield.HIDDEN_KEYS)
        for k in ("score", "net", "entry", "stop", "target", "side", "symbol", "price", "balance", "best", "worst"): self.assertNotIn(k, vshield.HIDDEN_KEYS)   # the normal trading things stay

    def test_a_viewer_notification_says_closed_not_our_exit_rule(self):
        for raw, want in (("Closed another way: time limit. Loss -1.20 USDT.", "Closed. Loss -1.20 USDT."),
                          ("Closed another way: trailing stop. Profit +0.50 USDT.", "Stop loss hit. Profit +0.50 USDT."),
                          ("Closed another way: stopped at break-even. Profit +0.01 USDT.", "Stop loss hit. Profit +0.01 USDT."),
                          ("Closed another way: liquidated. Loss -2.00 USDT.", "Liquidated. Loss -2.00 USDT."),
                          ("Closed another way: setup broke (structure turned against the trade). Loss -0.10 USDT.", "Closed. Loss -0.10 USDT."),
                          ("Closed another way: trend break. Profit +1.00 USDT.", "Closed. Profit +1.00 USDT."),
                          ("Take profit hit. Profit +3.00 USDT.", "Take profit hit. Profit +3.00 USDT."), ("Stop loss hit. Loss -1.00 USDT.", "Stop loss hit. Loss -1.00 USDT.")):
            note = {"id": 1, "t": 1, "type": "trade_closed", "title": "Account A: Trade closed, BTC", "body": raw, "url": "/coin/BTCUSDT", "symbol": "BTCUSDT", "account": "A", "tag": "x",
                    "push": True, "practice": True}
            self.assertEqual(vshield.note_for_viewers(note)["body"], want, raw)
            self.assertEqual(vshield.plain_note(note)["body"], want, raw)
            self.assertNotIn("practice", vshield.plain_note(note))
        self.assertEqual(note["body"], "Stop loss hit. Loss -1.00 USDT.")      # the owner's note is not changed

    def test_nothing_about_trading_or_the_kelly_fix_changed(self):
        self.assertIn("-1.0 if r == 0", read("app", "kelly.py"))                # the Kelly fix of step 21
        for name in ("vshield.py", "vpages.py"):                                # the new files only shape what is shown: they never touch a trade
            text = read("app", name)
            for word in ("broker", "engine", "runner", "open_trade", "close_trade", "close_now"):
                self.assertNotIn("import " + word, text, (name, word)); self.assertNotIn("from . import " + word, text, (name, word))
        self.assertNotIn("import " + "node", read("tests", "test_step33.py")); self.assertNotIn("sub" + "process", read("tests", "test_step33.py"))

class Web(WebBase):
    def setUp(self):
        super().setUp()
        names = ("report_store", "notifier", "life_store", "life_stages")
        old = {k: getattr(main, k, None) for k in names}
        self.addCleanup(lambda: [setattr(main, k, v) for k, v in old.items()])
        main.report_store = reports.Store(os.path.join(self.dir, "r.db"))
        main.notifier = push.Notifier(push.Store(os.path.join(self.dir, "p.db")), settings_path=os.path.join(self.dir, "n.json"), viewer_targets=viewers.push_targets)
        main.life_store = lifecycle.Store(os.path.join(self.dir, "l.db"))
        main.life_stages = lifecycle.Stages(main.life_store)
        main.api_market._cache = (0, {})        # the market list is kept for one second between requests

    async def trades(self):
        """A signal, the paper trades it made on both accounts, and one closed trade on A that left through the trailing stop."""
        await self.signal()
        t = next(t for t in self.broker.live if t["account"] == "A")
        t["trail"] = [{"old": 98, "new": 100, "reason": "trailing stop", "t": self.clock()}]
        t["partial"] = {"lock": True, "r": 1.0, "qty": 0.1, "price": 102.0, "net": 0.2, "fees": 0.01, "t": self.clock()}
        t["reason_signal"], t["parts"], t["checklist"] = "EMA 20 crossed EMA 50", [{"name": "Trend", "points": 9, "max": 10}], [{"label": "Volume supports the move", "ok": True}]
        self.broker.close_now(t, "trailing stop", 100.5, 100.6, self.clock() + 60_000)
        return t

    def walk(self, client, extra=()):
        """Every answer of every API a viewer may call, as (path, json)."""
        paths = ["/api/coins", "/api/market", "/api/accounts", "/api/signals?account=A", "/api/signals?account=B", "/api/upcoming", "/api/upcoming?account=A", f"/api/signal/{S}?account=A",
                 f"/api/signal/{S}?account=B", f"/api/coin/{S}?account=A", f"/api/coin/{S}?account=B", f"/api/coin/{S}/history?account=A", "/api/history?account=A", "/api/history?account=B",
                 "/api/history?account=A&strategy=S1&kind=STRONG&reason=trailing%20stop", "/api/reports?account=A&kind=daily", "/api/reports?account=B&kind=weekly",
                 "/api/notifications", "/api/notifications/poll", "/api/news/breaking", f"/api/news/coin/{S}", *extra]
        return [(p, client.get(p)) for p in paths]

class ViewerAnswers(Web):
    async def test_no_hidden_field_in_any_answer_a_viewer_can_get(self):
        t = await self.trades()
        c = self.viewer()
        rows = c.get("/api/history?account=A").json()["rows"]
        self.assertEqual(len(rows), 1)
        for path, r in self.walk(c, (f"/api/history/{t['id']}?account=A",)):
            self.assertIn(r.status_code, (200, 404, 502), path)
            if r.headers.get("content-type", "").startswith("application/json"):
                self.assertEqual(vshield.leaks(r.json()), [], path)
                text = r.text
                for word in ("Trend Momentum", "EMA 20 crossed", "Volume supports", '"S10"', '"S1"', "trailing stop", "time limit"):
                    self.assertNotIn(word, text, (path, word))

    async def test_the_same_answers_for_the_owner_still_have_everything(self):
        t = await self.trades()
        o = self.owner()
        row = o.get("/api/history?account=A").json()["rows"][0]
        for k in ("strategy", "kind", "tf", "r", "tags", "partial", "trail", "best_r", "reason"): self.assertIn(k, row, k)
        self.assertEqual(row["reason"], "trailing stop"); self.assertEqual(row["reason_text"], "Trailing stop hit")
        d = o.get(f"/api/history/{t['id']}?account=A").json()["trade"]
        for k in ("why", "parts", "checklist", "snap", "partial", "trail"): self.assertIn(k, d, k)
        sig = o.get(f"/api/signal/{S}?account=B").json()
        for k in ("sides", "analysis", "patterns", "floor"): self.assertIn(k, sig, k)
        self.assertIn("kelly", sig["signal"] or {"kelly": 0}); self.assertIn("strategy", sig["signal"] or {"strategy": 0})
        for path in ("/api/research", "/api/performance"): self.assertEqual(o.get(path).status_code, 200, path)
        for path in ("/research", "/performance", "/knowledge", "/learning", "/strategies"): self.assertEqual(o.get(path).status_code, 200, path)
        self.assertIn("by_strategy", o.get("/api/reports?account=A&kind=daily").json()["live"])

    async def test_a_viewer_still_gets_the_normal_trading_things(self):
        t = await self.trades()
        c = self.viewer()
        sig = c.get(f"/api/signal/{S}?account=B").json()["signal"]
        for k in ("score", "entry", "stop", "target", "zone_lo", "zone_hi", "leverage", "liquidation", "word", "side", "expires", "margin"): self.assertIn(k, sig, k)
        self.assertEqual((sig["entry"], sig["stop"], sig["target"]), (100.0, 98.0, 106.0)); self.assertEqual(sig["word"], "BUY"); self.assertEqual(sig["margin"], {"A": 10, "B": 1})
        card = c.get("/api/signals?account=B").json()["cards"][S]
        self.assertEqual(card["w"], "HOLD"); self.assertIn("score", card); self.assertIn("trade", card); self.assertIn("pnl", card)
        rows = c.get("/api/history?account=A").json()
        self.assertEqual(rows["total"], 1); r = rows["rows"][0]
        for k in ("net", "fees", "entry", "exit", "stop", "target", "side", "symbol", "coin", "leverage", "margin", "result", "closed", "opened", "score", "roe"): self.assertIn(k, r, k)
        self.assertEqual((r["reason"], r["reason_text"]), ("stop", "Stop loss hit"))
        for k in ("n", "wins", "losses", "win_rate", "net", "fees", "best", "worst"): self.assertIn(k, rows["summary"], k)
        d = c.get(f"/api/history/{t['id']}?account=A").json()["trade"]
        self.assertIn("net", d); self.assertEqual(d["reason_text"], "Stop loss hit")
        coin = c.get(f"/api/coin/{S}?account=B").json()
        self.assertEqual(coin["open"]["side"], "long")
        for k in ("entry", "stop", "target", "liquidation", "margin", "leverage", "notional", "risk_usdt", "locked_margin"): self.assertIn(k, coin["open"], k)
        past = c.get(f"/api/coin/{S}?account=A").json()["trades"]
        self.assertEqual((len(past), past[0]["reason"]), (1, "stop")); self.assertIn("net", past[0])
        self.assertEqual(c.get(f"/api/coin/{S}/history?account=A").json()["total"]["trades"], 1)
        self.assertNotIn("strategies", c.get(f"/api/coin/{S}/history?account=A").json())
        acc = c.get("/api/accounts").json()
        for k in ("balance", "today", "equity", "open", "closed"): self.assertIn(k, acc["A"], k)
        self.assertIn(S, c.get("/api/coins").json()["coins"]); self.assertIn("price", c.get("/api/coins").json()["coins"][S])
        self.assertTrue(c.get(f"/api/candles/{S}?tf=15m").status_code in (200, 502, 429))        # the chart itself is open

    async def test_a_viewer_cannot_use_a_filter_to_find_a_strategy(self):
        await self.trades()
        c = self.viewer()
        everything = c.get("/api/history?account=A").json()["total"]
        for q in ("strategy=S99", "kind=PRACTICE", "strategy=S1&kind=STRONG"): self.assertEqual(c.get(f"/api/history?account=A&{q}").json()["total"], everything, q)
        o = self.owner()
        self.assertEqual(o.get("/api/history?account=A&strategy=S99").json()["total"], 0)       # the owner's filter still works
        self.assertEqual(c.get("/api/history?account=A&reason=stop").json()["total"], 1)         # a trailing stop is a stop for a viewer
        self.assertEqual(c.get("/api/history?account=A&reason=target").json()["total"], 0)
        self.assertEqual(c.get("/api/history?account=A&reason=closed").json()["total"], 0)

    async def test_the_signal_and_upcoming_answers_have_no_reasons(self):
        await self.trades()
        o = self.owner(); c = self.viewer()
        up_o, up_v = o.get("/api/upcoming").json(), c.get("/api/upcoming").json()
        self.assertIn("practice", up_o); self.assertNotIn("practice", up_v)
        for x in up_v["signals"] + up_v["items"]:
            for k in ("strategy", "name", "tf", "kind", "reason", "need", "parts", "checklist", "expected", "blocked", "fast"): self.assertNotIn(k, x, k)
        card_o = o.get("/api/signals?account=A").json()["cards"][S]
        self.assertIn("kind", card_o)
        card_v = c.get("/api/signals?account=A").json()["cards"][S]
        self.assertEqual(sorted(card_v), sorted(set(card_v) & {"w", "side", "score", "exp", "pnl", "trade", "timers", "why", "ended"}))
        self.assertNotIn("scan", c.get("/api/signals?account=A").json())
        self.m.all = {S: {"price": 100.0}}
        main.api_market._cache = (0, {})
        market = c.get("/api/market").json()["coins"][S]
        self.assertTrue(market["eligible"])

    async def test_the_not_eligible_reason_is_plain(self):
        self.m.all = {"BADUSDT": {"price": 1.0}}
        self.m.removed = {"BADUSDT": "slow non-crypto token (gold, silver, stablecoin or fiat)"}
        c, o = self.viewer(), self.owner()
        self.assertEqual(c.get("/api/market").json()["coins"]["BADUSDT"]["why"], "not available for trading")
        self.assertIn("gold", o.get("/api/market").json()["coins"]["BADUSDT"]["why"])

    async def test_the_chart_drawings_of_our_analysis_are_empty_for_a_viewer(self):
        data = {"ok": True, "n": 100, "first": 1, "last": 2, "tf_min": 15, "series": {"t": [1], "rsi": [50]}, "zones": [{"low": 1, "high": 2, "side": "support", "touches": 3, "strength": .9, "t0": 1, "t1": 2}],
                "levels": [{"kind": "pdh", "price": 5, "t": None}], "gaps": [{"t": 1}], "blocks": [{"t": 1}], "breakers": [1], "sweeps": [1], "unicorns": [1], "golden": {"x": 1},
                "structure": {"events": [1], "swings": [1]}, "candles": [1], "shapes": [1], "breakouts": [1], "retests": [1], "poles": [1], "counts": {"gaps": 1}}
        out = vshield.shape("/api/overlays/BTCUSDT", data)
        self.assertEqual(out["series"], data["series"]); self.assertEqual(out["levels"], data["levels"]); self.assertEqual(out["zones"][0], {"low": 1, "high": 2, "side": "support", "t0": 1, "t1": 2})
        for k in ("gaps", "blocks", "breakers", "sweeps", "unicorns", "candles", "shapes", "breakouts", "retests", "poles"): self.assertEqual(out[k], [], k)
        self.assertIsNone(out["golden"]); self.assertEqual(out["structure"], {"events": [], "swings": []}); self.assertEqual(out["counts"]["gaps"], 0)
        self.assertEqual(vshield.shape("/api/overlays/BTCUSDT", {"ok": False, "n": 3}), {"ok": False, "n": 3})

    async def test_the_shield_covers_a_route_nobody_listed(self):
        """A route added later that returns a hidden field still reaches a viewer without it."""
        @main.app.get("/api/zz_step33_test")
        async def zz(): return {"net": 1.5, "strategy": "S10", "deep": [{"parts": [1], "score": 70}]}
        self.addCleanup(lambda: main.app.router.routes.pop())
        o = self.owner()
        self.assertEqual(o.get("/api/zz_step33_test").json()["strategy"], "S10")
        v = self.viewer()
        self.assertEqual(v.get("/api/zz_step33_test").status_code, 403)                       # closed for a viewer anyway
        self.assertEqual(vshield.shape("/api/zz_step33_test", o.get("/api/zz_step33_test").json()), {"net": 1.5, "deep": [{"score": 70}]})

class ViewerPages(Web):
    async def test_closed_pages_and_data(self):
        c = self.viewer()
        for path in ("/research", "/performance", "/knowledge", "/learning", "/strategies", "/admin"):
            r = c.get(path, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers["location"]), (303, "/"), path)
        for path in ("/api/research", "/api/performance", "/api/knowledge", "/api/learning", "/api/learning/changes", "/api/learning/export.csv", "/api/strategies", "/api/timemachine",
                     "/api/timemachine/1", "/api/lengths", "/api/history.csv", "/static/ui.js", "/static/knowledge.html", "/static/research.html", "/static/performance.html",
                     "/static/strategies.html", "/static/learning.html"):
            self.assertEqual(c.get(path).status_code, 403, path)
        for path in ("/api/timemachine/run", "/api/strategies/retire", "/api/strategies/validate", "/api/learning/run"): self.assertEqual(c.post(path, json={}).status_code, 403, path)
        for path in ("/research", "/performance", "/api/research", "/api/performance"): self.assertFalse(viewers.allowed({"accounts": ("A", "B")}, "GET", path, {}), path)
        nobody = self.client()
        for path in ("/research", "/knowledge", "/learning", "/strategies", "/performance"): self.assertEqual(nobody.get(path, follow_redirects=False).status_code, 303, path)
        for path in ("/api/research", "/api/knowledge", "/api/performance", "/api/strategies", "/api/timemachine"): self.assertEqual(nobody.get(path).status_code, 401, path)

    async def test_the_pages_a_viewer_gets_have_none_of_our_words(self):
        await self.trades()
        c = self.viewer()
        for path in ("/", "/upcoming", "/trades", "/history", "/reports", "/about", "/notifications", f"/coin/{S}"):
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path)
            for word in SECRET_WORDS: self.assertNotIn(word, r.text, (path, word))
            for gone in ('href="/research"', 'href="/performance"', 'href="/knowledge"', 'href="/learning"', 'href="/strategies"'): self.assertNotIn(gone, r.text, (path, gone))
        coin = c.get(f"/coin/{S}").text
        self.assertIn("Overlays.KEYS.splice", coin)                                             # only the standard indicator lines are on offer
        self.assertIn("Open trade", coin); self.assertIn("Past trades", coin); self.assertIn("Trade plan", coin)
        hist = c.get("/history").text
        self.assertIn("Net USDT", hist); self.assertIn("Take profit", hist); self.assertIn("Liquidated", hist)
        self.assertNotIn("trailing", hist.lower()); self.assertNotIn("time limit", hist.lower())

    async def test_the_owner_pages_are_exactly_what_they_were(self):
        o = self.owner()
        for path, words in (("/coin/BTCUSDT", ("Score breakdown", "Checklists", "Profit lock", "Research: patterns found now", "History by strategy")),
                            ("/history", ("Mistake", "Profit lock", "Strategy", "Kind")), ("/reports", ("Results by strategy", "Strong and practice trades", "Lessons")),
                            ("/upcoming", ("Still needed",)), ("/about", ("How We Test Strategies", "Learning from closed trades")), ("/research", ("Research",)),
                            ("/knowledge", ("Knowledge",)), ("/performance", ("strateg",)), ("/learning", ("earning",)), ("/strategies", ("trateg",))):
            r = o.get(path)
            self.assertEqual(r.status_code, 200, path)
            for w in words: self.assertIn(w, r.text, (path, w))
        self.assertIn("/static/ui.js", o.get("/").text); self.assertEqual(o.get("/static/ui.js").status_code, 200)

    async def test_the_public_about_page_is_the_short_one(self):
        nobody = self.client()
        r = nobody.get("/about")
        self.assertEqual(r.status_code, 200)
        for word in SECRET_WORDS: self.assertNotIn(word, r.text, word)
        for word in ("About this terminal", "Zero Money Trading Terminal"): self.assertIn(word, r.text, word)
        self.assertIn('href="/login"', r.text)
        for gone in ("/static/ui.js", "notify.js", "manifest", "/knowledge", "/learning", "/research"): self.assertNotIn(gone, r.text, gone)
        self.assertEqual(nobody.get("/static/ui.js", follow_redirects=False).status_code, 401)
        self.assertEqual(nobody.get("/static/viewer.js").status_code, 401)
        v = self.viewer().get("/about")
        for word in SECRET_WORDS: self.assertNotIn(word, v.text, word)
        self.assertIn("viewer.js", v.text)

    async def test_the_viewer_menu_script_has_no_hidden_page(self):
        js = self.viewer().get("/static/viewer.js").text
        for word in ("Research", "Performance", "/research", "/performance"): self.assertNotIn(word, js, word)
        self.assertIn("viewer.js?v=6", main.VIEWER_END)

class ViewerAlerts(Web):
    async def test_the_notification_a_viewer_gets_says_closed_in_plain_words(self):
        await self.signal()
        n = {"id": None, "t": 1, "type": "trade_closed", "title": "Account A: Trade closed, BTC", "body": "Closed another way: trend break. Profit +1.00 USDT.", "url": "/coin/BTCUSDT",
             "symbol": "BTCUSDT", "account": "A", "tag": "closed-1", "push": False, "practice": False}
        main.notifier.store.add_vnote(dict(n))
        c = self.viewer()
        items = c.get("/api/notifications").json()["items"]
        mine = [x for x in items if x["tag"] == "closed-1"]
        self.assertTrue(mine, items)
        self.assertEqual(mine[0]["body"], "Closed. Profit +1.00 USDT.")
        for x in items + c.get("/api/notifications/poll?since=0").json()["items"]: self.assertNotIn("trend break", json.dumps(x)); self.assertNotIn("practice", x)

if __name__ == "__main__":
    unittest.main()
