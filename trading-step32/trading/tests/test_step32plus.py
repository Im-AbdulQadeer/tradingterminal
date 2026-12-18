"""Step 32+: Account B daily loss limit flat 0.5 USDT; admin reset A only / B only / both."""
import os, tempfile, unittest
from decimal import Decimal as D
from app import broker as bk, engine as e

NOW = 1_760_000_000_000
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def closed(b, account, net, now=NOW):
    t = dict(account=account, symbol="XUSDT", closed=now - 1000, net=D(net), opened=now - 2000)
    t.update({k: None for k in bk.MONEY if k not in t})
    b.save(t); b.all.append(t)
    return t


class DailyLimitTests(unittest.TestCase):
    def test_b_limit_flat_half_usdt_a_stays_3_percent(self):
        self.assertEqual(e.daily_loss_limit("B", D(10)), D("0.5"))
        self.assertEqual(e.daily_loss_limit("B", D(9)), D("0.5"))    # flat, not % of balance
        self.assertEqual(e.daily_loss_limit("A", D(1000)), D("30.00"))

    def test_b_blocks_at_half_not_at_030(self):
        with tempfile.TemporaryDirectory() as d:
            b = bk.Broker(os.path.join(d, "t.db"))
            closed(b, "B", "-0.40")                                   # past old 0.30, under new 0.5
            s = b.summary("B", NOW)
            state = {**s, "losses_in_row": 0}
            self.assertIsNone(e.block_reason("B", state, "BTCUSDT", D(2), 1.0, False, 0.0001))
            closed(b, "B", "-0.10")                                   # today -0.50 = limit
            s = b.summary("B", NOW + 1000)
            state = {**s, "losses_in_row": 0}
            self.assertEqual(e.block_reason("B", state, "BTCUSDT", D(2), 1.0, False, 0.0001),
                             "daily loss limit")


class SeparateResetTests(unittest.TestCase):
    def broker_with_losses(self, d):
        b = bk.Broker(os.path.join(d, "t.db"))
        closed(b, "A", "-7")
        closed(b, "B", "-0.40")
        return b

    def test_reset_a_only_leaves_b_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            b = self.broker_with_losses(d)
            self.assertIsNone(b.reset_balances(NOW, {"A"}))
            self.assertEqual(b.summary("A", NOW + 1000)["balance"], D(1000))
            self.assertEqual(b.summary("A", NOW + 1000)["today_pnl"], D(0))
            self.assertEqual(b.summary("B", NOW + 1000)["balance"], D("9.60"))
            self.assertEqual(b.summary("B", NOW + 1000)["today_pnl"], D("-0.40"))
            self.assertEqual(len(b.all), 2)                           # history kept

    def test_reset_b_only_leaves_a_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            b = self.broker_with_losses(d)
            self.assertIsNone(b.reset_balances(NOW, {"B"}))
            self.assertEqual(b.summary("B", NOW + 1000)["balance"], D(10))
            self.assertEqual(b.summary("B", NOW + 1000)["today_pnl"], D(0))
            self.assertEqual(b.summary("A", NOW + 1000)["balance"], D(993))
            self.assertEqual(b.summary("A", NOW + 1000)["today_pnl"], D("-7"))

    def test_reset_both_default_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            b = self.broker_with_losses(d)
            self.assertIsNone(b.reset_balances(NOW))
            self.assertEqual(b.summary("A", NOW + 1000)["balance"], D(1000))
            self.assertEqual(b.summary("B", NOW + 1000)["balance"], D(10))

    def test_admin_page_has_three_reset_options(self):
        with open(os.path.join(ROOT, "app", "static", "admin.html"), encoding="utf-8") as f:
            html = f.read()
        for words in ("Reset A only", "Reset B only", "Reset both", "account:which"):
            self.assertIn(words, html)


if __name__ == "__main__":
    unittest.main()
