import os, tempfile, time, unittest
from fastapi.testclient import TestClient
from app import admin, auth, engine as e, main, plan, viewers
from tests.test_runner import RunnerBase, S, RES

HOUR, DAY = 3600, 86400
FORM = {"content-type": "application/x-www-form-urlencoded"}
WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"

def tomorrow(days=1): return time.strftime("%Y-%m-%d", time.gmtime(time.time() + days * DAY + 5 * HOUR))

class Store(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        old, viewers.PATH = viewers.PATH, os.path.join(d.name, "viewers.db")
        self.addCleanup(setattr, viewers, "PATH", old)

    def add(self, email="Fan@Example.com", visibility="AB", day=None, now=None):
        return viewers.create(email, "viewer-pass-1", visibility, day or tomorrow(), now)

class StoreTests(Store):
    def test_create_checks_everything_and_never_stores_the_password(self):
        for args in (("nobody", "viewer-pass-1", "A", tomorrow()), ("a@b.co", "short", "A", tomorrow()), ("a@b.co", "viewer-pass-1", "C", tomorrow()),
                     ("a@b.co", "viewer-pass-1", "A", "not a date"), ("a@b.co", "viewer-pass-1", "A", "2001-01-01"), ("a@b.co", "viewer-pass-1", "A", tomorrow(4000))):
            with self.assertRaises(ValueError, msg=args): viewers.create(*args)
        vid = self.add()
        with self.assertRaises(ValueError): self.add("fan@example.com")                 # the same email in other letters
        self.assertEqual(viewers.email_of(vid), "fan@example.com")
        with open(viewers.PATH, "rb") as f: self.assertNotIn(b"viewer-pass-1", f.read())

    def test_the_expiry_date_is_the_end_of_that_day_in_pakistan(self):
        end = viewers.day_end("2030-03-05")
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M", time.gmtime(end)), "2030-03-05 19:00")      # midnight at +05:00 is 19:00 UTC
        self.assertEqual(viewers.day_of(end), "2030-03-05")
        vid = self.add(day="2030-03-05", now=end - 5 * DAY)
        self.assertTrue(viewers.login("fan@example.com", "viewer-pass-1", "1.1.1.1", "a", now=end - 1)["ok"])
        self.assertEqual(viewers.login("fan@example.com", "viewer-pass-1", "1.1.1.1", "a", now=end + 1)["error"], "expired")
        self.assertEqual(viewers.overview(now=end + 1)[0]["status"], "expired")
        self.assertEqual(viewers.overview(now=end - 1)[0]["status"], "active")

    def test_login_wrong_unknown_and_expired(self):
        self.add()
        self.assertEqual(viewers.login("fan@example.com", "nope", "1.1.1.1", "a"), {"ok": False, "error": "wrong", "viewer": 1})
        self.assertEqual(viewers.login("who@example.com", "viewer-pass-1", "1.1.1.1", "a")["error"], "wrong")      # unknown looks the same
        self.assertEqual(viewers.login("not-an-email", "x", "1.1.1.1", "a")["error"], "wrong")
        ok = viewers.login(" FAN@example.com ", "viewer-pass-1", "1.1.1.1", "a")
        self.assertTrue(ok["ok"]); self.assertEqual(ok["viewer"]["accounts"], ("A", "B"))
        self.assertEqual(viewers.session(ok["token"], "1.1.1.1", "a")[0]["email"], "fan@example.com")
        self.assertEqual(viewers.session("made-up", "1.1.1.1", "a"), (None, "gone"))

    def test_only_one_device_the_older_one_is_logged_out(self):
        self.add()
        one = viewers.login("fan@example.com", "viewer-pass-1", "1.1.1.1", WIN)["token"]
        two = viewers.login("fan@example.com", "viewer-pass-1", "2.2.2.2", IPHONE)["token"]
        self.assertEqual(viewers.session(one, "1.1.1.1", WIN), (None, "replaced"))
        self.assertIsNotNone(viewers.session(two, "2.2.2.2", IPHONE)[0])
        v = viewers.overview()[0]
        self.assertEqual([(d["name"], d["live"], d["state"]) for d in v["devices"]],
                         [("Safari on iPhone", True, "active"), ("Chrome on Windows", False, "logged out by a login on another device")])
        self.assertEqual([x["what"] for x in v["logins"]], ["logged in, the other device was logged out", "logged in"])
        self.assertEqual(v["devices"][0]["ip"], "2.2.2.2")

    def test_expire_remove_password_and_logout_end_the_session(self):
        for name, act in (("expire", lambda vid: viewers.expire(vid)), ("remove", lambda vid: viewers.remove(vid)),
                          ("password", lambda vid: viewers.update(vid, password="another-pass-9"))):
            vid = self.add(f"{name}@example.com")
            token = viewers.login(f"{name}@example.com", "viewer-pass-1", "1.1.1.1", "a")["token"]
            self.assertIsNotNone(viewers.session(token, "1.1.1.1", "a")[0])
            self.assertTrue(act(vid))
            self.assertIsNone(viewers.session(token, "1.1.1.1", "a")[0], name)
        self.assertEqual(viewers.login("expire@example.com", "viewer-pass-1", "1.1.1.1", "a")["error"], "expired")
        self.assertEqual(viewers.login("remove@example.com", "viewer-pass-1", "1.1.1.1", "a")["error"], "wrong")
        self.assertTrue(viewers.login("password@example.com", "another-pass-9", "1.1.1.1", "a")["ok"])
        self.assertFalse(viewers.login("password@example.com", "viewer-pass-1", "1.1.1.1", "a")["ok"])
        self.assertEqual([v["email"] for v in viewers.overview()], ["password@example.com", "expire@example.com"])
        token = viewers.login("password@example.com", "another-pass-9", "1.1.1.1", "a")["token"]
        self.assertTrue(viewers.logout(token)); self.assertFalse(viewers.logout(token))
        self.assertEqual(viewers.session(token, "1.1.1.1", "a"), (None, "logout"))
        self.assertFalse(viewers.expire(999)); self.assertFalse(viewers.remove(999)); self.assertFalse(viewers.update(999, visibility="A"))

    def test_visibility_and_expiry_can_be_changed_while_logged_in(self):
        vid = self.add(visibility="AB")
        token = viewers.login("fan@example.com", "viewer-pass-1", "1.1.1.1", "a")["token"]
        self.assertTrue(viewers.update(vid, visibility="B", day=tomorrow(10)))
        self.assertEqual(viewers.session(token, "1.1.1.1", "a")[0]["accounts"], ("B",))
        self.assertEqual(viewers.overview()[0]["expires_day"], tomorrow(10))
        with self.assertRaises(ValueError): viewers.update(vid, visibility="Z")
        with self.assertRaises(ValueError): viewers.update(vid, password="short")

    def test_a_session_does_not_outlive_the_cookie(self):
        self.add(day=tomorrow(40))
        now = time.time()
        token = viewers.login("fan@example.com", "viewer-pass-1", "1.1.1.1", "a", now=now)["token"]
        self.assertIsNotNone(viewers.session(token, "1.1.1.1", "a", now=now + 29 * DAY)[0])
        self.assertEqual(viewers.session(token, "1.1.1.1", "a", now=now + 31 * DAY), (None, "expired"))

    def test_login_history_is_kept_with_a_limit(self):
        self.add()
        for i in range(viewers.LOGIN_KEEP + 20): viewers.login("fan@example.com", "wrong", "1.1.1.1", "a", now=1000 + i)
        c = viewers.db()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM logins").fetchone()[0], viewers.LOGIN_KEEP); c.close()

class PolicyTests(unittest.TestCase):
    A, B, AB = {"accounts": ("A",)}, {"accounts": ("B",)}, {"accounts": ("A", "B")}

    def ok(self, viewer, path, method="GET", **params): return viewers.allowed(viewer, method, path, params)

    def test_a_viewer_opens_only_the_view_only_pages(self):
        for path in ("/", "/upcoming", "/history", "/reports", "/coin/BTCUSDT", "/about", "/api/coins", "/api/accounts", "/api/upcoming", "/api/candles/BTCUSDT", "/api/overlays/BTCUSDT", "/api/signal/BTCUSDT", "/api/coin/BTCUSDT", "/api/history/12",
                     "/static/theme.css", "/static/viewer.js", "/static/overlays.js", "/static/lightweight-charts.js",
                     "/notifications", "/api/notifications", "/api/notifications/poll", "/static/valerts.js"):       # step 18: a viewer has its own notifications
            self.assertTrue(self.ok(self.AB, path), path)
        for path in ("/admin", "/api/admin", "/learning", "/knowledge", "/research", "/api/research", "/performance", "/api/performance", "/strategies", "/api/learning", "/api/knowledge", "/api/ops", "/api/ping", "/status", "/api/history.csv", "/api/learning/export.csv", "/api/chat", "/chat", "/settings",
                     "/coin/../admin", "/coin/BTC/x", "/api/history/abc", "/static/notify.js", "/static/admin.html", "/static/home.html", "/static/sub/x.js", "/api/password"):
            self.assertFalse(self.ok(self.AB, path), path)

    def test_nothing_is_ever_changed_by_a_viewer(self):
        for path in ("/api/admin/reset", "/api/admin/viewer-add", "/api/learning/run", "/api/learning/cancel", "/api/learning/rollback", "/api/password",
                     "/api/push/test", "/login", "/anything"):
            self.assertFalse(self.ok(self.AB, path, "POST"), path)
        for path in ("/api/push/subscribe", "/api/push/unsubscribe", "/api/notifications/settings"):      # step 18: only a viewer's own device and switches
            self.assertTrue(self.ok(self.AB, path, "POST"), path)
        for method in ("PUT", "DELETE", "PATCH"): self.assertFalse(self.ok(self.AB, "/", method))
        self.assertTrue(self.ok(self.AB, "/logout", "POST"))

    def test_the_account_of_the_request_must_be_visible(self):
        for path in ("/api/signals", "/api/signal/BTCUSDT", "/api/coin/BTCUSDT", "/api/history", "/api/history/5", "/api/reports", "/api/report"):
            self.assertTrue(self.ok(self.A, path, account="A"), path)
            self.assertFalse(self.ok(self.A, path, account="B"), path)
            self.assertFalse(self.ok(self.A, path, account="Z"), path)
            self.assertTrue(self.ok(self.A, path), path)                      # the default account is A
            self.assertTrue(self.ok(self.B, path, account="B"), path)
            self.assertFalse(self.ok(self.B, path, account="A"), path)
            self.assertFalse(self.ok(self.B, path), path)
            self.assertTrue(self.ok(self.AB, path, account="B"), path)

    def test_trimming_what_is_shown(self):
        sig = {"leverage": {"A": 3, "B": 6}, "liquidation": {"A": 1.0, "B": 2.0}, "traded": {"A": True}, "blocked": {"B": "balance too small"}, "entry": 5}
        out = viewers.trim_signal(sig, ("A",))
        self.assertEqual((out["leverage"], out["liquidation"], out["traded"], out["blocked"], out["entry"]), ({"A": 3}, {"A": 1.0}, {"A": True}, {}, 5))
        self.assertEqual(sig["leverage"], {"A": 3, "B": 6})                    # the original is not changed
        ev = [{"text": "Account A opened BUY X"}, {"text": "CLOSE NOW Y (Account B): stop"}, {"text": "BUY Z score 80"}, {"text": "Daily report", "account": "B"}]
        self.assertEqual([x["text"] for x in viewers.trim_events(ev, ("A",))], ["Account A opened BUY X", "BUY Z score 80"])
        self.assertEqual(len(viewers.trim_events(ev, ("A", "B"))), 4)

    def test_page_extras_choose_the_account_before_the_page_starts(self):
        script, style = viewers.page_extras(("B",))
        self.assertIn('window.VIEWER={accounts:["B"]}', script); self.assertIn('localStorage.acc="B"', script)
        self.assertIn("#A{display:none!important}", style); self.assertNotIn("#B{", style); self.assertIn("#csv{display:none", style)
        script, style = viewers.page_extras(("A", "B"))
        self.assertNotIn("localStorage", script); self.assertNotIn("#A{", style)

class PlanTests(unittest.TestCase):
    def test_liquidation_estimate_matches_the_engine(self):
        from decimal import Decimal as D
        for side in ("long", "short"):
            for lev in (3, 6, 10):
                qty, entry = D("2"), D("100")
                margin = qty * entry / lev
                exact = float(e.liquidation(side, entry, qty, margin))
                self.assertAlmostEqual(plan.liquidation(side, 100.0, lev), exact, places=6)
        self.assertLess(plan.liquidation("long", 100, 3), 100); self.assertGreater(plan.liquidation("short", 100, 3), 100)

    def test_decorate_adds_only_the_accounts_given(self):
        item = {"side": "long", "entry": 100.0, "stop": 98.0, "target": 106.0, "rr_net": None}
        out = plan.decorate(dict(item), ("B",))
        self.assertEqual(list(out["leverage"]), ["B"]); self.assertEqual(list(out["liquidation"]), ["B"]); self.assertGreater(out["rr_net"], 1)
        self.assertEqual(plan.decorate(None), None); self.assertEqual(plan.decorate({"side": "long"}), {"side": "long"})
        keep = plan.decorate({"side": "short", "entry": 10.0, "stop": 11.0, "target": 8.0, "rr_net": 1.7})
        self.assertEqual(keep["rr_net"], 1.7); self.assertEqual(keep["leverage"], {"A": 3, "B": 6})

class WebBase(RunnerBase):
    """The real application with the viewer, admin and owner files in a temporary folder."""
    def setUp(self):
        super().setUp()
        self.old = (main.market, main.broker, main.signals, viewers.PATH, admin.PATH, auth.PATH, dict(main.fails))
        main.market, main.broker, main.signals = self.m, self.broker, self.e
        viewers.PATH, admin.PATH, auth.PATH = (os.path.join(self.dir, n) for n in ("viewers.db", "admin.db", "auth.json"))
        main.fails.clear()
        auth.create("owner-password-1")

    def tearDown(self):
        main.market, main.broker, main.signals, viewers.PATH, admin.PATH, auth.PATH = self.old[:6]
        main.fails.clear()
        main.fails.update(self.old[6])

    def client(self, ip="203.0.113.7", agent=WIN):
        return TestClient(main.app, base_url="https://testserver", headers={"x-forwarded-for": ip, "user-agent": agent})

    def viewer(self, email="fan@example.com", visibility="AB", client=None, **kw):
        if not viewers.email_of(1) and email == "fan@example.com": viewers.create(email, "viewer-pass-1", visibility, tomorrow())
        c = client or self.client(**kw)
        r = c.post("/login", content=f"e={email}&p=viewer-pass-1&v=1", headers=FORM, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/"), r.text)
        return c

    def owner(self, **kw):
        c = self.client(**kw)
        self.assertEqual(c.post("/login", content="p=owner-password-1", headers=FORM, follow_redirects=False).status_code, 303)
        return c

    async def signal(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())

class LoginTests(WebBase):
    async def test_the_owner_login_is_exactly_what_it_was(self):
        c = self.client()
        r = c.post("/login", content="p=owner-password-1", headers=FORM, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/"))
        self.assertIn("s=", r.headers["set-cookie"]); self.assertNotIn("v=", r.headers["set-cookie"])
        self.assertEqual(c.post("/login", content="p=wrong", headers=FORM).status_code, 401)
        self.assertEqual(c.get("/admin").status_code, 200)
        self.assertIn('manifest', c.get("/").text); self.assertIn("/static/notify.js", c.get("/").text)
        form = self.client().get("/login?as=owner").text           # step 24: the owner login is the smaller option under the viewer login
        self.assertIn("type=password", form); self.assertIn("manifest.webmanifest", form); self.assertIn("<details class=owner open>", form)

    async def test_the_viewer_form_has_email_and_no_install_files(self):
        text = self.client().get("/login?as=viewer").text
        self.assertIn("type=email", text); self.assertIn("name=v", text); self.assertNotIn("manifest", text); self.assertIn("Owner login", text)
        plain = self.client().get("/login").text           # step 24: /login starts with the viewer login; the owner part is there but folded
        self.assertLess(plain.index("type=email"), plain.index("Owner login")); self.assertIn("<details class=owner>", plain); self.assertNotIn("manifest", plain)

    async def test_a_viewer_logs_in_with_email_and_password(self):
        c = self.viewer()
        self.assertEqual(c.get("/").status_code, 200)
        self.assertEqual(self.client().post("/login", content="e=fan@example.com&p=wrong&v=1", headers=FORM).status_code, 401)
        r = self.client().post("/login", content="e=nobody@example.com&p=viewer-pass-1&v=1", headers=FORM)
        self.assertEqual((r.status_code, "Wrong email or password." in r.text), (401, True))
        self.assertEqual(self.client().post("/login", content="e=&p=owner-password-1&v=1", headers=FORM).status_code, 401)   # the owner password is no viewer key
        self.assertEqual(self.client().post("/login", content="e=fan@example.com&p=owner-password-1", headers=FORM).status_code, 401)

    async def test_the_cookie_is_safe_and_the_owner_cookie_is_not_used(self):
        c = self.client()
        viewers.create("fan@example.com", "viewer-pass-1", "AB", tomorrow())
        h = c.post("/login", content="e=fan@example.com&p=viewer-pass-1&v=1", headers=FORM, follow_redirects=False).headers["set-cookie"]
        for part in ("HttpOnly", "Secure", "SameSite=strict", "v="): self.assertIn(part, h)
        self.assertEqual(self.client().get("/", follow_redirects=False).status_code, 303)           # no cookie: login
        stolen = self.client()
        stolen.cookies.set("s", "123.abc"); stolen.cookies.set("v", "x" * 40)
        self.assertEqual(stolen.get("/api/coins").status_code, 401)

    async def test_five_wrong_tries_lock_that_address_for_viewers_too(self):
        viewers.create("fan@example.com", "viewer-pass-1", "AB", tomorrow())
        c = self.client(ip="198.51.100.9")
        for _ in range(5): self.assertEqual(c.post("/login", content="e=fan@example.com&p=bad&v=1", headers=FORM).status_code, 401)
        r = c.post("/login", content="e=fan@example.com&p=viewer-pass-1&v=1", headers=FORM)
        self.assertEqual((r.status_code, "Too many tries" in r.text), (429, True))
        other = self.client(ip="198.51.100.10")
        self.assertEqual(other.post("/login", content="e=fan@example.com&p=viewer-pass-1&v=1", headers=FORM, follow_redirects=False).status_code, 303)
        main.fails["v-198.51.100.9"] = (5, time.time() - 301)                                         # the lock ends after 5 minutes
        self.assertEqual(c.post("/login", content="e=fan@example.com&p=viewer-pass-1&v=1", headers=FORM, follow_redirects=False).status_code, 303)

    async def test_a_viewer_login_cannot_wash_away_wrong_owner_tries(self):
        viewers.create("fan@example.com", "viewer-pass-1", "AB", tomorrow())
        c = self.client(ip="198.51.100.20")
        for _ in range(3): c.post("/login", content="p=wrong", headers=FORM)
        c.post("/login", content="e=fan@example.com&p=viewer-pass-1&v=1", headers=FORM, follow_redirects=False)
        for _ in range(2): c.post("/login", content="p=wrong", headers=FORM)
        self.assertEqual(c.post("/login", content="p=owner-password-1", headers=FORM).status_code, 429)

    async def test_an_expired_viewer_cannot_log_in(self):
        vid = viewers.create("fan@example.com", "viewer-pass-1", "AB", tomorrow())
        viewers.expire(vid)
        r = self.client().post("/login", content="e=fan@example.com&p=viewer-pass-1&v=1", headers=FORM)
        self.assertEqual((r.status_code, "expired" in r.text), (403, True))

class AccessTests(WebBase):
    async def test_a_viewer_sees_the_view_only_pages_without_install_files(self):
        c = self.viewer()
        for path in ("/", "/upcoming", "/history", "/reports", "/coin/BTCUSDT", "/about"):  # step 33: no Research for viewers
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn('<script src="/static/viewer.js', r.text, path)
            for gone in ("manifest", "apple-touch-icon", "apple-mobile-web-app", "notify.js", "/static/ui.js", 'href="/learning"', 'href="/knowledge"', 'href="/notifications"', "serviceWorker"):
                self.assertNotIn(gone, r.text, (path, gone))
            self.assertIn("window.VIEWER", r.text); self.assertIn("/static/theme.css", r.text)
        self.assertEqual(c.get("/manifest.webmanifest").status_code, 404)
        self.assertEqual(c.get("/static/viewer.js").status_code, 200); self.assertEqual(c.get("/static/theme.css").status_code, 200)
        js = c.get("/static/viewer.js").text
        self.assertIn("beforeinstallprompt", js); self.assertNotIn("serviceWorker.register", js); self.assertNotIn("'copy'", js)
        self.assertNotIn("/admin", js); self.assertNotIn("/learning", js)

    async def test_the_owner_still_gets_the_full_pages(self):
        c = self.owner()
        for path in ("/", "/learning", "/knowledge", "/notifications", "/admin"):
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path); self.assertNotIn("viewer.js", r.text); self.assertNotIn("window.VIEWER", r.text)
        self.assertIn("rel=\"manifest\"", c.get("/").text); self.assertIn("/static/notify.js", c.get("/").text)
        self.assertEqual(c.get("/manifest.webmanifest").status_code, 200)

    async def test_everything_else_is_closed_for_a_viewer(self):
        c = self.viewer()
        for path in ("/admin", "/learning", "/knowledge"):
            r = c.get(path, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers["location"]), (303, "/"), path)
        for path in ("/chat", "/settings", "/api/chat", "/api/admin", "/api/learning", "/api/knowledge", "/status", "/api/ops", "/api/ping",
                     "/api/history.csv", "/api/learning/export.csv", "/api/learning/changes", "/static/notify.js", "/static/admin.html", "/static/learning.html"):
            self.assertEqual(c.get(path).status_code, 403, path)
        for path in ("/api/admin/reset", "/api/admin/viewer-add", "/api/admin/revoke", "/api/learning/run", "/api/learning/rollback", "/api/password",
                     "/api/push/test"):
            self.assertEqual(c.post(path, json={}).status_code, 403, path)
        self.assertEqual(self.broker.summary("A", 0)["balance"], 1000)

    async def test_the_data_a_viewer_needs_is_open_with_the_full_trade_plan(self):
        await self.signal()
        c = self.viewer()
        for path in ("/api/coins", "/api/accounts", "/api/signals?account=A", "/api/upcoming", "/api/history?account=B"):
            self.assertEqual(c.get(path).status_code, 200, path)
        d = c.get(f"/api/signal/{S}?account=A").json()["signal"]
        self.assertEqual((d["entry"], d["stop"], d["target"]), (100.0, 98.0, 106.0))
        self.assertEqual(d["leverage"], {"A": 3, "B": 6}); self.assertEqual(d["rr_net"], 2.5)
        self.assertAlmostEqual(d["liquidation"]["A"], 100 * (1 - 1 / 3) / 0.98, places=6)
        self.assertAlmostEqual(d["liquidation"]["B"], 100 * (1 - 1 / 6) / 0.98, places=6)
        o = c.get(f"/api/coin/{S}?account=A").json()["open"]                        # the paper trade that follows the signal
        for k in ("entry", "stop", "target", "leverage", "liquidation", "margin"): self.assertIsNotNone(o[k], k)
        up = c.get("/api/upcoming").json()
        self.assertNotIn("practice", up)  # step 33: practice class is ours
        for x in up["items"]: self.assertIn("liquidation", x)

    async def test_visibility_account_a_only(self):
        await self.signal()
        viewers.create("a@example.com", "viewer-pass-1", "A", tomorrow())
        c = self.viewer("a@example.com")
        self.assertEqual(c.get("/api/signals?account=A").status_code, 200)
        for path in ("/api/signals?account=B", f"/api/signal/{S}?account=B", f"/api/coin/{S}?account=B", "/api/history?account=B", "/api/reports?account=B", "/api/report?account=B"):
            self.assertEqual(c.get(path).status_code, 403, path)
        acc = c.get("/api/accounts").json()
        self.assertIn("A", acc); self.assertNotIn("B", acc)
        d = c.get(f"/api/signal/{S}?account=A").json()["signal"]
        for k in ("leverage", "liquidation", "traded"): self.assertEqual(list(d[k]), ["A"], k)
        self.assertEqual(c.get("/api/research").status_code, 403)  # step 33: research is ours
        page = c.get("/").text
        self.assertIn('localStorage.acc="A"', page); self.assertIn("#B{display:none!important}", page); self.assertNotIn("#A{display", page)
        self.assertEqual(self.owner().get("/api/accounts").json().keys() >= {"A", "B"}, True)

    async def test_visibility_account_b_only(self):
        await self.signal()
        viewers.create("b@example.com", "viewer-pass-1", "B", tomorrow())
        c = self.viewer("b@example.com")
        self.assertEqual(c.get("/api/signals?account=A").status_code, 403)
        self.assertEqual(c.get("/api/signals?account=B").status_code, 200)
        self.assertEqual(c.get("/api/signals").status_code, 403)                     # the default account is A
        acc = c.get("/api/accounts").json()
        self.assertIn("B", acc); self.assertNotIn("A", acc)
        d = c.get(f"/api/signal/{S}?account=B").json()["signal"]
        self.assertEqual(d["leverage"], {"B": 6}); self.assertEqual(list(d["liquidation"]), ["B"])
        self.assertIn('localStorage.acc="B"', c.get("/coin/BTCUSDT").text)
        self.assertIn("#A{display:none!important}", c.get("/history").text)
        self.assertEqual(c.get("/api/research").status_code, 403)  # step 33

    async def test_visibility_both_and_the_owner_see_both(self):
        await self.signal()
        c = self.viewer()
        acc = c.get("/api/accounts").json()
        self.assertTrue({"A", "B"} <= set(acc))
        self.assertEqual(c.get("/api/signals?account=B").status_code, 200)
        self.assertEqual(self.owner().get(f"/api/signal/{S}?account=A").json()["signal"]["leverage"], {"A": 3, "B": 6})
        self.assertEqual(self.owner().get("/api/history.csv?account=A").status_code, 200)

    async def test_logout_ends_the_session_for_good(self):
        c = self.viewer()
        r = c.post("/logout", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/login?as=viewer"))
        old = self.client(); old.cookies.set("v", "whatever")
        self.assertEqual(old.get("/api/coins").status_code, 401)
        self.assertEqual(c.get("/api/coins").status_code, 401)

class OneDeviceTests(WebBase):
    async def test_a_second_device_kicks_the_first_and_says_why(self):
        first = self.viewer(ip="1.1.1.1", agent=WIN)
        self.assertEqual(first.get("/api/coins").status_code, 200)
        second = self.viewer(client=self.client(ip="2.2.2.2", agent=IPHONE))
        self.assertEqual(second.get("/api/coins").status_code, 200)
        r = first.get("/api/coins"); self.assertEqual(r.status_code, 401)
        self.assertIn("vwhy=replaced", r.headers.get("set-cookie", "")); first.cookies.clear()
        page = self.client().get("/", follow_redirects=False); self.assertEqual(page.status_code, 303)
        kicked = self.client(ip="1.1.1.1", agent=WIN)
        kicked.cookies.set("v", "stale"); kicked.cookies.set("vwhy", "replaced")
        text = kicked.get("/login").text
        self.assertIn("opened on another device", text); self.assertIn("type=email", text)
        self.assertEqual(second.get("/api/coins").status_code, 200)

    async def test_the_admin_panel_shows_both_devices(self):
        self.viewer(ip="1.1.1.1", agent=WIN)
        self.viewer(client=self.client(ip="2.2.2.2", agent=IPHONE))
        owner = self.owner(ip="9.9.9.9")
        v = owner.get("/api/admin").json()["viewers"][0]
        self.assertEqual(v["email"], "fan@example.com")
        self.assertEqual([(d["name"], d["ip"], d["live"]) for d in v["devices"]], [("Safari on iPhone", "2.2.2.2", True), ("Chrome on Windows", "1.1.1.1", False)])
        self.assertTrue(v["online"]); self.assertEqual(len(v["logins"]), 2)

    async def test_expired_by_the_admin_ends_a_running_session_at_once(self):
        c = self.viewer()
        self.assertEqual(c.get("/api/coins").status_code, 200)
        viewers.expire(1)
        r = c.get("/api/coins"); self.assertEqual(r.status_code, 401)
        self.assertIn("vwhy=expired", r.headers["set-cookie"])
        self.assertEqual(c.get("/", follow_redirects=False).status_code, 303)

class AdminTests(WebBase):
    def act(self, c, action, **body): return c.post("/api/admin/" + action, json=body)

    async def test_the_owner_adds_changes_expires_and_removes_a_viewer(self):
        c = self.owner(ip="9.9.9.9")
        r = self.act(c, "viewer-add", email="New@Example.com", password="viewer-pass-1", expires=tomorrow(30), visibility="A")
        self.assertEqual(r.status_code, 200, r.text)
        v = c.get("/api/admin").json()["viewers"]
        self.assertEqual([(x["email"], x["visibility"], x["expires_day"], x["status"]) for x in v], [("new@example.com", "A", tomorrow(30), "active")])
        for bad in (dict(email="x", password="viewer-pass-1", expires=tomorrow(), visibility="A"), dict(email="b@example.com", password="short", expires=tomorrow(), visibility="A"),
                    dict(email="b@example.com", password="viewer-pass-1", expires="", visibility="A"), dict(email="b@example.com", password="viewer-pass-1", expires=tomorrow(), visibility="Z"),
                    dict(email="new@example.com", password="viewer-pass-1", expires=tomorrow(), visibility="A")):
            r = self.act(c, "viewer-add", **bad); self.assertEqual(r.status_code, 400, bad); self.assertTrue(r.json()["error"])
        vid = v[0]["id"]
        viewer = self.viewer("new@example.com")
        self.assertEqual(viewer.get("/api/signals?account=A").status_code, 200)
        self.assertEqual(self.act(c, "viewer-update", id=vid, visibility="B", expires="", password="").status_code, 200)
        self.assertEqual(viewer.get("/api/signals?account=A").status_code, 403)             # takes effect at once
        self.assertEqual(self.act(c, "viewer-update", id=vid, expires=tomorrow(60)).status_code, 200)
        self.assertEqual(c.get("/api/admin").json()["viewers"][0]["expires_day"], tomorrow(60))
        self.assertEqual(self.act(c, "viewer-expire", id=vid).status_code, 200)
        self.assertEqual(viewer.get("/api/coins").status_code, 401)
        self.assertEqual(c.get("/api/admin").json()["viewers"][0]["status"], "expired")
        self.assertEqual(self.client().post("/login", content="e=new@example.com&p=viewer-pass-1&v=1", headers=FORM).status_code, 403)
        self.assertEqual(self.act(c, "viewer-update", id=vid, expires=tomorrow(5)).status_code, 200)       # the owner can give access back
        self.assertEqual(self.client().post("/login", content="e=new@example.com&p=viewer-pass-1&v=1", headers=FORM, follow_redirects=False).status_code, 303)
        self.assertEqual(self.act(c, "viewer-remove", id=vid).status_code, 200)
        self.assertEqual(c.get("/api/admin").json()["viewers"], [])
        self.assertEqual(self.client().post("/login", content="e=new@example.com&p=viewer-pass-1&v=1", headers=FORM).status_code, 401)
        for action in ("viewer-update", "viewer-expire", "viewer-remove"):
            self.assertEqual(self.act(c, action, id=vid).status_code, 404, action)
            self.assertEqual(self.act(c, action, id="1; DROP").status_code, 404, action)
        self.assertEqual(self.act(c, "viewer-nope", id=1).status_code, 404)
        self.assertEqual(self.act(c, "reset", password="wrong").status_code, 401)           # the old actions still work as before

    async def test_the_audit_log_names_the_change_but_never_the_password(self):
        c = self.owner(ip="9.9.9.9")
        self.act(c, "viewer-add", email="log@example.com", password="viewer-pass-1", expires=tomorrow(), visibility="AB")
        self.act(c, "viewer-update", id=1, password="brand-new-pass-3")
        text = " ".join(x["what"] for x in c.get("/api/admin").json()["audit"])
        self.assertIn("viewer added: log@example.com", text); self.assertIn("viewer changed: log@example.com (new password)", text)
        self.assertNotIn("viewer-pass-1", text); self.assertNotIn("brand-new-pass-3", text)

    async def test_a_viewer_cannot_use_the_admin_panel(self):
        viewers.create("fan@example.com", "viewer-pass-1", "AB", tomorrow())
        c = self.viewer()
        self.assertEqual(self.act(c, "viewer-add", email="x@example.com", password="viewer-pass-1", expires=tomorrow(), visibility="AB").status_code, 403)
        self.assertEqual([v["email"] for v in viewers.overview()], ["fan@example.com"])

    async def test_viewer_wrong_logins_reach_the_audit_log(self):
        self.client(ip="7.7.7.7").post("/login", content="e=who@example.com&p=bad&v=1", headers=FORM)
        c = self.owner(ip="9.9.9.9")
        self.assertIn("viewer login: wrong email or password", " ".join(x["what"] for x in c.get("/api/admin").json()["audit"]))

class AdminPageTests(unittest.TestCase):
    def test_the_panel_lists_everything_the_owner_asked_for(self):
        with open("app/static/admin.html", encoding="utf-8") as f: html = f.read()
        for part in ("viewer-add", "viewer-update", "viewer-expire", "viewer-remove", "Expiry date", "Login history", "Device ", "Account A only", "Account B only", "Account A and B", "Reset balances", "Revoke"):
            self.assertIn(part, html, part)
        self.assertNotIn("innerHTML", html)                                           # an email is typed by a person: text only, never markup

if __name__ == "__main__":
    unittest.main()
