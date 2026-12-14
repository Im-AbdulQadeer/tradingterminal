"""Step 23: one account for the whole terminal, account-tagged notifications, and the Trades page fixes.

Nothing here may change when a trade opens or closes, a strategy, a score, the learning or the backup: the tests read the notification, display and
page code only, and the last class proves the trading files were not touched by reading their source."""
import json, os, re, shutil, subprocess, types, unittest

from app import lifecycle, main, push, viewers
from tests.test_push import NotifierBase
from tests.test_runner import RunnerBase, RES, S
from tests.test_viewer_alerts import NODE, SIGNAL, FORMING, ViewerWeb, SUB, read

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def page(name):
    return read(ROOT, "app", "static", name)


# ------------------------------------------------------------------------------------------ the one account (account.js)

class OneAccountTests(unittest.TestCase):
    js = page("account.js")

    def test_the_choice_is_kept_on_the_device_and_a_link_can_switch_it(self):
        for want in ("localStorage.getItem(KEY)", "searchParams.get('acct')", "history.replaceState", "window.Acct"): self.assertIn(want, self.js)

    def test_a_page_in_the_background_follows_a_change_made_elsewhere(self):
        for want in ("addEventListener('storage'", "'pageshow'", "visibilitychange", "location.reload()"): self.assertIn(want, self.js)

    def test_the_server_puts_it_in_the_head_of_every_page_for_the_owner_and_for_viewers(self):
        self.assertIn('<script src="/static/account.js?v=1"></script>', main.INJECT_HEAD + main.ACCOUNT_JS)
        src = read(ROOT, "app", "main.py")
        self.assertIn('"</title>" + INJECT_HEAD + ACCOUNT_JS', src)
        self.assertIn('"</title>" + VIEWER_HEAD + script + ACCOUNT_JS', src)

    def test_the_pages_without_their_own_buttons_show_which_account_they_are_in_and_have_no_switch(self):
        for name in ("upcoming", "performance", "notifications", "vnotifications"):
            html = page(name + ".html")
            self.assertIn('class="acct-pill"', html, name)
            self.assertNotIn('id="A"', html, name)
            self.assertNotIn('id="B"', html, name)

    def test_the_pages_that_show_one_account_read_the_same_choice(self):
        for name in ("home", "history", "reports", "coin"): self.assertRegex(page(name + ".html"), r'localStorage\.acc', name)
        for name in ("upcoming", "performance"): self.assertIn('localStorage.acc==="B"?"B":"A"', page(name + ".html"), name)


class AccountScriptTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_notification_link_switches_the_account_before_the_page_starts(self):
        script = r"""
const fs = require("fs"), vm = require("vm");
const store = { acc: "A" };
let url = "https://x.test/coin/BTCUSDT?acct=B&tf=5m", replaced = null, reloads = 0; const handlers = {};
const ctx = vm.createContext({ URL, localStorage: { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; } },
  location: { get href() { return url; }, reload() { reloads++; } }, history: { replaceState: (a, b, u) => { replaced = u; } },
  document: { readyState: "complete", head: { appendChild() {} }, createElement: () => ({}), querySelectorAll: () => [], addEventListener(k, f) { handlers[k] = f; }, hidden: false },
  window: { addEventListener(k, f) { handlers["w" + k] = f; } } });
ctx.window.Acct = undefined;
vm.runInContext(fs.readFileSync(process.env.JS, "utf8"), ctx);
const first = { acc: store.acc, replaced };
store.acc = "A"; handlers["wstorage"]({ key: "acc" });
console.log(JSON.stringify({ first, reloads, get: ctx.window.Acct && 0 }));
"""
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30, env=dict(os.environ, JS=os.path.join(ROOT, "app", "static", "account.js")))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["first"], {"acc": "B", "replaced": "/coin/BTCUSDT?tf=5m"})     # the switch happened and the link was cleaned
        self.assertEqual(out["reloads"], 1)                                                    # another tab changed it back: this page reloads in that account


# ------------------------------------------------------------------------------------------ notifications

class PerAccountNotesTests(NotifierBase):
    def titles(self, notes): return sorted((n["account"], n["title"].split(",")[0]) for n in notes)

    async def tick_notes(self, secs=1000):
        await self.n.tick(self.t0 + secs, self.book, self.broker)
        return self.store.latest(20)

    async def test_a_strong_signal_is_announced_to_both_accounts_each_naming_its_own(self):
        self.announce(self.signal(kind="STRONG"))
        found = await self.tick_notes()
        self.assertEqual(self.titles(found), [("A", "Account A: Signal made"), ("B", "Account B: Signal made")])
        for n in found: self.assertTrue(n["url"].endswith(f"/coin/{S}?acct={n['account']}"), n["url"])
        self.assertEqual(len({n["tag"] for n in found}), 2)                                    # two different push tags: one does not replace the other

    async def test_a_practice_signal_makes_no_note_for_any_account(self):       # step 25
        self.announce(self.signal(kind="PRACTICE"))
        self.assertEqual(await self.tick_notes(), [])

    async def test_a_trade_result_stays_in_its_own_account_and_opens_that_account(self):
        self.closed_trade("target", account="B")
        found = await self.tick_notes()
        self.assertEqual(sorted((n["account"], n["type"]) for n in found), [("B", "trade_closed"), ("B", "trade_opened")])
        for n in found:
            self.assertIn("Account B", n["title"]); self.assertNotIn("Account A", n["title"] + n["body"])
            self.assertEqual(n["url"], f"/coin/{S}?acct=B")

    async def test_a_note_of_no_account_becomes_one_note_per_account(self):
        notes = self.n.per_account(self.n.note("signal", "Signal made, Buy BTC", "Entry 100. 4 min left to enter.", "/", 1, tag="signal-1"))
        self.assertEqual(sorted((n["account"], n["title"], n["url"], n["tag"]) for n in notes),
                         [("A", "Account A: Signal made, Buy BTC", "/?acct=A", "signal-1-A"), ("B", "Account B: Signal made, Buy BTC", "/?acct=B", "signal-1-B")])

    def test_a_report_says_its_account_in_the_title_too(self):
        [n] = self.n.per_account(self.n.note("report", "Report ready", "Daily report is ready: 15 Dec (Account B)", "/reports", 1, account="B", tag="report-1"))
        self.assertEqual((n["title"], n["url"], n["tag"]), ("Account B: Report ready", "/reports?acct=B", "report-1"))

    def test_the_account_of_an_old_note_is_read_from_its_words_and_unclear_ones_belong_to_none(self):
        old = {"title": "Trade opened: BTC (Account B)", "body": "x", "account": None}
        self.assertEqual(push.account_of(old), "B")
        self.assertIsNone(push.account_of({"title": "BUY BTC", "body": "x"}))
        self.assertIsNone(push.account_of({"title": "Account A and Account B", "body": ""}))
        self.assertEqual(push.only_account([old, {"title": "BUY BTC", "body": "", "account": None}], "A"), [])

    async def test_a_test_notification_names_the_account_it_was_asked_in(self):
        n, _ = await self.n.test(self.t0, "B")
        self.assertEqual((n["title"], n["account"], n["url"]), ("Test notification (Account B)", "B", "/notifications?acct=B"))


class NotificationListTests(ViewerWeb):
    def fill(self, table="notes"):
        add = self.store.add_note if table == "notes" else self.store.add_vnote
        for i, (acct, kind) in enumerate((("A", "trade_opened"), ("B", "trade_opened"), ("A", "trade_closed"), (None, "signal"), ("B", "trade_closed"))):
            title = f"x{i} (Account {acct})" if acct else f"x{i} BUY BTC"
            add({"t": 1000 + i, "type": kind, "title": title, "body": "b", "url": "/", "symbol": "BTCUSDT", "account": acct, "tag": f"t{i}", "push": False, "practice": False})

    async def test_the_owner_list_holds_only_the_selected_account(self):
        self.fill()
        o = self.owner()
        a, b, every = (o.get(f"/api/notifications?account={x}").json() for x in ("A", "B", ""))
        self.assertEqual([n["account"] for n in a["items"]], ["A", "A"])
        self.assertEqual([n["account"] for n in b["items"]], ["B", "B"])
        self.assertEqual(len(every["items"]), 5)                                                # the popup and the push setup still ask without an account
        self.assertEqual(a["last_id"], b["last_id"])                                            # the unread number counts everything

    async def test_the_limit_counts_after_the_account_is_picked(self):
        self.fill()
        self.assertEqual(len(self.owner().get("/api/notifications?account=A&limit=1").json()["items"]), 1)

    async def test_a_viewer_with_both_accounts_sees_the_selected_one_only(self):
        self.fill("vnotes")
        c = self.viewer()
        a = c.get("/api/notifications?account=A").json()["items"]
        b = c.get("/api/notifications?account=B").json()["items"]
        self.assertEqual(sorted(n["account"] for n in a), ["A", "A"])
        self.assertEqual(sorted(n["account"] for n in b), ["B", "B"])

    async def test_the_polled_popup_feed_still_has_both_accounts(self):
        self.fill()
        j = self.owner().get("/api/notifications/poll?since=0").json()
        self.assertEqual({n["account"] for n in j["items"]}, {"A", "B", None})

    async def test_the_test_button_sends_the_selected_account(self):
        o = self.owner()
        j = o.post("/api/push/test", json={"account": "B"}).json()
        self.assertEqual(j["note"]["title"], "Test notification (Account B)")
        self.assertEqual(o.post("/api/push/test", json={"account": "Z"}).json()["note"]["title"], "Test notification")

    def test_the_page_order_is_recent_then_this_device_then_what_to_send(self):
        for name in ("notifications", "vnotifications"):
            h = page(name + ".html")
            order = [h.index(f"<h2>{t}</h2>") for t in ("Recent notifications", "This device", "What to send")]
            self.assertEqual(order, sorted(order), name)
            self.assertIn("account=", h, name)


# ------------------------------------------------------------------------------------------ performance, upcoming (server)

class PerformanceByAccountTests(ViewerWeb):
    def setUp(self):
        super().setUp()
        old = (main.life_store, main.life_stages)
        main.life_store = lifecycle.Store(os.path.join(self.dir, "life.db"))
        main.life_stages = lifecycle.Stages(main.life_store)
        self.addCleanup(lambda: setattr(main, "life_store", old[0]) or setattr(main, "life_stages", old[1]))

    async def test_the_numbers_are_for_the_selected_account_only(self):
        o = self.owner()
        both, a, b = (o.get("/api/performance" + q).json() for q in ("", "?account=A", "?account=B"))
        self.assertEqual(list(both["strategies"][0]["by_account"]), ["A", "B"])
        self.assertEqual(list(a["strategies"][0]["by_account"]), ["A"]); self.assertEqual(a["account"], "A")
        self.assertEqual(list(b["strategies"][0]["by_account"]), ["B"])
        self.assertEqual(o.get("/api/performance?account=Z").status_code, 404)

    async def test_a_viewer_cannot_ask_for_an_account_it_may_not_see(self):
        viewers.create("b@example.com", "viewer-pass-1", "B", __import__("tests.test_viewers", fromlist=["tomorrow"]).tomorrow())
        c = self.viewer("b@example.com", "B")
        self.assertEqual(c.get("/api/performance?account=A").status_code, 403)
        self.assertEqual(list(c.get("/api/performance").json()["strategies"][0]["by_account"]), ["B"])
        self.assertEqual(c.get("/api/performance?account=B").status_code, 200)

    def test_the_page_has_no_other_account_columns(self):
        h = page("performance.html")
        self.assertIn('fetch("/api/performance?account="+acc', h)
        self.assertNotIn("by_account.B", h); self.assertNotIn("B: trades", h)


class UpcomingByAccountTests(ViewerWeb):
    REQ = types.SimpleNamespace(state=types.SimpleNamespace(viewer=None))

    def test_a_setup_carries_the_selected_accounts_leverage_and_liquidation_only(self):
        for acct in ("A", "B"):
            x = main.shaped({"side": "long", "entry": 100.0, "stop": 98.0, "target": 106.0}, self.REQ, acct)
            self.assertEqual((list(x["leverage"]), list(x["liquidation"])), ([acct], [acct]))
        both = main.shaped({"side": "long", "entry": 100.0, "stop": 98.0, "target": 106.0}, self.REQ)
        self.assertEqual(list(both["leverage"]), ["A", "B"])                                    # without an account it is as before

    async def test_an_unknown_account_is_refused(self):
        self.assertEqual(self.owner().get("/api/upcoming?account=Z").status_code, 404)
        j = self.owner().get("/api/upcoming?account=B").json()
        self.assertEqual((j["account"], sorted(j)), ("B", ["account", "items", "now", "practice", "signals"]))


class SignalsOpenForEntryTests(RunnerBase):
    async def test_a_strong_signal_open_for_entry_is_listed(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        up = self.e.upcoming(self.clock())
        self.assertEqual([g["kind"] for g in up["signals"]], ["STRONG"])      # step 22 listed practice signals only, so this list stayed empty
        self.assertEqual(up["practice"], [])                                  # the old key keeps its old meaning
        self.assertEqual([g["kind"] for g in self.e.upcoming(self.clock(), "B")["signals"]], ["STRONG"])
        self.assertEqual([g["kind"] for g in self.e.upcoming(self.clock(), "A")["signals"]], ["STRONG"])

    async def test_account_b_is_not_offered_a_practice_signal_it_does_not_trade(self):
        self.run_with(self.fresh(), dict(RES, total=65))
        await self.e.evaluate(S, self.clock())
        up = self.e.upcoming(self.clock())
        self.assertEqual(([g["kind"] for g in up["signals"]], [g["kind"] for g in up["practice"]]), (["PRACTICE"], ["PRACTICE"]))
        self.assertEqual(self.e.upcoming(self.clock(), "A")["signals"], up["signals"])
        self.assertEqual(self.e.upcoming(self.clock(), "B")["signals"], [])

    async def test_forming_setups_are_listed_whatever_the_account(self):
        self.run_with(self.fresh(triggered=False, trigger=None, need="a bullish candle"), dict(RES, total=66))
        await self.e.evaluate(S, self.clock())
        for acct in (None, "A", "B"): self.assertEqual(len(self.e.upcoming(self.clock(), acct)["items"]), 1, acct)


# ------------------------------------------------------------------------------------------ the Trades page

class TradesPageSourceTests(unittest.TestCase):
    html = page("upcoming.html")

    def test_search_the_signals_dropdown_and_refresh_are_one_row_like_home(self):
        self.assertIn(".qrow{display:flex;gap:8px;align-items:center}", self.html)
        self.assertRegex(self.html, r'<div class="qrow"><input id="q"[^>]*><select id="sort"[^>]*>.*?</select><button id="resort"[^>]*>&#8635;</button></div>')
        for f in ("Open", "Buy", "Sell", "Wait"): self.assertIn(f'"{f}"', self.html)       # the four filters stay

    def test_the_trade_box_has_no_account_row_and_shows_the_live_price(self):
        body = self.html[self.html.index("function trade(x)"):self.html.index("function draw()")]
        self.assertNotIn('row("Account"', body)
        self.assertIn("liveRow(x.symbol)", body)
        self.assertIn('fetch("/api/coins"', self.html)
        self.assertIn("setTimeout(prices,1000)", self.html)

    def test_every_box_has_the_score_ring_in_the_top_right_corner(self):
        self.assertEqual(self.html.count("scoreRing(coinScore("), 2)                         # the trade box and the signal / setup box
        self.assertIn("conic-gradient(from 0deg,var(--grad1),var(--accent)", self.html)       # theme colours only
        self.assertNotRegex(self.html[self.html.index(".sc-score{"):self.html.index(".sc-top{")], r"#[0-9a-fA-F]{3,6}")

    def test_the_page_asks_for_one_account_only(self):
        self.assertIn('"/api/upcoming?account="+acc', self.html)
        self.assertIn('"/api/signals?account="+acc', self.html)
        self.assertNotIn('for(const ac of["A","B"])', self.html)

    def test_the_signals_heading_and_the_honest_empty_messages_stay(self):
        self.assertIn('<h2 id="h2">Signals open for entry</h2>', self.html)
        for text in ("No signal is open for entry.", "No setup is forming right now.", "No trade is running."): self.assertIn(text, self.html)
        self.assertIn("last.signals||last.practice||[]", self.html)


@unittest.skipUnless(shutil.which("node"), "node is not installed here; the card test runs where it is")
class TradesPageDrawTests(unittest.TestCase):
    def node(self, body, routes, acc="A"):
        script = NODE.replace("module.exports =", "const T =") + f"\nT.run('localStorage.acc = {json.dumps(acc)}');\n(async () => {{\n" + body + "\n})().catch(e => { console.error(e.stack); process.exit(1); });"
        env = dict(os.environ, ROUTES=json.dumps(routes), PAGE=os.path.join(ROOT, "app", "static", "upcoming.html"), TIMERS=os.path.join(ROOT, "app", "static", "timers.js"))
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    DRAW = "T.run(T.page);\nfor (let i = 0; i < 5; i++) await T.settle();\n"
    HOLD = {"w": "HOLD", "side": "long", "score": 81, "pnl": 1.5, "trade": {"entry": 100, "target": 106, "stop": 98, "opened": 1}, "timers": None}
    CARDS = {"BTCUSDT": HOLD, "ETHUSDT": {"w": "WAIT", "side": "short", "score": 64}}
    STRONG = {**SIGNAL, "id": 9, "kind": "STRONG", "score": 88, "traded": {"A": True}}

    def routes(self, acct, **more):
        return {f"/api/upcoming?account={acct}": {"now": 1_000_000, "items": [FORMING], "practice": [], "signals": [self.STRONG], **more},
                f"/api/signals?account={acct}": {"now": 1_000_000, "cards": self.CARDS}}

    def test_a_strong_signal_and_a_forming_setup_are_both_drawn(self):
        out = self.node(self.DRAW + """
const sig = T.els.prac.children[0], form = T.els.list.children[0];
console.log(JSON.stringify({ sig: sig.find("sc-state").map(t => t.textContent), form: form.find("sc-state").map(t => t.textContent), follow: sig.find("sc-followbtn").map(t => t.textContent), h: [T.els.h1.textContent, T.els.h2.textContent],
  ring: [sig.find("sc-score")[0].textContent, form.find("sc-score")[0].textContent], none: form.find("sc-score")[0].className }));
""", self.routes("A"))
        self.assertEqual(out["sig"], ["Confirmed"]); self.assertEqual(out["follow"], ["☆ Follow"])   # step 28 slim box
        self.assertEqual(out["form"], ["Not confirmed"])
        self.assertEqual(out["h"], ["Forming setups (1)", "Signals open for entry (1)"])
        self.assertEqual(out["ring"], ["81", "64"])                                # the coin's score from the selected account's card

    def test_the_ring_shows_the_coins_score_from_the_selected_accounts_card(self):
        routes = self.routes("A")
        routes["/api/signals?account=A"]["cards"] = {"BTCUSDT": {**self.HOLD, "score": 81}, "ETHUSDT": {"w": "WAIT", "side": "short", "score": 64}}
        out = self.node(self.DRAW + """
const sig = T.els.prac.children[0], form = T.els.list.children[0], run = T.els.run.children[0];
console.log(JSON.stringify({ ring: [sig.find("sc-score")[0].textContent, form.find("sc-score")[0].textContent, run.find("sc-score")[0].textContent],
  p: [sig.find("sc-score")[0].style.props["--p"], run.find("sc-score")[0].style.props["--p"]], label: run.find("sc-score")[0].attrs["aria-label"] }));
""", routes)
        self.assertEqual(out["ring"], ["81", "64", "81"])
        self.assertEqual(out["p"], [81, 81]); self.assertEqual(out["label"], "Coin score 81 out of 100")

    def test_the_trade_box_shows_the_live_price_and_it_moves_without_a_redraw(self):
        out = self.node(self.DRAW + """
const run = T.els.run.children[0];
const labels = run.find("sc-k").map(x => x.textContent);
const before = run.find("sc-live")[0].textContent;
T.run('px["BTCUSDT"] = { v: 123.45, late: false }; paintPrices()');
const mid = run.find("sc-live")[0].textContent;
T.run('px["BTCUSDT"] = { v: 120.5, late: false }; paintPrices()');
console.log(JSON.stringify({ labels, before, mid, after: run.find("sc-live")[0].textContent, cls: run.find("sc-live")[0].className, same: T.els.run.children[0] === run }));
""", self.routes("A"))
        self.assertIn("Live price", out["labels"]); self.assertNotIn("Account", out["labels"])
        self.assertEqual((out["before"], out["mid"], out["after"]), ("Unavailable", "123.45", "120.5"))
        self.assertIn("down", out["cls"]); self.assertTrue(out["same"])

    def test_account_b_sees_account_b_only(self):
        routes = self.routes("B")
        routes["/api/upcoming?account=B"]["signals"] = [{**self.STRONG, "traded": {"B": True}, "leverage": {"B": 6}, "liquidation": {"B": 85.4}}]
        routes["/api/upcoming?account=B"]["items"] = [{**FORMING, "leverage": {"A": 3, "B": 6}, "liquidation": {"A": 3250.0, "B": 2850.0}}]
        out = self.node(self.DRAW + """
const sig = T.els.prac.children[0], form = T.els.list.children[0];
const rows = c => Object.fromEntries(c.find("sc-row").map(r => [r.children[0].textContent, r.children[1].textContent]));
console.log(JSON.stringify({ s: rows(sig), f: rows(form), state: sig.find("sc-state").map(t => t.textContent), all: form.textContent + sig.textContent }));
""", routes, acc="B")
        self.assertEqual(out["s"]["Leverage"], "6x")                                    # step 28: no Liquidation row
        self.assertEqual(out["s"]["Profit / Loss"], "+0.72 / −0.24 USDTat target / at stop")
        self.assertEqual(out["f"]["Leverage"], "6x")
        self.assertEqual(out["state"], ["Confirmed"])
        self.assertNotIn("Account A", out["all"]); self.assertNotIn("3250", out["all"])

    def test_only_the_selected_accounts_running_trades_are_shown(self):
        routes = self.routes("B")
        routes["/api/signals?account=B"]["cards"] = {"SOLUSDT": {**self.HOLD, "score": 70}}
        routes["/api/signals?account=A"] = {"now": 1_000_000, "cards": {"BTCUSDT": self.HOLD}}
        out = self.node(self.DRAW + "console.log(JSON.stringify({ run: T.els.run.children.map(c => c.textContent.slice(0, 12)), h: T.els.h0.textContent }));", routes, acc="B")
        self.assertEqual(out["h"], "Running trades (1)"); self.assertTrue(out["run"][0].startswith("SOL"))

    def test_nothing_forming_and_nothing_open_say_so_honestly(self):
        out = self.node(self.DRAW + "console.log(JSON.stringify({ a: T.els.list.children.map(c => c.textContent), b: T.els.prac.children.map(c => c.textContent), c: T.els.run.children.map(c => c.textContent) }));",
                        {"/api/upcoming?account=A": {"now": 1, "items": [], "practice": [], "signals": []}, "/api/signals?account=A": {"now": 1, "cards": {}}})
        self.assertEqual(out, {"a": ["No setup is forming right now."], "b": ["No signal is open for entry."], "c": ["No trade is running."]})


# ------------------------------------------------------------------------------------------ nothing in trading changed

class TradingUntouchedTests(unittest.TestCase):
    def test_the_trading_files_have_no_step_23_code(self):
        for name in ("engine.py", "broker.py", "strategies.py", "score.py", "learn.py", "backup.py", "kelly.py", "lifecycle.py", "trail.py"):
            self.assertNotIn("step 23", read(ROOT, "app", name).lower(), name)

    def test_the_runner_only_got_a_display_change(self):
        src = read(ROOT, "app", "runner.py")
        body = src[src.index("    def upcoming("):src.index("    def explain(")]
        for forbidden in ("self.b.open", "broker.open", "close_now", "self.book.add", ".event("): self.assertNotIn(forbidden, body)


if __name__ == "__main__":
    unittest.main()
