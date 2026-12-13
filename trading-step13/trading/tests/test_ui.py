import re
import unittest

from app import main


class UiTest(unittest.TestCase):
    def test_every_page_gets_theme_and_menu(self):
        for name in ("home", "coin", "upcoming", "research", "history", "reports", "learning", "knowledge", "notifications"):
            html = main.page(name).body.decode()
            self.assertLess(html.index("</style>"), html.index("/static/theme.css"), name)
            self.assertLess(html.index("/static/ui.js"), html.index("/static/notify.js"), name)

class Step12DesignTest(unittest.TestCase):
    PAGES = ("home", "coin", "upcoming", "research", "history", "reports", "learning", "knowledge", "notifications")

    def read(self, name):
        with open("app/static/" + name, encoding="utf-8") as f: return f.read()

    def test_every_page_has_its_own_design_class_and_the_new_stylesheet(self):
        for name in self.PAGES:
            html = main.page(name).body.decode()
            self.assertIn(f'<body class="p-{name}">', html, name)
            self.assertIn("/static/theme.css?v=17", html, name)

    def test_menu_is_never_a_side_menu_and_hidden_things_stay_hidden(self):
        css = self.read("theme.css")
        self.assertNotIn("flex-direction:column;border-top:0", css)      # the step 11 side menu
        self.assertIn("[hidden]{display:none!important}", css)           # History: the closed trade box was still shown

    def test_dark_and_light_colours_are_plain_hex_for_the_charts(self):
        css = self.read("theme.css")
        self.assertIn(':root[data-theme="light"]', css)
        self.assertNotIn("prefers-color-scheme", css)
        for name in ("--up", "--down", "--accent", "--dim", "--ink", "--card", "--grid"):
            values = re.findall(name + r":(#[0-9a-f]+)[;}]", css)
            self.assertGreaterEqual(len(values), 2, name)                # one for light, one for dark

    def test_tables_of_the_chart_library_are_not_styled(self):
        css = self.read("theme.css")
        for line in css.splitlines():                                    # a bare table / td / canvas rule would break the chart
            self.assertIsNone(re.match(r"\s*(table|th|td|tr|canvas)\b[^{]*\{", line), line)

class ThemeAndAboutTest(unittest.TestCase):
    def test_dark_is_the_default_and_there_is_a_switch(self):
        self.assertIn('?"light":"dark"', main.page("home").body.decode())
        with open("app/static/ui.js", encoding="utf-8") as f: self.assertIn("themebtn", f.read())

    def test_about_is_public(self):
        self.assertIn("/about", main.PUBLIC)
        with open("app/static/about.html", encoding="utf-8") as f: self.assertIn("https://abdulqadeer.me", f.read())

class LogoAndAboutTest(unittest.TestCase):
    def test_logo_only_on_home_and_about_uses_the_shell(self):
        self.assertIn("/icons/logo.png", main.page("home").body.decode())
        for name in ("coin", "about"):
            self.assertNotIn("/icons/logo", main.page(name).body.decode(), name)
        self.assertIn('class="p-about"', main.page("about").body.decode())
        with open("app/static/ui.js", encoding="utf-8") as f: self.assertNotIn("brand-logo", f.read())
