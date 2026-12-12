import os, tempfile, time, unittest
from app import learndb

def version(store, status, approved=("S1|5m|trend|major",), job=1, groups=None, model=None):
    return store.add_version(job, status, "note", {"x": 1}, {"approved": list(approved), "groups": groups or {"XUSDT": "major"}}, model)

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "l.db")
        self.s = learndb.Store(self.path)

    def test_job_lifecycle_and_progress(self):
        j = self.s.new_job({"days": 30}, 5)
        self.s.update_job(j, done=2, current="BTCUSDT", message="x", counts={"signals": 3}, errors=["a"])
        row = self.s.job()
        self.assertEqual((row["state"], row["done"], row["total"], row["current"]), ("running", 2, 5, "BTCUSDT"))
        self.assertEqual((row["params"], row["counts"], row["errors"]), ({"days": 30}, {"signals": 3}, ["a"]))
        self.assertEqual(self.s.running()["id"], j)
        self.s.update_job(j, state="done", finished=learndb.now_ms())
        self.assertIsNone(self.s.running()); self.assertIsNotNone(self.s.last_finished())
        with self.assertRaises(KeyError): self.s.update_job(j, evil=1)

    def test_a_job_that_stopped_beating_is_closed_as_failed(self):
        j = self.s.new_job({}, 1)
        self.s.db.execute("UPDATE jobs SET updated=? WHERE id=?", (learndb.now_ms() - 3_600_000, j)); self.s.db.commit()
        self.assertIsNone(self.s.running())
        self.assertEqual(self.s.job()["state"], "failed")

    def test_trades_saved_and_old_runs_pruned(self):
        ids = [self.s.new_job({}, 1) for _ in range(learndb.KEEP_RUNS + 2)]
        for i in ids: self.s.add_trades(i, [{"symbol": "X", "signal_t": 5, "v": i}, {"symbol": "X", "signal_t": 1, "v": i}])
        self.assertEqual([t["signal_t"] for t in self.s.trades(ids[0])], [1, 5])
        self.s.prune()
        self.assertEqual(self.s.trades(ids[0]), []); self.assertEqual(len(self.s.trades(ids[-1])), 2)

    def test_only_one_version_is_active_and_rollback_restores_the_previous(self):
        a = version(self.s, "active"); self.assertEqual(self.s.active()["id"], a)
        b = version(self.s, "active", approved=("S2|5m|trend|major",))
        self.assertEqual(self.s.active()["id"], b)
        self.assertEqual([v["status"] for v in self.s.versions()], ["active", "retired"])
        self.assertEqual(self.s.rollback(), a); self.assertEqual(self.s.active()["id"], a)
        self.assertIn("rolled back", self.s.version(b)["note"])
        c = version(self.s, "rejected"); self.assertEqual(self.s.active()["id"], a)      # a rejected version never becomes active
        self.assertEqual(self.s.version(c)["status"], "rejected")

    def test_rollback_without_history_does_nothing(self):
        self.assertIsNone(self.s.rollback())
        version(self.s, "active"); self.assertIsNone(self.s.rollback())

class RulesTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "l.db")
        self.now = [1000.0]
        self.clock = lambda: self.now[0]

    def test_everything_is_allowed_until_a_version_is_active(self):
        r = learndb.Rules(self.path, 60, self.clock)
        self.assertTrue(r.allows("S1", "5m", "trend", "XUSDT")); self.assertFalse(r.active)          # no file at all
        s = learndb.Store(self.path); version(s, "rejected"); s.db.close()
        self.now[0] += 100
        self.assertTrue(r.allows("S9", "5m", "x", "XUSDT")); self.assertFalse(r.active)

    def test_active_version_gates_by_group_and_picks_up_changes(self):
        s = learndb.Store(self.path); version(s, "active", model={"model": {}, "eval": {"reliable": False}})
        r = learndb.Rules(self.path, 60, self.clock)
        self.assertTrue(r.allows("S1", "5m", "trend", "XUSDT"))
        self.assertFalse(r.allows("S1", "5m", "range", "XUSDT"))         # other condition
        self.assertFalse(r.allows("S1", "5m", "trend", "OTHERUSDT"))     # unknown coin counts as group "other"
        self.assertFalse(r.allows("S3", "5m", "trend", "XUSDT"))
        self.assertTrue(r.active); self.assertIsNotNone(r.model)
        version(s, "active", approved=("S3|5m|trend|major",))
        self.assertFalse(r.allows("S3", "5m", "trend", "XUSDT"))         # not re-read before the refresh time
        self.now[0] += 61
        self.assertTrue(r.allows("S3", "5m", "trend", "XUSDT"))
        s.deactivate(); self.now[0] += 61
        self.assertTrue(r.allows("S1", "5m", "range", "XUSDT")); self.assertFalse(r.active)

if __name__ == "__main__":
    unittest.main()
