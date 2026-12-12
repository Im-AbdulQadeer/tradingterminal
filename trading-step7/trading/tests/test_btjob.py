import io, os, re, tempfile, unittest, zipfile
from datetime import datetime, timezone
from unittest import mock
from fastapi.testclient import TestClient
from app import backtest as bt, btjob, history as hx, learn, learndb, main
from tests.helpers import walk
from tests.test_runner import RunnerBase, S, candidate

M = 300_000
T0 = 1_767_225_600_000                      # 2026-01-01 00:00 UTC

def day_zip(rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("k.csv", "\n".join(f"{int(r[0])},{r[1]},{r[2]},{r[3]},{r[4]},{r[5]},{int(r[0]) + 299999},1,1,1,1,0" for r in rows))
    return buf.getvalue()

def fake_fetch(days):
    """Serves daily kline zips from a repeatable random walk (test data: the maths is tested, never the market). Nothing else exists."""
    series, asked = {}, []
    def fetch(url):
        asked.append(url)
        m = re.search(r"klines/(\w+)/5m/\w+-5m-(\d{4})-(\d{2})-(\d{2})\.zip$", url)
        if not m: return None
        sym, y, mo, d = m.group(1), *map(int, m.groups()[1:])
        if sym not in series: series[sym] = walk(int(days * 288), sum(map(ord, sym)), step=M, vol=0.004)
        t = int(datetime(y, mo, d, tzinfo=timezone.utc).timestamp() * 1000)
        rows = [b for b in series[sym] if t <= b[0] < t + 86_400_000]
        return day_zip(rows) if rows else None
    fetch.asked = asked
    return fetch

class JobTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = learndb.Store(os.path.join(self.dir, "l.db"))
        self.patches = [mock.patch.object(bt, "WARMUP_DAYS", 11), mock.patch.object(btjob, "MIN_DAYS", 1)]
        for p in self.patches: p.start()

    def tearDown(self):
        for p in self.patches: p.stop()

    def test_a_whole_job_from_download_to_version(self):
        now = T0 + int(12.5 * 86_400_000)
        job = btjob.run({"days": 1, "symbols": ["AAAUSDT", "BBBUSDT"]}, self.store, fake_fetch(12.5), {"AAAUSDT": 1e9, "BBBUSDT": 5e8}, now, log=lambda *_: None)
        j = self.store.job(job)
        self.assertEqual(j["state"], "done", j)
        self.assertEqual((j["done"], j["total"]), (2, 2))
        trades = self.store.trades(job)
        self.assertGreater(len(trades), 0)
        self.assertEqual({t["symbol"] for t in trades} <= {"AAAUSDT", "BBBUSDT"}, True)
        v = self.store.versions(True)[0]
        self.assertEqual(v["job"], job); self.assertEqual(v["report"]["n_trades"], len(trades))
        self.assertIn(v["status"], ("active", "rejected"))
        if v["status"] == "rejected": self.assertTrue(v["note"])                 # a refusal always says why
        self.assertEqual(v["rules"]["groups"], {"AAAUSDT": "major", "BBBUSDT": "major"})
        self.assertIsNone(self.store.running())

    def test_a_coin_that_cannot_be_loaded_is_reported_and_the_rest_continue(self):
        f = fake_fetch(12.5)
        real = f
        def fetch(url): return None if "BBBUSDT" in url else real(url)
        now = T0 + int(12.5 * 86_400_000)
        job = btjob.run({"days": 1, "symbols": ["AAAUSDT", "BBBUSDT"]}, self.store, fetch, {"AAAUSDT": 1e9}, now, log=lambda *_: None)
        j = self.store.job(job)
        self.assertTrue(any("BBBUSDT" in e for e in j["errors"]))
        self.assertTrue(all(t["symbol"] == "AAAUSDT" for t in self.store.trades(job)))

    def test_no_data_at_all_is_a_failed_job_not_a_fake_result(self):
        job = btjob.run({"days": 1, "symbols": ["AAAUSDT"]}, self.store, lambda url: None, {}, T0 + 12 * 86_400_000, log=lambda *_: None)
        self.assertEqual(self.store.job(job)["state"], "failed"); self.assertEqual(self.store.versions(), [])

    def test_no_coins_is_refused(self):
        with self.assertRaises(ValueError): btjob.run({"days": 1}, self.store, lambda u: None, {}, T0)

    def test_coin_choice(self):
        self.assertEqual(btjob.pick({"A": 1, "B": 5, "C": 3}, 2), ["B", "C"])
        self.assertEqual(btjob.pick({}, 5, ["X", "Y"]), ["X", "Y"])

class GateTests(RunnerBase):
    """The live engine only lets approved groups make STRONG signals once a version is active."""
    def setUp(self):
        super().setUp()
        self.db = os.path.join(self.dir, "l.db")
        s = learndb.Store(self.db)
        s.add_version(1, "active", "n", {}, {"approved": ["S1|5m|trend|major"], "groups": {S: "major"}}, None)
        s.db.close()

    def test_rules_object_demotes_everything_not_approved(self):
        r = learndb.Rules(self.db, 0)
        self.assertTrue(r.allows("S1", "5m", "trend", S))
        self.assertFalse(r.allows("S1", "5m", "range", S))
        self.assertFalse(r.allows("S2", "5m", "trend", S))

    def test_win_chance_is_hidden_until_the_model_is_proven(self):
        eng = self.e
        eng.rules = learndb.Rules(self.db, 0); eng.rules.refresh()
        sig = {"tf": "5m", "side": "long", "strategy": "S1", "rr_net": 2.0, "created": self.clock(), "parts": [{"points": 10, "max": 20}] * 7}
        self.assertIsNone(eng.win_chance(S, sig, {"cond": "trend"}))
        rows = [{"symbol": "X", "group": "g", "side": "long", "strategy": "S1", "tf": "5m", "cond": "trend", "pf": [0.5] * 7, "rr_net": 2.0, "hour": 1,
                 "atr_pct": 0.5, "reason": "target" if i % 2 else "stop"} for i in range(60)]
        model = learn.fit(rows, epochs=5)
        eng.rules.model = {"model": model, "eval": {"reliable": False}}
        self.assertIsNone(eng.win_chance(S, sig, {"cond": "trend"}))
        eng.rules.model = {"model": model, "eval": {"reliable": True}}
        self.assertTrue(0 <= eng.win_chance(S, sig, {"cond": "trend"}) <= 100)

class LearningApiTests(RunnerBase):
    def setUp(self):
        super().setUp()
        self.old = (main.market, main.broker, main.signals)
        main.market, main.broker, main.signals = self.m, self.broker, self.e
        self.p = mock.patch.object(learndb, "PATH", os.path.join(self.dir, "api.db")); self.p.start()
        self.signed_in = mock.patch.object(main.auth, "valid", return_value=True); self.signed_in.start()      # the owner's cookie
        self.c = TestClient(main.app)

    def tearDown(self):
        self.signed_in.stop(); self.p.stop()
        main.market, main.broker, main.signals = self.old

    def test_empty_state_is_honest(self):
        j = self.c.get("/api/learning").json()
        self.assertEqual((j["job"], j["versions"], j["report"], j["active"]), (None, [], None, None))
        self.assertFalse(j["rules"]["gate_on"])
        self.assertEqual(set(j["readiness"]), {"A", "B"}); self.assertEqual(j["readiness"]["A"]["status"], "LEARNING")
        self.assertEqual(self.c.get("/learning").status_code, 200)

    def test_shows_the_active_version_and_rolls_back(self):
        s = learndb.Store()
        a = s.add_version(1, "active", "first", {"overall": {"n": 1}}, {"approved": ["x"], "groups": {}}, None)
        b = s.add_version(2, "active", "second", {"overall": {"n": 2}}, {"approved": ["x", "y"], "groups": {}}, None)
        s.db.close()
        j = self.c.get("/api/learning").json()
        self.assertEqual((j["active"], j["shown"], j["rules"]["approved"]), (b, b, 2)); self.assertEqual(j["report"]["overall"]["n"], 2)
        self.assertEqual(self.c.get(f"/api/learning?version={a}").json()["report"]["overall"]["n"], 1)
        self.assertEqual(self.c.post("/api/learning/rollback").json()["active"], a)
        self.assertEqual(self.c.get("/api/learning").json()["active"], a)
        self.assertEqual(self.c.post("/api/learning/rollback").json()["active"], b)           # going back again returns to the newer one
        self.assertEqual(self.c.get("/api/learning").json()["active"], b)

    def test_rollback_with_one_version_is_refused(self):
        s = learndb.Store(); s.add_version(1, "active", "only", {}, {"approved": [], "groups": {}}, None); s.db.close()
        self.assertEqual(self.c.post("/api/learning/rollback").status_code, 409)

    def test_run_and_cancel(self):
        with mock.patch.object(main, "start_job", return_value=4242) as sj:
            r = self.c.post("/api/learning/run", json={"days": 999, "coins": 0})
            self.assertEqual(r.json(), {"ok": True, "pid": 4242, "days": 120, "coins": 1}); sj.assert_called_once_with(120, 1)
        with mock.patch.object(main, "start_job", return_value=None):
            self.assertEqual(self.c.post("/api/learning/run", json={}).status_code, 409)
        self.assertEqual(self.c.post("/api/learning/cancel").status_code, 409)
        s = learndb.Store(); j = s.new_job({}, 1); s.update_job(j, pid=999_999_999); s.db.close()
        self.assertEqual(self.c.post("/api/learning/cancel").status_code, 200)
        self.assertEqual(learndb.Store().job()["state"], "cancelled")

    def test_changes_need_the_password_from_outside(self):
        self.signed_in.stop()
        hdr = {"x-forwarded-for": "1.2.3.4"}
        for path in ("/api/learning/run", "/api/learning/cancel", "/api/learning/rollback"):
            self.assertEqual(self.c.post(path, headers=hdr).status_code, 401, path)
        self.assertEqual(self.c.get("/api/learning", headers=hdr).status_code, 401)
        r = self.c.get("/learning", headers=hdr, follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/login"))
        self.signed_in.start()

if __name__ == "__main__":
    unittest.main()
