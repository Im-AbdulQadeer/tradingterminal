"""Step 26b: look fixes only. The About page order (owner box, contact, disclaimer, then the rest, no "Meet the Team" heading, no backend
words) and the Admin page layout (At a glance, Devices with the detail of each device, Viewers, Reset balances, Audit log with a filter).

Nothing here may change when a trade opens or closes, a strategy, a score, the learning, a notification or the backup: the tests read the
two pages, run the Admin page script in node, check the admin data is still the same, and the last class proves the trading files were
not touched (and the Kelly fix is still in app/kelly.py) by reading their source."""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock

from app import admin, kelly, main
from tests.test_timers import FakeDom

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()


ABOUT = read("app", "static", "about.html")
ADMIN = read("app", "static", "admin.html")
CSS = read("app", "static", "theme.css")


def sections(html):
    return re.findall(r"<section[^>]*>.*?</section>", html, re.S)


def heading(section):
    m = re.search(r"<h[23]>([^<]*)</h[23]>", section)
    return m.group(1) if m else ""


class AboutOrderTests(unittest.TestCase):
    def test_the_order_is_owner_contact_disclaimer_then_the_rest(self):
        names = [heading(s) for s in sections(ABOUT)]
        self.assertEqual(names[:3], ["Abdul Qadeer", "Get in Touch", "Disclaimer"])
        self.assertEqual(names[3:], ["What you get", "How it works", "Which coins are included", "How We Test Strategies", "How to see signals",
                                     "How to read a signal card", "How to trade from a signal", "How to follow a signal", "What the timers mean"])

    def test_every_section_is_still_there_once(self):
        names = [heading(s) for s in sections(ABOUT)]
        self.assertEqual(len(names), 12); self.assertEqual(len(set(names)), 12)

    def test_the_owner_box_has_no_meet_the_team_heading_and_nothing_above_the_name(self):
        self.assertNotIn("Meet the Team", ABOUT)
        owner = sections(ABOUT)[0]
        self.assertIn('class="owner"', owner)
        self.assertNotIn("<h3>", owner)
        self.assertTrue(owner.split(">", 1)[1].lstrip().startswith("<h2>Abdul Qadeer</h2>"))

    def test_the_owner_box_keeps_only_the_owner_facts(self):
        owner = sections(ABOUT)[0]
        self.assertIn('<p class="role">Founder &amp; Developer</p>', owner)
        self.assertIn("<blockquote>", owner)
        self.assertIn("Learn the game without risking a single dollar.", owner)
        self.assertIn("https://abdulqadeer.me", owner)
        self.assertEqual(owner.lower().count("founder"), 1)
        self.assertNotIn("Owner", owner)
        self.assertNotIn("mailto:", owner)            # the email is in the contact box right below

    def test_contact_email_copy_button_and_portfolio_stay(self):
        contact = sections(ABOUT)[1]
        self.assertIn("mailto:work.abdul.qadeer@gmail.com", contact)
        self.assertIn('id="cp"', contact)
        self.assertIn('Portfolio: <a href="https://abdulqadeer.me">abdulqadeer.me</a>', contact)
        self.assertIn("navigator.clipboard.writeText('work.abdul.qadeer@gmail.com')", ABOUT)

    def test_the_disclaimer_text_is_unchanged(self):
        self.assertIn("Paper trading only. The money is virtual and no real orders are placed. Nothing here is financial advice.", sections(ABOUT)[2])

    def test_no_backend_details_anywhere_on_the_page(self):
        text = re.sub(r"<[^>]+>", " ", ABOUT).lower()
        for word in ("fastapi", "uvicorn", "python", "sqlite", "systemd", "caddy", "vps", "droplet", "database", "backend", "back end", "api ", "server",
                     "endpoint", "json", "cron", "ubuntu", "linux", "nginx", "docker", "postgres", "redis", "websocket"):
            self.assertNotIn(word, text, word)

    def test_the_page_reads_in_order_also_on_a_wide_screen(self):
        # one row-by-row grid instead of two newspaper columns, so the order on the screen is the order of the page
        self.assertIn('<main class="ab">', ABOUT)
        style = ABOUT[ABOUT.index("<style>"):ABOUT.index("</style>")]
        self.assertIn("display:grid", style)
        self.assertIn("main.ab>.owner{grid-column:1/-1}", style)
        self.assertIn("column-count:auto", style)

    def test_it_still_uses_the_card_look_and_the_step_24_rules(self):
        self.assertIn('<body class="p-about">', ABOUT)
        self.assertIn('class="intro"', ABOUT)
        self.assertIn("body.p-about main>section", CSS)

    def test_it_is_served_in_order_to_everyone(self):
        self.assertIn("/about", main.PUBLIC)
        html = main.page("about").body.decode()
        self.assertLess(html.index("Abdul Qadeer</h2>"), html.index("Get in Touch"))
        self.assertLess(html.index("Get in Touch"), html.index("Disclaimer"))
        self.assertLess(html.index("Disclaimer"), html.index("What you get"))
        viewer = main.page("about", {"accounts": ("A", "B")}).body.decode()
        self.assertLess(viewer.index("Abdul Qadeer</h2>"), viewer.index("Get in Touch"))


class AdminLayoutTests(unittest.TestCase):
    def test_the_parts_come_in_a_clear_order(self):
        names = re.findall(r"<h2>([^<]*)</h2>", ADMIN)
        self.assertEqual(names, ["At a glance", "Devices", "Viewers", "Reset balances", "Audit log"])

    def test_viewer_management_is_unchanged(self):
        part = ADMIN[ADMIN.index("<section><h2>Viewers</h2>"):ADMIN.index("<section><h2>Reset balances</h2>")]
        self.assertIn("People you let watch the platform, view only", part)
        for want in ('id="vadd"', 'id="ve"', 'id="vp"', 'id="vd"', 'id="vv"', "Add viewer", 'id="vmsg"', 'id="vlist"'):
            self.assertIn(want, part)
        for want in ("viewer-add", "viewer-update", "viewer-expire", "viewer-remove", "Expire now", "Remove", "Login history", "Online now", "Account A only"):
            self.assertIn(want, ADMIN)

    def test_the_balance_reset_is_unchanged(self):
        part = ADMIN[ADMIN.index("<h2>Reset balances</h2>"):ADMIN.index('<section class="cat"><h2>Audit log</h2>')]
        self.assertIn("Resetting one account leaves the other untouched. History and learning are kept.", part)   # step 32+: separate resets
        self.assertIn('id="pw"', part); self.assertIn('id="reset"', part); self.assertIn('id="msg"', part)
        self.assertIn("post('reset',{password:$('pw').value,account:which})", ADMIN)   # step 32+

    def test_the_audit_log_stays_with_its_revoke_button_and_gets_a_filter(self):
        self.assertIn('<ul id="audit">', ADMIN)
        self.assertIn('id="afilter"', ADMIN)
        self.assertIn("Revoke this device", ADMIN); self.assertIn("Not signed in", ADMIN); self.assertIn("This device", ADMIN)
        self.assertIn("[['all','All'],['login','Logins'],['fail','Failed logins'],['page','Pages opened'],['action','Actions']]", ADMIN)

    def test_the_device_detail_is_there(self):
        for want in ('id="devlist"', 'id="devcount"', "First seen", "Last seen", "Addresses (IP)", "Logins from this device", "Still signed in",
                     "Login sessions (", "Full browser details", "Signed in", "Signed out"):
            self.assertIn(want, ADMIN, want)

    def test_text_only_never_markup(self):
        self.assertNotIn("innerHTML", ADMIN)

    def test_labels_are_plain_words(self):
        for word in ("revoked_at", "agent_id", "sha256", "session id", "uuid"):
            self.assertNotIn(word, ADMIN.lower())


class AdminDataStaysTests(unittest.TestCase):
    """The page only draws what /api/admin already sends: the data of the owner's devices is the same as before."""
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        old, admin.PATH = admin.PATH, os.path.join(d.name, "admin.db")
        self.addCleanup(setattr, admin, "PATH", old)

    def test_the_device_rows_carry_everything_the_page_draws(self):
        agent = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"
        admin.touch("t1", "8.8.8.8", agent); admin.touch("t2", "9.9.9.9", "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0 Safari/537.36")
        admin.log("8.8.8.8", "t1", "logged in", agent)
        data = admin.overview("t2")
        self.assertEqual(set(data), {"devices", "device_count", "audit"})
        for d in data["devices"]: self.assertEqual(set(d), {"id", "ip", "agent", "first", "seen", "revoked", "name", "mine"})
        self.assertEqual(data["device_count"], 2)
        self.assertEqual(sorted(d["name"] for d in data["devices"]), ["Chrome on Windows", "Safari on iPhone"])
        self.assertEqual(set(data["audit"][0]), {"t", "ip", "device", "what", "id", "name", "mine", "revoked"})

    def test_the_audit_log_still_keeps_50_entries(self):
        self.assertIn("LIMIT 50", read("app", "admin.py"))


@unittest.skipUnless(shutil.which("node"), "node is not installed here; the page tests run where it is")
class AdminPageDrawTests(unittest.TestCase):
    """The Admin page script, run in node with a fake page and a made up /api/admin answer."""
    EXTRA = ("get textContent() { return this._t; } set textContent(v) { this._t = v; if (v === '') this.children = []; }\n"
             "  get childNodes() { return this.children; }")

    PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"
    PC = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    DATA = {
        "devices": [
            {"id": "d3", "ip": "9.9.9.9", "agent": PC, "first": 1700000000, "seen": 1700090000, "revoked": 0, "name": "Chrome on Windows", "mine": True},
            {"id": "d2", "ip": "8.8.4.4", "agent": PHONE, "first": 1700010000, "seen": 1700080000, "revoked": 0, "name": "Safari on iPhone", "mine": False},
            {"id": "d1", "ip": "8.8.8.8", "agent": PHONE, "first": 1699990000, "seen": 1700000000, "revoked": 1, "name": "Safari on iPhone", "mine": False}],
        "device_count": 2,
        "audit": [
            {"t": 1700090000, "ip": "9.9.9.9", "device": "d3", "what": "logged in", "id": "d3", "name": "Chrome on Windows", "mine": True, "revoked": False},
            {"t": 1700080000, "ip": "7.7.7.7", "device": "", "what": "wrong password", "id": None, "name": "", "mine": False, "revoked": False},
            {"t": 1700070000, "ip": "9.9.9.9", "device": "d3", "what": "viewed /history", "id": "d3", "name": "Chrome on Windows", "mine": True, "revoked": False},
            {"t": 1700060000, "ip": "9.9.9.9", "device": "d3", "what": "viewed /coin/BTCUSDT", "id": "d3", "name": "Chrome on Windows", "mine": True, "revoked": False},
            {"t": 1700050000, "ip": "9.9.9.9", "device": "d3", "what": "revoke d1", "id": "d3", "name": "Chrome on Windows", "mine": True, "revoked": False},
            {"t": 1700040000, "ip": "5.5.5.5", "device": "", "what": "viewer login: wrong email or password", "id": None, "name": "", "mine": False, "revoked": False},
            {"t": 1700030000, "ip": "5.5.5.5", "device": "", "what": "viewer logged in: fan@example.com", "id": None, "name": "", "mine": False, "revoked": False}],
        "viewers": [
            {"id": 1, "email": "fan@example.com", "visibility": "AB", "accounts": ["A", "B"], "expires": 1800000000, "expires_day": "2027-01-15", "created": 1700000000,
             "status": "active", "last_login": 1700030000, "devices": [], "logins": [], "online": True},
            {"id": 2, "email": "old@example.com", "visibility": "A", "accounts": ["A"], "expires": 1600000000, "expires_day": "2020-09-13", "created": 1590000000,
             "status": "expired", "last_login": None, "devices": [], "logins": [], "online": False}]}

    def run_page(self, extra=""):
        script = FakeDom.SCRIPT
        self.assertIn("get childNodes() { return this.children; }", script)
        script = script.replace("get childNodes() { return this.children; }", self.EXTRA, 1)
        script = script.replace("createElement: t => new El(t),", "createElement: t => new El(t), createTextNode: t => { const e = new El('#text'); e.textContent = t; return e; },", 1)
        script = script.replace("module.exports =", "const T =")
        body = f"""
const html = T.fs.readFileSync({json.dumps(os.path.join(ROOT, "app", "static", "admin.html"))}, "utf8");
const text = e => (e.textContent || "") + " " + e.children.map(text).join(" ");
const [page] = T.scripts(html);
T.run("var confirm = () => true;");
T.run(page); for (let i = 0; i < 4; i++) await T.settle();
const E = T.els;
{extra}"""
        script += "\n(async () => {\n" + body + "\n})().catch(e => { console.error(e.stack); process.exit(1); });"
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, env=dict(os.environ, ROUTES=json.dumps({"/api/admin": self.DATA})))
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    def test_devices_are_grouped_and_described(self):
        out = self.run_page("""console.log(JSON.stringify({ n: E.devlist.children.length, count: E.devcount.textContent, word: E.devword.textContent,
  first: text(E.devlist.children[0]), second: text(E.devlist.children[1]), cls: E.devlist.children.map(x => x.className) }));""")
        self.assertEqual(out["n"], 2)                                         # the phone logged in twice: one device
        self.assertEqual(str(out["count"]), "2"); self.assertEqual(out["word"], "devices")
        first, second = re.sub(r"\s+", " ", out["first"]), re.sub(r"\s+", " ", out["second"])
        self.assertIn("Chrome on Windows", first); self.assertIn("Computer", first); self.assertIn("This device", first); self.assertIn("Signed in", first)
        self.assertIn("9.9.9.9", first); self.assertIn("Full browser details", first); self.assertIn("Windows NT 10.0", first)
        self.assertIn("Safari on iPhone", second); self.assertIn("Phone", second); self.assertNotIn("This device", second)
        self.assertIn("Addresses (IP)", second); self.assertIn("8.8.4.4, 8.8.8.8", second)
        self.assertIn("Logins from this device 2", second); self.assertIn("Still signed in 1 of 2", second); self.assertIn("Login sessions (2)", second)
        self.assertIn("signed out", second)                                   # the revoked session says so
        self.assertEqual(out["cls"], ["dev", "dev"])

    def test_a_device_with_every_session_revoked_is_marked_signed_out(self):
        self.DATA["devices"][1]["revoked"] = 1
        try: out = self.run_page("console.log(JSON.stringify({ t: text(E.devlist.children[1]), c: E.devlist.children[1].className, count: E.devcount.textContent }));")
        finally: self.DATA["devices"][1]["revoked"] = 0
        self.assertIn("Signed out", re.sub(r"\s+", " ", out["t"])); self.assertIn("gone", out["c"])

    def test_at_a_glance_counts(self):
        out = self.run_page("console.log(JSON.stringify(E.glance.children.map(x => text(x).replace(/\\s+/g, ' ').trim())));")
        self.assertEqual(out, ["2 Devices signed in", "2 of 2 Devices still signed in", "2 Viewers", "1 Viewers with access", "1 Viewers online now", "2 Failed logins in the log"])

    def test_the_audit_log_is_in_plain_words_with_a_category(self):
        out = self.run_page("console.log(JSON.stringify(E.audit.children.map(x => text(x).replace(/\\s+/g, ' ').trim())));")
        joined = " | ".join(out)
        self.assertEqual(len(out), 7)
        for want in ("Owner logged in Login", "Wrong owner password Failed login", "Opened History Page", "Opened Coin page BTCUSDT Page", "Signed a device out Action",
                     "Viewer login failed: wrong email or password Failed login", "Viewer logged in: fan@example.com Login"):
            self.assertIn(want, joined, want)
        self.assertIn("Not signed in", joined); self.assertIn("This device", joined)

    def test_the_filter_shows_one_category_and_counts_it(self):
        out = self.run_page("""const labels = E.afilter.children.map(b => b.textContent);
E.afilter.children[2].onclick();                                              // Failed logins
const failed = E.audit.children.length, pressed = E.afilter.children.map(b => b.attrs['aria-pressed']);
E.afilter.children[3].onclick();                                              // Pages opened
const pages = E.audit.children.length;
E.afilter.children[0].onclick();                                              // All
console.log(JSON.stringify({ labels, failed, pressed, pages, all: E.audit.children.length }));""")
        self.assertEqual(out["labels"], ["All (7)", "Logins (2)", "Failed logins (2)", "Pages opened (2)", "Actions (1)"])
        self.assertEqual((out["failed"], out["pages"], out["all"]), (2, 2, 7))
        self.assertEqual(out["pressed"], ["false", "false", "true", "false", "false"])

    def test_viewers_are_still_listed_with_their_tools(self):
        out = self.run_page("console.log(JSON.stringify({ n: E.vlist.children.length, t: text(E.vlist.children[0]).replace(/\\s+/g, ' ') }));")
        self.assertEqual(out["n"], 2)
        for want in ("fan@example.com", "Active", "Online now", "Sees: Account A and B", "No device has logged in yet.", "Login history (0)", "Save", "Expire now", "Remove"):
            self.assertIn(want, out["t"], want)

    def test_an_empty_service_draws_empty_messages(self):
        saved = dict(self.DATA)
        self.DATA.update({"devices": [], "device_count": 0, "audit": [], "viewers": []})
        try: out = self.run_page("console.log(JSON.stringify({ d: E.devlist.children.length, a: E.audit.children.length, c: E.devcount.textContent, w: E.devword.textContent }));")
        finally: self.DATA.update(saved)
        self.assertEqual((out["d"], out["a"], str(out["c"]), out["w"]), (0, 0, "0", "devices"))
        self.assertIn("No device has signed in during the last 30 days.", ADMIN)


class LifeCheckLookTests(unittest.TestCase):
    """The two new RESULT lines of lifecheck.py: they pass on the real pages and fail when something is missing."""
    def run_check(self, name, about=ABOUT, admin_html=None):
        sys.path.insert(0, ROOT)
        import lifecheck as lc
        problems = []
        real_open = open
        def fake_open(path, *a, **k):
            if admin_html is not None and str(path).endswith("admin.html"):
                import io; return io.StringIO(admin_html)
            return real_open(path, *a, **k)
        with mock.patch.object(lc, "ours", lambda path, raw=False: about), mock.patch("builtins.open", fake_open):
            getattr(lc, name)(problems, lambda s: None)
        return problems

    def test_they_pass_on_the_real_pages(self):
        self.assertEqual(self.run_check("check_look_about"), [])
        self.assertEqual(self.run_check("check_look_admin"), [])

    def test_the_old_heading_a_wrong_order_and_backend_words_are_caught(self):
        self.assertTrue(any("Meet the Team" in p for p in self.run_check("check_look_about", about=ABOUT.replace('<section class="owner">', '<section class="owner"><h3>Meet the Team</h3>'))))
        s = sections(ABOUT)
        swapped = ABOUT.replace(s[1], "@@").replace(s[2], s[1]).replace("@@", s[2])
        self.assertTrue(any("does not start with" in p for p in self.run_check("check_look_about", about=swapped)))
        self.assertTrue(any("backend detail: python" in p for p in self.run_check("check_look_about", about=ABOUT.replace("Learning from closed trades.", "Python scripts."))))

    def test_a_lost_admin_part_is_caught(self):
        self.assertTrue(any("Audit log" in p for p in self.run_check("check_look_admin", admin_html=ADMIN.replace("<h2>Audit log</h2>", "<h2>Log</h2>"))))
        self.assertTrue(any("device detail" in p for p in self.run_check("check_look_admin", admin_html=ADMIN.replace('id="devlist"', 'id="x"'))))
        self.assertTrue(any("filter" in p for p in self.run_check("check_look_admin", admin_html=ADMIN.replace('id="afilter"', 'id="x"'))))

    def test_the_main_list_has_both_result_lines(self):
        src = read("lifecheck.py")
        self.assertIn('("Look: About page", check_look_about), ("Look: Admin page", check_look_admin)', src)
        self.assertIn("Look: About page, Look: Admin page", src)


class NothingElseChangedTests(unittest.TestCase):
    TRADING = ("engine.py", "signals.py", "score.py", "strategies.py", "learn.py", "learndb.py", "learnlog.py", "kelly.py", "push.py", "backup.py",
               "runner.py", "broker.py", "lifecycle.py", "checklist.py", "b13.py", "trail.py", "viewers.py", "auth.py", "admin.py", "main.py")

    def test_the_trading_files_do_not_know_about_step_26b(self):
        for name in self.TRADING: self.assertNotIn("26b", read("app", name), name)

    def test_the_kelly_fix_is_still_there(self):
        self.assertIn("f = w if r is None else (-1.0 if r == 0 else w - (1 - w) / r)", read("app", "kelly.py"))
        self.assertEqual(kelly.stats([{"closed": 1, "net": -1.0}, {"closed": 2, "net": -2.0}])["f"], -1.0)
        self.assertEqual(kelly.stats([{"closed": 1, "net": 1.0}])["f"], 1.0)
        self.assertIsNone(kelly.stats([]))

    def test_the_style_sheet_and_the_server_code_are_as_in_26a(self):
        self.assertIn("theme.css?v=31", main.INJECT_STYLE)
        self.assertIn("step 26a: look fixes only", CSS)
        self.assertNotIn("step 26b", CSS)

    def test_the_new_page_code_never_touches_the_trading_files(self):
        for name, html in (("about", ABOUT), ("admin", ADMIN)):
            for word in ("/api/signals", "/api/trade", "/api/strategies", "/api/learning", "/api/backup", "/api/push"):
                self.assertNotIn(word, html, f"{name} {word}")

    def test_the_admin_page_uses_only_the_admin_addresses(self):
        self.assertEqual(sorted(set(re.findall(r"fetch\('(/api/[a-z/]+)", ADMIN))), ["/api/admin", "/api/admin/"])      # the page and the existing admin actions (reset, viewers, revoke)


if __name__ == "__main__":
    unittest.main()
