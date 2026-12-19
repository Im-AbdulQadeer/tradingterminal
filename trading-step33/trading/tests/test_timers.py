"""Step 17 tests: the entry and expected-close timer chips, the self-sizing news boxes, and the stable coin order on Home.
Nothing here may change trading: the timers are display data only (proved by reading the source of the trading code)."""
import ast, json, os, re, shutil, subprocess, unittest
from unittest import mock

from app import main, runner, timers as tm, viewers
from tests.test_runner import RunnerBase, RES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAS_NODE = bool(shutil.which("node"))


def source(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()


# ------------------------------------------------------------------------------------------ the numbers (app/timers.py)

class TimerDataTests(unittest.TestCase):
    TRADE = {"opened": 1_000_000, "expected_lo": 600, "expected_hi": 1500, "max_hold_ms": 6_000_000}

    def test_an_open_trade_closes_in_the_middle_of_the_expected_length_counted_from_the_open(self):
        t = tm.for_trade(self.TRADE)
        self.assertEqual((t["state"], t["opened"], t["entry_at"], t["estimate"]), ("open", 1_000_000, None, True))
        self.assertEqual(t["close_at"], 1_000_000 + 1_050_000)                   # (600 + 1500) / 2 = 1050 seconds
        self.assertEqual((t["close_lo_at"], t["close_hi_at"]), (1_600_000, 2_500_000))
        self.assertEqual(t["limit_at"], 7_000_000)
        self.assertEqual(t["len_text"], "10 to 25 minutes")

    def test_a_signal_counts_the_entry_window_and_the_close_from_the_moment_it_was_made(self):
        g = {"created": 5_000_000, "expires": 5_240_000, "expected": {"lo": 40, "hi": 90}, "max_hold_ms": 1_800_000}
        t = tm.for_signal(g)
        self.assertEqual((t["state"], t["entry_at"], t["opened"]), ("entry", 5_240_000, None))
        self.assertEqual(t["close_at"], 5_000_000 + 65_000)
        self.assertEqual(t["limit_at"], 6_800_000)
        self.assertEqual(t["len_text"], "40 to 90 seconds")

    def test_a_forming_setup_has_no_clock_time_only_the_expected_length(self):
        t = tm.for_forming({"lo": 1800, "hi": 5400})
        self.assertEqual(t["state"], "forming")
        for k in ("entry_at", "opened", "close_at", "close_lo_at", "close_hi_at", "limit_at"): self.assertIsNone(t[k], k)
        self.assertEqual(t["len_text"], "30 to 90 minutes")

    def test_missing_or_nonsense_lengths_give_no_close_time_and_never_an_error(self):
        for lo, hi in ((None, None), (0, 10), (-5, 10), (50, 10), ("a", 3), (True, 5), (float("nan"), 4)):
            t = tm.for_trade({"opened": 1000, "expected_lo": lo, "expected_hi": hi})
            self.assertIsNone(t["close_at"], (lo, hi)); self.assertIsNone(t["len_text"], (lo, hi))
        self.assertIsNone(tm.for_trade({"expected_lo": 1, "expected_hi": 2})["close_at"])          # no open time, no clock time
        self.assertEqual(tm.for_signal({})["state"], "entry")
        self.assertEqual(tm.for_forming(None)["state"], "forming")

    def test_the_answer_is_plain_json(self):
        json.dumps([tm.for_trade(self.TRADE), tm.for_signal({"created": 1, "expires": 2, "expected": {"lo": 1, "hi": 2}}), tm.for_forming({"lo": 1, "hi": 2})])


# ------------------------------------------------------------------------------------------ the engine hands them out

class EngineTimerTests(RunnerBase):
    async def strong(self):
        self.run_with(self.fresh())
        await self.e.evaluate("BTCUSDT", self.clock())
        return self.e.active_signal("BTCUSDT")

    async def test_a_signal_nobody_has_traded_yet_shows_the_entry_window_and_the_expected_close(self):
        sig = await self.strong()
        card = self.e.cards("A", self.clock())["BTCUSDT"]
        t = card["timers"]
        self.assertEqual((card["w"], t["state"], t["entry_at"]), ("BUY", "entry", sig["expires"]))
        self.assertEqual(t["close_at"], sig["created"] + round((sig["expected"]["lo"] + sig["expected"]["hi"]) / 2 * 1000))
        self.assertEqual(t["limit_at"], sig["created"] + sig["max_hold_ms"])
        self.assertEqual(self.e.public(sig)["timers"], t)

    async def test_an_open_trade_shows_when_it_opened_and_when_it_is_expected_to_close(self):
        sig = await self.strong()
        await self.e.tick(self.clock())
        trade = [x for x in self.broker.live if x["account"] == "A"][0]
        card = self.e.cards("A", self.clock())["BTCUSDT"]
        t = card["timers"]
        self.assertEqual((card["w"], t["state"], t["opened"], t["entry_at"]), ("HOLD", "open", trade["opened"], None))
        self.assertEqual(t["close_at"], trade["opened"] + round((trade["expected_lo"] + trade["expected_hi"]) / 2 * 1000))
        self.assertEqual(t["limit_at"], trade["opened"] + trade["max_hold_ms"])
        self.assertEqual(self.e.detail("BTCUSDT", "A", self.clock())["trade"]["timers"], t)

    async def test_the_other_account_without_a_trade_still_sees_the_entry_window(self):
        self.run_with(self.fresh(), dict(RES, total=65))                  # a practice signal: only account A trades it
        await self.e.evaluate("BTCUSDT", self.clock()); await self.e.tick(self.clock())
        self.assertEqual(self.e.cards("A", self.clock())["BTCUSDT"]["timers"]["state"], "open")
        self.assertEqual(self.e.cards("B", self.clock())["BTCUSDT"]["timers"]["state"], "entry")

    async def test_nothing_to_time_means_no_chips(self):
        self.run_with(self.fresh(), dict(RES, total=40))
        await self.e.evaluate("BTCUSDT", self.clock())
        self.assertIsNone(self.e.cards("A", self.clock())["BTCUSDT"]["timers"])

    async def test_a_forming_setup_carries_only_the_expected_length(self):
        self.run_with(self.fresh(triggered=False, trigger=None, need="a bullish candle"), dict(RES, total=66))
        await self.e.evaluate("BTCUSDT", self.clock())
        self.assertIsNone(self.e.cards("A", self.clock())["BTCUSDT"]["timers"])           # Home stays compact
        row = self.e.upcoming(self.clock())["items"][0]["timers"]
        self.assertEqual((row["state"], row["len_text"], row["close_at"]), ("forming", "10 to 25 minutes", None))
        self.assertEqual(self.e.detail("BTCUSDT", "A", self.clock())["forming"][0]["timers"], row)

    async def test_practice_rows_on_the_upcoming_page_have_timers(self):
        self.run_with(self.fresh(), dict(RES, total=65))
        await self.e.evaluate("BTCUSDT", self.clock())
        self.assertEqual(self.e.upcoming(self.clock())["practice"][0]["timers"]["state"], "entry")

    async def test_a_failing_timer_never_breaks_a_screen(self):
        sig = await self.strong()
        with mock.patch.object(runner.tm, "for_signal", side_effect=KeyError("x")), mock.patch.object(runner.tm, "for_trade", side_effect=TypeError("x")):
            self.assertIsNone(self.e.public(sig)["timers"])
            self.assertIsNone(self.e.cards("A", self.clock())["BTCUSDT"]["timers"])
            self.assertEqual(self.e.cards("A", self.clock())["BTCUSDT"]["w"], "BUY")
        self.assertIsNone(self.e.safe_timers(lambda x: x["nope"], {}))

    async def test_the_timers_do_not_change_what_the_engine_does(self):
        sig = await self.strong()
        await self.e.tick(self.clock())
        before = (sorted(sig["trades"]), sig["status"], len(self.broker.live), len(self.e.book.shadows))
        for _ in range(3): self.e.cards("A", self.clock()); self.e.upcoming(self.clock()); self.e.detail("BTCUSDT", "B", self.clock())
        self.assertEqual(before, (sorted(sig["trades"]), sig["status"], len(self.broker.live), len(self.e.book.shadows)))


class TradingCodeIsUntouchedTests(unittest.TestCase):
    """Trading, signal, learning and backup code must not know the timers exist (the 7 day run is going)."""
    def test_only_the_display_methods_of_the_runner_use_the_timers(self):
        tree = ast.parse(source("app", "runner.py"))
        users = set()
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for fn in [n for n in cls.body if isinstance(n, ast.FunctionDef)]:
                if any(isinstance(n, ast.Name) and n.id == "tm" for n in ast.walk(fn)): users.add(fn.name)
        self.assertEqual(sorted(users), ["card", "detail", "forming_timers", "public"])

    def test_no_trading_signal_learning_or_backup_file_imports_the_timers(self):
        for name in sorted(os.listdir(os.path.join(ROOT, "app"))):
            if name.endswith(".py") and name not in ("runner.py", "timers.py", "vshield.py", "vpages.py"):  # step 33 display shaping only
                self.assertNotRegex(source("app", name), r"\btimers\b", name)

    def test_the_timers_module_only_reads_a_text_helper(self):
        imports = [l for l in source("app", "timers.py").splitlines() if re.match(r"\s*(import|from)\s", l)]
        self.assertEqual(imports, ["from .signals import human_range"])


# ------------------------------------------------------------------------------------------ the pages

class PageTests(unittest.TestCase):
    def test_home_upcoming_and_coin_load_the_timer_script_before_their_own_script(self):
        for name in ("home", "upcoming", "coin"):
            html = main.page(name).body.decode()
            self.assertIn("/static/timers.js?v=1", html, name)
            self.assertLess(html.index("/static/timers.js"), html.index("const $=id=>"), name)
            self.assertIn("/static/timers.js?v=1", main.page(name, {"accounts": ("A", "B")}).body.decode(), name + " (viewer)")

    def test_a_viewer_may_load_the_timer_script(self):
        self.assertTrue(viewers.allowed({"accounts": ("A",)}, "GET", "/static/timers.js", {}))

    def test_timer_words_say_estimate_not_promise(self):
        js = source("app", "static", "timers.js")
        self.assertIn("not a promise", js)
        self.assertNotIn("innerHTML", js)

    def test_research_news_boxes_size_themselves_and_stack_on_a_phone(self):
        html = source("app", "static", "research.html")
        self.assertIn('class="rs-news"', html)
        for box in ('id="breaking"', 'id="scoreNews"'): self.assertIn(box, html)
        self.assertRegex(html, r"\.rs-news>section\{flex:var\(--c,1\) 1 0;min-width:min\(100%,")   # wide as its share of the headlines; wraps (stacks) when narrow
        self.assertIn("column-count:var(--c,1)", html)
        self.assertIn("function layoutNews", html)
        self.assertIn('setProperty("--c"', html)
        self.assertNotIn("grid-template-columns:repeat(auto-fit,minmax(min(360px", html)        # the old equal columns are not set by this page

    def test_the_other_research_boxes_are_still_there(self):
        html = source("app", "static", "research.html")
        for h in ("Status", "Scheduled US news", "Live feed", "News the score reads", "Breaking market news"): self.assertIn(f"<h2>{h}</h2>", html)

    def test_coin_live_news_sizes_itself_and_the_chart_and_other_boxes_are_untouched(self):
        html = source("app", "static", "coin.html")
        self.assertIn("#liveNews.wide", html)
        self.assertIn("column-width", html)
        self.assertIn('classList.toggle("wide"', html)
        style = html[html.index("<style>"):html.index("</style>")]
        for other in ("#wrap", "#box", "#chart", "#planBody", "aside section", "#patterns", "#past"): self.assertNotIn(other, style, other)

    def test_home_never_sorts_by_itself(self):
        html = source("app", "static", "home.html")
        self.assertNotIn("arrange(", html)
        self.assertEqual(len(re.findall(r"function resort\(\)", html)), 1)
        tick = html[html.index("async function tick"):html.index("const late=")]
        self.assertNotRegex(tick, r"\.sort\(")                       # the live update never sorts
        self.assertEqual(len(re.findall(r"\bresort\(\)", tick)), 3)  # page open, account switch, one settling before the user touched anything
        self.assertIn("function syncOrder", html)                     # new coins go to the end, removed coins leave
        self.assertEqual(html.count("userSort()"), 3)                 # sort menu, list buttons, pin (the sort button is wired to userSort itself)
        self.assertIn('$("resort").onclick=userSort', html)
        self.assertIn('id="sort"', html)


# ------------------------------------------------------------------------------------------ the scripts run in node

class FakeDom:
    SCRIPT = r"""
const fs = require("fs"), vm = require("vm");
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.style = {setProperty() {}}; this.attrs = {}; this.className = ""; this.textContent = ""; this.hidden = false; this.value = ""; this._h = "";
    this.classList = {toggle() {}, add() {}, remove() {}}; this.title = ""; }
  append(...n) { this.children.push(...n); }
  appendChild(n) { this.children.push(n); return n; }
  replaceChildren(...n) { this.children = n; }
  setAttribute(k, v) { this.attrs[k] = v; }
  insertAdjacentHTML() {}
  querySelector() { return new El("x"); }
  get childNodes() { return this.children; }
  get firstChild() { return this.children[0]; }
  get lastChild() { return this.children[this.children.length - 1]; }
  set innerHTML(v) { this._h = v; }
  get innerHTML() { return this._h; }
}
const els = {};
const document = { hidden: false, head: new El("head"), body: new El("body"), documentElement: new El("html"),
  getElementById: id => els[id] || (els[id] = new El("x")), createElement: t => new El(t), querySelectorAll: () => [], addEventListener() {} };
const route = JSON.parse(process.env.ROUTES || "{}");
const state = { routes: route };
const ctx = vm.createContext({ document, localStorage: {}, location: {}, console, Date, JSON, Math, Object, Array, Set, Map, Promise, Number, String, Infinity, NaN,
  addEventListener() {}, setTimeout() {}, setInterval() {}, AbortSignal: { timeout() {} }, state,
  fetch: async url => { const k = Object.keys(state.routes).find(x => url.startsWith(x)); const body = state.routes[k];
    return { ok: !!k, status: k ? 200 : 404, json: async () => JSON.parse(JSON.stringify(body)) }; } });
ctx.window = ctx;
const run = code => vm.runInContext(code, ctx);
const scripts = html => [...html.matchAll(/<script(?![^>]*src)[^>]*>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const settle = () => new Promise(r => setImmediate(r));
module.exports = { El, els, ctx, run, scripts, settle, fs, state };
"""


@unittest.skipUnless(HAS_NODE, "node is not installed here; the chip and list tests run where it is")
class NodeTests(unittest.TestCase):
    def node(self, body, routes=None):
        script = FakeDom.SCRIPT.replace("module.exports =", "const T =") + "\n(async () => {\n" + body + "\n})().catch(e => { console.error(e.stack); process.exit(1); });"
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, env=dict(os.environ, ROUTES=json.dumps(routes or {})))
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    TIMERS = os.path.join(ROOT, "app", "static", "timers.js")

    def test_chips_count_down_in_words_a_person_can_read(self):
        out = self.node(f"""
T.run(T.fs.readFileSync({json.dumps(self.TIMERS)}, "utf8"));
const now = Date.now(), words = c => [...c.children].map(x => x.firstChild.textContent + " " + x.lastChild.textContent + (x.className.includes("t-late") ? " (late)" : ""));
const R = {{}};
R.entry = words(T.ctx.Timers.chips({{state: "entry", entry_at: now + 130000, close_at: now + 754000, limit_at: now + 4000000, len_text: "10 to 25 minutes"}}));
R.over = words(T.ctx.Timers.chips({{state: "entry", entry_at: now - 5000, close_at: now + 60000}}));
R.open = words(T.ctx.Timers.chips({{state: "open", opened: now - 312000, close_at: now + 3700000}}));
R.long = words(T.ctx.Timers.chips({{state: "open", opened: now, close_at: now + 90000000}}));
R.due = words(T.ctx.Timers.chips({{state: "open", opened: now - 900000, close_at: now - 1000, limit_at: now + 3700000}}));
R.limit = words(T.ctx.Timers.chips({{state: "open", opened: now - 900000, close_at: now - 5000, limit_at: now - 1000}}));
R.forming = words(T.ctx.Timers.chips({{state: "forming", len_text: "30 to 90 minutes"}}));
R.noest = words(T.ctx.Timers.chips({{state: "open", opened: now - 1000}}));
R.none = T.ctx.Timers.chips(null);
console.log(JSON.stringify(R));
""")
        self.assertEqual(out["entry"], ["Entry 02:10 left", "Close in ~12:34"])
        self.assertEqual(out["over"], ["Entry window over", "Close in ~01:00"])
        self.assertEqual(out["open"], ["Opened 05:12 ago", "Close in ~1:01:40"])
        self.assertEqual(out["long"], ["Opened 00:00 ago", "Close in ~1d 01h"])
        self.assertEqual(out["due"], ["Opened 15:00 ago", "Close due limit 1:01:40 (late)"])
        self.assertEqual(out["limit"], ["Opened 15:00 ago", "Time limit reached (late)"])
        self.assertEqual(out["forming"], ["Entry when it triggers", "Length 30 to 90 minutes"])
        self.assertEqual(out["noest"], ["Opened 00:01 ago", "Close no estimate"])
        self.assertIsNone(out["none"])

    HOME = os.path.join(ROOT, "app", "static", "home.html")

    def coins(self, **v):
        base = {"BTCUSDT": (100, 5.0, 900), "ETHUSDT": (50, -1.0, 800), "SOLUSDT": (20, 9.0, 700), "XRPUSDT": (1, 2.0, 600), "ADAUSDT": (2, -4.0, 500)}
        base.update(v)
        return {k: {"price": p, "change": c, "volume": vol, "delayed": False} for k, (p, c, vol) in base.items()}

    def drive(self, steps):
        """Open the real Home script against a fake exchange, then play `steps` (JS) and return what each `show()` printed."""
        routes = {"/api/coins": {"coins": self.coins()}, "/api/accounts": {"A": {}, "B": {}, "rate": 280},
                  "/api/signals": {"now": 1, "ready": 5, "total": 5, "cards": {"BTCUSDT": {"w": "BUY", "side": "long", "score": 80, "exp": 99999999999999, "timers": {"state": "entry", "entry_at": 99999999999999, "close_at": 99999999999999}}}}}
        routes["/api/accounts"] = {"A": {"balance": 1000, "today": 0, "open": 0}, "B": {"balance": 1000, "today": 0, "open": 0}, "rate": 280}
        return self.node(f"""
const html = T.fs.readFileSync({json.dumps(self.HOME)}, "utf8");
T.run(T.fs.readFileSync({json.dumps(self.TIMERS)}, "utf8"));
const [main] = T.scripts(html);
T.run(main); await T.settle(); await T.settle();
const names = () => [...T.els.list.children].map(a => a._r.name.textContent);
const word = s => T.run("cards.get('" + s + "')._r.word.textContent");
const price = s => String(T.run("cards.get('" + s + "')._r.price.textContent"));
const feed = async (coins, cards) => {{ T.state.routes["/api/coins"] = {{coins}}; if (cards) T.state.routes["/api/signals"].cards = cards; await T.run("tick(true)"); await T.settle(); await T.settle(); }};
const out = [];
{steps}
console.log(JSON.stringify(out));
""", routes)

    def test_home_coins_stay_in_place_while_values_and_signals_update(self):
        out = self.drive("""
out.push(names());                                                         // 0: the order when the page opened
const moved = {"BTCUSDT": [101, 5.5, 100], "ETHUSDT": [51, -1.5, 9e9], "SOLUSDT": [21, 8.0, 1], "XRPUSDT": [1.1, 12.0, 5e9], "ADAUSDT": [2.1, -9, 2]};
const m = {}; for (const [k, v] of Object.entries(moved)) m[k] = {price: v[0], change: v[1], volume: v[2], delayed: false};
for (let i = 0; i < 4; i++) await feed(m, {"BTCUSDT": {w: "WAIT"}, "SOLUSDT": {w: "SELL", side: "short", score: 99, exp: 99999999999999}});
out.push(names());                                                         // 1: after volumes, signals and prices all changed
out.push([price("ETHUSDT"), word("SOLUSDT"), word("BTCUSDT")]);            // 2: the values did change, in place
""")
        self.assertEqual(out[0], ["BTC", "ETH", "SOL", "XRP", "ADA"])
        self.assertEqual(out[1], out[0])                                    # nothing moved
        self.assertEqual(out[2][0], "51")
        self.assertIn("SELL", out[2][1]); self.assertEqual(out[2][2], "WAIT")

    def test_home_sorts_again_only_when_the_user_asks(self):
        out = self.drive("""
const m = {}; for (const [k, v] of Object.entries({"BTCUSDT": [101, 5.5, 100], "ETHUSDT": [51, -1.5, 9e9], "SOLUSDT": [21, 8.0, 1], "XRPUSDT": [1.1, 12.0, 5e9], "ADAUSDT": [2.1, -9, 2]})) m[k] = {price: v[0], change: v[1], volume: v[2], delayed: false};
await feed(m); out.push(names());                                          // 0: unchanged although everything moved
T.els.sort.value = "volume"; T.els.sort.onchange(); out.push(names());      // 1: the user picks 24h volume
T.els.sort.value = "gain"; T.els.sort.onchange(); out.push(names());        // 2: top gainers
T.els.sort.value = "lose"; T.els.sort.onchange(); out.push(names());        // 3: top losers
T.els.sort.value = "name"; T.els.sort.onchange(); out.push(names());        // 4: A to Z
T.els.sort.value = "smart"; T.els.sort.onchange(); out.push(names());       // 5: signals first (BTC has a BUY signal)
m.ADAUSDT.volume = 9.5e9; await feed(m); out.push(names());                // 6: live update: still the same order
T.els.resort.onclick(); out.push(names());                                 // 7: the sort button: now ADA has the most volume
""")
        self.assertEqual(out[0], ["BTC", "ETH", "SOL", "XRP", "ADA"])
        self.assertEqual(out[1], ["ETH", "XRP", "BTC", "ADA", "SOL"])
        self.assertEqual(out[2], ["XRP", "SOL", "BTC", "ETH", "ADA"])
        self.assertEqual(out[3], ["ADA", "ETH", "BTC", "SOL", "XRP"])
        self.assertEqual(out[4], ["ADA", "BTC", "ETH", "SOL", "XRP"])
        self.assertEqual(out[5][0], "BTC")
        self.assertEqual(out[6], out[5])
        self.assertEqual(out[7][:2], ["BTC", "ADA"])                          # BTC keeps its BUY signal on top, ADA now leads the rest

    def test_a_new_coin_goes_to_the_end_and_a_removed_coin_leaves_without_moving_the_rest(self):
        out = self.drive("""
const c = {};
const base = {"BTCUSDT": [100, 5, 900], "ETHUSDT": [50, -1, 800], "SOLUSDT": [20, 9, 700], "XRPUSDT": [1, 2, 600], "ADAUSDT": [2, -4, 500], "DOGEUSDT": [0.1, 1, 9e12]};
for (const [k, v] of Object.entries(base)) c[k] = {price: v[0], change: v[1], volume: v[2], delayed: false};
await feed(c); out.push(names());                                           // 0: DOGE is new, with the biggest volume: still last
delete c.ETHUSDT; await feed(c); out.push(names());                         // 1: ETH is gone, nothing else moved
""")
        self.assertEqual(out[0], ["BTC", "ETH", "SOL", "XRP", "ADA", "DOGE"])
        self.assertEqual(out[1], ["BTC", "SOL", "XRP", "ADA", "DOGE"])

    def test_a_refresh_sorts_from_the_newest_values(self):
        out = self.drive("""
const m = {}; for (const [k, v] of Object.entries({"BTCUSDT": [101, 5.5, 100], "ETHUSDT": [51, -1.5, 9e9], "SOLUSDT": [21, 8.0, 1], "XRPUSDT": [1.1, 12.0, 5e9], "ADAUSDT": [2.1, -9, 2]})) m[k] = {price: v[0], change: v[1], volume: v[2], delayed: false};
await feed(m); out.push(names());
// the page is opened again: a new script instance reads the same server data
T.run("data = {}; order = []; shownKey = null; cards.clear();");
await feed(m); out.push(names());
""")
        self.assertEqual(out[0], ["BTC", "ETH", "SOL", "XRP", "ADA"])
        self.assertEqual(out[1], ["BTC", "ETH", "XRP", "ADA", "SOL"])          # BTC: BUY signal first, then by the new volumes

    def test_the_chips_appear_on_home_cards_with_a_signal(self):
        out = self.drive("""
out.push([...T.run("cards.get('BTCUSDT')._r.tm.children")].map(c => c.firstChild.textContent));
out.push(T.run("cards.get('BTCUSDT')._r.tm.hidden"));
out.push(T.run("cards.get('ETHUSDT')._r.tm.hidden"));
""")
        self.assertEqual(out[0], ["Entry", "Close in"])
        self.assertEqual((out[1], out[2]), (False, True))


if __name__ == "__main__":
    unittest.main()
