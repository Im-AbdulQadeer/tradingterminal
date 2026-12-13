import os, tempfile, time, unittest
from decimal import Decimal as D
from fastapi.testclient import TestClient
from app import admin, broker, main

class AdminTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        old, admin.PATH = admin.PATH, os.path.join(d.name, "admin.db")
        self.addCleanup(setattr, admin, "PATH", old)
        self.path = os.path.join(d.name, "trades.db")

    def test_admin_is_blocked_without_a_session(self):
        c, outside = TestClient(main.app), {"x-forwarded-for": "1.2.3.4"}
        self.assertEqual(c.get("/admin", headers=outside, follow_redirects=False).status_code, 303)
        for headers in (outside, {}):                      # local requests get no shortcut into admin
            self.assertEqual(c.get("/api/admin", headers=headers).status_code, 401)
        self.assertEqual(c.post("/api/admin/reset", json={}).status_code, 401)

    def test_a_revoked_device_stays_out(self):
        self.assertTrue(admin.touch("t", "ip", "agent"))
        self.assertTrue(admin.revoke(admin.key("t")))
        self.assertFalse(admin.touch("t", "ip", "agent"))

    def test_reset_restores_balances_and_keeps_history(self):
        b = broker.Broker(self.path)
        t = dict(account="A", symbol="X", closed=5, net=D("-7"), opened=1)
        t.update({k: None for k in broker.MONEY if k not in t})
        b.save(t)
        b.all.append(t)
        self.assertIsNone(b.reset_balances(10))
        for x in (b, broker.Broker(self.path)):
            self.assertEqual(x.summary("A", 10)["balance"], 1000)
            self.assertEqual(len(x.all), 1)

    def test_testclient_logins_are_never_recorded(self):
        self.assertTrue(admin.touch("tc", "203.0.113.5", "testclient"))
        admin.log("203.0.113.5", "tc", "logged in", "testclient")
        admin.log("1.2.3.4", None, "wrong password", "testclient")
        self.assertEqual(admin.overview()["devices"], [])
        self.assertEqual(admin.overview()["audit"], [])

    def test_a_revoked_device_still_refuses_a_testclient_touch(self):
        self.assertTrue(admin.touch("t", "ip", "agent"))
        self.assertTrue(admin.revoke(admin.key("t")))
        self.assertFalse(admin.touch("t", "ip", "testclient"))

    def test_cleanup_deletes_test_rows_but_keeps_real_ones(self):
        self.assertTrue(admin.touch("real", "9.9.9.9", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"))
        c = admin.db()
        with c:   # rows the old code recorded before the fix
            c.execute("INSERT INTO devices VALUES(?,?,?,?,?,0)", ("x1", "1.2.3.4", "testclient", 1, 1))
            c.execute("INSERT INTO devices VALUES(?,?,?,?,?,0)", ("x2", "203.0.113.5", "Mozilla/5.0", 1, 1))
            c.execute("INSERT INTO devices VALUES(?,?,?,?,?,0)", ("x3", "testclient", "agent", 1, 1))
            c.execute("INSERT INTO audit VALUES(?,?,?,?)", (time.time(), "203.0.113.5", "x2", "logged in"))
            c.execute("INSERT INTO audit VALUES(?,?,?,?)", (time.time(), "testclient", "x3", "logged in"))
        c.close()
        admin.log("9.9.9.9", "real", "logged in")
        self.assertEqual(admin.cleanup(), {"devices": 3, "audit": 2})
        devs = admin.overview()["devices"]
        self.assertEqual([d["id"] for d in devs], [admin.key("real")])
        self.assertEqual(devs[0]["name"], "Chrome on Windows")
        self.assertEqual([a["what"] for a in admin.overview()["audit"]], ["logged in"])

    def test_friendly_device_names(self):
        self.assertEqual(admin.friendly("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"), "Chrome on Windows")
        self.assertEqual(admin.friendly("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"), "Safari on iPhone")
        self.assertEqual(admin.friendly("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"), "Firefox on Linux")
        self.assertEqual(admin.friendly("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"), "Chrome on Mac")
        self.assertEqual(admin.friendly("weird-agent"), "weird-agent")
        self.assertEqual(admin.friendly("testclient"), "testclient")

    def test_overview_marks_the_current_device(self):
        admin.touch("mine", "9.9.9.9", "agent")
        admin.touch("other", "8.8.8.8", "agent")
        by_id = {d["id"]: d for d in admin.overview("mine")["devices"]}
        self.assertTrue(by_id[admin.key("mine")]["mine"])
        self.assertFalse(by_id[admin.key("other")]["mine"])
