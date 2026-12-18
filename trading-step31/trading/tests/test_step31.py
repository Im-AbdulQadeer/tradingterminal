"""Step 31: follow the Six Terminals futures - quality over quantity, market direction guard,
clean balance box. Owner correction: NO coin cooldown after a loss and NO entry cap per coin."""
import os, unittest
from app import runner
from tests.test_history_api import COIN
from tests.test_runner import RunnerBase, S, RULES, RES, candidate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def s10(t, side="long"):
    stop, target = (98.5, 103.3) if side == "long" else (101.5, 96.7)
    return candidate(strategy="S10", name="Trend Momentum (6T)", side=side, tf="1h",
                     entry=100.0, stop=stop, target=target, rr=2.2, rr_net=2.0, t=t,
                     max_hold_ms=24 * 3_600_000)


class QualityBarAndRegimeTests(RunnerBase):
    def regime(self, ema20, ema50, age_ms=0):
        self.e.facts[(S, "1h")].update(ok=True, ema20=ema20, ema50=ema50, t=self.clock() - age_ms)

    async def signal_for(self, side, total):
        self.run_with(s10(self.clock() - 5 * 60_000 - 10_000, side), dict(RES, total=total))
        await self.e.evaluate(S, self.clock())
        return self.e.active_signal(S)

    async def test_score_under_65_makes_no_s10_signal(self):
        self.regime(101.0, 100.0)                      # Bitcoin regime up, long is with it
        self.assertIsNone(await self.signal_for("long", 64))

    async def test_score_65_with_the_regime_makes_a_strong_signal(self):
        self.regime(101.0, 100.0)
        sig = await self.signal_for("long", 65)
        self.assertIsNotNone(sig)
        self.assertEqual(sig["kind"], "STRONG")

    async def test_against_the_regime_needs_10_more_points(self):
        self.regime(101.0, 100.0)                      # regime up: a short is against it, bar 75
        self.assertIsNone(await self.signal_for("short", 74))

    async def test_against_the_regime_is_harder_not_banned(self):
        self.regime(101.0, 100.0)
        sig = await self.signal_for("short", 75)
        self.assertIsNotNone(sig)
        self.assertEqual(sig["kind"], "STRONG")

    async def test_stale_bitcoin_data_turns_the_guard_off(self):
        self.regime(101.0, 100.0, age_ms=3 * 3_600_000)
        self.assertIsNone(self.e.btc_regime(self.clock()))
        sig = await self.signal_for("short", 65)       # plain quality bar only
        self.assertIsNotNone(sig)

    async def test_no_coin_cooldown_after_a_loss(self):
        # owner correction: a losing close must NOT block the next signal on the same coin
        self.regime(101.0, 100.0)
        now = self.clock()
        t = self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, now - 120_000,
                             extra={"strategy": "S10", "kind": "STRONG", "score": 80, "tf": "1h"})
        self.broker.close_now(t, "stop", 96.0, 96.1, now - 60_000)
        self.assertLess(t["net"], 0)
        sig = await self.signal_for("long", 80)
        self.assertIsNotNone(sig)

    def test_no_trade_reason_names_the_regime_bar(self):
        self.regime(101.0, 100.0)
        cand = s10(self.clock(), "short")
        view = {"safety": None, "rows": [{"c": cand, "res": {"total": 70}, "kind": None}]}
        self.assertEqual(self.e.no_trade_words(S, view, self.clock()),
                         "against Bitcoin trend, score too low")


class BalanceBoxCleanTests(unittest.TestCase):
    def test_clean_grid_same_size_and_mobile_less_crowd(self):
        css = read("app", "static", "theme.css")
        tail = css[css.index("step 31:"):]
        for want in ("grid-template-columns:repeat(3,minmax(0,1fr))",   # PC: 6 numbers, 3 even columns, no empty gap
                     "min-height:152px",                                 # same box size PC
                     "min-height:184px",                                 # same box size mobile
                     ".p-home .hero-grid small.pkr{display:none}"):      # mobile: PKR only under portfolio value
            self.assertIn(want, tail)
        self.assertIn("theme.css?v=31", read("app", "main.py"))

    def test_no_cooldown_or_entry_cap_code(self):
        src = read("app", "runner.py") + read("app", "broker.py")
        for banned in ("coin_guard", "entries_today", "MAX_ENTRIES_COIN_DAY", "cooling down"):
            self.assertNotIn(banned, src)

    def test_kelly_fix_is_untouched(self):
        self.assertIn("f = w if r is None else (-1.0 if r == 0 else w - (1 - w) / r)",
                      read("app", "kelly.py"))
