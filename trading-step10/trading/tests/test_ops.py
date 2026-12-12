import asyncio, logging, os, tempfile, time, unittest
from unittest import mock
from fastapi.testclient import TestClient
from app import broker as paper, main, ops, push

class Clock:
    def __init__(self, t=1_800_000_000.0): self.t = t
    def __call__(self): return self.t

def monitor(clock=None):
    d = tempfile.mkdtemp()
    return ops.Monitor(os.path.join(d, "ops.db"), clock=clock or Clock())

class SignatureTests(unittest.TestCase):
    def test_numbers_coins_and_addresses_are_removed(self):
        a = ops.signature("WARNING", "funding BTCUSDT: TimeoutError('timed out after 10 s') at 0x7f12ab")
        b = ops.signature("WARNING", "funding ETHUSDT: TimeoutError('timed out after 12 s') at 0x55cd01")
        self.assertEqual(a, b)
        self.assertIn("COIN", a)
        self.assertNotIn("BTC", a)

    def test_different_problems_stay_different_and_exception_name_is_kept(self):
        self.assertNotEqual(ops.signature("WARNING", "stream reconnect"), ops.signature("WARNING", "book stream reconnect"))
        self.assertNotEqual(ops.signature("WARNING", "x"), ops.signature("ERROR", "x"))
        self.assertTrue(ops.signature("ERROR", "signal worker", "KeyError").endswith("[KeyError]"))

    def test_signature_is_short(self):
        self.assertLessEqual(len(ops.signature("ERROR", "x" * 5000)), 200)

class ErrorRecordingTests(unittest.TestCase):
    def setUp(self):
        self.m = monitor()
        self.m.start_logging()
        self.log = logging.getLogger("uvicorn.error")

    def tearDown(self):
        self.m.stop_logging()

    def test_warnings_and_errors_are_grouped_and_counted(self):
        for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT"): self.log.warning("funding %s: %r", s, TimeoutError("timed out"))
        try: {}["x"]
        except KeyError: self.log.exception("signal worker")
        self.log.info("routine line, not recorded")
        self.m.flush()
        rows = {e["sig"]: e for e in self.m.store.read()["errors"]}
        funding = next(e for k, e in rows.items() if k.startswith("WARNING funding"))
        self.assertEqual(funding["n"], 3)
        err = next(e for k, e in rows.items() if k.startswith("ERROR signal worker"))
        self.assertEqual(err["level"], "ERROR")
        self.assertIn("KeyError", err["sig"])
        self.assertIn("Traceback", err["sample"])
        self.assertFalse(any("routine" in k for k in rows))

    def test_counts_add_up_over_several_flushes(self):
        for _ in range(2): self.log.warning("stream reconnect: %r", OSError("x"))
        self.m.flush()
        for _ in range(5): self.log.warning("stream reconnect: %r", OSError("x"))
        self.m.flush()
        self.assertEqual(self.m.store.read()["errors"][0]["n"], 7)

    def test_a_storm_of_equal_warnings_is_one_row(self):
        for i in range(5000): self.log.warning("bad thing %d", i)
        self.assertEqual(len(self.m.handler.pending), 1)
        self.m.flush()
        self.assertEqual(self.m.store.read()["errors"][0]["n"], 5000)

    def test_number_of_different_signatures_is_capped(self):
        for i in range(ops.MAX_SIGNATURES + 50): self.log.warning("kind %s", "x" * (i % 150) + chr(97 + i % 26) * (i // 26 + 1))
        self.assertLessEqual(len(self.m.handler.pending), ops.MAX_SIGNATURES)

    def test_handler_is_removed_again(self):
        self.m.stop_logging()
        self.assertNotIn(self.m.handler, self.log.handlers)

class BootTests(unittest.TestCase):
    def test_first_start_has_no_history(self):
        b = monitor().boot()
        self.assertIsNone(b["clean"]); self.assertIsNone(b["prev_t"])

    def test_clean_stop_and_unclean_stop_are_told_apart(self):
        c = Clock(); d = tempfile.mkdtemp(); path = os.path.join(d, "ops.db")
        m1 = ops.Monitor(path, clock=c); m1.boot()
        m1.store.add_sample(int(c() * 1000), {"rss": 100})
        c.t += 30; m1.goodbye()                                  # clean stop
        c.t += 120
        m2 = ops.Monitor(path, clock=c); b2 = m2.boot()
        self.assertEqual(b2["clean"], 1)
        self.assertAlmostEqual(b2["down_ms"], 120_000, delta=1)
        c.t += 600; m2.store.add_sample(int(c() * 1000), {"rss": 100})   # runs, writes samples, then dies without goodbye
        c.t += 300
        m3 = ops.Monitor(path, clock=c); b3 = m3.boot()
        self.assertEqual(b3["clean"], 0)
        self.assertAlmostEqual(b3["down_ms"], 300_000, delta=1)
        self.assertEqual([x["clean"] for x in m3.store.read()["boots"]], [None, 1, 0])

class SampleAndPingTests(unittest.TestCase):
    def test_sample_has_process_facts_and_application_state(self):
        m = monitor()
        row = m.sample({"coins": 92, "delayed": 0.01})
        for k in ("pid", "up", "rss", "fds", "threads", "lag_ms", "data_mb", "free_mb"): self.assertIn(k, row)
        self.assertEqual(row["coins"], 92)
        self.assertGreater(row["rss"], 5)
        self.assertGreater(row["fds"], 2)

    def test_lag_is_the_worst_since_the_last_sample_and_resets(self):
        m = monitor(); m.max_lag = 2.5
        self.assertEqual(m.sample()["lag_ms"], 2500)
        self.assertEqual(m.sample()["lag_ms"], 0)

    def test_ping_shows_a_loop_that_stopped_running_its_probe(self):
        c = Clock(); m = monitor(c)
        c.t += 90
        p = m.ping({"coins": 3})
        self.assertEqual((p["ok"], p["uptime"], p["loop_age_s"], p["coins"]), (True, 90, 90.0, 3))

    def test_run_writes_samples_and_errors_and_measures_the_loop(self):
        m = monitor(time_clock := time.time)
        m.start_logging()
        async def go():
            task = asyncio.create_task(m.run(lambda: {"coins": 5}, interval=1))
            logging.getLogger("uvicorn.error").warning("something odd %d", 1)
            await asyncio.sleep(3.3)
            task.cancel()
        try: asyncio.run(go())
        finally: m.stop_logging()
        data = m.store.read()
        self.assertGreaterEqual(len(data["samples"]), 2)
        self.assertEqual(data["samples"][-1]["coins"], 5)
        self.assertTrue(any("something odd" in e["sig"] for e in data["errors"]))
        self.assertLess(time.time() - m.last_probe, 2)

    def test_a_blocked_loop_shows_as_lag(self):
        m = monitor(time.time)
        async def go():
            task = asyncio.create_task(m.run(lambda: {}, interval=100))
            await asyncio.sleep(0.2)
            time.sleep(2.5)                                      # something blocks the loop
            await asyncio.sleep(1.2)
            task.cancel()
        asyncio.run(go())
        self.assertGreater(m.max_lag, 1.0)

    def test_old_rows_are_pruned(self):
        m = monitor()
        now = int(m.clock() * 1000)
        m.store.add_sample(now - ops.KEEP_SAMPLES_MS - 1000, {"rss": 1}); m.store.add_sample(now, {"rss": 2})
        m.store.prune(now)
        self.assertEqual([s["rss"] for s in m.store.read()["samples"]], [2])

class SupervisorTests(unittest.TestCase):
    def test_a_crashing_loop_is_started_again_and_counted(self):
        calls, crashes, waits = [], [], []
        async def factory():
            calls.append(1)
            if len(calls) < 3: raise ValueError("boom")
            await asyncio.sleep(3600)
        async def fake_sleep(s): waits.append(s); await asyncio.sleep(0)
        async def go():
            t = ops.supervise("demo", factory, lambda n, w: crashes.append((n, w)), sleep=fake_sleep)
            for _ in range(20): await asyncio.sleep(0)
            t.cancel()
            with self.assertRaises(asyncio.CancelledError): await t
        asyncio.run(go())
        self.assertEqual(len(calls), 3)
        self.assertEqual([c[0] for c in crashes], ["demo", "demo"])
        self.assertIn("ValueError", crashes[0][1])
        self.assertEqual(waits, [5, 10])                         # waits grow after quick crashes

    def test_a_loop_that_returns_is_also_restarted(self):
        calls = []
        async def factory(): calls.append(1)
        async def fake_sleep(s): await asyncio.sleep(0)
        async def go():
            t = ops.supervise("demo", factory, sleep=fake_sleep)
            for _ in range(10): await asyncio.sleep(0)
            t.cancel()
        asyncio.run(go())
        self.assertGreater(len(calls), 2)

    def test_wait_is_capped_and_resets_after_a_long_run(self):
        clock, waits = Clock(0.0), []
        async def factory():
            clock.t += 400 if len(waits) == 6 else 1
            raise RuntimeError("x")
        async def fake_sleep(s): waits.append(s); await asyncio.sleep(0)
        async def go():
            t = ops.supervise("demo", factory, sleep=fake_sleep, max_delay=40, clock=clock)
            for _ in range(60): await asyncio.sleep(0)
            t.cancel()
        asyncio.run(go())
        self.assertEqual(waits[:7], [5, 10, 20, 40, 40, 40, 5])   # capped at 40, back to 5 after a run of 400 s

    def test_cancel_stops_it_for_good_and_crashes_reach_the_database(self):
        m = monitor()
        async def factory(): raise OSError("disk gone")
        async def fake_sleep(s): await asyncio.sleep(0)
        async def go():
            t = ops.supervise("demo", factory, m.crash, sleep=fake_sleep)
            for _ in range(5): await asyncio.sleep(0)
            t.cancel()
        asyncio.run(go())
        rows = m.store.read()["crashes"]
        self.assertTrue(rows and rows[0]["task"] == "demo" and "OSError" in rows[0]["error"])

class WebTests(unittest.TestCase):
    OUT = {"x-forwarded-for": "203.0.113.5"}

    def setUp(self):
        self.old = main.monitor
        self.c = TestClient(main.app, base_url="https://testserver")

    def tearDown(self):
        main.monitor = self.old

    def test_ping_before_the_service_is_ready(self):
        main.monitor = None
        r = self.c.get("/api/ping")
        self.assertEqual(r.json(), {"ok": False, "state": "starting"})

    def test_ping_and_ops_answer_from_this_server_and_need_the_password_from_outside(self):
        main.monitor = monitor()
        main.monitor.boot()
        with mock.patch.object(main, "market", None), mock.patch.object(main, "broker", None), mock.patch.object(main, "signals", None):
            r = self.c.get("/api/ping")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body["ok"]); self.assertEqual(body["coins"], 0)
            for k in ("uptime", "loop_age_s", "lag_ms", "pid"): self.assertIn(k, body)
            o = self.c.get("/api/ops").json()
            self.assertEqual(o["boot"]["clean"], None)
            self.assertIn("errors", o)
            for path in ("/api/ping", "/api/ops"): self.assertEqual(self.c.get(path, headers=self.OUT).status_code, 401, path)

    def test_ops_state_counts_trades_per_account(self):
        class B:
            all = [{"account": "A"}, {"account": "A"}, {"account": "B"}]
            def open_trades(self, a): return [1] if a == "A" else []
        with mock.patch.object(main, "market", None), mock.patch.object(main, "broker", B()), mock.patch.object(main, "signals", None):
            s = main.ops_state()
        self.assertEqual((s["opened_a"], s["opened_b"], s["open_a"], s["open_b"], s["trades_mem"]), (2, 1, 1, 0, 3))

class BrokerStreamTests(unittest.TestCase):
    """Step 10 fix: the live quote stream of the open trades is cancelled when the broker loop stops, and started again if it ends."""
    class FakeBroker:
        def __init__(self, symbols): self.live = [{"symbol": s} for s in symbols]; self.all = []

    def test_stream_is_cancelled_when_the_loop_is_cancelled(self):
        started = []
        async def fake_book(broker, market, names):
            started.append(names)
            try: await asyncio.sleep(3600)
            finally: started.append("cancelled")
        async def go():
            with mock.patch.object(paper, "book", fake_book):
                t = asyncio.create_task(paper.run(self.FakeBroker(["BTCUSDT"]), None))
                await asyncio.sleep(0.05)
                t.cancel()
                with self.assertRaises(asyncio.CancelledError): await t
                await asyncio.sleep(0.05)
        asyncio.run(go())
        self.assertEqual(started, [["BTCUSDT"], "cancelled"])

    def test_stream_that_ended_is_started_again(self):
        runs = []
        async def fake_book(broker, market, names):
            runs.append(1)
            if len(runs) == 1: raise RuntimeError("stream died")
            await asyncio.sleep(3600)
        async def go():
            with mock.patch.object(paper, "book", fake_book):
                t = asyncio.create_task(paper.run(self.FakeBroker(["BTCUSDT"]), None))
                await asyncio.sleep(1.4)
                t.cancel()
                with self.assertRaises(asyncio.CancelledError): await t
        asyncio.run(go())
        self.assertEqual(len(runs), 2)

class NotifierBootTests(unittest.TestCase):
    """Step 10 fix: a stop or target that closed a trade right after a restart (before the first scan) is announced, not swallowed."""
    def test_prime_skips_only_trades_closed_before_this_start(self):
        n = push.Notifier(push.Store(os.path.join(tempfile.mkdtemp(), "p.db")), os.path.join(tempfile.mkdtemp(), "n.json"), vapid=("k", "p"), boot_ms=1_000_000)
        class Book: events = []; signals = []
        def active(self): return []
        class Broker:
            all = [{"id": 1, "closed": 900_000}, {"id": 2, "closed": 1_000_500}, {"id": 3, "closed": None}]
        b = Book(); b.active = lambda: []
        n.prime(1_005_000, b, Broker())
        self.assertEqual(n.seen_trades, {1})

    def test_without_boot_time_nothing_changes(self):
        n = push.Notifier(push.Store(os.path.join(tempfile.mkdtemp(), "p.db")), os.path.join(tempfile.mkdtemp(), "n.json"), vapid=("k", "p"))
        class Book: events = []
        b = Book(); b.active = lambda: []
        class Broker: all = [{"id": 1, "closed": 5}, {"id": 2, "closed": None}]
        n.prime(10, b, Broker())
        self.assertEqual(n.seen_trades, {1})

if __name__ == "__main__":
    unittest.main()
