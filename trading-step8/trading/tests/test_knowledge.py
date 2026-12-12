import csv, io, os, unittest
from app import knowledge as kn, learnlog as ll, tradelog as tl
from tests.helpers import T0
from tests.test_tradelog import trade

APP = os.path.join(os.path.dirname(__file__), "..", "app")
TESTS = os.path.dirname(__file__)

def stat(n=0, net=0.0, avg_r=None, pf=None):
    return {"n": n, "wins": 0, "win_rate": None, "avg_r": avg_r, "pf": pf, "net": net, "max_dd": 0.0, "max_dd_pct": 0.0, "avg_s": None}

REPORT = {"by_strategy": [{"strategy": "S1", "all": stat(120, 12.5, 0.2, 1.4), "groups": 6, "approved": 2},
                          {"strategy": "S2", "all": stat(80, -9.0, -0.1, 0.8), "groups": 4, "approved": 0},
                          {"strategy": "S3", "all": stat(0), "groups": 0, "approved": 0}],
          "parts": [{"part": "Trend and structure", "high": stat(50, avg_r=0.3), "low": stat(60, avg_r=0.1), "lift_r": 0.2},
                    {"part": "Key levels", "high": stat(50, avg_r=0.0), "low": stat(60, avg_r=0.1), "lift_r": -0.1}]}

class CatalogueTests(unittest.TestCase):
    def test_ids_are_unique_and_sources_exist(self):
        ids = [r["id"] for r in kn.RULES]
        self.assertEqual(len(ids), len(set(ids)))
        src = {s["id"] for s in kn.SOURCES}
        self.assertEqual(len(src), len(kn.SOURCES))
        for r in kn.RULES: self.assertTrue(set(r["sources"]) <= src, r["id"])

    def test_every_rule_points_at_real_code_and_real_tests(self):
        for r in kn.RULES:
            self.assertTrue(os.path.exists(os.path.join(APP, r["module"])), (r["id"], r["module"]))
            for f in r["tests"]: self.assertTrue(os.path.exists(os.path.join(TESTS, f)), (r["id"], f))
            self.assertGreater(kn.test_count(r["tests"]), 0, r["id"])

    def test_all_eight_strategies_all_candle_chart_and_ict_groups_are_listed(self):
        self.assertEqual([r["strategy"] for r in kn.RULES if r["strategy"]], [f"S{i}" for i in range(1, 9)])
        names = {r["group"] for r in kn.RULES}
        for g in ("Strategies", "Candlestick patterns", "Chart patterns", "Price action", "ICT concepts", "Indicators", "Score", "Money and risk", "Signals and timer", "Learning"):
            self.assertIn(g, names)

    def test_only_the_brief_is_credited_and_nothing_unread_is_claimed(self):
        used = [s["id"] for s in kn.SOURCES if s["state"] == "used"]
        self.assertEqual(used, ["brief", "vision"])
        for s in kn.SOURCES:
            if s["kind"] in ("study", "book"): self.assertIn(s["state"], ("waiting", "missing"))
        self.assertEqual(sum(1 for s in kn.SOURCES if s["kind"] == "book"), 5)
        for r in kn.RULES: self.assertEqual(r["sources"], ["brief"])

    def test_test_count_counts_methods_in_the_files(self):
        self.assertGreaterEqual(kn.test_count(["test_tradelog.py"]), 25)
        self.assertEqual(kn.test_count(["no_such_file.py"]), 0)

class BuildTests(unittest.TestCase):
    def build(self, report=REPORT, live=None, shadows=()):
        return kn.build(report, {"id": 3}, live or {"A": [], "B": []}, list(shadows))

    def rule(self, out, rid): return next(r for g in out["groups"] for r in g["rules"] if r["id"] == rid)

    def test_strategy_with_an_approved_group(self):
        r = self.rule(self.build(), "S1")
        self.assertEqual((r["state"], r["back"]["n"], r["back"]["approved"], r["back"]["groups"]), ("ok", 120, 2, 6))
        self.assertIn("2 of 6", r["note"])

    def test_tested_but_nothing_approved_and_tested_without_trades(self):
        out = self.build()
        self.assertEqual(self.rule(out, "S2")["state"], "warn"); self.assertIn("no rule group passed", self.rule(out, "S2")["note"])
        self.assertIn("no trades", self.rule(out, "S3")["note"])
        self.assertEqual(self.rule(out, "S4")["state"], "warn")           # in the report's strategy list? no: not in it, so no numbers
        self.assertIsNone(self.rule(out, "S4")["back"])

    def test_s8_is_never_claimed_as_tested(self):
        r = self.rule(self.build(), "S8")
        self.assertIsNone(r["back"]); self.assertEqual(r["state"], "dim"); self.assertIn("Not back tested", r["note"])

    def test_without_any_back_test_nothing_is_claimed(self):
        out = self.build(report=None)
        for rid in ("S1", "Q1"): self.assertEqual((self.rule(out, rid)["back"], self.rule(out, rid)["state"]), (None, "dim"))
        self.assertIn("No back test", self.rule(out, "S1")["note"])

    def test_score_parts_use_the_lift_and_unavailable_parts_say_so(self):
        out = self.build()
        self.assertEqual(self.rule(out, "Q1")["state"], "ok"); self.assertEqual(self.rule(out, "Q2")["state"], "warn")
        self.assertIsNone(self.rule(out, "Q3")["back"])
        for rid in ("Q4", "Q7"): self.assertIn("Not measurable", self.rule(out, rid)["note"])

    def test_detectors_say_the_success_rate_is_not_measured(self):
        r = self.rule(self.build(), "C1")
        self.assertIsNone(r["back"]); self.assertIn("not measured", r["note"]); self.assertGreater(r["tests"]["n"], 0)

    def test_live_results_are_per_account_and_shadow_is_shared(self):
        a = tl.closed_rows([trade(id=1, strategy="S1"), trade(id=2, strategy="S1", exit="99", reason="stop")], "A")
        b = tl.closed_rows([trade(id=3, account="B", strategy="S1")], "B")
        sh = [{"strategy": "S1", "tf": "5m", "kind": "STRONG", "closed": 1, "r": 1.0}, {"strategy": "S1", "tf": "5m", "kind": "STRONG", "closed": 2, "r": -1.0}]
        r = self.rule(self.build(live={"A": a, "B": b}, shadows=sh), "S1")
        self.assertEqual((r["live"]["A"]["n"], r["live"]["A"]["wins"]), (2, 1)); self.assertEqual((r["live"]["B"]["n"], r["live"]["B"]["wins"]), (1, 1))
        self.assertEqual((r["shadow"]["n"], r["shadow"]["wins"]), (2, 1))
        self.assertAlmostEqual(r["live"]["A"]["net"], sum(x["net"] for x in a), places=7)

    def test_totals(self):
        out = self.build()
        self.assertEqual(out["n_rules"], len(kn.RULES)); self.assertEqual(out["version"], {"id": 3})
        files = sorted({f for g in out["groups"] for r in g["rules"] for f in r["tests"]["files"]})
        self.assertEqual(out["tests_total"], kn.test_count(files))                      # every file counted once
        self.assertLess(out["tests_total"], sum(r["tests"]["n"] for g in out["groups"] for r in g["rules"]))       # (rules share files)
        self.assertEqual(sum(len(g["rules"]) for g in out["groups"]), len(kn.RULES))

def version(i, approved, status="retired", activated=None, test=None, note="n"):
    return {"id": i, "created": T0 + i, "status": status, "note": note, "activated": activated, "rules": {"approved": approved},
            "report": {"sets": {"test": test}, "n_trades": 100 + i, "start": 1, "end": 2, "groups": [
                {"key": "S1|5m|trend|major", "strategy": "S1", "tf": "5m", "cond": "trend", "group": "major", "status": "approved", "why": "ok, yes",
                 "train": stat(40, 5.0, 0.2, 1.5), "valid": stat(12, 1.0, 0.1, 1.1), "test": stat(15, 2.0, 0.3, 1.8)},
                {"key": "S2|15m|range|other", "strategy": "S2", "tf": "15m", "cond": "range", "group": "other", "status": "too few", "why": "few",
                 "train": stat(3), "valid": stat(0), "test": None}]}, "model": None}

class LearnlogTests(unittest.TestCase):
    def test_changes_compare_with_the_version_that_was_active_before(self):
        vs = [version(1, ["a", "b"], "retired", activated=10), version(2, ["b", "c"], "active", activated=20), version(3, ["z"], "rejected")]
        ch = ll.changes(vs)
        self.assertEqual([c["id"] for c in ch], [3, 2, 1])
        c1, c2, c3 = ch[2], ch[1], ch[0]
        self.assertEqual((c1["added"], c1["removed"], c1["kept"]), (["a", "b"], [], 0))
        self.assertEqual((c2["added"], c2["removed"], c2["kept"]), (["c"], ["a"], 1))
        self.assertEqual((c3["added"], c3["removed"], c3["status"]), (["z"], ["b", "c"], "rejected"))      # a rejected version still shows what it would have changed
        self.assertEqual(c2["n_trades"], 102)

    def test_a_rejected_version_does_not_become_the_base_for_the_next(self):
        vs = [version(1, ["a"], "retired", activated=1), version(2, ["x"], "rejected"), version(3, ["a", "b"], "active", activated=3)]
        c3 = ll.changes(vs)[0]
        self.assertEqual((c3["added"], c3["removed"]), (["b"], []))

    def test_no_versions(self):
        self.assertEqual(ll.changes([]), [])

    def test_rules_csv(self):
        rows = list(csv.reader(io.StringIO(ll.rules_csv(version(1, ["a"])))))
        self.assertEqual(rows[0], ll.HEAD); self.assertEqual(len(rows), 3)
        w = dict(zip(rows[0], rows[1]))
        self.assertEqual((w["strategy"], w["status"], w["why"], w["train_trades"], w["train_profit_factor"], w["final_test_trades"]), ("S1", "approved", "ok, yes", "40", "1.5", "15"))
        w2 = dict(zip(rows[0], rows[2]))
        self.assertEqual((w2["status"], w2["final_test_trades"], w2["validation_trades"]), ("too few", "", "0"))
        self.assertEqual(list(csv.reader(io.StringIO(ll.rules_csv(None)))), [ll.HEAD])

if __name__ == "__main__":
    unittest.main()
