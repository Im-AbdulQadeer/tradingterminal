import unittest
from decimal import Decimal as D
from app import engine as e

R = dict(tick=D("0.01"), step=D("0.001"), min_qty=D("0.001"), max_qty=D(1000), min_notional=D(5))
STATE = dict(balance=D(1000), used_margin=D(0), open=set(), today_pnl=D(0), losses_in_row=0)

class EngineTests(unittest.TestCase):
    def test_net_pnl_by_hand(self):
        self.assertEqual(e.net_pnl("long", D(100), D(110), D("0.3"), D("0.00315")), D("2.96535"))
        self.assertEqual(e.net_pnl("short", D(100), D(90), D("0.3")), D("2.9715"))

    def test_fills_cost_us(self):
        self.assertEqual(e.fill("long", 100, 100, D("0.01")), D("100.02"))
        self.assertEqual(e.fill("short", 100, 100, D("0.01")), D("99.98"))
        self.assertEqual(e.fill("long", 100, 100, D("0.01"), opening=False), D("99.98"))

    def test_size_and_minimum(self):
        self.assertEqual(e.size(D(10), 3, D(100), R), (D("0.3"), 3))
        self.assertEqual(e.size(D(1), 6, D(100), {**R, "min_notional": D(7)})[1], 8)
        with self.assertRaises(e.Skip): e.size(D(2), 6, D(60000), {**R, "min_notional": D(50)})
        self.assertEqual(e.planned_margin("B", 85), 2)

    def test_open_exit_close(self):
        t = e.open_trade("long", 100, 100, 95, 110, D(10), 3, R, 0)
        self.assertLess(t["liquidation"], t["stop"])
        self.assertEqual(e.exit_reason(t, 94, 94, 94, 1), "stop")
        self.assertEqual(e.exit_reason(t, 111, 111, 111, 1), "target")
        self.assertEqual(e.exit_reason(t, 60, 60, 60, 1), "liquidation")
        self.assertEqual(e.exit_reason(t, 100, 100, 100, e.HOLD_MS), "time limit")
        self.assertEqual(e.close_trade(t, "liquidation", 60, 60, R["tick"])["net"], -t["margin"] - t["notional"] * e.TAKER)
        with self.assertRaises(e.Skip): e.open_trade("long", 100, 100, 85, 130, D(10), 3, R, 0)
        with self.assertRaises(e.Skip): e.open_trade("long", 100, 100, None, 130, D(10), 3, R, 0)

    def test_funding_uses_real_times_and_side(self):
        events = [{"fundingTime": t, "fundingRate": "0.0001", "markPrice": "105"} for t in (5, 10, 20)]
        t = dict(side="long", qty=D("0.3"), opened=5)
        self.assertEqual(e.funding_paid(t, events, 10), D("0.00315"))
        self.assertEqual(e.funding_paid({**t, "side": "short"}, events, 20), D("-0.0063"))

    def test_blocks(self):
        ok = lambda **kw: e.block_reason("A", {**STATE, **kw.pop("state", {})}, "X", D(10),
                                         **{"change": 5, "delayed": False, "spread": 0.0001, **kw})
        self.assertIsNone(ok())
        self.assertIn("40%", ok(change=-41))
        self.assertIn("40%", ok(change=245))
        self.assertEqual(ok(delayed=True), "data delayed")
        self.assertEqual(ok(state={"today_pnl": D(-50)}), "daily loss limit")
        self.assertEqual(ok(state={"balance": D(5)}), "balance too small")
