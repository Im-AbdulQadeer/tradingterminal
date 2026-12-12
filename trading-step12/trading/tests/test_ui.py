import re
import unittest

from fastapi.testclient import TestClient

from app import main

PAGES = ("home", "coin", "upcoming", "research", "history", "reports", "learning", "knowledge", "notifications")
LINKS = ("/", "/upcoming", "/history", "/research", "/reports", "/learning", "/knowledge")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class UiTest(unittest.TestCase):
    def test_every_page_gets_theme_and_menu(self):
        for name in PAGES:
            html = main.page(name).body.decode()
            self.assertLess(html.index("</style>"), html.index("/static/theme.css"), name)
            self.assertLess(html.index("/static/ui.js"), html.index("/static/notify.js"), name)

    def test_step12_files_are_versioned_so_phones_load_the_new_look(self):
        for name in PAGES:
            html = main.page(name).body.decode()
            self.assertIn("/static/theme.css?v=12", html, name)
            self.assertIn("/static/ui.js?v=12", html, name)

    def test_theme_is_chosen_before_the_page_paints(self):
        """The small inline script sets dark (default) or light from the saved choice, before the style sheet, so nothing flashes."""
        for name in PAGES:
            html = main.page(name).body.decode()
            self.assertIn('setAttribute("data-theme"', html, name)
            self.assertLess(html.index('setAttribute("data-theme"'), html.index("/static/theme.css"), name)

    def test_both_themes_define_every_colour(self):
        css = read("app/static/theme.css")
        dark = re.search(r":root\{(.*?)\n\}", css, re.S).group(1)
        light = re.search(r":root\[data-theme=light\]\{(.*?)\n\}", css, re.S).group(1)
        names = lambda block: set(re.findall(r"(--[a-z0-9]+):", block))
        needed = {"--bg", "--card", "--ink", "--dim", "--accent", "--up", "--down", "--warn", "--grid", "--line", "--chip", "--surface", "--aura", "--glass"}
        self.assertLessEqual(needed, names(dark))
        self.assertLessEqual(needed, names(light))
        self.assertIn("color-scheme:dark", dark)
        self.assertIn("color-scheme:light", light)

    def test_chart_colours_are_plain_hex(self):
        """overlays.js turns these six into numbers, so they must stay #rrggbb in both themes."""
        css = read("app/static/theme.css")
        for block in (re.search(r":root\{(.*?)\n\}", css, re.S).group(1), re.search(r":root\[data-theme=light\]\{(.*?)\n\}", css, re.S).group(1)):
            for var in ("--up", "--down", "--accent", "--dim", "--ink", "--card"):
                self.assertRegex(block, var + r":#[0-9a-fA-F]{6}[;}]")

    def test_menu_has_every_page_an_icon_and_the_theme_switch(self):
        js, css = read("app/static/ui.js"), read("app/static/theme.css")
        for link in LINKS:
            self.assertIn(f"['{link}'", js)
            self.assertIn(f'#appnav a[href="{link}"]', css, link)
        self.assertIn('#appnav a[href="/notifications"]', css)       # added by notify.js
        self.assertIn("themebtn", js)
        self.assertIn("ptheme", js)

    def test_menu_is_a_bottom_bar_on_phone_and_pc(self):
        css = read("app/static/theme.css")
        self.assertRegex(css, r"#appnav\{position:fixed;[^}]*bottom:")
        self.assertNotIn("border-right", re.search(r"@media\(min-width:900px\)\{(.*?)\n\}", css, re.S).group(1))     # no side menu on PC any more
        self.assertNotIn("padding:0 0 0 208px", css)

    def test_pages_still_hide_old_text_menus_but_keep_them_in_the_page(self):
        self.assertIn("header nav{display:none}", read("app/static/theme.css"))

    def test_home_keeps_every_id_its_script_uses(self):
        html = read("app/static/home.html")
        for ident in ("dot", "clock", "A", "B", "mode", "bal", "day", "q", "filters", "ready", "list"):
            self.assertIn(f'id="{ident}"', html, ident)
        self.assertNotIn("Close Trade", html)                         # still no big close button (brief 13.1)

    def test_coin_page_chart_follows_the_theme_switch(self):
        html = read("app/static/coin.html")
        self.assertIn('addEventListener("ptheme",theme)', html)
        for ident in ("mode", "dot", "clock", "price", "sigbar", "tools", "menu", "chart"):
            self.assertIn(f'id="{ident}"', html, ident)
        self.assertIn("TradingView", html)                            # attribution rule of the chart library

    def test_pro_and_simple_switch_rules_are_not_overridden(self):
        """The pages show or hide Pro-only parts with .pro; the new style sheet must never set display on it."""
        css = read("app/static/theme.css")
        self.assertNotRegex(css, r"\.pro\s*\{")
        self.assertNotIn("mode-pro", css)

    def test_login_and_offline_pages_use_the_new_look_and_keep_their_text(self):
        login = TestClient(main.app).get("/login", headers={"X-Forwarded-For": "203.0.113.9"})
        self.assertEqual(login.status_code, 200)
        for part in ("Open", "name=p", "type=password", 'data-theme'):
            self.assertIn(part, login.text)
        self.assertTrue("Enter password" in login.text or "Create your password" in login.text)
        offline = read("app/static/offline.html")
        self.assertIn("No connection", offline)
        self.assertIn("Try again", offline)


if __name__ == "__main__":
    unittest.main()
