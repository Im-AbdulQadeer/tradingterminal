import os, tempfile, unittest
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
