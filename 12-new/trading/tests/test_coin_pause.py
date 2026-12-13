import types, unittest
from app import runner

class CoinPauseTest(unittest.TestCase):
    def paused(self, nets, now=10):
        trades = [{"symbol": "X", "closed": i, "net": n} for i, n in enumerate(nets)]
        return runner.Engine.paused(types.SimpleNamespace(b=types.SimpleNamespace(all=trades)), "X", now)

    def test_three_losses_pause_the_coin_for_a_week(self):
        self.assertTrue(self.paused([-1, -1, -1]))
        self.assertFalse(self.paused([-1, -1]))
        self.assertFalse(self.paused([-1, 1, -1]))
        self.assertFalse(self.paused([-1, -1, -1], 8 * 86_400_000))
