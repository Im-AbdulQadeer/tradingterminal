import os, unittest
from fastapi.testclient import TestClient
import historycheck as hc
from app import learndb, main
from tests.test_history_api import Step8Base

class HistoryCheckTests(Step8Base):
    def setUp(self):
        super().setUp()
        client = TestClient(main.app)
        self.old_hc = (hc.ours, hc.page)
        hc.ours = lambda path, text=False: client.get(path).text if text else client.get(path).json()
        hc.page = lambda path, word: word.encode() in client.get(path).content

    def tearDown(self):
        hc.ours, hc.page = self.old_hc[:2]
        super().tearDown()

    def run_check(self):
        problems, lines = [], []
        hc.run(problems, lines.append)
        return problems, lines

    def test_a_healthy_service_passes(self):
        self.finished(); self.finished(side="short", exit_bid=96, exit_ask=96.1); self.finished(account="B")
        problems, lines = self.run_check()
        self.assertEqual(problems, [])
        self.assertTrue(any(l.startswith("history A: 2 finished trades") for l in lines), lines)
        self.assertTrue(any(l.startswith("history B: 1 finished trades") for l in lines))
        self.assertTrue(any(l.startswith("knowledge:") and "no back test yet" in l for l in lines))

    def test_an_empty_service_passes_too(self):
        problems, lines = self.run_check()
        self.assertEqual(problems, []); self.assertTrue(any("0 finished trades" in l for l in lines))

    def test_a_wrong_money_number_is_caught(self):
        t = self.finished()
        t["net"] = t["net"] + 1                                   # a profit that the fees and prices cannot explain
        problems, _ = self.run_check()
        self.assertTrue(any("give net" in p for p in problems), problems)

    def test_a_wrong_fee_is_caught(self):
        t = self.finished()
        t["exit"] = t["exit"] + 5                                 # exit price no longer matches the fees and the gross profit saved with it
        problems, _ = self.run_check()
        self.assertTrue(problems)

    def test_versions_are_listed_and_exported(self):
        s = learndb.Store()
        g = {"key": "S1|5m|trend|major", "strategy": "S1", "tf": "5m", "cond": "trend", "group": "major", "status": "approved", "why": "ok",
             "train": {"n": 40, "pf": 1.5, "avg_r": 0.2, "net": 5.0}, "valid": {"n": 12, "pf": 1.1, "avg_r": 0.1, "net": 1.0}, "test": None}
        s.add_version(1, "active", "first", {"groups": [g], "sets": {"test": None}, "n_trades": 50, "by_strategy": [], "parts": []}, {"approved": [g["key"]], "groups": {}}, None)
        s.db.close()
        problems, lines = self.run_check()
        self.assertEqual(problems, [])
        self.assertTrue(any("1 versions listed" in l and "rules export 1 lines" in l for l in lines), lines)

if __name__ == "__main__":
    unittest.main()
