"""Step 24: look and polish only. The tests read the served pages and style sheet (nothing is drawn here; the look was checked in a browser) and
prove the rules of the step: the side menu, the theme icon, the fixed logo, the Home coin boxes, the box sizes, About, Login and Admin."""
import os, re, tempfile, time, unittest

from app import admin, main
from tests.test_viewers import WebBase, FORM, WIN, IPHONE


def read(*parts):
    with open(os.path.join("app", *parts), encoding="utf-8") as f: return f.read()

CSS = read("static", "theme.css")


def rule(css, selector):
    """The text of the first rule that starts with `selector{`."""
    i = css.index(selector + "{")
    return css[i:css.index("}", i) + 1]


class SideMenuTests(unittest.TestCase):
    def test_no_scrollbar_line_in_either_state(self):
        r = rule(CSS, "#appnav::-webkit-scrollbar")
        self.assertIn("display:none", r)
        self.assertIn("scrollbar-width:none", CSS[CSS.index("@media(min-width:700px){\n body{padding-left"):])
        desktop = CSS[CSS.index("@media(min-width:700px){\n body{padding-left"):]
        self.assertIn("-ms-overflow-style:none", desktop)
        self.assertIn("overflow-x:hidden", desktop)

    def test_collapsed_is_a_narrow_icon_bar_and_expanded_opens_to_the_side(self):
        self.assertIn(":root[data-side=min]{--navw:78px}", CSS)           # collapsed: narrow
        self.assertIn("--navw:244px", CSS)                                 # expanded: wide, icon and name
        self.assertIn("width:var(--navw)", CSS)
        self.assertIn("transition:width", CSS)                             # it opens to the side
        self.assertIn("padding-left:calc(var(--navw) + 38px)", CSS)        # the content shifts beside it
        self.assertIn(":root[data-side=min] #appnav a", CSS)               # collapsed: only the icons (labels are hidden)

    def test_items_are_round_pills_on_glass(self):
        desktop = CSS[CSS.index("@media(min-width:700px){\n body{padding-left"):]
        self.assertIn("border-radius:999px", desktop)
        self.assertIn("backdrop-filter:blur(28px)", CSS)
        self.assertIn("border-radius:30px", desktop)

    def test_the_choice_is_remembered_and_applied_before_the_first_paint(self):
        for js in (read("static", "ui.js"), read("static", "viewer.js")):
            self.assertIn("localStorage.setItem('side'", js)
            self.assertIn("localStorage.getItem('side')", js)
            self.assertIn("'Expand'", js); self.assertIn("'Collapse'", js)
        self.assertIn('getItem("side")==="min"', main.THEME_BOOT)

    def test_chat_and_strategies_stay_owner_only(self):
        ui, viewer = read("static", "ui.js"), read("static", "viewer.js")
        self.assertNotIn("chat", ui.lower()); self.assertNotIn("chat", viewer.lower())
        self.assertIn("'/strategies'", ui); self.assertNotIn("strategies", viewer.lower())

    def test_the_mobile_bar_and_more_sheet_are_untouched(self):
        for want in ("@media(max-width:699px){#appnav #sidebtn{display:none}", "#appnav.open{display:grid;grid-template-columns:repeat(20,minmax(0,1fr));gap:6px}",
                     "#appnav.open>*:not(.more){grid-column:span 4}", "#appnav.open>.more{grid-column:span 5;min-height:66px"):
            self.assertIn(want, CSS)
        ui = read("static", "ui.js")
        self.assertIn("morebtn", ui)
        self.assertEqual(re.findall(r"\['(/[^']*)','([^']*)'(?:,(\d))?\]", ui)[:3], [("/", "Home", ""), ("/trades", "Trades", ""), ("/history", "History", "")])


class ThemeIconAndLogoTests(unittest.TestCase):
    def test_the_theme_icon_is_not_in_the_menu_but_beside_the_mode_button(self):
        for name in ("ui.js", "viewer.js"):
            js = read("static", name)
            self.assertIn("mode.insertAdjacentElement('afterend', theme)", js)
            self.assertNotIn("nav.appendChild(theme)", js)
            self.assertIn("theme.id = 'themebtn'", js)
            self.assertNotIn("theme.className = 'more'", js)             # it is no menu item any more
        self.assertIn("#mode+#themebtn", CSS)
        self.assertNotIn("#appnav #themebtn", CSS)

    def test_the_theme_icon_is_on_every_kind_of_page(self):
        ui = read("static", "ui.js")
        self.assertIn("bar.classList.add('has-theme')", ui)              # a page without a Simple / Pro button gets it in the top corner
        for name in ("home", "coin", "history", "reports", "knowledge"): self.assertIn('id="mode"', read("static", name + ".html"), name)

    def test_the_logo_has_one_fixed_size(self):
        self.assertIn("--logo-w:140px", CSS)
        r = rule(CSS, ".homelogo img")
        self.assertIn("width:var(--logo-w)", r); self.assertIn("height:calc(var(--logo-w) / 5)", r)
        self.assertNotIn("%", r); self.assertNotIn("max-width:220px", CSS)
        self.assertIn("width:140px;height:28px", main.LOGIN_CSS)       # the login page uses the same size

    def test_on_the_home_page_the_logo_sits_between_the_live_text_and_the_time(self):
        html = read("static", "home.html")
        a, b, c = html.index('id="dot"'), html.index('class="homelogo"'), html.index('id="clock"')
        self.assertLess(a, b); self.assertLess(b, c)
        top = html[html.index('<div class="row top">'):html.index("</div>", html.index('<div class="row top">'))]
        self.assertIn("homelogo", top)


class HomeBoxTests(unittest.TestCase):
    html = read("static", "home.html")

    def test_the_coin_boxes_are_boxes_again_and_not_flat_rows(self):
        self.assertNotIn(".p-home #list{display:block}", CSS)
        self.assertNotIn("border-bottom:1px solid var(--line);border-radius:0;background:none", CSS)
        r = rule(CSS, ".p-home #list article")
        self.assertIn("border-radius:24px", r); self.assertIn("linear-gradient", r)

    def test_the_step_22_details_are_inside_the_box(self):
        card = self.html[self.html.index("function card(s)"):self.html.index("const rank=")]
        for cls in ("price", "chg", "vol", "trend", "sig", "word", "count", "tchips", "why", "pin"): self.assertIn(f'class="{cls}"', card, cls)
        areas = rule(CSS, ".p-home #list article")
        for area in ("name", "trend", "price", "pin", "chg", "vol", "sig", "tm", "why"): self.assertIn(area, areas)
        for text in ('"Vol Unavailable"', '"24h Unavailable"', "Trend up", "Trend down", "Sideways"): self.assertIn(text.strip('"') if text.startswith('"') else text, self.html)

    def test_all_coins_only_all_and_pinned_and_not_eligible_stay_marked(self):
        self.assertIn('const FILTERS=[["all","All"],["pin","Pinned"]];', self.html)
        self.assertIn('word="Not eligible"', self.html)
        self.assertIn('a.className=off?"noteligible":cls', self.html)
        self.assertIn("article.noteligible", CSS)
        self.assertIn("border-style:dashed", rule(CSS, ".p-home #list article.noteligible"))
        self.assertIn("eligible!==false", self.html)                      # a coin that is not eligible has no coin page link

    def test_the_list_stays_light_on_the_server(self):
        self.assertEqual(self.html.count('fetch("/api/market"'), 1)
        self.assertIn("Date.now()-marketAt<5000", self.html)
        self.assertEqual(self.html.count('fetch("/api/coins"'), 1)
        self.assertIn("content-visibility:auto", rule(CSS, ".p-home #list article"))      # a phone paints only the boxes on the screen

    def test_no_blur_on_every_coin_box(self):
        self.assertNotIn("backdrop-filter", rule(CSS, ".p-home #list article"))


class BoxSizeTests(unittest.TestCase):
    def test_the_boxes_under_the_chart_follow_their_content(self):
        self.assertIn("body.p-coin aside{display:block;column-count:2", CSS)
        self.assertIn("body.p-coin aside>section{break-inside:avoid", CSS)
        self.assertIn("align-items:start", rule(CSS, "body.p-coin aside"))
        self.assertIn("body.p-coin aside>#liveNews.wide{column-span:all}", CSS)
        self.assertIn("align-self:start;height:auto", CSS)                  # a box never stretches to the height of its neighbour

    def test_the_chart_box_does_not_change(self):
        self.assertIn("#box{position:relative;height:65vh;height:65dvh;min-height:320px}", CSS)
        self.assertIn("body.p-coin #box{width:100%;flex:none}", CSS)
        self.assertNotIn("backdrop-filter", rule(CSS, "#wrap"))

    def test_learning_knowledge_and_news_boxes_are_not_stretched(self):
        self.assertIn("body.p-research .rs-top{align-items:flex-start}", CSS)
        self.assertIn("body.p-research .rs-news{align-items:flex-start}", CSS)
        for name in ("learning", "knowledge"):
            html = read("static", name + ".html")
            self.assertNotRegex(html[html.index("<style>"):html.index("</style>")], r"(?<!line-)height:\s*\d")


class AboutTests(unittest.TestCase):
    html = read("static", "about.html")

    def test_the_owner_section(self):
        owner = self.html[self.html.index('<section class="owner">'):]
        owner = owner[:owner.index("</section>")]
        self.assertIn("<h2>Abdul Qadeer</h2>", owner)
        self.assertIn('<p class="role">Founder &amp; Developer</p>', owner)
        self.assertNotIn("Owner", owner)
        self.assertNotRegex(owner, r"<p>\s*Founder\s*</p>")                  # no separate Founder line
        self.assertEqual(owner.lower().count("founder"), 1)
        self.assertIn("freelance web developer", owner); self.assertIn("Learn the game without risking a single dollar.", owner)

    def test_contact_and_portfolio_stay(self):
        self.assertIn("mailto:work.abdul.qadeer@gmail.com", self.html)
        self.assertIn("Portfolio: <a href=\"https://abdulqadeer.me\">abdulqadeer.me</a>", self.html)
        self.assertIn('id="cp"', self.html)

    def test_no_backend_details(self):
        text = re.sub(r"<[^>]+>", " ", self.html).lower()
        for word in ("fastapi", "uvicorn", "python", "sqlite", "systemd", "caddy", "vps", "droplet", "database", "backend", "back end", "api ", "server"):
            self.assertNotIn(word, text, word)

    def test_the_page_uses_the_card_look_of_the_other_pages(self):
        self.assertIn('<body class="p-about">', self.html)
        self.assertIn('class="intro"', self.html)
        self.assertIn("body.p-about main>section", CSS)
        self.assertNotIn("<q>", self.html)


class LoginTests(WebBase):
    async def test_the_login_page_starts_with_the_viewer_login(self):
        text = self.client().get("/login").text
        self.assertLess(text.index("type=email"), text.index("Owner login"))
        self.assertIn("Sign in", text); self.assertIn("/icons/logo.png", text); self.assertIn("/icons/logo-light.png", text)
        self.assertIn("<details class=owner>", text)                         # the owner part is the smaller option, folded
        self.assertEqual(text.count("type=email"), 1); self.assertEqual(text.count("type=password"), 2)
        self.assertNotIn("manifest", text)                                   # viewers cannot install the app

    async def test_the_owner_part_opens_for_the_owner(self):
        text = self.client().get("/login?as=owner").text
        self.assertIn("<details class=owner open>", text); self.assertIn("manifest.webmanifest", text)
        self.assertLess(text.index("type=email"), text.index("Owner login"))   # still starts with the viewer login

    async def test_errors_are_shown_where_they_belong(self):
        c = self.client()
        owner = c.post("/login", content="p=wrong", headers=FORM)
        self.assertEqual(owner.status_code, 401)
        part = owner.text[owner.text.index("<details"):]
        self.assertIn("Wrong password.", part); self.assertIn("<details class=owner open>", owner.text)
        viewer = self.client().post("/login", content="e=nobody@example.com&p=x&v=1", headers=FORM)
        self.assertEqual(viewer.status_code, 401)
        self.assertIn("Wrong email or password.", viewer.text[:viewer.text.index("<details")])
        self.assertNotIn("Wrong email or password.", viewer.text[viewer.text.index("<details"):])

    async def test_creating_the_first_owner_password_still_works(self):
        os.remove(main.auth.PATH)
        text = self.client().get("/login").text
        self.assertIn("Create your password", text); self.assertIn("<details class=owner open>", text)
        r = self.client().post("/login", content="p=short", headers=FORM)
        self.assertEqual(r.status_code, 400); self.assertIn("Use at least 8 characters.", r.text)
        self.assertEqual(self.client().post("/login", content="p=long-enough-1", headers=FORM, follow_redirects=False).status_code, 303)

    async def test_viewer_rules_do_not_change(self):
        first = self.viewer(ip="1.1.1.1", agent=WIN)
        second = self.viewer(client=self.client(ip="2.2.2.2", agent=IPHONE))
        self.assertEqual(first.get("/api/coins").status_code, 401)           # one device per viewer
        self.assertEqual(second.get("/api/coins").status_code, 200)
        for path in ("/chat", "/strategies", "/admin", "/api/chat"):
            r = second.get(path, follow_redirects=False)
            self.assertIn(r.status_code, (303, 403), path)
        self.assertEqual(second.post("/api/admin/reset", json={}).status_code, 403)    # view only

    async def test_a_viewer_login_reaches_the_audit_log(self):
        self.viewer(ip="5.5.5.5", agent=WIN)
        audit = self.owner(ip="9.9.9.9").get("/api/admin").json()["audit"]
        self.assertIn("viewer logged in: fan@example.com", [a["what"] for a in audit])


class AdminTests(WebBase):
    def setUp(self):
        super().setUp()
        import itertools
        from unittest import mock
        count, real = itertools.count(1), main.auth.token
        p = mock.patch.object(main.auth, "token", lambda now=None: real(time.time() + next(count)))      # every login gets its own session, like a real second apart
        p.start(); self.addCleanup(p.stop)

    def test_the_page_counts_the_devices_and_since_step_26b_lists_them(self):
        html = read("static", "admin.html")
        self.assertIn('id="devcount"', html)
        self.assertIn('id="devlist"', html)                                  # step 26b: the detail of every device is shown under the number
        self.assertNotIn('id="devices"', html)
        self.assertIn("Viewers</h2>", html); self.assertIn("Reset balances</h2>", html)      # viewer management and the balance reset stay

    async def test_the_same_phone_logging_in_again_is_one_device_and_every_login_is_in_the_audit_log(self):
        for _ in range(4):
            c = self.owner(ip="8.8.8.8", agent=IPHONE)
            c.get("/api/admin")
        other = self.owner(ip="9.9.9.9", agent=WIN)
        data = other.get("/api/admin").json()
        self.assertEqual(data["device_count"], 2)                            # one phone and one PC, however often the phone logged in
        self.assertGreaterEqual(len(data["devices"]), 5)                     # the sessions themselves are still kept (revoke works)
        logins = [a for a in data["audit"] if a["what"] == "logged in"]
        self.assertEqual(len(logins), 5)
        self.assertEqual(sorted({a["name"] for a in logins}), ["Chrome on Windows", "Safari on iPhone"])
        self.assertEqual(sum(a["mine"] for a in logins), 1)                  # "This device" is marked on exactly one entry
        mine = [a for a in logins if a["mine"]][0]
        self.assertEqual((mine["name"], mine["ip"]), ("Chrome on Windows", "9.9.9.9"))

    async def test_revoked_sessions_are_not_counted_and_unknown_devices_say_so(self):
        c = self.owner(ip="8.8.8.8", agent=IPHONE); c.get("/api/admin")
        owner = self.owner(ip="9.9.9.9", agent=WIN)
        self.client(ip="7.7.7.7").post("/login", content="p=wrong", headers=FORM)
        data = owner.get("/api/admin").json()
        phone = [d for d in data["devices"] if d["name"] == "Safari on iPhone"][0]
        self.assertEqual(owner.post("/api/admin/revoke", json={"id": phone["id"]}).status_code, 200)
        data = owner.get("/api/admin").json()
        self.assertEqual(data["device_count"], 1)
        wrong = [a for a in data["audit"] if a["what"] == "wrong password"][0]
        self.assertEqual((wrong["name"], wrong["mine"]), ("", False))        # the page writes "Not signed in"
        self.assertIn("Not signed in", read("static", "admin.html"))
        self.assertIn("This device", read("static", "admin.html"))

    def test_the_overview_without_any_session(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        old, admin.PATH = admin.PATH, os.path.join(d.name, "a.db"); self.addCleanup(setattr, admin, "PATH", old)
        self.assertEqual(admin.overview(), {"devices": [], "device_count": 0, "audit": []})


class VersionTests(unittest.TestCase):
    def test_new_files_are_fetched_fresh(self):
        html = main.page("home").body.decode()
        self.assertIn("/static/theme.css?v=31", html); self.assertIn("/static/ui.js?v=24", html)
        self.assertIn("viewer.js?v=5", main.VIEWER_END)

    def test_both_themes_keep_plain_hex_tokens(self):
        for name in ("--bg", "--card", "--card2", "--line", "--ink", "--dim", "--accent", "--up", "--down", "--warn", "--grid"):
            self.assertGreaterEqual(len(re.findall(name + r":(#[0-9a-f]+)[;}]", CSS)), 2, name)


if __name__ == "__main__":
    unittest.main()
