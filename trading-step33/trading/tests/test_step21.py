"""Step 21: the Six Terminals futures logic in Zero Money.

S1 to S9 in shadow, S10 Trend Momentum (6T) live on its own conditions (1h chart, EMA stack, MACD, RSI band,
stop 1.2 ATR (step 29, was 1.5), target 3.3 ATR, trailing only, no partial profit, 24 hour longest hold, trend-break early exit),
S9 aligned (1h, RSI 40-60, stop 1.3 ATR, target 2.6 ATR, 24 hours), daily loss limit 3% of the balance per
account per Pakistan day, max open 30 on A and 5 on B, coin filter 15M USDT volume / 180 days / 0.1% spread,
Trend Momentum sizing A 10 USDT at 3x and B 2 USDT at 3x.
"""
import os, tempfile, unittest
from decimal import Decimal as D
from app import engine as e, filter as coinfilter, lifecycle, runner, signals as sg, strategies as strat, trail
from tests.test_history_api import Step8Base, COIN
from tests.test_runner import RunnerBase, S, RULES, RES, candidate

HOUR = 3_600_000
DAY = 86_400_000
HOLD24 = 24 * HOUR


def ctx10(close=105.0, ema20=102.0, ema50=100.0, ema200=95.0, macd=0.5, rsi=60.0, atr=2.0):
    return {"f": {"1h": {"ok": True, "close": close, "ema20": ema20, "ema50": ema50, "ema200": ema200,
                         "macd": macd, "rsi": rsi, "atr": atr, "t": 1_700_000_000_000}},
            "price": close}


class TrendMomentumRuleTests(unittest.TestCase):
    def test_long_fires_on_the_exact_six_terminals_conditions(self):
        c = strat.s10(ctx10(), 1)
        self.assertIsNotNone(c)
        self.assertEqual((c["strategy"], c["name"], c["side"], c["tf"]), ("S10", "Trend Momentum (6T)", "long", "1h"))
        self.assertTrue(c["triggered"])
        self.assertFalse(c["practice_only"])
        self.assertEqual(c["max_hold_ms"], HOLD24)

    def test_long_stop_and_target_are_1_2_and_3_3_atr(self):
        c = strat.s10(ctx10(), 1)                       # entry 105, ATR 2
        self.assertEqual((c["entry"], c["stop"], c["target"]), (105.0, 102.6, 111.6))
        self.assertAlmostEqual(c["rr"], 2.75)

    def test_long_rsi_band_edges(self):
        self.assertIsNotNone(strat.s10(ctx10(rsi=48), 1))
        self.assertIsNotNone(strat.s10(ctx10(rsi=70), 1))
        self.assertIsNone(strat.s10(ctx10(rsi=47.9), 1))
        self.assertIsNone(strat.s10(ctx10(rsi=70.1), 1))

    def test_long_needs_the_ema_stack_price_and_macd(self):
        self.assertIsNone(strat.s10(ctx10(ema20=100.0), 1))          # EMA 20 not above EMA 50
        self.assertIsNone(strat.s10(ctx10(ema50=95.0, ema200=96.0), 1))   # EMA 50 not above EMA 200
        self.assertIsNone(strat.s10(ctx10(close=100.0), 1))          # price not above EMA 50
        self.assertIsNone(strat.s10(ctx10(close=99.0), 1))
        self.assertIsNone(strat.s10(ctx10(macd=0.0), 1))             # MACD must be above zero
        self.assertIsNone(strat.s10(ctx10(macd=-0.1), 1))
        self.assertIsNone(strat.s10(ctx10(macd=None), 1))            # missing data never trades

    def test_short_is_the_exact_mirror(self):
        c = strat.s10(ctx10(close=95.0, ema20=98.0, ema50=100.0, ema200=105.0, macd=-0.5, rsi=40.0), -1)
        self.assertIsNotNone(c)
        self.assertEqual((c["side"], c["entry"], c["stop"], c["target"]), ("short", 95.0, 97.4, 88.4))
        self.assertAlmostEqual(c["rr"], 2.75)

    def test_short_rsi_band_edges(self):
        base = dict(close=95.0, ema20=98.0, ema50=100.0, ema200=105.0, macd=-0.5)
        self.assertIsNotNone(strat.s10(ctx10(rsi=30, **base), -1))
        self.assertIsNotNone(strat.s10(ctx10(rsi=52, **base), -1))
        self.assertIsNone(strat.s10(ctx10(rsi=29.9, **base), -1))
        self.assertIsNone(strat.s10(ctx10(rsi=52.1, **base), -1))
        self.assertIsNone(strat.s10(ctx10(rsi=40, macd=0.1, **{k: v for k, v in base.items() if k != "macd"}), -1))

    def test_s9_params_aligned_to_the_six_terminals(self):
        ctx = {"f": {"1h": {"ok": True, "trend": "up", "close": 100.0, "atr": 2.0, "t": 1_700_000_000_000,
                            "rsi3": [45, 48, 52]}}, "price": 100.0}
        c = strat.s9(ctx, 1)
        self.assertEqual((c["tf"], c["entry"], c["stop"], c["target"]), ("1h", 100.0, 97.4, 105.2))   # 1.3 / 2.6 ATR
        self.assertEqual(c["max_hold_ms"], HOLD24)
        sh = sg.shadow_from_candidate(S, c, 1_700_000_000_000)
        self.assertFalse(sg.shadow_step(sh, 100.0, sh["opened"] + 23 * HOUR))      # still open at 23 hours
        self.assertTrue(sg.shadow_step(sh, 100.0, sh["opened"] + HOLD24))          # time exit at 24 hours
        self.assertEqual(sh["result"], "time")


class StageSeedingTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "life.db")

    def test_owner_stages_seed_once_and_persist_across_a_restart(self):
        store = lifecycle.Store(self.path)
        for sid in ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"):      # the server as step 20 left it
            store.db.execute("INSERT INTO stages VALUES(?, 'deployed', 'step 20', 1, '[]')", (sid,))
        store.db.commit()
        changed = store.seed_owner_stages(now=1000)
        self.assertEqual(len(changed), 10)
        again = lifecycle.Store(self.path)                                  # simulated restart: a fresh store on the same file
        for sid in ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"):
            self.assertEqual(again.stage(sid), "shadow", sid)
        self.assertEqual(again.stage("S10"), "deployed")
        self.assertEqual(again.seed_owner_stages(now=2000), [])             # seeding again changes nothing

    def test_seeding_never_overrules_a_later_owner_choice_or_a_retired_strategy(self):
        store = lifecycle.Store(self.path)
        store.set_stage("S3", "retired", "retired by the owner", 1)
        store.seed_owner_stages(now=1000)
        self.assertEqual(store.stage("S3"), "retired")                      # retired is final
        store.set_stage("S1", "evaluation", "enough paper trades", 2000)
        store.set_stage("S1", "deployed", "passed validation", 3000)
        self.assertEqual(store.seed_owner_stages(now=4000), [])
        self.assertEqual(store.stage("S1"), "deployed")                     # the owner's later choice stands

    def test_defaults_alone_give_the_owner_stages(self):                    # even if lifecycle.db is lost
        stages = lifecycle.Stages()
        for sid in ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"):
            self.assertEqual(stages.stage(sid), "shadow", sid)
        self.assertEqual(stages.stage("S10"), "deployed")


def s10_candidate(t):
    return candidate(strategy="S10", name="Trend Momentum (6T)", tf="1h", entry=100.0, stop=98.5, target=103.3,
                     rr=2.2, rr_net=2.0, t=t, max_hold_ms=HOLD24)


class TrendMomentumRunnerTests(RunnerBase):
    def losing(self, strategy, n=4):
        """Losing closed trades (with one small win between, so the coin is not paused): Kelly zero or below."""
        t0 = self.clock() - 60 * 60_000
        results = [("stop", 96.0, 96.1), ("stop", 96.0, 96.1), ("target", 103.9, 104.0), ("stop", 96.0, 96.1)]
        for i, (why, bid, ask) in enumerate(results[:n]):
            t = self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, t0 + i * 60_000,
                                 extra={"strategy": strategy, "kind": "STRONG", "score": 80, "tf": "1h"})
            self.broker.close_now(t, why, bid, ask, t0 + (i + 1) * 60_000)

    async def test_entries_are_not_blocked_by_kelly_or_checklist_when_score_clears_the_step31_bar(self):
        self.losing("S10")                                                  # Kelly zero or below
        self.e.facts[(S, "1h")].update(trend="down", rsi=75)                # BTC trend down, RSI chased: ticks fail
        self.run_with(s10_candidate(self.clock() - 5 * 60_000 - 10_000), dict(RES, total=80))   # step 31: score clears the 65 quality bar
        await self.e.evaluate(S, self.clock())
        sig = self.e.active_signal(S)
        self.assertIsNotNone(sig)
        self.assertEqual(sig["kind"], "STRONG")                             # it trades on its own conditions
        self.assertLessEqual(sig["kelly"]["f"], 0)                          # ...while the checks are still shown
        self.assertFalse(all(t["ok"] for t in sig["grand"]))
        self.assertEqual(len(sig["b13"]), 5)
        self.assertEqual(sig["max_hold_ms"], HOLD24)

    async def test_the_btc_gate_still_blocks_a_starter_long(self):
        self.e.facts[(S, "1h")].update(trend="down")
        self.run_with(self.fresh())                                         # S1 long, score 80
        await self.e.evaluate(S, self.clock())
        self.assertIsNone(self.e.active_signal(S))

    async def test_sizing_is_big_fish_by_score_at_3x(self):   # step 29 final: score 90 -> A 15, B 5
        self.e.facts[(S, "15m")].update(trend="up", ema20=101.0, ema50=100.0)   # step 29 final: 15 minute confirmation
        self.run_with(s10_candidate(self.clock() - 5 * 60_000 - 10_000), dict(RES, total=90))
        await self.e.evaluate(S, self.clock())
        await self.e.tick(self.clock())
        trades = {t["account"]: t for t in self.broker.live}
        self.assertEqual(sorted(trades), ["A", "B"])
        self.assertEqual(trades["A"]["leverage"], 3)
        self.assertTrue(D(14) < trades["A"]["margin"] <= D(15))    # big-fish margin by score; stored margin is the rounded size used
        self.assertEqual(trades["B"]["leverage"], 3)               # futures-10 sizing, big fish at score 90
        self.assertTrue(D("4.9") < trades["B"]["margin"] <= D(5))
        for t in trades.values():
            self.assertNotIn("no_partial", t)                         # step 32: the profit lock applies to S10 too
            self.assertEqual(t["max_hold_ms"], HOLD24)
            self.assertIn("trigger_t", t)

    def open_s10(self, side="long", trigger_t=None, strategy="S10", symbol=S):
        now = self.clock()
        stop, target = (98.5, 103.3) if side == "long" else (101.5, 96.7)
        return self.broker.open("A", symbol, side, stop, target, 80, 99.97, 100.03, RULES, COIN, now,
                                extra={"strategy": strategy, "kind": "STRONG", "score": 80, "tf": "1h",
                                       "max_hold_ms": HOLD24, "trigger_t": trigger_t if trigger_t is not None else now - HOUR,
                                       "no_partial": strategy == "S10"})

    def test_the_profit_lock_applies_to_trend_momentum_at_1r(self):           # step 32: was "no partial profit"
        t = self.open_s10()
        qty = t["qty"]
        self.broker.on_price(S, 102.0, 102.1, 102.05, self.clock() + 60_000)   # past +1R (risk about 1.5), below the final target
        self.assertIsNotNone(t["partial"])
        self.assertLess(t["qty"], qty)
        self.assertGreater(t["realized"], D(0))

    def test_trailing_stop_still_moves_to_break_even_at_1r(self):
        t = self.open_s10()
        self.broker.quotes[S] = (102.0, 102.1, self.clock())                # more than 1R in profit (risk about 1.5)
        self.e.manage_trade(t, self.clock())
        self.assertGreater(t["stop"], t["stop0"])                           # moved up to the entry (on the tick grid)
        self.assertLessEqual(abs(t["stop"] - t["entry"]), D("0.1"))
        self.assertEqual(t["trail"][-1]["reason"], "break-even")

    def test_time_exit_at_24_hours_not_48(self):
        t = self.open_s10()
        self.e.facts[(S, "1h")].update(ok=True, t=self.clock(), ema20=101.0, ema50=100.0, event=None)
        self.assertIsNone(self.e.exit_why(t, t["opened"] + 23 * HOUR))
        self.assertEqual(self.e.exit_why(t, t["opened"] + HOLD24), "time limit")
        self.assertIsNone(e.exit_reason(t, 100.0, 100.1, 100.05, t["opened"] + 23 * HOUR))
        self.assertEqual(e.exit_reason(t, 100.0, 100.1, 100.05, t["opened"] + HOLD24), "time limit")

    def test_trend_break_exit_fires_on_a_new_candle_against_the_trade(self):
        t = self.open_s10(trigger_t=self.clock() - HOUR)
        self.e.facts[(S, "1h")].update(ok=True, t=self.clock(), ema20=99.0, ema50=100.0, event=None)
        self.assertEqual(self.e.exit_why(t, self.clock()), "trend break")   # long, EMA 20 crossed below EMA 50

    def test_trend_break_does_not_fire_on_the_entry_candle_or_with_the_trend(self):
        t = self.open_s10(trigger_t=self.clock() - HOUR)
        self.e.facts[(S, "1h")].update(ok=True, t=self.clock() - HOUR, ema20=99.0, ema50=100.0, event=None)
        self.assertIsNone(self.e.exit_why(t, self.clock()))                 # still the entry candle
        self.e.facts[(S, "1h")].update(t=self.clock(), ema20=101.0, ema50=100.0)
        self.assertIsNone(self.e.exit_why(t, self.clock()))                 # trend still with the trade

    def test_trend_break_short_mirror_and_other_strategies_untouched(self):
        t = self.open_s10(side="short", trigger_t=self.clock() - HOUR)
        self.e.facts[(S, "1h")].update(ok=True, t=self.clock(), ema20=101.0, ema50=100.0, event=None)
        self.assertEqual(self.e.exit_why(t, self.clock()), "trend break")   # short, EMA 20 crossed above EMA 50
        other = self.open_s10(strategy="S1", trigger_t=self.clock() - HOUR, symbol="ETHUSDT")
        self.e.facts[("ETHUSDT", "1h")] = dict(self.e.facts[(S, "1h")])
        self.e.facts[(S, "1h")].update(ema20=99.0, ema50=100.0)
        self.assertIsNone(self.e.exit_why(other, self.clock()))             # S1 has no trend-break exit

    async def test_shadow_strategies_build_paper_data_one_open_shadow_per_coin(self):
        self.e.stages = lifecycle.Stages()                                  # the owner's stages: S1 in shadow
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        mine = [x for x in self.e.book.shadows if x["strategy"] == "S1"]
        self.assertEqual(len(mine), 1)
        self.assertIsNone(self.e.active_signal(S))                          # paper trade only, no live signal
        self.run_with(candidate(t=self.clock() - 60_000))                  # a newer trigger while the shadow is open
        await self.e.evaluate(S, self.clock())
        self.assertEqual(len([x for x in self.e.book.shadows if x["strategy"] == "S1"]), 1)

    def test_shown_risk_uses_the_real_margin(self):
        cand = candidate(entry=100.0, stop=98.0)
        qty, _lev = e.size(D(10), 3, D("100"), RULES)
        self.assertAlmostEqual(self.e.risk_usdt(S, cand, 80), 2.0 * float(qty))


class DailyLossAndLimitsTests(RunnerBase):
    def state(self, balance, today_pnl, open_n=0):
        return {"balance": D(str(balance)), "used_margin": D(0), "open": {f"C{i}USDT" for i in range(open_n)},
                "today_pnl": D(str(today_pnl)), "losses_in_row": 0}

    def test_daily_loss_limit_is_3_percent_of_the_balance(self):
        self.assertEqual(e.daily_loss_limit("A", D(1000)), D("30.00"))
        self.assertEqual(e.daily_loss_limit("B", D(10)), D("0.5"))   # step 32+: B flat 0.5 USDT
        self.assertIsNone(e.block_reason("A", self.state(1000, -29), S, D(10), 1.0, False, 0.0001))
        self.assertEqual(e.block_reason("A", self.state(970, -30), S, D(10), 1.0, False, 0.0001), "daily loss limit")
        self.assertEqual(e.block_reason("B", self.state(10, -0.5), S, D(2), 1.0, False, 0.0001), "daily loss limit")
        self.assertIsNone(e.block_reason("B", self.state(10, -0.29), S, D(2), 1.0, False, 0.0001))

    def test_max_open_30_on_a_and_5_on_b(self):
        self.assertEqual((e.ACCOUNTS["A"]["max_open"], e.ACCOUNTS["B"]["max_open"]), (30, 5))
        self.assertIsNone(e.block_reason("A", self.state(1000, 0, 29), S, D(10), 1.0, False, 0.0001))
        self.assertEqual(e.block_reason("A", self.state(1000, 0, 30), S, D(10), 1.0, False, 0.0001), "maximum open positions")
        self.assertIsNone(e.block_reason("B", self.state(10, 0, 4), S, D(2), 1.0, False, 0.0001))
        self.assertEqual(e.block_reason("B", self.state(10, 0, 5), S, D(2), 1.0, False, 0.0001), "maximum open positions")

    def test_limit_stops_new_opens_per_account_and_resets_next_day(self):
        now = self.clock()
        self.broker.all.append({"account": "A", "symbol": "ETHUSDT", "closed": now, "net": D(-35), "reset": False})
        with self.assertRaises(e.Skip) as cm:
            self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, now)
        self.assertEqual(str(cm.exception), "daily loss limit")
        t = self.broker.open("B", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, now)   # B is unaffected
        self.assertEqual(t["account"], "B")
        t = self.broker.open("A", "ETHUSDT", "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, now + DAY)   # next Pakistan day
        self.assertEqual(t["account"], "A")

    def test_other_strategies_keep_their_sizing(self):
        self.assertEqual(e.planned_margin("A", 90), D(10))
        self.assertEqual(e.planned_margin("B", 80), D(1))
        self.assertEqual(e.planned_margin("B", 90), D(2))
        self.assertEqual(e.ACCOUNTS["B"]["leverage"], 6)                    # only Trend Momentum trades at 3x on B


class FilterFloorTests(unittest.TestCase):
    NOW = 1_800_000_000_000

    def symbol(self, listed_days=400):
        return {"symbol": "TESTUSDT", "status": "TRADING", "contractType": "PERPETUAL", "underlyingType": "COIN",
                "underlyingSubType": [], "deliveryDate": coinfilter.FOREVER,
                "onboardDate": self.NOW - listed_days * DAY}

    def test_volume_floor_15m(self):
        self.assertEqual(coinfilter.reason(self.symbol(), 14_900_000, 0.0005, set(), set(), self.NOW),
                         "24h volume under 15M USDT")
        self.assertIsNone(coinfilter.reason(self.symbol(), 15_000_000, 0.0005, set(), set(), self.NOW))

    def test_minimum_history_180_days(self):
        self.assertEqual(coinfilter.reason(self.symbol(179), 20_000_000, 0.0005, set(), set(), self.NOW),
                         "listed under 180 days")
        self.assertIsNone(coinfilter.reason(self.symbol(181), 20_000_000, 0.0005, set(), set(), self.NOW))

    def test_max_spread_0_1_percent(self):
        self.assertIsNone(coinfilter.reason(self.symbol(), 20_000_000, 0.001, set(), set(), self.NOW))
        self.assertEqual(coinfilter.reason(self.symbol(), 20_000_000, 0.0011, set(), set(), self.NOW),
                         "spread over 0.1% or unavailable")


class AccountsApiTests(Step8Base):
    def test_accounts_show_the_daily_loss_limit_and_stopped_state(self):
        j = self.c.get("/api/accounts").json()
        self.assertAlmostEqual(j["A"]["daily_loss_limit"], 30.0)
        self.assertFalse(j["A"]["daily_loss_stopped"])
        self.assertAlmostEqual(j["B"]["daily_loss_limit"], 0.5)   # step 32+: B flat 0.5 USDT
        self.broker.all.append({"account": "A", "symbol": "ETHUSDT", "closed": self.now, "net": D(-35), "reset": False})
        j = self.c.get("/api/accounts").json()
        self.assertAlmostEqual(j["A"]["daily_loss_limit"], 0.03 * 965)
        self.assertTrue(j["A"]["daily_loss_stopped"])
        self.assertFalse(j["B"]["daily_loss_stopped"])


if __name__ == "__main__":
    unittest.main()


class MenuCleanupTests(unittest.TestCase):
    """Step 21 menu cleanup: mobile bar Home, Upcoming, History, Notifications, More; desktop More holds
    Chat, Research, Learning, Strategies, Knowledge. Viewer rules intact."""

    def read(self, name):
        with open("app/static/" + name, encoding="utf-8") as f: return f.read()

    def entries(self, js):
        import re
        return [(m.group(2), int(m.group(3)) if m.group(3) else 0)
                for m in re.finditer(r"\['(/[^']*)','([^']*)'(?:,(\d))?\]", js)]

    def test_mobile_bar_has_exactly_five_options(self):
        bar = [name for name, flag in self.entries(self.read("ui.js")) if flag == 0]
        self.assertEqual(bar, ["Home", "Trades", "History"])          # + Notifications (notify.js) + More button = 5
        self.assertIn("ptn-link", self.read("notify.js"))
        self.assertIn("morebtn", self.read("ui.js"))
        self.assertIn("a.className = 'more desk'", self.read("chatnav.js"))   # Chat is inside More, not in the bar

    def test_desktop_more_contains_exactly_the_five_pages(self):
        desk = [name for name, flag in self.entries(self.read("ui.js")) if flag == 2]
        self.assertEqual(sorted(desk + ["Chat"]), ["Chat", "Knowledge", "Learning", "Research", "Strategies"])
        main = [name for name, flag in self.entries(self.read("ui.js")) if flag == 1]
        self.assertEqual(main, ["Reports", "Performance", "About"])     # stay in the main desktop menu
        css = self.read("theme.css")
        self.assertIn("data-side=min", css)
        self.assertIn("#appnav.open>.more", css)
        self.assertIn("#appnav #morebtn{display:none}", css)

    def test_viewer_menu_rules_intact(self):
        import re
        js = self.read("viewer.js")
        names = [m.group(2) for m in re.finditer(r"\['(/[^']*)', '([^']*)'(?:, (\d))?\]", js)]
        self.assertNotIn("Performance", names)                           # step 33: owner only
        self.assertNotIn("Research", names)
        self.assertNotIn("Chat", names)                                  # owner only, never for viewers
        self.assertNotIn("Strategies", names)
        self.assertNotIn("chat", self.read("ui.js").lower())             # the public menu never mentions the chat
        import re
        js = self.read("viewer.js")
        names = [m.group(2) for m in re.finditer(r"\['(/[^']*)', '([^']*)'(?:, (\d))?\]", js)]
        self.assertNotIn("Performance", names)                           # step 33: owner only
        self.assertNotIn("Research", names)
        self.assertNotIn("Chat", names)                                  # owner only, never for viewers
        self.assertNotIn("Strategies", names)
        self.assertNotIn("chat", self.read("ui.js").lower())             # the public menu never mentions the chat

class KellyNoWinsFix(unittest.TestCase):
    """Step 21 fix (14 Dec 2026): a strategy whose closed trades are all losses made R zero and kelly.stats divided
    by it, crashing evaluate (100,665 errors on the server since step 20). It must return f = -1 instead."""

    def test_all_losses_never_crashes_and_never_passes(self):
        from app import kelly
        trades = [{"closed": 1, "net": -0.5}, {"closed": 2, "net": -1.2}, {"closed": 3, "net": 0}]
        k = kelly.stats(trades)
        self.assertEqual(k["r"], 0.0)
        self.assertEqual(k["f"], -1.0)
        self.assertFalse(kelly.passes(k))

    def test_all_wins_and_mixed_still_work(self):
        from app import kelly
        self.assertEqual(kelly.stats([{"closed": 1, "net": 2.0}])["f"], 1.0)
        k = kelly.stats([{"closed": 1, "net": 2.0}, {"closed": 2, "net": -1.0}])
        self.assertAlmostEqual(k["f"], 0.5 - 0.5 / 2.0)
