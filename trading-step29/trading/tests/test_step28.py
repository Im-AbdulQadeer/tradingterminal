"""Step 28: mobile header one line, logo centred, balance box green/red (no blue), slim signal box, signals under Open."""
import os, unittest
ROOT = os.path.join(os.path.dirname(__file__), "..")
def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()
CSS = read("app", "static", "theme.css")
HOME = read("app", "static", "home.html")
TRADES = read("app", "static", "upcoming.html")
TAIL = CSS[CSS.rfind("step 28:"):]

class HeaderTests(unittest.TestCase):
    def test_one_line_never_wraps(self):
        self.assertIn(".p-home header .bar2{flex-wrap:nowrap}", TAIL)
        self.assertIn(".p-home header .bar2 .modebox{flex:none;margin-left:auto}", TAIL)
    def test_smaller_on_phones(self):
        self.assertIn("@media(max-width:699px)", TAIL)
        self.assertIn(".p-home header .bar2 .seg button{min-height:34px", TAIL)
        self.assertIn(".p-home header .bar2 #themebtn{width:38px", TAIL)
    def test_logo_exactly_centred(self):
        self.assertIn(".p-home header .top{grid-template-columns:minmax(0,1fr) auto minmax(0,1fr)}", TAIL)
        self.assertIn(".p-home .homelogo{justify-self:center}", TAIL)

class BalanceBoxTests(unittest.TestCase):
    def test_green_profit_red_loss_no_blue(self):
        self.assertIn(".p-home .hero.profit{--box:var(--up)}", TAIL)
        self.assertIn(".p-home .hero.loss{--box:var(--down)}", TAIL)
        self.assertNotIn("#0a6cff", TAIL); self.assertNotIn("#1c4bbd", TAIL); self.assertNotIn("#64d2ff", TAIL)
    def test_home_colours_by_today(self):
        self.assertIn('class="hero" id="hero"', HOME)
        self.assertIn('$("hero").className="hero"+(m.today>0?" profit":m.today<0?" loss":"")', HOME)

class SignalBoxTests(unittest.TestCase):
    def test_removed_parts_gone(self):
        for gone in ("sc-ladder", "sc-ring", "sc-tags", "More detail", "Reward to risk", "Risk per trade",
                     "Liquidation", "from entry", "chart\",", "Signal score", "sc-more"):
            self.assertNotIn(gone, TRADES, gone)
    def test_confirmed_and_follow_pill_under_name(self):
        self.assertIn('statusLine(live?"Confirmed":"Not confirmed",key)', TRADES)
        self.assertIn('"sc-followbtn"', TRADES)
        self.assertIn('"★ Following":"☆ Follow"', TRADES)
        self.assertIn(".sc-followbtn{", TRADES)
    def test_kept_rows_and_profit_loss_line(self):
        for row in ('row("Entry zone"', 'row("Leverage"', 'row("Target"', 'row("Stop loss"',
                    'row("Profit / Loss",pl,"at target / at stop")'):
            self.assertIn(row, TRADES, row)
    def test_box_ends_with_two_timers(self):
        self.assertIn("function timerRow(left,timers)", TRADES)
        self.assertIn('left.append(E("b","Entry"),c,E("span","left"))', TRADES)
        self.assertIn(".sc-timers .tchip:last-child{margin-left:auto}", TRADES)
    def test_click_opens_coin_page(self):
        self.assertIn('a.onclick=e=>{if(!e.target.closest("button"))location="/coin/"+x.symbol}', TRADES)

class OpenFilterTests(unittest.TestCase):
    def test_open_shows_running_then_signals(self):
        self.assertIn('filter==="open"?kind==="run"||kind==="live"', TRADES)
        self.assertLess(TRADES.index('id="run"'), TRADES.index('id="prac"'))
        self.assertLess(TRADES.index('id="prac"'), TRADES.index('id="list"'))
    def test_running_box_ends_after_timers(self):
        self.assertIn('statusLine(x.g.w==="CLOSE"?"Close now":"Trade is open",key)', TRADES)

class VersionTests(unittest.TestCase):
    def test_stylesheet_version_bumped(self):
        self.assertIn("theme.css?v=29", read("app", "main.py"))
        self.assertIn("theme.css?v=29", read("lifecheck.py"))

if __name__ == "__main__":
    unittest.main()
