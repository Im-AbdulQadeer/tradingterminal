"""Step 26a: look fixes only. Profit and loss colours on the coin and trade boxes, the hover outline, the score ring colours, one clean logo and
no dark strip behind the search / filter row.

Nothing here may change when a trade opens or closes, a strategy, a score, the learning, a notification or the backup: the tests read the style
sheet and the page code, run the page scripts in node, and the last class proves the trading files were not touched (and the Kelly fix is still
in app/kelly.py) by reading their source."""
import json, os, re, shutil, subprocess, sys, unittest
from unittest import mock

from app import kelly, main
from tests import test_step23 as t23
from tests.test_timers import FakeDom

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()


CSS = read("app", "static", "theme.css")
HOME = read("app", "static", "home.html")
TRADES = read("app", "static", "upcoming.html")
COIN = read("app", "static", "coin.html")
STEP = CSS[CSS.index("step 26a: look fixes only"):]          # the whole step 26a block of the style sheet


def rules(css):
    """[(selector text, body text)] of the plain rules of a piece of css (no nested blocks, comments left out)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)]


def body_of(css, selector):
    """The bodies of all the rules whose selector list holds `selector` exactly, joined (None when there is none)."""
    found = [body for sel, body in rules(css) if selector in [s.strip() for s in sel.split(",")]]
    return ";".join(found) if found else None


class LogoTests(unittest.TestCase):
    def test_one_logo_at_a_time_the_dark_one_on_dark_and_the_light_one_on_light(self):
        self.assertIn("display:none", body_of(CSS, ".homelogo img.lt"))                               # dark theme: the light picture is hidden
        self.assertIn("display:none", body_of(CSS, ':root[data-theme="light"] .homelogo img.dk'))     # light theme: the dark picture is hidden
        self.assertIn("display:block", body_of(CSS, ':root[data-theme="light"] .homelogo img.lt'))
        self.assertEqual(HOME.count('class="dk"'), 1); self.assertEqual(HOME.count('class="lt"'), 1)

    def test_the_two_pictures_have_the_same_shape_so_the_swap_never_changes_the_size(self):
        def size(name):
            with open(os.path.join(ROOT, "app", "brand", name), "rb") as f: head = f.read(24)
            return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
        self.assertEqual(size("logo.png"), size("logo-light.png"))

    def test_one_fixed_size_on_home_and_login(self):
        r = body_of(CSS, ".homelogo img")
        self.assertIn("width:var(--logo-w)", r); self.assertIn("height:calc(var(--logo-w) / 5)", r)
        self.assertIn("--logo-w:140px", CSS)
        self.assertIn("width:140px;height:28px", main.LOGIN_CSS)
        self.assertEqual(CSS.count("--logo-w:"), 1)

    def test_the_logo_is_only_on_home_and_login(self):
        for name in ("upcoming", "coin", "history", "reports"): self.assertNotIn("/icons/logo", read("app", "static", name + ".html"), name)


class FindRowTests(unittest.TestCase):
    def test_no_strip_behind_the_search_and_filter_row_of_home_and_trades(self):
        last = body_of(STEP, ".find")                                 # the step 26a rule comes last in the file, so it wins
        self.assertTrue(CSS.rindex(".find{") > CSS.index("step 26a: look fixes only"))
        self.assertIn("background:none", last)
        self.assertIn("backdrop-filter:none", last); self.assertIn("-webkit-backdrop-filter:none", last)

    def test_the_row_keeps_its_controls_and_buttons(self):
        for html in (HOME, TRADES):
            self.assertIn('class="find"', html)
            for i in ("q", "sort", "resort", "filters"): self.assertIn(f'id="{i}"', html)
        self.assertIn('const FILTERS=[["all","All"],["pin","Pinned"]];', HOME)


class BoxColourTests(unittest.TestCase):
    def test_profit_is_green_and_loss_is_red_with_the_theme_colours(self):
        for sel in (".p-home #list article.profit", ".p-upcoming article.sc.profit"): self.assertIn("--box:var(--up)", body_of(STEP, sel), sel)
        for sel in (".p-home #list article.loss", ".p-upcoming article.sc.loss"): self.assertIn("--box:var(--down)", body_of(STEP, sel), sel)
        self.assertNotRegex(STEP, r"#[0-9a-fA-F]{3,8}\b")             # theme colours only, so dark and light are both right

    def test_the_gradient_and_the_matching_outline_are_always_on(self):
        for sel in (".p-home #list article.profit", ".p-home #list article.loss", ".p-upcoming article.sc.profit", ".p-upcoming article.sc.loss",
                    "body.p-coin section.profit", "body.p-coin section.loss"):
            self.assertNotIn(":hover", sel)                            # not a hover rule: always on
            body = body_of(STEP, sel)
            self.assertIsNotNone(body, sel)
            self.assertIn("linear-gradient", body, sel)
            self.assertIn("border-color:color-mix(in srgb,var(--box)", body, sel)

    def test_dark_and_light_both_have_their_own_strength(self):
        self.assertIn(":root{--pl-a:9%", STEP)
        self.assertIn(':root[data-theme="light"]{--pl-a:7%', STEP)

    def test_the_hover_outline_follows_the_box_colour_and_is_not_blue(self):
        for sel in (".p-home #list article.profit:hover", ".p-home #list article.loss:hover", ".p-upcoming article.sc.profit:hover", ".p-upcoming article.sc.loss:hover"):
            body = body_of(STEP, sel)
            self.assertIn("border-color:color-mix(in srgb,var(--box) 70%,var(--line))", body, sel); self.assertNotIn("--accent", body, sel)
        plain = body_of(STEP, ".p-home #list article:hover")
        self.assertIn("var(--hov)", plain); self.assertNotIn("--accent", plain)
        self.assertEqual(body_of(STEP, ".p-upcoming article.sc:hover"), plain)
        self.assertNotIn("--accent", STEP[STEP.index("/* plain boxes"):STEP.index("/* the Coin page")])   # no blue anywhere in the box rules

    def test_a_signal_that_is_not_a_trade_yet_is_a_plain_box(self):
        plain = body_of(STEP, ".p-home #list article.buy")
        self.assertIn("linear-gradient", plain); self.assertNotIn("--tone", plain)
        for cls in ("sell", "hold", "close"): self.assertEqual(body_of(STEP, f".p-home #list article.{cls}"), plain)

    def test_the_coin_page_follows_profit_and_loss(self):
        self.assertIn("--tone:var(--up)", body_of(STEP, ".sigbar.profit")); self.assertIn("--tone:var(--down)", body_of(STEP, ".sigbar.loss"))
        self.assertIn("--box:var(--up)", body_of(STEP, "body.p-coin section.profit")); self.assertIn("--box:var(--down)", body_of(STEP, "body.p-coin section.loss"))
        self.assertIn("function tintTrade()", COIN)
        self.assertIn("p>=0", COIN)
        self.assertIn("panel(d);tintTrade()", COIN)                    # the colour follows the live number every second
        self.assertIn("drawBar(d);tintTrade();", COIN)                 # and survives the call-out bar being drawn again
        self.assertEqual(body_of(STEP, ".sigbar.buy"), body_of(STEP, ".sigbar.sell"))

    def test_the_home_code_only_colours_trades_that_have_a_profit_or_loss_number(self):
        self.assertIn('a.classList.add(g.pnl>=0?"profit":"loss")', HOME)
        self.assertIn('(g.w==="HOLD"||g.w==="CLOSE")&&g.pnl!=null', HOME)
        self.assertIn('a.className=off?"noteligible":cls', HOME)       # the class line of step 24 is still there

    def test_the_trades_code_colours_only_the_running_trade_boxes(self):
        body = TRADES[TRADES.index("function trade(x)"):TRADES.index("function draw()")]
        self.assertIn('(+x.g.pnl>=0?" profit":" loss")', body)
        self.assertNotIn('" profit"', TRADES[TRADES.index("function card(x,live,key)"):TRADES.index("async function tick()")])   # step 28: the Profit / Loss row is a number, the box itself stays plain


class ScoreRingTests(unittest.TestCase):
    def test_good_is_green_bad_is_red_normal_stays_blue(self):
        good, bad = body_of(TRADES, ".sc-score.good"), body_of(TRADES, ".sc-score.bad")
        self.assertIn("var(--up)", good); self.assertIn("var(--down)", bad)
        self.assertIn("conic-gradient", good); self.assertIn("conic-gradient", bad)
        self.assertIn("conic-gradient(from 0deg,var(--grad1),var(--accent)", body_of(TRADES, ".sc-score"))
        self.assertNotRegex(TRADES[TRADES.index(".sc-score{"):TRADES.index(".sc-top{")], r"#[0-9a-fA-F]{3,6}")

    def test_the_levels_are_plain(self):
        self.assertIn('n>=75?" good":n<50?" bad":""', TRADES)          # 75 is the STRONG level; under 50 cannot even make a practice signal


@unittest.skipUnless(shutil.which("node"), "node is not installed here; the page tests run where it is")
class RingAndBoxDrawTests(unittest.TestCase):
    node = t23.TradesPageDrawTests.node
    DRAW, HOLD, STRONG, CARDS, routes = (getattr(t23.TradesPageDrawTests, n) for n in ("DRAW", "HOLD", "STRONG", "CARDS", "routes"))

    def test_a_ring_is_good_bad_or_normal_by_the_coin_score(self):
        for score, want in ((88, "sc-score good"), (75, "sc-score good"), (74, "sc-score"), (50, "sc-score"), (49, "sc-score bad"), (12, "sc-score bad")):
            routes = self.routes("A"); routes["/api/signals?account=A"]["cards"] = {"BTCUSDT": {**self.HOLD, "score": score}}
            out = self.node(self.DRAW + 'const run = T.els.run.children[0]; console.log(JSON.stringify({ cls: run.find("sc-score")[0].className }));', routes)
            self.assertEqual(out["cls"], want, score)

    def test_a_missing_score_is_the_grey_ring(self):
        routes = self.routes("A"); routes["/api/signals?account=A"]["cards"] = {}
        out = self.node(self.DRAW + 'const f = T.els.list.children[0]; console.log(JSON.stringify({ cls: f.find("sc-score")[0].className }));', routes)
        self.assertEqual(out["cls"], "sc-score none")

    def test_a_running_trade_box_is_green_in_profit_and_red_in_loss_and_other_boxes_are_plain(self):
        for pnl, want in ((1.5, "sc long profit"), (0, "sc long profit"), (-0.4, "sc long loss")):
            routes = self.routes("A"); routes["/api/signals?account=A"]["cards"] = {"BTCUSDT": {**self.HOLD, "pnl": pnl}}
            out = self.node(self.DRAW + "console.log(JSON.stringify({ run: T.els.run.children[0].className, sig: T.els.prac.children[0].className, form: T.els.list.children[0].className }));", routes)
            self.assertEqual(out["run"], want, pnl)
            self.assertNotIn("profit", out["sig"] + out["form"]); self.assertNotIn("loss", out["sig"] + out["form"])

    def test_a_trade_without_a_number_is_plain(self):
        routes = self.routes("A"); routes["/api/signals?account=A"]["cards"] = {"BTCUSDT": {k: v for k, v in self.HOLD.items() if k != "pnl"}}
        out = self.node(self.DRAW + "console.log(JSON.stringify({ run: T.els.run.children[0].className }));", routes)
        self.assertEqual(out["run"], "sc long")


@unittest.skipUnless(shutil.which("node"), "node is not installed here; the page tests run where it is")
class HomeBoxDrawTests(unittest.TestCase):
    """Home run in node with a fake page whose classList really works (the shared fake one does nothing)."""
    OLD = "this.classList = {toggle() {}, add() {}, remove() {}};"
    NEW = "this.classList = {toggle() {}, remove() {}, add: c => { if (!(' ' + this.className + ' ').includes(' ' + c + ' ')) this.className += ' ' + c; }};"

    def run_home(self, cards):
        assert self.OLD in FakeDom.SCRIPT
        script = FakeDom.SCRIPT.replace(self.OLD, self.NEW).replace("module.exports =", "const T =")
        coins = {s: {"price": 10, "change": 1.0, "volume": 1e9, "delayed": False} for s in cards}
        routes = {"/api/coins": {"coins": coins}, "/api/accounts": {"A": {"balance": 1000, "today": 0, "open": 0}, "B": {"balance": 1000, "today": 0, "open": 0}, "rate": 280},
                  "/api/signals": {"now": 1, "ready": len(cards), "total": len(cards), "cards": cards}}
        body = f"""
const html = T.fs.readFileSync({json.dumps(os.path.join(ROOT, "app", "static", "home.html"))}, "utf8");
T.run(T.fs.readFileSync({json.dumps(os.path.join(ROOT, "app", "static", "timers.js"))}, "utf8"));
const [main] = T.scripts(html);
T.run(main); for (let i = 0; i < 4; i++) await T.settle();
const out = {{}};
for (const s of {json.dumps(list(cards))}) out[s] = [T.run("cards.get('" + s + "').className"), T.run("cards.get('" + s + "')._r.word.className")];
console.log(JSON.stringify(out));"""
        script += "\n(async () => {\n" + body + "\n})().catch(e => { console.error(e.stack); process.exit(1); });"
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, env=dict(os.environ, ROUTES=json.dumps(routes)))
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    def test_open_trades_take_profit_or_loss_and_signals_stay_plain(self):
        far = 99999999999999
        out = self.run_home({
            "BTCUSDT": {"w": "HOLD", "side": "long", "score": 80, "pnl": 2.5},
            "ETHUSDT": {"w": "HOLD", "side": "short", "score": 70, "pnl": -1.2},
            "SOLUSDT": {"w": "BUY", "side": "long", "score": 90, "exp": far},
            "XRPUSDT": {"w": "SELL", "side": "short", "score": 90, "exp": far},
            "ADAUSDT": {"w": "CLOSE", "side": "long", "score": 60, "pnl": -0.5, "exp": far},
            "DOGEUSDT": {"w": "HOLD", "side": "long", "score": 60},
            "BNBUSDT": {"w": "NO TRADE"}})
        self.assertEqual(out["BTCUSDT"][0], "hold profit"); self.assertEqual(out["BTCUSDT"][1], "word up")
        self.assertEqual(out["ETHUSDT"][0], "hold loss"); self.assertEqual(out["ETHUSDT"][1], "word down")      # a short in loss is red, not green
        self.assertEqual(out["ADAUSDT"][0], "close loss")
        self.assertEqual(out["SOLUSDT"][0], "buy"); self.assertEqual(out["XRPUSDT"][0], "sell")
        self.assertEqual(out["DOGEUSDT"][0], "hold")
        self.assertEqual(out["BNBUSDT"][0], "")


class NothingElseChangedTests(unittest.TestCase):
    TRADING = ("engine.py", "signals.py", "score.py", "strategies.py", "learn.py", "learndb.py", "learnlog.py", "kelly.py", "push.py", "backup.py",
               "runner.py", "broker.py", "lifecycle.py", "checklist.py", "b13.py", "trail.py", "viewers.py", "auth.py")

    def test_the_trading_files_do_not_know_about_step_26a(self):
        for name in self.TRADING: self.assertNotIn("26a", read("app", name), name)

    def test_the_kelly_fix_is_still_there(self):
        self.assertIn("f = w if r is None else (-1.0 if r == 0 else w - (1 - w) / r)", read("app", "kelly.py"))
        self.assertEqual(kelly.stats([{"closed": 1, "net": -1.0}, {"closed": 2, "net": -2.0}])["f"], -1.0)     # only losses: -1, no division by zero
        self.assertEqual(kelly.stats([{"closed": 1, "net": 1.0}])["f"], 1.0)
        self.assertIsNone(kelly.stats([]))

    def test_the_new_look_is_fetched_not_the_cached_one(self):
        self.assertIn("theme.css?v=29", main.INJECT_STYLE)


class LifeCheckLookTests(unittest.TestCase):
    """The new RESULT lines of lifecheck.py: they pass on the real files and fail when a rule is missing."""
    def served(self, css=CSS, home=HOME, trades=TRADES, coin=COIN, cards=None):
        stamp = '<link href="/static/theme.css?v=29">'
        pages = {"/": home + stamp, "/trades": trades + stamp, "/coin/BTCUSDT": coin + stamp, "/static/theme.css": css}
        def ours(path, raw=False):
            if path.startswith("/api/signals"): return {"cards": cards or {}}
            return pages[path]
        return ours

    def run_check(self, name, **kw):
        sys.path.insert(0, ROOT)
        import lifecheck as lc
        problems = []
        with mock.patch.object(lc, "ours", self.served(**kw)): getattr(lc, name)(problems, lambda s: None)
        return problems

    def test_they_pass_on_the_real_files(self):
        cards = {"BTCUSDT": {"w": "HOLD", "pnl": 1.0}, "ETHUSDT": {"w": "WAIT"}}
        for name in ("check_look_boxes", "check_look_ring", "check_look_logo_and_row"): self.assertEqual(self.run_check(name, cards=cards), [], name)

    def test_a_missing_loss_box_or_ring_or_logo_rule_is_caught(self):
        self.assertTrue(any("loss box" in p for p in self.run_check("check_look_boxes", css=CSS.replace("article.loss", "article.zzz"))))
        self.assertTrue(any("red ring" in p for p in self.run_check("check_look_ring", trades=TRADES.replace(".sc-score.bad", ".sc-score.zzz"))))
        self.assertTrue(any("light logo" in p for p in self.run_check("check_look_logo_and_row", css=CSS.replace(".homelogo img.lt{display:none}", ""))))
        self.assertTrue(any("strip" in p for p in self.run_check("check_look_logo_and_row", css=CSS + "\n.find{background:#000}")))

    def test_an_open_trade_without_a_number_is_caught(self):
        self.assertTrue(any("without a profit or loss number" in p for p in self.run_check("check_look_boxes", cards={"BTCUSDT": {"w": "HOLD"}})))


if __name__ == "__main__":
    unittest.main()
