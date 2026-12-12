import calendar, os, tempfile, unittest
import soakcheck as sk
from app import ops

T0 = 1_800_000_000_000
MIN = 60_000
HOUR = 3_600_000

def samples(hours, rss=lambda h: 300.0, step=1, pid=1, start=T0, **more):
    out = []
    for i in range(0, int(hours * 60), step):
        h = i / 60
        row = {"t": start + i * MIN, "pid": pid, "up": i * 60, "rss": rss(h), "fds": 40, "threads": 12, "tasks": 150, "lag_ms": 20,
               "data_mb": 500 + h * 0.5, "free_mb": 40_000, "coins": 90, "delayed": 0.0, "opened_a": int(h * 1.5), "opened_b": int(h / 8),
               "open_a": 4, "open_b": 1}
        row.update({k: (v(h) if callable(v) else v) for k, v in more.items()})
        out.append(row)
    return out

def data(sam, errors=(), crashes=(), boots=()):
    return {"samples": sam, "errors": list(errors), "crashes": list(crashes), "boots": list(boots)}

def levels(lines): return [lv for lv, _ in lines]
def text(lines): return "\n".join(f"{lv} {t}" for lv, t in lines)

class MathTests(unittest.TestCase):
    def test_slope(self):
        self.assertAlmostEqual(sk.slope_per_day([(0, 10), (1, 30), (2, 50)]), 20)
        self.assertEqual(sk.slope_per_day([(1, 5)]), 0.0)
        self.assertEqual(sk.slope_per_day([(1, 5), (1, 9)]), 0.0)

    def test_hourly_medians_ignore_one_spike(self):
        pts = [(i / 1440, 100.0) for i in range(60)]
        pts[30] = (30 / 1440, 5000.0)
        self.assertEqual({y for _, y in sk.hourly(pts)}, {100.0})

    def test_percentile(self):
        self.assertEqual(sk.percentile(list(range(100)), 0.99), 99)
        self.assertEqual(sk.percentile([], 0.99), 0)

class VerdictTests(unittest.TestCase):
    def go(self, d, now=None, watch=(), need=168):
        last = d["samples"][-1]["t"] if d["samples"] else T0
        return sk.analyse(d, last + 30_000 if now is None else now, watch, need)

    def test_no_samples_is_wait(self):
        lines, v = sk.analyse(data([]), T0)
        self.assertEqual(v, "WAIT")

    def test_less_than_an_hour_is_wait(self):
        lines, v = self.go(data(samples(0.5)))
        self.assertEqual(v, "WAIT")

    def test_a_flat_healthy_week_is_ok(self):
        lines, v = self.go(data(samples(170)))
        self.assertEqual(v, "OK", text(lines))
        self.assertNotIn("FAIL", levels(lines)); self.assertNotIn("WARN", levels(lines))

    def test_a_healthy_two_days_is_running_not_ok(self):
        lines, v = self.go(data(samples(48)))
        self.assertEqual(v, "RUNNING", text(lines))

    def test_memory_leak_fails(self):
        lines, v = self.go(data(samples(48, rss=lambda h: 200 + h * 10)))     # +240 MB a day
        self.assertEqual(v, "FAIL")
        self.assertTrue(any(lv == "FAIL" and "memory" in t for lv, t in lines), text(lines))

    def test_small_growth_is_warn_and_early_data_never_fails(self):
        lines, v = self.go(data(samples(48, rss=lambda h: 300 + h * 0.5)))     # +12 MB a day: below the warning
        self.assertEqual(v, "RUNNING")
        lines, v = self.go(data(samples(48, rss=lambda h: 300 + h * 1.0)))     # +24 MB a day
        self.assertEqual(v, "WARN", text(lines))
        lines, v = self.go(data(samples(8, rss=lambda h: 200 + h * 10)))       # steep, but only 5 hours after warm-up: too early to fail
        self.assertNotEqual(v, "FAIL", text(lines))

    def test_growth_during_warm_up_is_not_a_leak(self):
        lines, v = self.go(data(samples(48, rss=lambda h: 300 + min(h, 2) * 100)))
        self.assertEqual(v, "RUNNING", text(lines))

    def test_leaking_open_files_and_tasks_fail(self):
        lines, v = self.go(data(samples(48, fds=lambda h: 40 + h * 3)))
        self.assertEqual(v, "FAIL"); self.assertIn("open files", text([x for x in lines if x[0] == "FAIL"]))
        lines, v = self.go(data(samples(48, tasks=lambda h: 150 + h * 3)))
        self.assertEqual(v, "FAIL"); self.assertIn("async tasks", text([x for x in lines if x[0] == "FAIL"]))

    def test_memory_next_to_the_systemd_limit(self):
        lines, v = self.go(data(samples(10, rss=lambda h: 620 if h > 9 else 300)))
        self.assertTrue(any(lv == "FAIL" and "700 MB" in t for lv, t in lines))
        lines, v = self.go(data(samples(10, rss=lambda h: 520 if h > 9 else 300)))
        self.assertTrue(any(lv == "WARN" and "700 MB" in t for lv, t in lines))

    def test_a_gap_counts_as_downtime(self):
        s = samples(48, step=1)
        s = [x for x in s if not (20 * HOUR < x["t"] - T0 < 20 * HOUR + 40 * MIN)]            # 40 minutes missing
        lines, v = self.go(data(s))
        row = next(t for lv, t in lines if t.startswith("running time"))
        self.assertIn("1 gap(s)", row); self.assertIn("39 minutes", row)
        s = [x for x in samples(48, step=1) if not (20 * HOUR < x["t"] - T0 < 20 * HOUR + 120 * MIN)]
        lines, v = self.go(data(s))
        self.assertEqual(v, "FAIL")                                                            # 2 h of 48 h missing = 95.8%

    def test_stale_newest_sample_fails(self):
        d = data(samples(5))
        lines, v = sk.analyse(d, d["samples"][-1]["t"] + 20 * MIN)
        self.assertEqual(v, "FAIL"); self.assertIn("not running", text(lines))

    def test_unclean_starts_and_crashes_and_watchdog(self):
        b = [{"t": T0 + 5 * HOUR, "pid": 2, "clean": 0, "prev_t": T0 + 5 * HOUR - 10 * MIN, "down_ms": 10 * MIN}]
        lines, v = self.go(data(samples(24), boots=b))
        self.assertEqual(v, "WARN"); self.assertIn("1 after an unclean stop", text(lines))
        c = [{"t": T0 + i * HOUR, "task": "worker", "error": "KeyError('x')"} for i in range(3)]
        lines, v = self.go(data(samples(24), crashes=c))
        self.assertEqual(v, "FAIL"); self.assertIn("worker x3", text(lines))
        lines, v = self.go(data(samples(24)), watch=[(T0 + 6 * HOUR, "RESTART: no answer (systemctl exit 0)")])
        self.assertEqual(v, "WARN"); self.assertIn("watchdog restarted the service 1 time", text(lines))
        lines, v = self.go(data(samples(24)), watch=[(T0 - 9 * HOUR, "RESTART: old one")])
        self.assertEqual(v, "RUNNING")                                                       # before this run's first sample: not counted

    def test_planned_clean_restart_is_fine(self):
        b = [{"t": T0, "pid": 1, "clean": None, "prev_t": None, "down_ms": None}, {"t": T0 + 5 * HOUR, "pid": 2, "clean": 1, "prev_t": T0 + 5 * HOUR - 40_000, "down_ms": 40_000}]
        lines, v = self.go(data(samples(24), boots=b))
        self.assertEqual(v, "RUNNING", text(lines)); self.assertIn("2, of them 0 after an unclean stop", text(lines))

    def test_stuck_event_loop(self):
        lines, v = self.go(data(samples(24, lag_ms=lambda h: 20_000 if 10 < h < 10.1 else 20)))
        self.assertEqual(v, "FAIL"); self.assertIn("worst 20000 ms", text(lines))

    def test_dead_price_feed_share(self):
        lines, v = self.go(data(samples(24, delayed=lambda h: 1.0 if 5 < h < 8 else 0.0)))   # 3 of 24 hours
        self.assertEqual(v, "FAIL"); self.assertIn("12.4%", text(lines))

    def test_disk_filling_up(self):
        lines, v = self.go(data(samples(48, data_mb=lambda h: 500 + h * 400, free_mb=3000)))
        self.assertEqual(v, "FAIL"); self.assertIn("full in about", text(lines))
        lines, v = self.go(data(samples(48, free_mb=600)))
        self.assertEqual(v, "FAIL")

    def test_idle_account_a_is_a_warning_and_counts_are_shown(self):
        lines, v = self.go(data(samples(30, opened_a=0)))
        self.assertEqual(v, "WARN"); self.assertIn("Account A opened no trade", text(lines))
        lines, v = self.go(data(samples(30)))
        row = next(t for lv, t in lines if t.startswith("trades opened"))
        self.assertIn("Account A 36", row); self.assertIn("target 30", row)

    def test_errors_are_sorted_into_noise_and_real_problems(self):
        e = lambda sig, level, n: {"sig": sig, "level": level, "n": n, "first": T0 + HOUR, "last": T0 + 9 * HOUR, "sample": "uvicorn.error: example\nTraceback ..."}
        errs = [e("WARNING stream reconnect: TimeoutError", "WARNING", 30), e("WARNING funding COIN: OSError", "WARNING", 12)]
        lines, v = self.go(data(samples(24), errs))
        self.assertEqual(v, "RUNNING", text(lines)); self.assertIn("no ERROR line was logged", text(lines))
        self.assertIn("stream reconnects: 30", text(lines)); self.assertIn("12 warning(s) of the expected network kind", text(lines))
        errs.append(e("ERROR signal worker [KeyError]", "ERROR", 4))
        lines, v = self.go(data(samples(24), errs))
        self.assertEqual(v, "WARN"); self.assertIn("ERROR x4", text(lines)); self.assertIn("signal worker", text(lines))
        errs = [e("WARNING push keys unavailable: N", "WARNING", 50)]
        lines, v = self.go(data(samples(24), errs))
        self.assertEqual(v, "WARN"); self.assertIn("unusual WARNING", text(lines))
        lines, v = self.go(data(samples(24), [e("WARNING stream reconnect: x", "WARNING", 5000)]))
        self.assertEqual(v, "WARN")                                                           # 5000 reconnects in a day is not normal

class MainTests(unittest.TestCase):
    def test_main_reads_the_database_and_prints_the_result_line(self):
        d = tempfile.mkdtemp(); path = os.path.join(d, "ops.db")
        st = ops.Store(path)
        st.boot(T0 - 5000, 1)
        for s in samples(3):
            t = s.pop("t"); st.add_sample(t, s)
        out = []
        code = sk.main([], now_ms=T0 + 3 * HOUR, path=path, watch_path=os.path.join(d, "none.log"), out=out.append)
        self.assertEqual(code, 0)
        self.assertEqual(out[-1], "RESULT: Soak RUNNING (nothing wrong so far; keep it running to 7 days)")
        out = []
        sk.main(["--hours", "1"], now_ms=T0 + 3 * HOUR, path=path, watch_path=os.path.join(d, "none.log"), out=out.append)
        self.assertIn("60 samples", out[0])

    def test_failure_gives_exit_code_1_and_missing_database_is_wait(self):
        d = tempfile.mkdtemp(); out = []
        self.assertEqual(sk.main([], now_ms=T0, path=os.path.join(d, "missing.db"), watch_path="x", out=out.append), 0)
        self.assertTrue(out[-1].startswith("RESULT: Soak WAIT"))
        path = os.path.join(d, "ops.db"); st = ops.Store(path)
        st.add_sample(T0, {"rss": 100}); st.add_sample(T0 + 2 * HOUR, {"rss": 100})
        out = []
        self.assertEqual(sk.main([], now_ms=T0 + 2 * HOUR + 10_000, path=path, watch_path="x", out=out.append), 1)
        self.assertTrue(out[-1].startswith("RESULT: Soak FAIL"))

    def test_bad_arguments(self):
        self.assertEqual(sk.main(["--hours"], out=lambda x: None), 2)

    def test_watch_log_lines_are_parsed(self):
        rows = sk.parse_watch(["2026-12-12T10:00:00Z RESTART: no answer (systemctl exit 0)", "junk"])
        self.assertEqual(len(rows), 1); self.assertTrue(rows[0][1].startswith("RESTART")); self.assertEqual(rows[0][0], calendar.timegm((2026, 12, 12, 10, 0, 0)) * 1000)

if __name__ == "__main__":
    unittest.main()
