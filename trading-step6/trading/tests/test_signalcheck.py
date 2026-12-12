import unittest
from unittest import mock
from fastapi.testclient import TestClient
import signalcheck as sc
from app import main, strategies
from tests.helpers import T0, walk
from tests.test_runner import RunnerBase, S

STEP = {"4h": 14_400_000, "1h": 3_600_000, "15m": 900_000, "5m": 300_000}
NOW = T0 + 800 * STEP["4h"]

def fetch(symbol, tf, n):
    bars = walk(n, 11, step=STEP[tf])
    for i, b in enumerate(bars): b[0] = NOW - (n + 1 - i) * STEP[tf]
    return [[b[0], *(str(x) for x in b[1:6]), b[0] + STEP[tf] - 1] for b in bars]

class OfflineTests(unittest.TestCase):
    def test_real_shaped_candles_pass(self):
        ok, line = sc.check(fetch, "BTCUSDT", NOW)
        self.assertTrue(ok, line)
        for word in ("PASS BTCUSDT", "long score", "short score", "forming", "entry window on 5m"): self.assertIn(word, line)

    def test_too_few_candles_fail(self):
        ok, line = sc.check(lambda s, tf, n: fetch(s, tf, 30), "BTCUSDT", NOW)
        self.assertFalse(ok); self.assertIn("closed candles", line)

    def test_a_plan_with_the_stop_on_the_wrong_side_is_caught(self):
        bad = {"strategy": "S1", "side": "long", "entry": 100.0, "stop": 101.0, "target": 105.0, "rr": 4.0, "rr_net": 3.0, "triggered": True, "tf": "5m",
               "practice_only": False}
        with mock.patch.object(sc.strat, "run", lambda ctx: [bad]):
            ok, line = sc.check(fetch, "BTCUSDT", NOW)
        self.assertFalse(ok); self.assertIn("wrong side", line)

class ServiceTests(RunnerBase):
    def setUp(self):
        super().setUp()
        self.old = (main.market, main.broker, main.signals, sc.ours)
        main.market, main.broker, main.signals = self.m, self.broker, self.e
        client = TestClient(main.app)
        sc.ours = lambda path, text=False: client.get(path).content if text else client.get(path).json()

    def tearDown(self):
        main.market, main.broker, main.signals, sc.ours = self.old

    async def test_a_healthy_service_passes_and_a_bad_countdown_is_caught(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        ok, lines = sc.service()
        self.assertTrue(ok, lines); self.assertTrue(any("1 of 1 coins analysed" in l for l in lines))
        self.e.active_signal(S)["expires"] += 10 * 3_600_000                # a countdown longer than its window must be reported
        ok, lines = sc.service()
        self.assertFalse(ok); self.assertTrue(any("outside its entry window" in l for l in lines))

if __name__ == "__main__":
    unittest.main()
