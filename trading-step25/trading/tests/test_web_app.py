import os, tempfile, unittest
from unittest import mock
from fastapi.testclient import TestClient
from app import auth, main, push

OUT = {"x-forwarded-for": "203.0.113.5"}                     # what Caddy adds to every visitor's request
PAGES = ["/", "/upcoming", "/research", "/learning", "/history", "/reports", "/knowledge", "/notifications", "/coin/BTCUSDT"]
SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "B" * 40, "auth": "a" * 16}}

class Fake:
    def __init__(self): self.sent = []
    def __call__(self, sub, payload, vapid, subject, ttl):
        self.sent.append((payload, subject)); return 201, None

class WebBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = (auth.PATH, main.notifier, dict(main.fails))
        auth.PATH = os.path.join(self.dir, "auth.json")
        main.fails.clear()
        self.fake = Fake()
        main.notifier = push.Notifier(push.Store(os.path.join(self.dir, "p.db")), os.path.join(self.dir, "notify.json"), vapid=("k", "pub-key"), send=self.fake)
        self.c = TestClient(main.app, base_url="https://testserver")

    def tearDown(self):
        auth.PATH, main.notifier = self.old[0], self.old[1]
        main.fails.clear()

    def login(self, password="long-password-1"):
        r = self.c.post("/login", content=f"p={password}", headers={**OUT, "content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303, r.text)
        return r

class PublicAndGuardTests(WebBase):
    def test_install_files_open_before_login(self):
        auth.create("long-password-1")
        for path, kind in (("/manifest.webmanifest", "application/manifest+json"), ("/sw.js", "application/javascript"), ("/offline", "text/html"),
                           ("/icons/192.png", "image/png"), ("/icons/512.png", "image/png"), ("/icons/maskable-512.png", "image/png"),
                           ("/icons/apple-180.png", "image/png"), ("/icons/badge.png", "image/png"), ("/login", "text/html")):
            r = self.c.get(path, headers=OUT)
            self.assertEqual(r.status_code, 200, path)
            self.assertTrue(r.headers["content-type"].startswith(kind), (path, r.headers["content-type"]))

    def test_everything_else_needs_the_password_from_outside(self):
        auth.create("long-password-1")
        for path in PAGES:
            r = self.c.get(path, headers=OUT, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers["location"]), (303, "/login"), path)
        for path in ("/api/notifications", "/api/notifications/poll", "/api/signals", "/static/notify.js", "/api/history", "/status"):
            self.assertEqual(self.c.get(path, headers=OUT).status_code, 401, path)
        for path in ("/api/push/test", "/api/push/subscribe", "/api/notifications/settings", "/api/password", "/api/learning/run"):
            self.assertEqual(self.c.post(path, headers=OUT, json={}).status_code, 401, path)
        self.assertEqual(self.c.get("/icons/nope.png", headers=OUT).status_code, 404)

    def test_the_server_itself_can_still_run_its_checks(self):
        auth.create("long-password-1")
        self.assertEqual(self.c.get("/api/notifications").status_code, 200)         # no X-Forwarded-For: only this machine

    def test_security_headers_on_every_answer(self):
        auth.create("long-password-1")
        for path in ("/login", "/api/signals", "/manifest.webmanifest"):
            h = self.c.get(path, headers=OUT).headers
            self.assertEqual(h["x-content-type-options"], "nosniff")
            self.assertEqual(h["x-frame-options"], "DENY")
            self.assertIn("max-age=", h["strict-transport-security"])

    def test_manifest_makes_the_app_installable(self):
        m = self.c.get("/manifest.webmanifest").json()
        self.assertEqual((m["display"], m["start_url"], m["scope"]), ("standalone", "/", "/"))
        sizes = {(i["sizes"], i["purpose"]) for i in m["icons"]}
        self.assertTrue({("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes)
        for i in m["icons"]: self.assertEqual(self.c.get(i["src"]).status_code, 200)
        sw = self.c.get("/sw.js")
        self.assertEqual((sw.headers["service-worker-allowed"], sw.headers["cache-control"]), ("/", "no-cache"))
        self.assertIn("addEventListener('push'", sw.text)

    def test_login_page_is_installable_too(self):
        self.assertIn("manifest.webmanifest", self.c.get("/login?as=owner", headers=OUT).text)      # step 24: the owner part of the login page; the viewer-first page has no install files

    def test_five_wrong_passwords_lock_that_visitor_only(self):
        auth.create("long-password-1")
        form = {"content-type": "application/x-www-form-urlencoded"}
        for _ in range(5): self.assertEqual(self.c.post("/login", content="p=wrong", headers={**OUT, **form}).status_code, 401)
        self.assertEqual(self.c.post("/login", content="p=long-password-1", headers={**OUT, **form}).status_code, 429)
        other = {"x-forwarded-for": "198.51.100.9", **form}
        self.assertEqual(self.c.post("/login", content="p=long-password-1", headers=other, follow_redirects=False).status_code, 303)

class PagesTests(WebBase):
    def test_every_page_has_the_app_tags_and_the_notification_script(self):
        auth.create("long-password-1")
        self.login()
        for path in PAGES:
            r = self.c.get(path, headers=OUT)
            self.assertEqual(r.status_code, 200, path)
            for part in ('rel="manifest"', 'rel="apple-touch-icon"', 'name="theme-color"', '<script src="/static/notify.js?v=9" defer></script>', "<title>"):
                self.assertIn(part, r.text, (path, part))
            self.assertLess(r.text.index('rel="manifest"'), r.text.index("<style>") if "<style>" in r.text else 10**9)
            self.assertEqual(r.headers["cache-control"], "no-cache")
        self.assertEqual(self.c.get("/static/notify.js", headers=OUT).status_code, 200)

class NotificationApiTests(WebBase):
    def setUp(self):
        super().setUp()
        auth.create("long-password-1")
        self.login()

    def get(self, path): return self.c.get(path, headers=OUT)
    def post(self, path, body=None): return self.c.post(path, headers=OUT, json=body if body is not None else {})

    def test_overview(self):
        j = self.get("/api/notifications").json()
        self.assertEqual((j["key"], j["push_ready"], j["devices"], j["items"]), ("pub-key", True, [], []))
        self.assertEqual(len(j["types"]), 3)         # step 25: signal made, trade opened, trade closed
        self.assertEqual(j["settings"], push.default_settings())

    def test_settings_are_saved(self):
        r = self.post("/api/notifications/settings", {"types": {"trade_closed": False}, "practice": True}).json()["settings"]
        self.assertFalse(r["types"]["trade_closed"]); self.assertNotIn("practice", r)       # step 25: there is no practice switch any more
        self.assertEqual(self.get("/api/notifications").json()["settings"], r)
        self.assertEqual(self.c.post("/api/notifications/settings", headers=OUT, content="nope").status_code, 400)
        self.assertEqual(self.post("/api/notifications/settings", []).status_code, 400)

    def test_device_turn_on_test_and_off(self):
        self.assertEqual(self.post("/api/push/subscribe", {"subscription": {"endpoint": "http://x", "keys": {}}}).status_code, 400)
        self.assertEqual(self.post("/api/push/subscribe", {}).status_code, 400)
        r = self.c.post("/api/push/subscribe", headers={**OUT, "host": "172-198-131-42.sslip.io", "user-agent": "TestPhone/1.0"}, json={"subscription": SUB})
        self.assertEqual(r.json(), {"ok": True, "devices": 1})
        self.assertEqual(self.get("/api/notifications").json()["devices"][0]["agent"], "TestPhone/1.0")
        t = self.post("/api/push/test").json()
        self.assertEqual((t["devices"], t["sent"], t["failed"]), (1, 1, 0))
        payload, subject = self.fake.sent[0]
        self.assertEqual((payload["title"], payload["type"], subject), ("Test notification", "test", "https://172-198-131-42.sslip.io"))
        items = self.get("/api/notifications/poll?since=0").json()
        self.assertEqual([n["label"] for n in items["items"]], ["Test"])
        self.assertEqual(items["items"][0]["id"], items["last_id"])
        self.assertEqual(self.get(f"/api/notifications/poll?since={items['last_id']}").json()["items"], [])
        off = self.post("/api/push/unsubscribe", {"endpoint": SUB["endpoint"]}).json()
        self.assertEqual((off["removed"], off["devices"]), (True, 0))

    def test_test_button_without_a_device_still_shows_in_the_app(self):
        t = self.post("/api/push/test").json()
        self.assertEqual((t["devices"], t["sent"]), (0, 0))
        self.assertEqual(len(self.get("/api/notifications").json()["items"]), 1)

    def test_device_limit(self):
        for i in range(push.MAX_DEVICES): main.notifier.store.add_sub({**SUB, "endpoint": f"https://p.example.com/{i}"}, "x", 1)
        self.assertEqual(self.post("/api/push/subscribe", {"subscription": SUB}).status_code, 409)

    def test_without_push_keys_the_server_says_so(self):
        main.notifier.vapid = None
        self.assertFalse(self.get("/api/notifications").json()["push_ready"])
        self.assertEqual(self.post("/api/push/subscribe", {"subscription": SUB}).status_code, 503)

class PasswordTests(WebBase):
    def test_change_password_logs_out_old_sessions(self):
        auth.create("long-password-1")
        self.login()
        old = self.c.cookies.get("s")
        self.assertEqual(self.c.post("/api/password", headers=OUT, json={"current": "wrong", "new": "another-pass-2"}).status_code, 401)
        self.assertEqual(self.c.post("/api/password", headers=OUT, json={"current": "long-password-1", "new": "short"}).status_code, 400)
        self.assertEqual(self.c.post("/api/password", headers=OUT, json={"current": "long-password-1", "new": "another-pass-2"}).status_code, 200)
        self.assertTrue(auth.check("another-pass-2"))
        self.assertFalse(auth.check("long-password-1"))
        self.assertEqual(self.c.get("/api/notifications", headers=OUT).status_code, 200)          # this device got a fresh session
        other = TestClient(main.app, base_url="https://testserver")
        other.cookies.set("s", old)
        self.assertEqual(other.get("/api/notifications", headers=OUT).status_code, 401)             # the old session is dead

    def test_five_wrong_current_passwords_lock_the_form(self):
        auth.create("long-password-1")
        self.login()
        for _ in range(5): self.assertEqual(self.c.post("/api/password", headers=OUT, json={"current": "x", "new": "another-pass-2"}).status_code, 401)
        self.assertEqual(self.c.post("/api/password", headers=OUT, json={"current": "long-password-1", "new": "another-pass-2"}).status_code, 429)

    def test_logout_removes_the_cookie(self):
        auth.create("long-password-1")
        self.login()
        r = self.c.post("/logout", headers=OUT, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/login"))
        self.assertIn("s=", r.headers["set-cookie"])
        self.assertEqual(self.c.get("/api/notifications", headers=OUT).status_code, 401)

    def test_auth_change_unit(self):
        auth.create("long-password-1")
        before = auth.load()["key"]
        self.assertFalse(auth.change("wrong", "another-pass-2"))
        self.assertFalse(auth.change("long-password-1", "short"))
        self.assertTrue(auth.change("long-password-1", "another-pass-2"))
        self.assertNotEqual(auth.load()["key"], before)
        self.assertEqual(oct(os.stat(auth.PATH).st_mode & 0o777), oct(0o600))

if __name__ == "__main__":
    unittest.main()
