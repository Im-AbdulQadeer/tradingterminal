"""Step 32: profit lock. At +1R (profit equal to the risk the trade opened with) half the trade is sold at market with fees
applied, the stop of the other half moves to break-even, once per trade, both accounts, long and short, every strategy
(Trend Momentum S10 included: before step 32 it was switched off for S10, the only live strategy).
Plain python only: nothing here needs node."""
import json, os, unittest
from decimal import Decimal as D
from app import broker as paper, engine as e, tradelog as tl, trail
from tests.test_history_api import Step8Base, COIN, MIN
from tests.test_runner import S, RULES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()


class LockBase(Step8Base):
    def open_trade(self, account="A", side="long", extra=None, rules=RULES, margin=None):
        stop, target = (98, 106) if side == "long" else (102, 94)
        t0 = self.now - 30 * MIN
        return self.broker.open(account, S, side, stop, target, 80, 99.97, 100.03, rules, COIN, t0,
                                extra=extra or {"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m"}, margin=margin)

    def drive(self, t, price, at):
        """Live price `price` for the side that exits (bid for a long, ask for a short)."""
        if t["side"] == "long": self.broker.on_price(S, price, price + 0.1, price + 0.05, at)
        else: self.broker.on_price(S, price - 0.1, price, price - 0.05, at)

    def one_r(self, t):
        d = 1 if t["side"] == "long" else -1
        return float(t["entry"]) + d * abs(float(t["entry"]) - float(t["stop0"]))


class ProfitLockTests(LockBase):
    def test_nothing_happens_just_under_1r(self):
        for side in ("long", "short"):
            t = self.open_trade(side=side)
            d = 1 if side == "long" else -1
            self.drive(t, self.one_r(t) - d * 0.2, self.now - 25 * MIN)
            self.assertIsNone(t["partial"], side)
            self.assertEqual(t["qty"], t["qty0"], side)
            self.assertEqual(t["stop"], t["stop0"], side)
            self.broker.close_now(t, "reset", 100, 100, self.now - 20 * MIN)

    def test_long_locks_at_exactly_1r_on_both_accounts(self):
        for account in ("A", "B"):
            self.broker.reset_balances(self.now) if False else None
            t = self.open_trade(account=account, margin=D(10) if account == "A" else D(2))
            self.drive(t, self.one_r(t), self.now - 25 * MIN)
            self.assertIsNotNone(t["partial"], account)
            self.assertTrue(t["partial"]["lock"])
            self.assertEqual(t["stop"], t["entry"], account)                           # break-even for the rest
            self.assertEqual(t["trail"][-1]["reason"], "break-even")
            self.broker.close_now(t, "reset", 100, 100, self.now - 20 * MIN)

    def test_short_locks_at_exactly_1r_on_both_accounts(self):
        for account in ("A", "B"):
            t = self.open_trade(account=account, side="short", margin=D(10) if account == "A" else D(2))
            self.drive(t, self.one_r(t), self.now - 25 * MIN)
            self.assertIsNotNone(t["partial"], account)
            self.assertEqual(t["stop"], t["entry"], account)
            self.assertGreater(float(t["partial"]["net"]), 0)
            self.broker.close_now(t, "reset", 100, 100, self.now - 20 * MIN)

    def test_half_is_sold_at_market_with_fees_and_counts_straight_away(self):
        t = self.open_trade()
        self.drive(t, self.one_r(t) + 0.3, self.now - 25 * MIN)
        p = t["partial"]
        half = D(str(p["qty"]))
        self.assertEqual(half + t["qty"], t["qty0"])
        self.assertLessEqual(abs(half - t["qty0"] / 2), D("0.001"))
        self.assertEqual(half % RULES["step"], 0)                                      # a real order size
        price = D(str(p["price"]))
        self.assertEqual(price, e.fill("long", self.one_r(t) + 0.3, self.one_r(t) + 0.4, t["tick"], opening=False))   # market: bid less slippage
        self.assertAlmostEqual(p["net"], float(e.net_pnl("long", t["entry"], price, half)), places=9)    # fees inside
        self.assertAlmostEqual(p["fees"], float((t["entry"] + price) * half * e.TAKER), places=9)
        self.assertGreater(p["fees"], 0)
        self.assertAlmostEqual(float(t["realized"]), p["net"], places=9)
        self.assertAlmostEqual(float(self.broker.summary("A", self.now)["balance"]), 1000 + p["net"], places=4)
        self.assertEqual(t["margin"], t["qty"] * t["entry"] / t["leverage"])           # margin of the half sold is free again

    def test_only_once_per_trade(self):
        t = self.open_trade()
        self.drive(t, self.one_r(t) + 0.2, self.now - 25 * MIN)
        first, qty, realized = dict(t["partial"]), t["qty"], t["realized"]
        self.drive(t, self.one_r(t) - 0.5, self.now - 24 * MIN)                        # back under 1R
        self.drive(t, self.one_r(t) + 0.8, self.now - 23 * MIN)                        # over it again
        self.assertEqual((t["partial"], t["qty"], t["realized"]), (first, qty, realized))
        self.assertEqual(sum(1 for m in t["trail"] if m["reason"] == "break-even"), 1)

    def test_a_dip_back_to_the_entry_is_a_break_even_exit_and_the_halves_add_up(self):
        t = self.open_trade()
        self.drive(t, self.one_r(t) + 0.2, self.now - 25 * MIN)
        self.drive(t, float(t["entry"]) - 0.01, self.now - 20 * MIN)
        self.assertEqual(t["reason"], "break-even")
        rest = e.net_pnl("long", t["entry"], t["exit"], t["qty"], t["funding"])
        self.assertAlmostEqual(float(t["net"]), t["partial"]["net"] + float(rest), places=9)

    def test_the_rest_still_reaches_the_target(self):
        t = self.open_trade()
        self.drive(t, self.one_r(t) + 0.2, self.now - 25 * MIN)
        self.drive(t, float(t["target"]) + 0.5, self.now - 20 * MIN)
        self.assertEqual(t["reason"], "target")
        self.assertGreater(float(t["net"]), t["partial"]["net"])

    def test_the_rest_still_ends_on_the_time_limit(self):
        t = self.open_trade(extra={"strategy": "S10", "kind": "STRONG", "score": 80, "tf": "1h", "max_hold_ms": 20 * MIN})
        self.drive(t, self.one_r(t) + 0.2, self.now - 29 * MIN)                        # still inside the hold: lock first
        self.assertIsNotNone(t["partial"])
        self.assertIsNone(t["reason"])
        self.drive(t, float(t["entry"]) + 1.0, self.now)                                # in profit, but the 20 minute hold is over
        self.assertEqual(t["reason"], "time limit")

    def test_a_jump_straight_to_the_target_still_locks_then_closes(self):
        t = self.open_trade()
        self.drive(t, float(t["target"]) + 0.5, self.now - 25 * MIN)
        self.assertIsNotNone(t["partial"])
        self.assertEqual(t["reason"], "target")
        rest = e.net_pnl("long", t["entry"], t["exit"], t["qty"], t["funding"])
        self.assertAlmostEqual(float(t["net"]), t["partial"]["net"] + float(rest), places=9)

    def test_a_trade_that_never_reaches_1r_is_left_alone(self):
        t = self.open_trade()
        self.drive(t, float(t["entry"]) + 0.5, self.now - 25 * MIN)
        self.drive(t, float(t["stop"]) - 0.5, self.now - 20 * MIN)
        self.assertEqual(t["reason"], "stop")
        self.assertIsNone(t["partial"])


class TrendMomentumTests(LockBase):
    S10 = {"strategy": "S10", "kind": "STRONG", "score": 80, "tf": "1h", "max_hold_ms": 24 * 3_600_000}

    def test_s10_locks_like_every_strategy(self):
        t = self.open_trade(extra=dict(self.S10))
        self.drive(t, self.one_r(t), self.now - 25 * MIN)
        self.assertIsNotNone(t["partial"])
        self.assertEqual(t["stop"], t["entry"])

    def test_a_trade_open_before_step_32_with_the_old_flag_and_half_way_point_is_locked_at_1r(self):
        t = self.open_trade(extra={**self.S10, "no_partial": True})
        t["target1"] = D("103.5")                                                      # the old half-way-to-target point (1.65 ATR): not 1R
        self.drive(t, self.one_r(t) - 0.05, self.now - 25 * MIN)
        self.assertIsNone(t["partial"])
        self.drive(t, self.one_r(t) + 0.01, self.now - 24 * MIN)
        self.assertIsNotNone(t["partial"])

    def test_the_runner_no_longer_switches_the_lock_off_for_s10(self):
        self.assertNotIn("no_partial", read("app", "runner.py"))


class RestartAndSmallTradeTests(LockBase):
    def test_the_lock_survives_a_restart_and_does_not_fire_twice(self):
        t = self.open_trade()
        self.drive(t, self.one_r(t) + 0.2, self.now - 25 * MIN)
        again = paper.Broker(os.path.join(self.dir, "t.db"))
        t2 = next(x for x in again.all if x["id"] == t["id"])
        self.assertEqual(t2["partial"]["qty"], t["partial"]["qty"])
        self.assertEqual(t2["stop"], t["stop"])
        realized = t2["realized"]
        again.on_price(S, self.one_r(t) + 1.0, self.one_r(t) + 1.1, self.one_r(t) + 1.05, self.now - 20 * MIN)
        self.assertEqual(t2["realized"], realized)

    def test_a_trade_with_no_saved_lot_size_still_locks_on_a_plain_half(self):
        t = self.open_trade()
        data = json.loads(self.broker.db.execute("SELECT data FROM trades WHERE id=?", (t["id"],)).fetchone()[0])
        for k in ("lot_step", "min_qty", "target1", "partial", "realized", "trail"): data.pop(k, None)
        self.broker.db.execute("UPDATE trades SET data=? WHERE id=?", (json.dumps(data), t["id"]))
        self.broker.db.commit()
        again = paper.Broker(os.path.join(self.dir, "t.db"))
        t2 = next(x for x in again.all if x["id"] == t["id"])
        self.assertIsNone(t2.get("lot_step"))
        again.on_price(S, 103.5, 103.6, 103.55, self.now - 25 * MIN)
        self.assertIsNotNone(t2["partial"])
        self.assertEqual(t2["qty"], t2["qty0"] / 2)

    def test_a_trade_too_small_to_split_only_gets_the_break_even_stop(self):
        tiny = {**RULES, "step": D("0.1"), "min_qty": D("0.1")}
        t = self.open_trade(rules=tiny, margin=D("3.4"))
        self.assertEqual(t["qty"], D("0.1"))                          # one lot only
        self.drive(t, self.one_r(t) + 0.2, self.now - 25 * MIN)
        self.assertIsNone(t["partial"])
        self.assertIn("too small to split", t["lock_note"])
        self.assertEqual(t["stop"], t["entry"])                       # the stop still moved
        self.assertEqual(t["realized"], D(0))
        self.drive(t, self.one_r(t) + 0.8, self.now - 24 * MIN)       # and it is not tried again
        self.assertEqual(sum(1 for m in t["trail"] if m["reason"] == "break-even"), 1)


class StopNeverLoosensTests(unittest.TestCase):
    def trade(self, stop):
        return {"side": "long", "entry": 100.0, "stop": stop, "stop0": 98.0, "target": 106.0, "tick": 0.1}

    def test_break_even_is_only_added_while_the_stop_is_on_the_losing_side(self):
        self.assertEqual(trail.trail_actions(self.trade(98.0), 102.5, [], 1.0), [("stop", 100.0, "break-even")])
        self.assertEqual(trail.trail_actions(self.trade(100.0), 102.5, [], 1.0), [])
        self.assertEqual(trail.trail_actions(self.trade(101.0), 102.5, [], 1.0), [])          # a trailed stop is not pulled back to the entry

    def test_short_mirror(self):
        t = {"side": "short", "entry": 100.0, "stop": 99.0, "stop0": 102.0, "target": 94.0, "tick": 0.1}
        self.assertEqual(trail.trail_actions(t, 97.5, [], 1.0), [])
        t["stop"] = 102.0
        self.assertEqual(trail.trail_actions(t, 97.5, [], 1.0), [("stop", 100.0, "break-even")])

    def test_lock_price_and_due(self):
        t = {"side": "short", "entry": 100.0, "stop": 102.0, "stop0": 102.0, "partial": None}
        self.assertFalse(trail.partial_due(t, 98.1))
        self.assertTrue(trail.partial_due(t, 98.0))
        t["lock_done"] = True
        self.assertFalse(trail.partial_due(t, 90.0))


class ShowTheLockTests(LockBase):
    def locked_and_closed(self):
        t = self.open_trade()
        self.drive(t, self.one_r(t) + 0.2, self.now - 25 * MIN)
        self.drive(t, float(t["target"]) + 0.5, self.now - 20 * MIN)
        t["settled"] = True
        return t

    def test_trade_detail_and_history_row_carry_the_amount(self):
        t = self.locked_and_closed()
        row, det = tl.row(t), tl.detail(t)
        for r in (row, det):
            self.assertEqual(r["partial"]["net"], t["partial"]["net"])
            self.assertEqual(r["partial"]["qty"], t["partial"]["qty"])
            self.assertTrue(r["partial"]["lock"])
        self.assertAlmostEqual(row["fees"], tl.fees(t), places=9)                        # both halves' fees are in the trade's fees

    def test_history_api_returns_the_lock(self):
        t = self.locked_and_closed()
        rows = self.c.get("/api/history?account=A").json()["rows"]
        self.assertEqual(rows[0]["partial"]["net"], t["partial"]["net"])
        det = self.c.get(f"/api/history/{t['id']}?account=A").json()["trade"]
        self.assertEqual(det["partial"]["qty"], t["partial"]["qty"])

    def test_pages_say_profit_lock_in_plain_words(self):
        hist = read("app", "static", "history.html")
        for want in ('"Profit lock"', "Profit lock: half sold", "Not used: the trade never reached +1R", "break-even", "Half sold "):
            self.assertIn(want, hist)
        coin = read("app", "static", "coin.html")
        self.assertIn("Waiting for +1R", coin)
        self.assertIn("Half sold:", coin)

    def test_coin_page_data_of_an_open_locked_trade(self):
        t = self.open_trade()
        self.drive(t, self.one_r(t) + 0.2, self.now - 25 * MIN)
        view = self.broker.coin_view("A", S, self.now - 25 * MIN)["open"]
        self.assertEqual(view["partial"]["net"], t["partial"]["net"])
        self.assertAlmostEqual(view["target1"], self.one_r(t), places=6)


class NoOtherChangeTests(unittest.TestCase):
    def test_kelly_fix_and_money_rules_untouched(self):
        self.assertIn("kelly", read("app", "kelly.py").lower())
        self.assertEqual((e.TAKER, e.SLIPPAGE), (D("0.0005"), D("0.0002")))
        self.assertEqual(e.ACCOUNTS["A"]["max_open"], 30)

    def test_lifecheck_prints_the_profit_lock_result(self):
        life = read("lifecheck.py")
        self.assertIn('"Profit lock"', life)
        self.assertIn("def check_profit_lock", life)

    def test_this_file_does_not_need_node(self):
        me = read("tests", "test_step32.py")
        self.assertNotIn("sub" + "process", me)
        self.assertNotIn("shutil." + "which", me)


if __name__ == "__main__":
    unittest.main()
