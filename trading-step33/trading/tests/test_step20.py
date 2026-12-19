"""Step 20 tests, parts 1-12: trailing stop, partial profit, strategy lifecycle, Trend Pullback (S9), Kelly check, grand
checklist, two-stage scan, B13 rules, Time Machine, per-strategy performance, worst-5% daily report, risk displays."""
import json, os, tempfile, time, unittest
from decimal import Decimal as D
from unittest import mock
from fastapi.testclient import TestClient
import lifecheck as lc
from app import analysis, b13, backtest as bt, broker as paper, checklist, engine as e, kelly, lifecycle, push, reports as rp, strategies as strat, timemachine as tm, tmjob, trail, tradelog as tl
from tests.helpers import walk
from tests.test_history_api import Step8Base
from tests.test_reports import t as report_trade, D1, START
from tests.test_runner import RunnerBase, S, RULES, RES, candidate

MIN = 60_000
COIN = {"change": 1.0, "delayed": False}
M = 300_000

class TrailTests(unittest.TestCase):
    def test_the_lock_price_is_one_risk_from_the_entry(self):                 # step 32: was "half way to the final target"
        self.assertEqual(trail.lock_price(100, 98, "long"), 102)
        self.assertEqual(trail.lock_price(100, 102, "short"), 98)
        self.assertEqual(trail.lock_price(100, 98, "long"), 102)                  # whatever the target is

    def test_r_multiple(self):
        self.assertEqual(trail.r_multiple(102, 100, 98, "long"), 1.0)
        self.assertEqual(trail.r_multiple(104, 100, 98, "long"), 2.0)
        self.assertEqual(trail.r_multiple(98, 100, 102, "short"), 1.0)
        self.assertEqual(trail.r_multiple(99, 100, 98, "long"), -0.5)

    def test_partial_due_only_at_the_first_target_and_only_once(self):
        t = {"side": "long", "entry": 100, "stop": 98, "target": 104, "target1": 102, "partial": None}
        self.assertFalse(trail.partial_due(t, 101.9))
        self.assertTrue(trail.partial_due(t, 102))
        t["partial"] = {"qty": 1}
        self.assertFalse(trail.partial_due(t, 103))                              # no second partial

    def test_partial_due_works_out_the_first_target_when_it_was_never_saved(self):
        t = {"side": "long", "entry": 100, "stop": 98, "target": 104, "partial": None}     # an old trade, from before step 20
        self.assertTrue(trail.partial_due(t, 102))

    def test_trail_stop_behind_the_newest_swing_with_a_small_buffer(self):
        swings = [{"price": 99, "kind": "low", "t": 1}, {"price": 101, "kind": "low", "t": 2}]
        self.assertAlmostEqual(trail.trail_stop("long", 100, 100, swings, 1.0, 103, 2.0), 100.9)   # newest low 101, less 0.1 ATR
        self.assertAlmostEqual(trail.trail_stop("short", 100, 100, [{"price": 99, "kind": "high", "t": 1}], 1.0, 97, 2.0), 99.1)

    def test_trail_stop_uses_a_tenth_of_the_risk_when_there_is_no_atr(self):
        swings = [{"price": 101, "kind": "low", "t": 2}]
        self.assertAlmostEqual(trail.trail_stop("long", 100, 100, swings, None, 103, 2.0), 100.8)

    def test_trail_stop_refuses_a_move_that_would_not_tighten_it(self):
        self.assertIsNone(trail.trail_stop("long", 100, 101, [{"price": 100.5, "kind": "low", "t": 1}], 1.0, 103, 2.0))   # 100.4 is looser than 101
        self.assertIsNone(trail.trail_stop("long", 100, 100, [{"price": 100, "kind": "low", "t": 1}], 1.0, 103, 2.0))     # no move at all
        self.assertIsNone(trail.trail_stop("long", 100, 100, [], 1.0, 103, 2.0))                                        # no swing yet

    def test_trail_stop_refuses_a_move_past_the_current_price(self):
        self.assertIsNone(trail.trail_stop("long", 100, 100, [{"price": 102.5, "kind": "low", "t": 1}], 1.0, 102, 2.0))

    def test_trail_actions_do_nothing_below_1r(self):
        t = {"side": "long", "entry": 100, "stop": 98, "target": 104}
        self.assertEqual(trail.trail_actions(t, 101.9, [{"price": 101, "kind": "low", "t": 1}], 1.0), [])

    def test_trail_actions_move_to_break_even_at_1r(self):
        t = {"side": "long", "entry": 100, "stop": 98, "target": 104}
        self.assertEqual(trail.trail_actions(t, 102, [], 1.0), [("stop", 100, "break-even")])

    def test_trail_actions_then_trail_behind_the_swing(self):
        t = {"side": "long", "entry": 100, "stop": 98, "target": 104}
        self.assertEqual(trail.trail_actions(t, 103, [{"price": 101, "kind": "low", "t": 1}], 1.0),
                         [("stop", 100, "break-even"), ("stop", 100.9, "trailing stop")])

    def test_trail_actions_never_widen_a_stop_that_already_moved(self):
        t = {"side": "long", "entry": 100, "stop": 100, "stop0": 98, "target": 104}     # already at break-even
        self.assertEqual(trail.trail_actions(t, 103, [{"price": 99, "kind": "low", "t": 1}], 1.0), [])

    def test_trail_actions_short_mirror(self):
        t = {"side": "short", "entry": 100, "stop": 102, "target": 96}
        self.assertEqual(trail.trail_actions(t, 97, [{"price": 99, "kind": "high", "t": 1}], 1.0),
                         [("stop", 100, "break-even"), ("stop", 99.1, "trailing stop")])


class BrokerPartialTests(Step8Base):
    def open_trade(self, side="long", stop=98, target=106, t0=None):
        t0 = t0 or self.now - 30 * MIN
        return self.broker.open("A", S, side, stop, target, 80, 99.97, 100.03, RULES, COIN, t0,
                                extra={"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m"})

    def drive(self, t, price, t0=None):
        """Move the live price to `price` (bid for a long, ask for a short)."""
        t0 = t0 or self.now
        if t["side"] == "long": self.broker.on_price(S, price, price + 0.1, price + 0.05, t0)
        else: self.broker.on_price(S, price - 0.1, price, price - 0.05, t0)

    def partialled(self, side="long"):
        t = self.open_trade(side, *( (98, 106) if side == "long" else (102, 94) ))
        t1 = float(t["target1"])
        self.drive(t, t1 + 0.5 if side == "long" else t1 - 0.5, self.now - 25 * MIN)
        return t

    def test_a_new_trade_stores_its_lot_size_and_first_target(self):
        t = self.open_trade()
        self.assertEqual((t["qty0"], t["stop0"], t["risk0"]), (t["qty"], t["stop"], abs(t["entry"] - t["stop"])))
        self.assertEqual(float(t["target1"]), float(t["entry"] + abs(t["entry"] - t["stop"])))       # step 32: the +1R price
        self.assertEqual((t["realized"], t["partial"], t["trail"]), (D(0), None, []))

    def test_half_is_sold_at_the_first_target_and_counts_in_the_balance(self):
        t = self.partialled()
        self.assertIsNotNone(t["partial"])
        self.assertEqual(t["qty"], t["qty0"] - D(str(t["partial"]["qty"])))      # step 32: half on the lot grid, the rest stays
        self.assertLessEqual(abs(t["qty"] - t["qty0"] / 2), D("0.001"))
        self.assertEqual(t["margin"], t["qty"] * t["entry"] / t["leverage"])      # margin freed
        self.assertGreater(float(t["partial"]["net"]), 0)
        self.assertAlmostEqual(float(t["realized"]), float(t["partial"]["net"]))
        self.assertAlmostEqual(float(self.broker.summary("A", self.now)["balance"]), 1000 + float(t["realized"]), places=4)

    def test_no_second_partial(self):
        t = self.partialled()
        qty, realized = t["qty"], t["realized"]
        self.drive(t, float(t["target"]) - 0.5, self.now - 20 * MIN)
        self.assertEqual((t["qty"], t["realized"]), (qty, realized))

    def test_the_two_halves_add_up_to_the_trades_net_on_a_target_close(self):
        t = self.partialled()
        self.drive(t, float(t["target"]) + 0.5, self.now - 10 * MIN)              # target hit
        self.assertEqual(t["reason"], "target")
        rest = e.net_pnl("long", t["entry"], t["exit"], t["qty"], t["funding"])
        self.assertAlmostEqual(float(t["net"]), float(t["partial"]["net"]) + float(rest), places=6)
        self.assertEqual(t["realized"], D(0))                                     # folded in, not counted twice
        self.broker.apply_funding(t, [], self.now)                               # the funding pass must not drop the sold half
        self.assertAlmostEqual(float(t["net"]), float(t["partial"]["net"]) + float(rest), places=6)

    def test_the_two_halves_add_up_on_a_stop_close_too(self):
        t = self.partialled()
        self.drive(t, float(t["stop"]) - 0.5, self.now - 10 * MIN)                # stop hit (step 32: the stop is at the entry after the lock)
        self.assertEqual(t["reason"], "break-even")
        rest = e.net_pnl("long", t["entry"], t["exit"], t["qty"], t["funding"])
        self.assertAlmostEqual(float(t["net"]), float(t["partial"]["net"]) + float(rest), places=6)

    def test_short_partial_mirror(self):
        t = self.partialled("short")
        self.assertIsNotNone(t["partial"])
        self.assertLessEqual(abs(t["qty"] - t["qty0"] / 2), D("0.001"))
        self.assertGreater(float(t["partial"]["net"]), 0)

    def test_a_stop_at_the_entry_price_is_a_break_even_exit(self):
        t = self.open_trade()
        self.broker.move_stop(t, t["entry"], "break-even", self.now - 20 * MIN)
        self.drive(t, float(t["entry"]), self.now - 10 * MIN)
        self.assertEqual(t["reason"], "break-even")

    def test_a_stop_that_was_trailed_is_a_trailing_stop_exit(self):
        t = self.open_trade()
        self.broker.move_stop(t, t["entry"], "break-even", self.now - 20 * MIN)
        self.broker.move_stop(t, D("101"), "trailing stop", self.now - 15 * MIN)
        self.drive(t, 101, self.now - 10 * MIN)
        self.assertEqual(t["reason"], "trailing stop")

    def test_an_untouched_stop_is_still_a_stop_exit(self):
        t = self.open_trade()
        self.drive(t, float(t["stop"]) - 0.5, self.now - 10 * MIN)
        self.assertEqual(t["reason"], "stop")

    def test_move_stop_records_each_move(self):
        t = self.open_trade()
        self.broker.move_stop(t, t["entry"], "break-even", self.now - 20 * MIN)
        self.assertEqual(len(t["trail"]), 1)
        self.assertEqual((t["trail"][0]["old"], t["trail"][0]["reason"]), (98.0, "break-even"))
        self.assertAlmostEqual(float(t["stop"]), float(t["entry"]), delta=0.1)   # on the tick grid, a hair under the entry

    def test_a_trade_from_before_step_20_still_gets_a_partial(self):
        t = self.open_trade()
        row = self.broker.db.execute("SELECT data FROM trades WHERE id=?", (t["id"],)).fetchone()[0]
        data = json.loads(row)
        for k in ("qty0", "stop0", "risk0", "target1", "realized", "partial", "trail"): data.pop(k, None)
        self.broker.db.execute("UPDATE trades SET data=? WHERE id=?", (json.dumps(data), t["id"]))
        self.broker.db.commit()
        again = paper.Broker(os.path.join(self.dir, "t.db"))                       # a fresh load, like a restart after the deploy
        t2 = next(x for x in again.all if x["id"] == t["id"])
        again.on_price(S, 103.5, 103.6, 103.55, self.now)
        self.assertIsNotNone(t2["partial"])                                        # first target worked out from the plan


class RunnerManageTests(RunnerBase):
    async def test_the_runner_moves_the_stop_to_break_even_at_1r(self):
        t0 = self.clock()
        t = self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, t0,
                             extra={"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m", "signal_id": 1})
        self.broker.on_price(S, 102.5, 102.6, 102.55, t0 + 1000)                  # 1R in profit, no exit
        self.e.manage_trade(t, t0 + 1000)
        self.assertAlmostEqual(float(t["stop"]), float(t["entry"]), delta=0.1)    # on the tick grid, a hair under the entry
        self.assertEqual([m["reason"] for m in t["trail"]], ["break-even"])

    async def test_the_runner_leaves_a_trade_below_1r_alone(self):
        t0 = self.clock()
        t = self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, t0,
                             extra={"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m", "signal_id": 1})
        self.broker.on_price(S, 100.5, 100.6, 100.55, t0 + 1000)
        self.e.manage_trade(t, t0 + 1000)
        self.assertEqual(t["stop"], D(98))
        self.assertEqual(t["trail"], [])

    async def test_swings_since_only_returns_swings_that_formed_after_the_trade_opened(self):
        now = self.clock()
        base = now - 10 * M
        lows = [100, 99, 98, 97, 96, 97, 98, 99, 100, 101]
        bars = [[base + i * M, (l + 0.5), (l + 0.5), l, (l + 0.25), 10] for i, l in enumerate(lows)]
        self.e.bars[(S, "5m")] = bars
        t = {"symbol": S, "side": "long", "tf": "5m", "opened": now - 5 * M}
        got = self.e.swings_since(t)
        self.assertEqual([s["price"] for s in got], [96])                          # the low at i=4, known at i=7, after the trade opened
        self.assertTrue(all(s["t"] > t["opened"] for s in got))


class TradelogTests(Step8Base):
    def test_fees_include_the_sold_half(self):
        t = self.finished()
        t["partial"] = {"qty": float(t["qty"] / 2), "price": 103.0, "net": 1.0, "fees": 0.5, "t": self.now}
        self.assertAlmostEqual(tl.fees(t), float((t["entry"] + t["exit"]) * t["qty"] * e.TAKER) + 0.5, places=9)

    def test_r_is_counted_on_the_original_risk_not_the_half_that_ran_on(self):
        t = self.finished()
        t["partial"] = {"qty": float(t["qty"] / 2), "price": 103.0, "net": 1.0, "fees": 0.5, "t": self.now}
        t["qty"], t["stop"] = t["qty"] / 2, D(100)                                 # the stop moved since the plan
        row = tl.row(t)
        self.assertAlmostEqual(row["r"], float(t["net"]) / (abs(float(t["entry"]) - 98.0) * float(t["qty0"])), places=6)

    def test_row_and_detail_carry_the_partial_and_the_stop_moves(self):
        t = self.finished()
        t["partial"] = {"qty": 1.0, "price": 103.0, "net": 1.0, "fees": 0.5, "t": self.now}
        t["trail"] = [{"t": self.now, "old": 98.0, "new": 100.0, "reason": "break-even"}]
        row, det = tl.row(t), tl.detail(t)
        self.assertEqual(row["partial"]["net"], 1.0)
        self.assertEqual(row["trail"][0]["reason"], "break-even")
        self.assertEqual(det["partial"]["net"], 1.0)
        self.assertEqual(det["trail"][0]["reason"], "break-even")

    def test_reason_texts_for_the_new_exits(self):
        self.assertEqual(tl.reason_text("break-even"), "Stopped at the entry price (break-even)")
        self.assertEqual(tl.reason_text("trailing stop"), "Trailing stop hit")
        self.assertEqual(tl.reason_text("stop"), "Stop loss hit")


class PushReasonTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.n = push.Notifier(push.Store(os.path.join(self.dir, "p.db")))

    def trade(self, reason):
        return {"id": 1, "symbol": "BTCUSDT", "account": "A", "side": "long", "kind": "STRONG",
                "entry": D(100), "exit": D(100), "net": D(-0.14), "reason": reason}

    def test_break_even_and_trailing_stop_get_their_own_titles(self):
        # step 25: one short Trade closed line; how it ended is in the body
        self.assertIn("break-even", self.n.from_trade(self.trade("break-even"), 1)["body"])
        self.assertIn("trailing stop", self.n.from_trade(self.trade("trailing stop"), 1)["body"])
        self.assertIn("Stop loss hit", self.n.from_trade(self.trade("stop"), 1)["body"])

    def test_other_reasons_still_work(self):
        self.assertIsNotNone(self.n.from_trade(self.trade("target"), 1))
        self.assertIsNotNone(self.n.from_trade(self.trade("time limit"), 1))   # step 25: every main close is announced


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = lifecycle.Store(os.path.join(self.dir, "life.db"))

    def test_starters_are_in_shadow_and_s10_is_deployed(self):   # step 21: the owner's stages
        stages = lifecycle.Stages(self.store)
        for sid in ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"): self.assertEqual(stages.stage(sid), "shadow", sid)
        self.assertEqual(stages.stage("S10"), "deployed")
        self.assertEqual(len(lifecycle.NAMES), 10)

    def test_only_deployed_strategies_may_make_live_signals(self):
        for stage, want in (("seeded", False), ("shadow", False), ("evaluation", False), ("deployed", True), ("retired", False)):
            self.assertEqual(lifecycle.can_signal(stage), want, stage)

    def test_the_only_way_to_deployed_is_from_evaluation(self):
        self.store.set_stage("S9", "evaluation", "enough paper trades", 1)
        self.store.set_stage("S9", "deployed", "passed validation", 2)
        self.assertEqual(self.store.stage("S9"), "deployed")
        self.store.set_stage("S9", "shadow", "back to shadow by hand", 3)      # step 21: the owner may move a live strategy back to shadow
        self.assertEqual(self.store.stage("S9"), "shadow")
        s2 = lifecycle.Store(os.path.join(self.dir, "life2.db"))
        with self.assertRaises(ValueError): s2.set_stage("S9", "deployed", "straight from shadow", 1)

    def test_retired_is_final_and_nothing_is_deleted(self):
        self.store.set_stage("S9", "retired", "retired by the owner", 1)
        with self.assertRaises(ValueError): self.store.set_stage("S9", "shadow", "bring it back", 2)
        self.assertEqual(self.store.stage("S9"), "retired")
        hist = next(r for r in self.store.all() if r["strategy"] == "S9")["history"]
        self.assertTrue(hist)

    def test_unknown_stage_and_unknown_strategy_are_refused(self):
        with self.assertRaises(ValueError): self.store.set_stage("S9", "live", "not a stage", 1)
        with self.assertRaises(ValueError): self.store.set_stage("S11", "shadow", "not a strategy", 1)

    def test_stage_changes_are_recorded_with_a_reason(self):
        self.store.set_stage("S9", "evaluation", "enough paper trades", 1000)
        hist = next(r for r in self.store.all() if r["strategy"] == "S9")["history"]
        self.assertEqual([(h["stage"], h["reason"]) for h in hist], [("evaluation", "enough paper trades")])
        self.assertEqual(hist[0]["t"], 1000)

    def test_review_sends_a_shadow_strategy_to_evaluation_after_30_finished_paper_trades(self):
        shadows = [{"strategy": "S9", "closed": 1}] * 30
        out = lifecycle.review(self.store, shadows, 2)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["strategy"], out[0]["action"]), ("S9", "validate"))
        self.assertIn("30 finished paper trades", out[0]["reason"])
        self.assertEqual(lifecycle.review(self.store, [{"strategy": "S9", "closed": 1}] * 29, 2), [])
        self.assertEqual(lifecycle.review(self.store, [{"strategy": "S9", "closed": None}] * 30, 2), [])     # open paper trades do not count

    def test_review_never_auto_retires_the_starters(self):
        self.store.set_stage("S1", "evaluation", "enough paper trades", 1)
        self.store.set_stage("S1", "deployed", "passed validation", 2)
        shadows = [{"strategy": "S1", "closed": 1, "r": -2.0}] * 50      # fifty losing paper trades, still deployed
        self.assertEqual(lifecycle.review(self.store, shadows, 2), [])

    def test_no_auto_retire_of_starters_flag(self):
        self.assertIs(lifecycle.AUTO_RETIRE_STARTERS, False)
        self.assertEqual(lifecycle.SHADOW_TO_EVAL, 30)


def ctx9(trend="up", rsi3=(45, 48, 52), close=100.0):
    return {"f": {"1h": {"ok": True, "trend": trend, "close": close, "atr": 1.0, "t": 1_700_000_000_000, "rsi3": list(rsi3),
                         "swing_lows": [97.0, 98.0], "swing_highs": [102.0, 103.0], "recent_low": 96.0, "recent_high": 104.0}},
            "price": close}

class S9Tests(unittest.TestCase):
    def test_long_triggers_when_the_rsi_turns_up_inside_40_to_60(self):
        c = strat.s9(ctx9(), 1)
        self.assertTrue(c["triggered"])
        self.assertEqual((c["strategy"], c["name"], c["side"], c["tf"]), ("S9", "Trend pullback", "long", "1h"))
        self.assertEqual(c["rr"], 2.0)                                        # step 21: stop 1.3 ATR, target 2.6 ATR
        self.assertIn("RSI", c["reason"])

    def test_short_is_the_exact_mirror(self):
        c = strat.s9(ctx9("down", (55, 52, 48)), -1)
        self.assertTrue(c["triggered"])
        self.assertEqual(c["side"], "short")

    def test_no_trigger_when_the_rsi_does_not_turn(self):
        self.assertFalse(strat.s9(ctx9(rsi3=(45, 48, 48)), 1)["triggered"])
        self.assertFalse(strat.s9(ctx9(rsi3=(45, 52, 48)), 1)["triggered"])    # turned down, not up

    def test_no_trigger_when_the_rsi_is_outside_40_to_60(self):
        self.assertIsNone(strat.s9(ctx9(rsi3=(45, 48, 65)), 1))                     # overbought, no pullback to buy
        self.assertIsNone(strat.s9(ctx9(rsi3=(30, 32, 35)), 1))                     # never reached 40

    def test_no_trigger_when_the_trend_disagrees(self):
        self.assertIsNone(strat.s9(ctx9("down"), 1))
        self.assertIsNone(strat.s9(ctx9("up"), -1))

    def test_s9_is_not_s1_it_needs_no_ema_band_or_candle_pattern(self):
        c = strat.s9(ctx9(), 1)                                                # a bare context, no EMA or candle keys at all
        self.assertIsNotNone(c)
        ctx = ctx9()
        ctx["f"]["15m"] = {"ok": True}; ctx["f"]["5m"] = {"ok": True}          # S1 now gets past its timeframe check...
        with self.assertRaises(KeyError): strat.s1(ctx, 1)                     # ...and needs the EMA band S9 never reads
        self.assertEqual(c["tf"], "1h")                                        # S1 works on the 5 minute chart

    def test_facts_carry_the_last_three_rsi_values(self):
        f = analysis.facts(walk(80, 3, step=900_000), 15)
        self.assertEqual(len(f["rsi3"]), 3)
        self.assertTrue(all(0 <= x <= 100 for x in f["rsi3"]))


class RunnerShadowTests(RunnerBase):
    async def test_s9_makes_a_shadow_trade_and_no_live_signal(self):
        self.e.facts[(S, "1h")].update(trend="up", rsi3=[45, 48, 52])          # step 21: S9 reads the 1 hour chart
        await self.e.evaluate(S, self.clock())
        mine = [s for s in self.e.book.shadows if s["strategy"] == "S9"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["kind"], "SHADOW")
        self.assertIsNone(self.e.active_signal(S))
        self.assertFalse(any(g["strategy"] == "S9" for g in self.e.book.signals))
        await self.e.evaluate(S, self.clock())                                 # the same trigger never makes a second shadow
        self.assertEqual(len([s for s in self.e.book.shadows if s["strategy"] == "S9"]), 1)

    async def test_s1_still_makes_a_live_signal(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        self.assertIsNotNone(self.e.active_signal(S))


class ReplayFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = walk(3300, 11, step=M, vol=0.004)
        cls.start = cls.bars[0][0] + 10.2 * 86_400_000

    def test_replay_with_only_s9_runs_without_errors(self):
        trades, counts = bt.replay("TESTUSDT", self.bars, [], "major", None, self.start, strategies={"S9"})
        self.assertIsInstance(trades, list)
        self.assertTrue(all(t["strategy"] == "S9" for t in trades))
        for t in trades: self.assertEqual(t["tf"], "1h")

    def test_replay_with_only_s1_has_no_s9_trades(self):
        trades, _ = bt.replay("TESTUSDT", self.bars, [], "major", None, self.start, strategies={"S1"})
        self.assertTrue(all(t["strategy"] == "S1" for t in trades))

    def test_replay_without_a_filter_still_works(self):
        trades, counts = bt.replay("TESTUSDT", self.bars, [], "major", None, self.start)
        self.assertGreater(counts["entered"], 0)


class StrategiesApiTests(Step8Base):
    def setUp(self):
        super().setUp()
        from app import main
        self.main = main
        self.old_life = (main.life_store, main.life_stages)
        main.life_store = lifecycle.Store(os.path.join(self.dir, "life.db"))
        main.life_stages = lifecycle.Stages(main.life_store)
        self.signed_in = mock.patch.object(main.auth, "valid", return_value=True); self.signed_in.start()      # the owner's cookie

    def tearDown(self):
        self.signed_in.stop()
        self.main.life_store, self.main.life_stages = self.old_life
        super().tearDown()

    def test_api_lists_all_ten_strategies_with_their_stages(self):
        j = self.c.get("/api/strategies").json()
        self.assertEqual(len(j["strategies"]), 10)
        got = {s["id"]: s for s in j["strategies"]}
        for sid in ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"): self.assertEqual(got[sid]["stage"], "shadow", sid)
        self.assertEqual((got["S9"]["stage"], got["S9"]["name"], got["S9"]["tf"]), ("shadow", "Trend pullback", "1h"))
        self.assertEqual((got["S10"]["stage"], got["S10"]["name"], got["S10"]["tf"]), ("deployed", "Trend Momentum (6T)", "1h"))
        self.assertEqual(j["running"], [])

    def test_strategies_page_is_served_and_in_the_menu(self):
        self.assertEqual(self.c.get("/strategies").status_code, 200)
        self.assertIn("All strategies", self.c.get("/strategies").text)
        with open("app/static/ui.js") as f: self.assertIn("'/strategies','Strategies',2", f.read())   # step 21: Strategies lives in More

    def test_strategies_are_owner_only(self):
        from app import viewers
        self.assertNotIn("/strategies", viewers.PAGES)
        self.assertNotIn("/api/strategies", viewers.APIS)

    def test_retire_by_hand(self):
        self.assertEqual(self.c.post("/api/strategies/retire", json={"strategy": "S9"}).status_code, 200)
        j = self.c.get("/api/strategies").json()
        s9 = next(s for s in j["strategies"] if s["id"] == "S9")
        self.assertEqual(s9["stage"], "retired")
        self.assertTrue(any(h["stage"] == "retired" for h in s9["history"]))
        self.assertEqual(self.c.post("/api/strategies/retire", json={"strategy": "S11"}).status_code, 400)

    def test_validate_starts_the_validation(self):
        with mock.patch.object(self.main, "start_lifecycle_validation", return_value=123) as start:
            self.assertEqual(self.c.post("/api/strategies/validate", json={"strategy": "S9"}).status_code, 200)
            start.assert_called_once_with("S9")
        s9 = next(s for s in self.c.get("/api/strategies").json()["strategies"] if s["id"] == "S9")
        self.assertEqual(s9["stage"], "evaluation")

    def test_validate_is_refused_when_one_is_already_running_or_the_stage_cannot_be_validated(self):
        vid = self.main.life_store.new_validation("S9", int(time.time() * 1000))
        self.assertEqual(self.c.post("/api/strategies/validate", json={"strategy": "S9"}).status_code, 409)
        self.main.life_store.finish_validation(vid, "failed", "done", None)
        self.assertEqual(self.c.post("/api/strategies/validate", json={"strategy": "S10"}).status_code, 409)   # deployed cannot be validated


class LifeCheckTests(Step8Base):
    def setUp(self):
        super().setUp()
        from app import main, push
        self.main = main
        self.old_life = (main.life_store, main.life_stages)
        main.life_store = lifecycle.Store(os.path.join(self.dir, "life.db"))
        main.life_stages = lifecycle.Stages(main.life_store)
        self.old_notifier = main.notifier                                     # step 23: lifecheck reads the notification list too
        main.notifier = push.Notifier(push.Store(os.path.join(self.dir, "push.db")), os.path.join(self.dir, "notify.json"), vapid=("k", "p"))
        client = TestClient(main.app)
        self.old_ours = lc.ours
        lc.ours = lambda path, raw=False: client.get(path).text if raw else client.get(path).json()

    def tearDown(self):
        lc.ours = self.old_ours
        self.main.notifier = self.old_notifier
        self.main.life_store, self.main.life_stages = self.old_life
        super().tearDown()

    def partialled_trade(self):
        t0 = self.now - 30 * MIN
        t = self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, t0,
                             extra={"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m"})
        self.broker.on_price(S, 103.5, 103.6, 103.55, t0 + 5 * MIN)            # step 32: half sold at +1R, the stop goes to break-even with it
        self.broker.move_stop(t, D("101.5"), "trailing stop", t0 + 7 * MIN)
        self.broker.on_price(S, 106.5, 106.6, 106.55, t0 + 10 * MIN)           # target hit
        return t

    def test_a_healthy_service_passes_all_four_checks(self):
        self.partialled_trade()
        self.finished(side="short", exit_bid=96, exit_ask=96.1)
        self.assertEqual(lc.main(), 0)

    def test_an_empty_service_passes_too(self):
        self.assertEqual(lc.main(), 0)

    def test_a_stop_move_the_wrong_way_is_caught(self):
        t = self.partialled_trade()
        t["trail"][1]["new"] = 99.0                                            # a long stop that moved down
        problems = []
        lc.check_trailing(problems, lambda s: None)
        self.assertTrue(any("wrong way" in p for p in problems), problems)

    def test_halves_that_do_not_add_up_are_caught(self):
        t = self.partialled_trade()
        t["partial"]["net"] += 1.0
        problems = []
        lc.check_partial(problems, lambda s: None)
        self.assertTrue(any("do not add up" in p for p in problems), problems)

    def test_the_profit_lock_check_passes_a_locked_trade_and_catches_a_doubled_break_even(self):     # step 32
        t = self.partialled_trade()
        problems = []
        lc.check_profit_lock(problems, lambda s: None)
        self.assertEqual(problems, [])
        t["trail"].insert(1, dict(t["trail"][0]))
        lc.check_profit_lock(problems, lambda s: None)
        self.assertTrue(any("want once" in p for p in problems), problems)

    def test_the_profit_lock_check_catches_a_trade_that_reached_1r_and_was_not_locked(self):         # step 32
        self.partialled_trade()
        late = self.finished(opened_ago=20 * MIN, length=5 * MIN)
        late["best"] = 110.0
        problems = []
        lc.check_profit_lock(problems, lambda s: None)
        self.assertTrue(any("no half was sold" in p for p in problems), problems)

    def test_a_wrong_stage_is_caught(self):
        self.main.life_store.db.execute("INSERT INTO stages VALUES('S10','shadow','wrong',1,'[]')")   # Trend Momentum lost its deployed stage
        self.main.life_store.db.commit()
        problems = []
        lc.check_stages(problems, lambda s: None)
        self.assertTrue(any("S10 Trend Momentum is not deployed" in p for p in problems), problems)


# ---------------------------------------------------------------- parts 5-8: Kelly, grand checklist, scan, B13

def closed(nets):
    """Fake closed trades with the given nets, for the Kelly stats."""
    return [{"closed": 1, "net": D(str(n))} for n in nets]

def good_ctx(**over):
    """A context where every checklist tick passes for a long on the 5m chart, unless overruled."""
    ctx = {"f": {"1h": {"trend": "up"}, "5m": {"rsi": 50, "vol_ratio": 1.2, "atr": 1.0,
            "zones": [{"side": "support", "low": 99.5, "high": 100.5, "touches": 4}]}}}
    for k, v in over.items(): ctx["f"]["5m"][k] = v
    return ctx

GOOD_CAND = {"side": "long", "tf": "5m", "entry": 100.0, "rr_net": 2.0}

class KellyTests(unittest.TestCase):
    def test_win_rate_r_and_f_from_real_closed_trades(self):
        k = kelly.stats(closed([2, 2, -1]))
        self.assertEqual((k["n"], k["wins"]), (3, 2))
        self.assertAlmostEqual(k["win_rate"], 2 / 3)
        self.assertAlmostEqual(k["r"], 2.0)                     # average win 2, average loss 1
        self.assertAlmostEqual(k["f"], 2 / 3 - (1 / 3) / 2)     # 0.5

    def test_no_closed_trades_means_no_kelly(self):
        self.assertIsNone(kelly.stats([]))
        self.assertIsNone(kelly.stats([{"closed": None, "net": 5}]))

    def test_a_losing_strategy_has_a_kelly_of_zero_or_below(self):
        k = kelly.stats(closed([-1, -1, 1]))
        self.assertAlmostEqual(k["f"], 1 / 3 - (2 / 3) / 1)     # -1/3
        self.assertFalse(kelly.passes(k))

    def test_no_losing_trade_makes_f_the_win_rate(self):
        k = kelly.stats(closed([1, 2, 3]))
        self.assertIsNone(k["r"])
        self.assertAlmostEqual(k["f"], 1.0)

    def test_passes_only_when_there_is_nothing_to_judge_or_f_is_positive(self):
        self.assertTrue(kelly.passes(None))
        self.assertTrue(kelly.passes({"f": 0.1}))
        self.assertFalse(kelly.passes({"f": 0.0}))
        self.assertFalse(kelly.passes({"f": -0.5}))

class ChecklistTests(unittest.TestCase):
    def test_all_six_ticks_pass_on_a_good_setup(self):
        ticks = checklist.grand(good_ctx(), GOOD_CAND, 0.3)
        self.assertEqual(len(ticks), 6)
        self.assertTrue(all(t["ok"] for t in ticks), ticks)
        self.assertEqual([t["name"] for t in ticks], ["Trend agrees", "RSI not chased", "Volume confirms", "RRR at least 1.5", "Zone tested", "Kelly check"])

    def test_each_tick_fails_on_its_own(self):
        ctx = good_ctx(); ctx["f"]["1h"]["trend"] = "down"
        self.assertFalse(checklist.grand(ctx, GOOD_CAND, 0.3)[0]["ok"])                    # trend against a long
        self.assertFalse(checklist.grand(good_ctx(rsi=75), GOOD_CAND, 0.3)[1]["ok"])       # overbought long
        self.assertFalse(checklist.grand(good_ctx(rsi=25), dict(GOOD_CAND, side="short"), 0.3)[1]["ok"])   # oversold short
        self.assertFalse(checklist.grand(good_ctx(vol_ratio=0.8), GOOD_CAND, 0.3)[2]["ok"])
        self.assertFalse(checklist.grand(good_ctx(), dict(GOOD_CAND, rr_net=1.2), 0.3)[3]["ok"])
        self.assertFalse(checklist.grand(good_ctx(zones=[{"side": "support", "low": 99.5, "high": 100.5, "touches": 2}]), GOOD_CAND, 0.3)[4]["ok"])
        self.assertFalse(checklist.grand(good_ctx(), GOOD_CAND, -0.1)[5]["ok"])            # Kelly zero or below

    def test_a_zone_that_does_not_apply_and_missing_data_pass_as_not_available(self):
        ticks = checklist.grand(good_ctx(zones=[{"side": "support", "low": 90, "high": 91, "touches": 1}]), GOOD_CAND, None)
        self.assertTrue(ticks[4]["ok"]); self.assertIn("no zone", ticks[4]["detail"])
        self.assertTrue(ticks[5]["ok"]); self.assertIn("no closed trades", ticks[5]["detail"])
        ctx = {"f": {"1h": {"trend": "up"}, "5m": {}}}
        self.assertTrue(all(t["ok"] for t in checklist.grand(ctx, dict(GOOD_CAND, rr_net=None), None)))

class B13Tests(unittest.TestCase):
    def test_all_five_rules_pass_on_a_good_setup(self):
        rules = b13.rules(good_ctx(), GOOD_CAND, risk_usdt=2.34, candle_range=1.5)
        self.assertEqual(len(rules), 5)
        self.assertTrue(all(r["ok"] for r in rules), rules)
        self.assertIn("2.34", rules[4]["detail"])          # the risk per trade is shown in USDT

    def test_candle_size_bounds(self):
        self.assertFalse(b13.rules(good_ctx(), GOOD_CAND, candle_range=0.3)[0]["ok"])     # too small: 0.3 ATR
        self.assertFalse(b13.rules(good_ctx(), GOOD_CAND, candle_range=3.0)[0]["ok"])     # too wild: 3.0 ATR
        self.assertTrue(b13.rules(good_ctx(), GOOD_CAND, candle_range=0.5)[0]["ok"])
        self.assertTrue(b13.rules(good_ctx(), GOOD_CAND, candle_range=2.5)[0]["ok"])
        self.assertTrue(b13.rules(good_ctx(), GOOD_CAND, candle_range=None)[0]["ok"])    # not available passes

    def test_the_other_rules_fail_on_their_own(self):
        self.assertFalse(b13.rules(good_ctx(zones=[{"side": "support", "low": 99.5, "high": 100.5, "touches": 2}]), GOOD_CAND)[1]["ok"])
        self.assertFalse(b13.rules(good_ctx(vol_ratio=0.8), GOOD_CAND)[2]["ok"])
        self.assertFalse(b13.rules(good_ctx(), dict(GOOD_CAND, rr_net=1.2))[3]["ok"])
        self.assertTrue(b13.rules(good_ctx(), GOOD_CAND, risk_usdt=0.01)[4]["ok"])        # the risk rule never blocks

class RunnerGateTests(RunnerBase):
    def losing_s1(self, n=3):
        """n losing S1 trades and one small win, so the Kelly fraction is zero or below. The win sits between the
        losses: 3 losses in a row would pause the coin, and no fourth trade could open at all."""
        t0 = self.clock() - 60 * MIN
        results = [("stop", 96.0, 96.1), ("stop", 96.0, 96.1), ("target", 103.9, 104.0), ("stop", 96.0, 96.1)]
        for i, (why, bid, ask) in enumerate(results):
            t = self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, t0 + i * MIN, extra={"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m"})
            self.broker.close_now(t, why, bid, ask, t0 + (i + 1) * MIN)

    async def test_a_kelly_of_zero_or_below_demotes_strong_to_practice(self):
        self.losing_s1()
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        sig = self.e.active_signal(S)
        self.assertIsNotNone(sig)
        self.assertEqual(sig["kind"], "PRACTICE")
        self.assertLessEqual(sig["kelly"]["f"], 0)
        self.assertFalse(all(t["ok"] for t in sig["grand"]))

    async def test_a_failed_checklist_tick_demotes_strong_to_practice(self):
        self.e.facts[(S, "5m")]["rsi"] = 75                # the RSI is overbought for a long: tick 2 fails (the BTC trend stays up, so the live gate still passes)
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        sig = self.e.active_signal(S)
        self.assertIsNotNone(sig)
        self.assertEqual(sig["kind"], "PRACTICE")
        self.assertFalse(sig["grand"][1]["ok"])             # the RSI tick failed
        self.assertEqual(len(sig["b13"]), 5)

    async def test_a_good_setup_stays_strong_with_kelly_and_checklist_on_the_signal(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        sig = self.e.active_signal(S)
        self.assertEqual(sig["kind"], "STRONG")
        self.assertIsNone(sig["kelly"])                     # no closed S1 trades yet
        self.assertEqual(len(sig["grand"]), 6)
        self.assertTrue(all(t["ok"] for t in sig["grand"]))
        self.assertEqual(len(sig["b13"]), 5)

class ScanTests(RunnerBase):
    def test_stage_one_drops_a_coin_with_no_live_price(self):
        self.e.coins_now = {S: {}}
        ok, why = self.e.scan_stage_one(S)
        self.assertFalse(ok); self.assertEqual(why, "no live price")

    def test_stage_one_drops_delayed_low_volume_and_trendless_coins(self):
        self.e.coins_now = {S: {"price": 100.0, "delayed": True, "volume": 1e9}}
        self.assertEqual(self.e.scan_stage_one(S), (False, "data delayed"))
        self.e.coins_now = {S: {"price": 100.0, "volume": 1_000_000}}
        self.assertEqual(self.e.scan_stage_one(S), (False, "24h volume too low"))
        self.e.coins_now = {S: {"price": 100.0, "volume": 1e9}}
        self.e.facts.pop((S, "1h"), None)
        self.assertEqual(self.e.scan_stage_one(S), (False, "no 1h trend yet"))

    def test_stage_one_passes_a_healthy_coin(self):
        self.assertEqual(self.e.scan_stage_one(S), (True, ""))

    async def test_evaluate_due_records_the_scan_and_only_evaluates_the_passers(self):
        self.e.coins_now = {S: {"price": 100.0, "volume": 1e9}}
        seen = []
        async def fake(s, now): seen.append(s)
        with mock.patch.object(self.e, "evaluate", fake):
            await self.e.evaluate_due(self.clock())
        self.assertEqual(seen, [S])
        self.assertEqual((self.e.last_scan["coins"], self.e.last_scan["stage1"]), (1, 1))
        self.assertEqual(self.e.last_scan["dropped"], {})

    async def test_evaluate_due_drops_a_coin_before_stage_two(self):
        self.e.coins_now = {S: {}}
        seen = []
        async def fake(s, now): seen.append(s)
        with mock.patch.object(self.e, "evaluate", fake):
            await self.e.evaluate_due(self.clock())
        self.assertEqual(seen, [])
        self.assertEqual((self.e.last_scan["coins"], self.e.last_scan["stage1"]), (1, 0))
        self.assertEqual(self.e.last_scan["dropped"], {"no live price": 1})


# ---------------------------------------------------------------- part 9: Time Machine

TM_PLAN = {"coin": "BTCUSDT", "side": "long", "entry": 100.0, "target": 106.0, "stop": 98.0, "leverage": 3.0, "margin": 10.0}

def tm_bars(n=2000, seed=11):
    """A random walk of 5m candles (300,000 ms apart)."""
    return walk(n, seed, step=300_000)

class TimeMachineTests(unittest.TestCase):
    def test_the_same_seed_repeats_the_same_run(self):
        a = tm.simulate(tm_bars(), TM_PLAN, n=200, seed=7)
        b = tm.simulate(tm_bars(), TM_PLAN, n=200, seed=7)
        self.assertEqual(a, b)
        self.assertNotEqual(a, tm.simulate(tm_bars(), TM_PLAN, n=200, seed=8))

    def test_the_outcome_percentages_add_up_to_100(self):
        s = tm.simulate(tm_bars(), TM_PLAN, n=500, seed=3)
        self.assertAlmostEqual(s["target_pct"] + s["stop_pct"] + s["liquidation_pct"] + s["timeout_pct"], 100.0, places=1)
        self.assertEqual(sum(h["n"] for h in s["histogram"]), 500)
        self.assertIsNotNone(s["expectancy"])

    def test_liquidation_is_checked_before_the_stop(self):
        bars = [[1000, 100, 100, 100, 100, 10], [1300000, 100, 100, 95, 96, 10]]   # one candle hits both the liquidation and the stop
        s = tm.simulate(bars, dict(TM_PLAN, leverage=20.0), n=1, seed=1)          # 20x puts the liquidation at 95.4, above the stop
        self.assertEqual(s["liquidation_pct"], 100.0)

    def test_the_stop_is_checked_before_the_target(self):
        bars = [[1000, 100, 100, 100, 100, 10], [1300000, 100, 106, 97, 100, 10]]   # one candle holds both the stop and the target
        s = tm.simulate(bars, TM_PLAN, n=1, seed=1)
        self.assertEqual(s["stop_pct"], 100.0)

    def test_a_target_hit_and_a_timeout(self):
        bars = [[1000, 100, 100, 100, 100, 10], [1300000, 100, 107, 99, 105, 10]]
        self.assertEqual(tm.simulate(bars, TM_PLAN, n=1, seed=1)["target_pct"], 100.0)
        flat = [[1000 + i * 300000, 100, 100.5, 99.5, 100, 10] for i in range(300)]
        self.assertEqual(tm.simulate(flat, TM_PLAN, n=10, seed=1)["timeout_pct"], 100.0)

    def test_the_stop_beyond_liquidation_warning(self):
        self.assertTrue(tm.stop_beyond_liquidation(dict(TM_PLAN, stop=50.0)))     # the stop is far past the liquidation
        self.assertFalse(tm.stop_beyond_liquidation(TM_PLAN))

    def test_the_real_history_check_counts_actual_entries(self):
        bars = [[1000 + i * 300000, 100, 101, 99, 100, 10] for i in range(200)]    # every candle holds the entry price
        self.assertEqual(tm.real_history(bars, TM_PLAN)["n"], 199)
        far = [[1000 + i * 300000, 200, 201, 199, 200, 10] for i in range(200)]    # the entry is never touched
        self.assertEqual(tm.real_history(far, TM_PLAN)["n"], 0)

    def test_a_bad_plan_is_refused(self):
        with self.assertRaises(ValueError): tm.run(tm_bars(100), dict(TM_PLAN, stop=102.0))    # the stop is above the entry of a long
        with self.assertRaises(ValueError): tm.run(tm_bars(100), dict(TM_PLAN, target=98.0))   # the target is below the entry of a long
        with self.assertRaises(ValueError): tm.simulate([], TM_PLAN)

    def test_runs_are_saved_and_can_be_re_opened(self):
        store = tm.Store(os.path.join(tempfile.mkdtemp(), "tm.db"))
        rid = store.new_run(TM_PLAN, now=1000)
        self.assertEqual(store.run(rid)["state"], "running")
        store.finish_run(rid, {"sim": {"n": 10}}, "done")
        got = store.run(rid)
        self.assertEqual((got["state"], got["stats"]["sim"]["n"], got["plan"]["coin"]), ("done", 10, "BTCUSDT"))
        self.assertEqual(len(store.runs()), 1)

    def test_tmjob_runs_on_real_code_with_downloaded_bars_replaced(self):
        db = os.path.join(tempfile.mkdtemp(), "tm.db")
        self.assertEqual(tm.Store(db).new_run(TM_PLAN, now=1000), 1)   # the API creates the run row before starting the job
        with mock.patch.object(tmjob.hx, "load_klines", return_value=tm_bars(2000)):
            rc = tmjob.main(["--run", "1", "--coin", "BTCUSDT", "--side", "long", "--entry", "100", "--target", "106", "--stop", "98",
                             "--leverage", "3", "--margin", "10", "--n", "50", "--db", db])
        self.assertEqual(rc, 0)
        run = tm.Store(db).run(1)
        self.assertEqual(run["state"], "done")
        self.assertEqual(run["stats"]["sim"]["n"], 50)

class TimeMachineApiTests(Step8Base):
    def setUp(self):
        super().setUp()
        from app import main
        self.main = main
        self.tm_db = os.path.join(self.dir, "tm.db")
        self.p_tm = mock.patch.object(tm, "PATH", self.tm_db); self.p_tm.start()
        self.p_auth = mock.patch.object(main.auth, "valid", return_value=True); self.p_auth.start()
        self.p_job = mock.patch.object(main, "start_tm_job", return_value=123); self.p_job.start()

    def tearDown(self):
        self.p_job.stop(); self.p_auth.stop(); self.p_tm.stop()
        super().tearDown()

    def test_the_list_starts_empty_and_a_run_is_started_and_listed(self):
        self.assertEqual(self.c.get("/api/timemachine").json(), {"runs": []})
        r = self.c.post("/api/timemachine/run", json=dict(TM_PLAN, coin="BTCUSDT"))
        self.assertEqual(r.status_code, 200)
        rid = r.json()["id"]
        runs = self.c.get("/api/timemachine").json()["runs"]
        self.assertEqual([(x["id"], x["state"]) for x in runs], [(rid, "running")])
        self.assertEqual(self.c.get(f"/api/timemachine/{rid}").json()["plan"]["side"], "long")
        self.assertEqual(self.c.get("/api/timemachine/999").status_code, 404)

    def test_a_second_run_while_one_is_running_is_refused(self):
        self.c.post("/api/timemachine/run", json=TM_PLAN)
        self.assertEqual(self.c.post("/api/timemachine/run", json=TM_PLAN).status_code, 409)

    def test_a_bad_plan_is_refused(self):
        self.assertEqual(self.c.post("/api/timemachine/run", json=dict(TM_PLAN, stop=102.0)).status_code, 400)
        self.assertEqual(self.c.post("/api/timemachine/run", json=dict(TM_PLAN, coin="NOPEUSDT")).status_code, 400)

    def test_the_learning_page_shows_the_time_machine_form(self):
        self.assertIn("Time Machine", self.c.get("/learning").text)


# ---------------------------------------------------------------- part 10: per-strategy performance

class PerformanceApiTests(Step8Base):
    def setUp(self):
        super().setUp()
        from app import main
        self.main = main
        self.old_life = (main.life_store, main.life_stages)
        main.life_store = lifecycle.Store(os.path.join(self.dir, "life.db"))
        main.life_stages = lifecycle.Stages(main.life_store)

    def tearDown(self):
        self.main.life_store, self.main.life_stages = self.old_life
        super().tearDown()

    def test_ten_strategies_with_numbers_recomputed_from_closed_trades(self):
        self.finished(exit_bid=103.9, exit_ask=104.0)                 # a win
        self.finished(exit_bid=103.9, exit_ask=104.0)                 # another win
        self.finished(side="short", exit_bid=104, exit_ask=104.1)     # a loss (a short closed above its entry)
        r = self.c.get("/api/performance")
        self.assertEqual(r.status_code, 200)
        got = {s["id"]: s for s in r.json()["strategies"]}
        self.assertEqual(len(got), 10)
        s1 = got["S1"]
        self.assertEqual((s1["trades"], s1["wins"]), (3, 2))
        self.assertAlmostEqual(s1["win_rate"], 2 / 3)
        self.assertEqual(s1["stage"], "shadow")      # step 21
        self.assertEqual(s1["by_account"]["A"]["trades"], 3)
        self.assertIsNotNone(s1["best"]); self.assertIsNotNone(s1["worst"])
        self.assertEqual(got["S9"]["trades"], 0)                      # no S9 trade has closed yet
        self.assertIsNone(got["S9"]["win_rate"])

    def test_the_performance_page_is_served_and_in_the_menu_for_viewers(self):
        from app import viewers  # step 33: performance (strategy names) is owner only now
        self.assertIn("/performance", self.c.get("/performance").text)
        self.assertNotIn("/performance", viewers.PAGES)
        self.assertNotIn("/api/performance", viewers.APIS)
        self.assertIn("/performance", self.c.get("/static/ui.js").text)


# ---------------------------------------------------------------- part 11: worst-5% daily report

def worst_row(i, net, tags=()):
    return {"id": i, "symbol": "BTCUSDT", "side": "long", "net": net, "reason": "stop", "reason_text": "Stop loss hit", "tags": list(tags)}

class WorstFiveTests(unittest.TestCase):
    def test_five_percent_of_forty_losses_is_two(self):
        rows = [worst_row(i, -i - 1) for i in range(40)]
        got = rp.worst_five(rows)
        self.assertEqual(len(got), 2)
        self.assertEqual([w["id"] for w in got], [39, 38])           # worst first

    def test_at_least_one_when_there_is_any_loss(self):
        self.assertEqual(len(rp.worst_five([worst_row(1, -2), worst_row(2, -1)])), 1)
        self.assertEqual(rp.worst_five([worst_row(1, -2)])[0]["id"], 1)

    def test_no_losses_means_an_empty_section(self):
        self.assertEqual(rp.worst_five([worst_row(1, 5)]), [])

    def test_the_mistake_tag_travels_with_the_trade(self):
        got = rp.worst_five([worst_row(1, -3, tags=["wrong-side-vs-BTC"])])
        self.assertEqual(got[0]["mistake"], "wrong-side-vs-BTC")
        self.assertEqual(got[0]["reason_text"], "Stop loss hit")

    def test_the_daily_report_holds_the_section_and_the_weekly_one_does_not(self):
        rows = tl.closed_rows([report_trade(i, -i - 1, (i + 1) * 3_600_000) for i in range(40)], "A")
        daily = rp.build(rows, [], "A", "daily", D1, START + 30 * 3_600_000)
        self.assertEqual(len(daily["worst"]), 2)
        self.assertTrue(all(w["net"] < 0 for w in daily["worst"]))
        self.assertEqual(rp.build(rows, [], "A", "weekly", D1, START + 30 * 3_600_000)["worst"], [])


# ---------------------------------------------------------------- part 12: risk, margin and liquidation displays

class RiskDisplayTests(Step8Base):
    def test_the_open_trade_shows_risk_margin_equity_and_liquidation_distance(self):
        t0 = self.now - 30 * MIN
        t = self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, t0, extra={"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m"})
        self.broker.on_price(S, 100.4, 100.5, 100.45, t0 + MIN)
        o = self.broker.coin_view("A", S, t0 + MIN)["open"]
        self.assertAlmostEqual(o["risk_usdt"], abs(float(t["entry"]) - float(t["stop"])) * float(t["qty"]))
        self.assertAlmostEqual(o["locked_margin"], float(t["margin"]))
        self.assertAlmostEqual(o["free_margin"], round(1000 - float(t["margin"]), 4))   # balance less the locked margin
        self.assertIsNotNone(o["equity"])
        self.assertGreater(o["liq_distance_pct"], 0)

    def test_a_closed_trade_row_carries_its_risk_in_usdt(self):
        t = self.finished()
        row = tl.row(t)
        self.assertAlmostEqual(row["risk_usdt"], abs(float(t["entry"]) - float(t["stop0"])) * float(t["qty0"]))

    def test_the_market_stores_the_index_price_from_the_mark_price_stream(self):
        self.m.on_message([{"s": S, "p": "100.5", "r": "0.0002", "i": "100.4"}])
        self.assertEqual(self.m.coins[S]["index"], 100.4)
        self.assertEqual(self.m.coins[S]["mark"], 100.5)

    def test_the_coin_page_shows_mark_index_basis_and_risk_labels(self):
        page = self.c.get("/coin/BTCUSDT").text
        for label in ("Risk per trade", "Locked margin", "Free margin", "Equity", "Index ", "Basis ", "Kelly fraction", "Grand checklist", "B13 rules"):
            self.assertIn(label, page, label)


# ---------------------------------------------------------------- the new lifecheck lines

class LifeCheckNewTests(LifeCheckTests):
    def setUp(self):
        super().setUp()
        self.p_tm = mock.patch.object(tm, "PATH", os.path.join(self.dir, "tm.db")); self.p_tm.start()

    def tearDown(self):
        self.p_tm.stop()
        super().tearDown()

    def test_all_result_lines_pass_on_a_healthy_service(self):
        self.partialled_trade()
        self.finished(side="short", exit_bid=96, exit_ask=96.1)
        self.assertEqual(lc.main(), 0)

    def test_a_time_machine_run_whose_percentages_do_not_add_up_is_caught(self):
        store = tm.Store(os.path.join(self.dir, "tm.db"))
        rid = store.new_run(TM_PLAN, now=1000)
        store.finish_run(rid, {"sim": {"target_pct": 10, "stop_pct": 10, "liquidation_pct": 10, "timeout_pct": 10, "expectancy": 1.0}}, "done")
        with mock.patch.object(tm, "PATH", os.path.join(self.dir, "tm.db")):
            problems = []
            lc.check_timemachine(problems, lambda s: None)
        self.assertTrue(any("add up to 40" in p for p in problems), problems)

    def test_a_worst_section_that_holds_a_winner_is_caught(self):
        rep = {"worst": [{"id": 1, "net": 5.0, "reason_text": "Take profit hit"}]}
        with mock.patch.object(lc, "ours", lambda path, raw=False: {"live": rep} if path.startswith("/api/reports") else "Worst 5%"):
            problems = []
            lc.check_worst(problems, lambda s: None)
        self.assertTrue(any("did not lose" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
