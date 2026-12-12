import os, tempfile, unittest
from fastapi.testclient import TestClient
import pushcheck as pc
from app import auth, main, push
from tests.test_web_app import WebBase

class PushCheckTests(WebBase):
    def setUp(self):
        super().setUp()
        auth.create("long-password-1")
        self.client = TestClient(main.app, base_url="https://testserver")
        self.old_fetch = pc.fetch
        def fetch(path, outside=False, method="GET"):
            r = self.client.request(method, path, headers=pc.OUTSIDE if outside else {}, content=b"{}" if method == "POST" else None, follow_redirects=False)
            return r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content
        pc.fetch = fetch

    def tearDown(self):
        pc.fetch = self.old_fetch
        super().tearDown()

    def run_check(self):
        problems, lines = [], []
        pc.run(problems, lines.append)
        return problems, lines

    def test_a_healthy_service_passes(self):
        main.notifier.vapid, main.notifier.key = push.load_vapid(os.path.join(self.dir, "v.pem"))
        problems, lines = self.run_check()
        self.assertEqual(problems, [])
        self.assertTrue(any(l.startswith("password:") for l in lines))
        self.assertTrue(any("0 device(s)" in l for l in lines))
        self.assertTrue(any("no phone or PC" in l for l in lines))

    def test_missing_push_key_is_reported(self):
        main.notifier.vapid, main.notifier.key = None, None
        problems, _ = self.run_check()
        self.assertTrue(any("no valid push key" in p for p in problems), problems)

    def test_an_open_data_address_is_caught(self):
        main.notifier.vapid, main.notifier.key = push.load_vapid(os.path.join(self.dir, "v.pem"))
        real = pc.fetch
        pc.fetch = lambda path, outside=False, method="GET": real(path, False, method) if path == "/api/notifications" else real(path, outside, method)
        problems, _ = self.run_check()
        self.assertTrue(any("open to a visitor" in p and "/api/notifications" in p for p in problems), problems)

    def test_a_broken_icon_is_caught(self):
        main.notifier.vapid, main.notifier.key = push.load_vapid(os.path.join(self.dir, "v.pem"))
        real = pc.fetch
        pc.fetch = lambda path, outside=False, method="GET": (200, {}, b"not a png") if path == "/icons/512.png" else real(path, outside, method)
        problems, _ = self.run_check()
        self.assertTrue(any("/icons/512.png" in p for p in problems), problems)

if __name__ == "__main__":
    unittest.main()
