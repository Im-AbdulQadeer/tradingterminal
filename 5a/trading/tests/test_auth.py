import os, tempfile, unittest
from app import auth

class AuthTests(unittest.TestCase):
    def test_password_and_session(self):
        with tempfile.TemporaryDirectory() as d:
            auth.PATH = os.path.join(d, "auth.json")
            self.assertFalse(auth.valid("1.x"))
            auth.create("long-password")
            self.assertTrue(auth.check("long-password"))
            self.assertFalse(auth.check("wrong"))
            t = auth.token(now=1000)
            self.assertTrue(auth.valid(t, now=2000))
            self.assertFalse(auth.valid(t, now=10**9))
            self.assertFalse(auth.valid("9999999999." + t.split(".")[1], now=2000))
            with self.assertRaises(FileExistsError): auth.create("someone-else")
