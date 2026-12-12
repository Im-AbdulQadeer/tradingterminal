import os, tempfile, unittest
from decimal import Decimal as D
from app import engine as e
from app.broker import Broker
from tests.test_engine import R

COIN = {"change": 1, "delayed": False}
def buy(b, account="A", now=1000):
    return b.open(account, "XUSDT", "long", 95, 110, 70, 100, 100, R, COIN, now)

class BrokerTests(unittest.TestCase):
    def test_trade_updates_balance_funding_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            b = Broker(path)
            t = buy(b)
            with self.assertRaises(e.Skip): buy(b)
            self.assertEqual(len(Broker(path).live), 1)
            b.on_price("XUSDT", 111, 111, 111, 2000)
            before = t["net"]
            b.apply_funding(t, [{"fundingTime": 1500, "fundingRate": "0.0001", "markPrice": "105"}], 200_000)
            self.assertEqual(t["qty"], D("0.299"))  # 30 USDT at entry 100.02
            self.assertEqual(before - t["net"], D("0.0031395"))  # 0.299 x 105 x 0.0001
            again = Broker(path)
            self.assertEqual(again.summary("A", 2000)["balance"], 1000 + t["net"])
            self.assertEqual(again.summary("B", 2000)["balance"], 10)
            self.assertEqual(again.summary("A", 90_000_000)["today_pnl"], 0)

    def test_cooldown_after_three_losses(self):
        b = Broker(":memory:")
        for i in range(3):
            buy(b, now=1000 + i * 10)
            b.on_price("XUSDT", 94, 94, 94, 1005 + i * 10)
        with self.assertRaisesRegex(e.Skip, "cooldown"): buy(b, now=2000)
