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
            self.assertEqual(t["qty"], D("0.150"))  # step 32: half (0.149, on the 0.001 lot grid) was sold at +1R (105.04) on the way to 111
            self.assertEqual(before - t["net"], D("0.001575"))  # funding on the half that ran on: 0.150 x 105 x 0.0001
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

    def test_coin_page_data(self):
        b = Broker(":memory:")
        t = buy(b)
        self.assertIsNone(b.coin_view("A", "XUSDT", 1500)["open"].get("pnl_now"))     # no live price yet
        b.on_price("XUSDT", 105, 105, 105, 2000)
        v = b.coin_view("A", "XUSDT", 2500)
        self.assertEqual(v["open"]["pnl_now"], float(e.close_trade(t, "now", 105, 105, t["tick"])["net"]))
        self.assertIsNone(b.coin_view("A", "XUSDT", 9000)["open"].get("pnl_now"))     # quote older than 3 s
        self.assertIsNone(b.coin_view("B", "XUSDT", 2500)["open"])                      # accounts stay separate
        b.on_price("XUSDT", 111, 111, 111, 3000)
        v = b.coin_view("A", "XUSDT", 3000)
        self.assertIsNone(v["open"]); self.assertEqual(v["trades"][0]["reason"], "target")
        self.assertEqual(b.coin_view("A", "YUSDT", 3000)["trades"], [])
