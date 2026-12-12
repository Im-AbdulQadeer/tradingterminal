import os, tempfile, unittest
import watch

NOW = 1_800_000_000.0
GOOD = {"ok": True, "uptime": 4000, "loop_age_s": 1.0, "coins": 90, "delayed": 0.02}

class JudgeTests(unittest.TestCase):
    def test_healthy(self):
        self.assertEqual(watch.judge(GOOD), (None, False))

    def test_no_answer(self):
        self.assertEqual(watch.judge(None), ("no answer", False))

    def test_a_service_that_just_started_gets_time(self):
        self.assertEqual(watch.judge({**GOOD, "uptime": 60, "loop_age_s": 500, "delayed": 1.0}), (None, False))

    def test_stuck_loop(self):
        reason, dead = watch.judge({**GOOD, "loop_age_s": 61})
        self.assertIn("stuck", reason); self.assertFalse(dead)
        self.assertEqual(watch.judge({**GOOD, "loop_age_s": 59}), (None, False))

    def test_dead_feed_only_when_almost_all_coins_are_delayed(self):
        self.assertEqual(watch.judge({**GOOD, "delayed": 0.9}), ("price feed dead", True))
        self.assertEqual(watch.judge({**GOOD, "delayed": 0.5}), (None, False))
        self.assertEqual(watch.judge({**GOOD, "coins": 0, "delayed": None}), (None, False))

class DecideTests(unittest.TestCase):
    def run_checks(self, pings, start=NOW, step=60, state=None):
        out = []
        for i, p in enumerate(pings):
            state, action, note = watch.decide(state, p, start + i * step)
            out.append((action, note))
        return state, out

    def test_three_bad_checks_in_a_row_restart(self):
        state, out = self.run_checks([None, None, None])
        self.assertEqual([a for a, _ in out], [None, None, "restart"])
        self.assertTrue(out[2][1].startswith("RESTART: no answer"))
        self.assertEqual(state["bad"], 0)

    def test_one_good_check_resets_the_count(self):
        _, out = self.run_checks([None, None, GOOD, None, None])
        self.assertEqual([a for a, _ in out], [None] * 5)
        self.assertIn("OK again after 2", out[2][1])

    def test_healthy_checks_write_nothing(self):
        _, out = self.run_checks([GOOD] * 3)
        self.assertEqual(out, [(None, None)] * 3)

    def test_stuck_loop_restarts_after_three_checks(self):
        stuck = {**GOOD, "loop_age_s": 300}
        _, out = self.run_checks([stuck] * 3)
        self.assertEqual(out[2][0], "restart"); self.assertIn("stuck", out[2][1])

    def test_dead_feed_waits_15_minutes_then_restarts(self):
        dead = {**GOOD, "delayed": 1.0}
        state, out = self.run_checks([dead] * 17)
        actions = [a for a, _ in out]
        self.assertEqual(actions.index("restart"), 15)           # 15 minutes after the first dead check
        self.assertIn("15 minutes", out[15][1])
        _, out2 = self.run_checks([dead, GOOD, dead] + [dead] * 5)
        self.assertNotIn("restart", [a for a, _ in out2])         # a good check in between starts the 15 minutes again

    def test_at_most_two_restarts_an_hour(self):
        state, out = self.run_checks([None] * 12)
        self.assertEqual([a for a, _ in out].count("restart"), 2)
        self.assertTrue(any("NOT restarting" in (n or "") for _, n in out))
        _, out = self.run_checks([None] * 3, start=NOW + 3 * 3600, state=state)    # still not answering an hour later: it may act again at once
        self.assertEqual(out[0][0], "restart")

class MainTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.old = (watch.STATE, watch.LOG)
        watch.STATE, watch.LOG = os.path.join(d, "w.json"), os.path.join(d, "w.log")

    def tearDown(self):
        watch.STATE, watch.LOG = self.old

    def test_state_is_kept_between_runs_and_restart_is_logged(self):
        restarted = []
        for i in range(3):
            action = watch.main(now=NOW + i * 60, fetcher=lambda: None, do_restart=lambda: restarted.append(1) or 0)
        self.assertEqual((action, len(restarted)), ("restart", 1))
        with open(watch.LOG) as f: text = f.read()
        self.assertIn("bad check 1 of 3", text); self.assertIn("RESTART: no answer (systemctl exit 0)", text)
        self.assertTrue(text.splitlines()[-1].endswith("Z RESTART: no answer (systemctl exit 0)") or "Z RESTART" in text.splitlines()[-1])

    def test_a_healthy_service_leaves_no_log_line(self):
        watch.main(now=NOW, fetcher=lambda: GOOD, do_restart=lambda: 0)
        self.assertFalse(os.path.exists(watch.LOG))

    def test_log_is_kept_short(self):
        for i in range(500): watch.write_log(f"line {i}", NOW + i)
        with open(watch.LOG) as f: lines = f.read().splitlines()
        self.assertEqual(len(lines), 400); self.assertTrue(lines[-1].endswith("line 499"))

    def test_broken_state_file_is_ignored(self):
        with open(watch.STATE, "w") as f: f.write("{not json")
        self.assertIsNone(watch.main(now=NOW, fetcher=lambda: GOOD, do_restart=lambda: 0))

    def test_fetch_gives_none_when_nothing_listens(self):
        self.assertIsNone(watch.fetch("http://127.0.0.1:9/api/ping", timeout=1))

if __name__ == "__main__":
    unittest.main()
