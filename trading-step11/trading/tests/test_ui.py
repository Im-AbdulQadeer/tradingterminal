import unittest

from app import main


class UiTest(unittest.TestCase):
    def test_every_page_gets_theme_and_menu(self):
        for name in ("home", "coin", "upcoming", "research", "history", "reports", "learning", "knowledge", "notifications"):
            html = main.page(name).body.decode()
            self.assertLess(html.index("</style>"), html.index("/static/theme.css"), name)
            self.assertLess(html.index("/static/ui.js"), html.index("/static/notify.js"), name)
