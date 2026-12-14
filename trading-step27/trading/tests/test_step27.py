"""Step 27: search/filter row scrolls with the page, coin box click opens the coin page, lighter profit/loss tint."""
import os, unittest
ROOT = os.path.join(os.path.dirname(__file__), "..")
def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()
CSS = read("app", "static", "theme.css")
HOME = read("app", "static", "home.html")
TRADES = read("app", "static", "upcoming.html")

class ScrollRowTests(unittest.TestCase):
    def test_row_not_pinned(self):
        self.assertNotIn(".find{position:sticky", CSS)
        self.assertIn(".find{position:static", CSS)
    def test_no_sticky_anywhere_in_css(self):
        self.assertNotIn("position:sticky", CSS)
    def test_both_pages_have_the_row(self):
        self.assertIn('class="find"', HOME); self.assertIn('class="find"', TRADES)

class CoinClickTests(unittest.TestCase):
    def test_trades_running_trade_click_opens_coin(self):
        self.assertIn('a.onclick=e=>{if(!e.target.closest("button,details"))location="/coin/"+x.symbol}', TRADES)
    def test_click_not_swallowed_by_comment(self):
        for line in TRADES.splitlines():
            if "//" in line: self.assertNotIn("a.onclick", line.split("//", 1)[1])
    def test_home_click_opens_coin(self):
        self.assertIn('location="/coin/"+s', HOME)
    def test_inner_buttons_keep_own_action(self):
        self.assertIn("stopPropagation", TRADES); self.assertIn("stopPropagation", HOME)
    def test_boxes_show_pointer(self):
        self.assertIn(".p-home #list article,.p-upcoming article.sc{cursor:pointer}", CSS)

class LighterColourTests(unittest.TestCase):
    def test_lighter_tint_both_themes(self):
        self.assertIn(":root{--pl-a:9%;--pl-b:2%", CSS)
        self.assertIn(':root[data-theme="light"]{--pl-a:7%;--pl-b:2%', CSS)
        self.assertNotIn("--pl-a:20%", CSS); self.assertNotIn("--pl-a:15%", CSS)
    def test_softer_outline(self):
        self.assertIn("border-color:color-mix(in srgb,var(--box) 32%,var(--line))", CSS)
    def test_stylesheet_version_bumped(self):
        self.assertIn("theme.css?v=27", read("app", "main.py"))

if __name__ == "__main__":
    unittest.main()
