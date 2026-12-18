"""Step 29: trade like the Six Terminals futures - fast movers first, no slow gold/stablecoin tokens,
a smaller single-trade loss (S10 stop 1.2 ATR), and a Reports balance that matches the dashboard after a reset."""
import asyncio, time, unittest
from decimal import Decimal as D
from app import filter as flt, main, reports as rp, runner, strategies as strat, tradelog as tl
from tests.test_reports import t, D1, START, HOUR
from tests.test_push import NotifierBase

NOW = START + 400 * 86_400_000

def sym(base, underlying="COIN"):
    return {"symbol": base + "USDT", "baseAsset": base, "quoteAsset": "USDT", "status": "TRADING",
            "contractType": "PERPETUAL", "underlyingType": underlying, "underlyingSubType": [],
            "deliveryDate": 4_000_000_000_000, "onboardDate": NOW - 400 * 86_400_000}

class SlowTokensTests(unittest.TestCase):
    def test_gold_silver_stablecoin_and_fiat_are_not_eligible(self):
        for base in ("PAXG", "XAUT", "XAU", "XAG", "USDC", "FDUSD", "DAI", "EUR"):
            why = flt.reason(sym(base), 50_000_000, 0.0005, set(), set(), NOW)
            self.assertIsNotNone(why, base)
            self.assertIn("slow non-crypto", why, base)

    def test_a_fast_crypto_coin_still_passes(self):
        self.assertIsNone(flt.reason(sym("SAPIEN"), 50_000_000, 0.0005, set(), set(), NOW))

    def test_home_reason_is_short_plain_words(self):
        why = flt.reason(sym("PAXG"), 50_000_000, 0.0005, set(), set(), NOW)
        self.assertEqual(main.not_eligible_words(why), "gold / stablecoin, too slow")

    def test_apply_keeps_slow_tokens_out_of_the_eligible_list(self):
        symbols = [sym("BTC"), sym("PAXG"), sym("XAU", "COMMODITY")]
        tickers = [{"symbol": s["symbol"], "quoteVolume": "50000000"} for s in symbols]
        books = [{"symbol": s["symbol"], "bidPrice": "100", "askPrice": "100.01"} for s in symbols]
        ok, removed = flt.apply(symbols, tickers, books, {}, NOW)
        self.assertEqual(ok, ["BTCUSDT"])
        self.assertEqual(sorted(removed), ["PAXGUSDT", "XAUUSDT"])

class PriorityTests(unittest.TestCase):
    def order(self, sigs, coins):
        eng = runner.Engine.__new__(runner.Engine)
        eng.coins_now = coins
        return [s["symbol"] for s in sorted(sigs, key=eng.entry_priority)]

    def test_strongest_first_then_biggest_move_then_volume(self):
        sigs = [{"symbol": "AAAUSDT", "score": 60}, {"symbol": "BBBUSDT", "score": 90},
                {"symbol": "CCCUSDT", "score": 90}, {"symbol": "DDDUSDT", "score": 90}]
        coins = {"AAAUSDT": {"change": 40.0, "volume": 900_000_000},
                 "BBBUSDT": {"change": 2.0, "volume": 500_000_000},
                 "CCCUSDT": {"change": -15.0, "volume": 100_000_000},
                 "DDDUSDT": {"change": 15.0, "volume": 300_000_000}}
        # score 90 group first; inside it the 15% movers before the 2% one; of the two 15% movers, more volume first
        self.assertEqual(self.order(sigs, coins), ["DDDUSDT", "CCCUSDT", "BBBUSDT", "AAAUSDT"])

    def test_missing_market_numbers_do_not_crash(self):
        sigs = [{"symbol": "AAAUSDT", "score": None}, {"symbol": "BBBUSDT", "score": 70}]
        self.assertEqual(self.order(sigs, {}), ["BBBUSDT", "AAAUSDT"])

class S10StopTests(unittest.TestCase):
    def ctx(self, d):
        f = {"ok": True, "close": 100.0, "atr": 2.0, "t": NOW,
             "ema20": 99.0 if d > 0 else 101.0, "ema50": 98.0 if d > 0 else 102.0,
             "ema200": 95.0 if d > 0 else 105.0, "macd": 1.0 if d > 0 else -1.0, "rsi": 60 if d > 0 else 40}
        return {"f": {"1h": f}}

    def test_stop_is_1_2_atr_and_target_stays_3_3_atr(self):
        long = strat.s10(self.ctx(1), 1)
        self.assertAlmostEqual(long["stop"], 100.0 - 1.2 * 2.0)
        self.assertAlmostEqual(long["target"], 100.0 + 3.3 * 2.0)
        short = strat.s10(self.ctx(-1), -1)
        self.assertAlmostEqual(short["stop"], 100.0 + 1.2 * 2.0)
        self.assertAlmostEqual(short["target"], 100.0 - 3.3 * 2.0)

class ReportBalanceTests(unittest.TestCase):
    def test_balance_chain_matches_the_dashboard_after_a_reset(self):
        # before the reset the account lost 58.43; the reset closed one trade at +1.51 and flagged every
        # old trade. After the reset one trade lost 2.90. Dashboard: 1000 - 2.90 = 997.10.
        trades = [t(1, -58.43, -2 * HOUR, reset=True), t(2, 1.51, 1 * HOUR, reset=True), t(3, -2.90, 3 * HOUR)]
        r = rp.build(tl.closed_rows(trades, "A"), [], "A", "daily", D1, START + 30 * HOUR)
        self.assertAlmostEqual(r["balance_start"], 1000.0)
        self.assertAlmostEqual(r["balance_end"], 997.10)
        self.assertEqual(r["all"]["n"], 1)                      # only the post-reset trade is in the report
        self.assertAlmostEqual(r["all"]["net"], -2.90)

    def test_without_a_reset_nothing_changes(self):
        trades = [t(1, 10, -2 * HOUR), t(2, -2.90, 3 * HOUR)]
        r = rp.build(tl.closed_rows(trades, "A"), [], "A", "daily", D1, START + 30 * HOUR)
        self.assertAlmostEqual(r["balance_start"], 1010.0)
        self.assertAlmostEqual(r["balance_end"], 1007.10)

    def test_row_carries_the_reset_flag(self):
        rows = tl.closed_rows([t(1, 5, HOUR, reset=True), t(2, 5, 2 * HOUR)], "A")
        self.assertEqual([r["reset"] for r in rows], [False, True])   # newest first

class InstantSignalPushTests(NotifierBase):
    async def test_signal_push_goes_out_at_once_without_waiting_for_the_poll(self):
        # step 29: the notifier poll is 60 seconds here; the wake on signal creation must beat it by far
        self.store.add_sub({"endpoint": "https://push.example.com/a", "keys": {"p256dh": "B" * 40, "auth": "a" * 16}}, "a", self.t0)
        task = asyncio.create_task(self.n.run(lambda: self.book, lambda: self.broker, lambda: None, interval=60))
        try:
            await asyncio.sleep(0.05)
            now = int(time.time() * 1000)
            sig = self.signal(now=now); self.announce(sig, now=now)
            started = time.time()
            self.n.wake_up()                       # what main.py wires to the engine's on_signal
            while not self.fake.sent and time.time() - started < 2: await asyncio.sleep(0.01)
            self.assertTrue(self.fake.sent, "no push was sent")
            self.assertLess(time.time() - started, 1.0)
            titles = [payload["title"] for _ep, payload, _s, _ttl in self.fake.sent]
            self.assertEqual(sorted(titles), ["Account A: Signal made, Buy BTC", "Account B: Signal made, Buy BTC"])
        finally:
            task.cancel()

    def test_practice_signal_still_never_pushes(self):
        sig = self.signal(kind="PRACTICE"); self.announce(sig)
        self.assertEqual(self.n.scan(self.t0 + 1000, self.book, self.broker), [])

class LagCacheTests(unittest.TestCase):
    def test_versioned_static_files_get_a_long_cache_header(self):
        from fastapi.testclient import TestClient
        from app import main
        with TestClient(main.app, raise_server_exceptions=False) as c:
            r = c.get("/static/theme.css?v=31")
            self.assertEqual(r.headers.get("cache-control"), "public, max-age=31536000, immutable")

    def test_account_summary_is_kept_for_one_second(self):
        from app import broker as paper
        import tempfile, os
        b = paper.Broker(os.path.join(tempfile.mkdtemp(), "t.db"))
        now = int(time.time() * 1000)
        first = b.summary("A", now)
        self.assertIs(b.summary("A", now), first)          # same second: served from the kept copy
        self.assertIsNot(b.summary("A", now + 2000), first)

class NotificationStyleTests(unittest.TestCase):
    def read(self, *parts):
        import os
        with open(os.path.join(os.path.dirname(__file__), "..", *parts), encoding="utf-8") as f: return f.read()

    def test_closed_profit_and_loss_boxes_get_the_coin_box_gradients(self):
        css = self.read("app", "static", "theme.css")
        for want in (".note.profit", ".note.loss", ".note.buy", ".note.sell", "var(--pl-a)"):
            self.assertIn(want, css)
        for page in ("notifications.html", "vnotifications.html"):
            html = self.read("app", "static", page)
            self.assertIn("trade_closed", html, page)
            self.assertIn("' profit'", html, page)
            self.assertIn("' loss'", html, page)

    def test_push_keeps_icon_badge_and_account_tap(self):
        sw = self.read("app", "static", "sw.js")
        for want in ("icon:'/icons/192.png'", "badge:'/icons/badge.png'", "vibrate", "notificationclick"):
            self.assertIn(want, sw)

    def test_stylesheet_version_bumped(self):
        self.assertIn("theme.css?v=31", self.read("app", "main.py"))

class FinalEntryGateTests(unittest.TestCase):
    """Step 29 final: 15 minute confirmation, no chasing, Time Machine light check, big-fish sizing."""
    def eng(self, price=100.0, trend="up", ema20=101.0, ema50=100.0):
        e = runner.Engine.__new__(runner.Engine)
        e.m = type("M", (), {"coins": {"BTCUSDT": {"price": price}}})()
        e.facts = {("BTCUSDT", "15m"): {"ok": True, "trend": trend, "ema20": ema20, "ema50": ema50}}
        e.bars, e._tm_cache = {}, {}
        return e

    def sig(self, **k):
        base = {"symbol": "BTCUSDT", "side": "long", "strategy": "S10", "entry": 100.0, "stop": 98.8,
                "target": 103.3, "atr": 1.0, "score": 80, "kind": "STRONG"}
        base.update(k); return base

    def test_confirmed_entry_is_allowed(self):
        self.assertIsNone(self.eng().entry_gate(self.sig(), NOW))

    def test_15m_against_the_trade_waits(self):
        why = self.eng(trend="down", ema20=99.0).entry_gate(self.sig(), NOW)
        self.assertIn("15 minute confirmation", why)

    def test_price_already_ran_waits_for_pullback(self):
        why = self.eng(price=100.4).entry_gate(self.sig(), NOW)   # beyond entry + 0.25 ATR
        self.assertIn("pullback", why)

    def test_other_strategies_are_not_gated(self):
        self.assertIsNone(self.eng(trend="down").entry_gate(self.sig(strategy="S1"), NOW))

    def test_big_fish_margin_bands(self):
        from app import engine as en
        self.assertEqual([en.big_fish_margin("B", s) for s in (60, 70, 80, 90)], [D(2), D(3), D(4), D(5)])
        self.assertEqual([en.big_fish_margin("A", s) for s in (60, 75, 85)], [D(10), D(12), D(15)])

    def test_time_machine_light_check_is_fast_and_honest(self):
        from app import timemachine as tm
        bars = [[i * 300_000, 100.0, 100.4, 99.6, 100.0, 1.0] for i in range(300)]
        plan = {"coin": "BTCUSDT", "side": "long", "entry": 100.0, "stop": 98.8, "target": 103.3,
                "leverage": 3, "margin": 10.0}
        started = time.time()
        res = tm.light_check(bars, plan)
        self.assertLess(time.time() - started, 1.0)
        self.assertEqual(res["n"], 200)
        self.assertIsNone(tm.light_check(bars[:10], plan))        # not enough bars: no judgement

    def test_tm_verdict_no_bars_never_blocks(self):
        verdict, margin = self.eng().tm_verdict(self.sig(), D(10), NOW)
        self.assertEqual((verdict, margin), ("ok", D(10)))

class ResetClearsDailyLimitTests(unittest.TestCase):
    """Step 29 fix: a same-day balance reset must clear today_pnl and the daily loss limit.
    Before the fix B stayed blocked until midnight after a reset (15 Dec 2026)."""

    def test_reset_same_day_clears_today_pnl_and_limit(self):
        import os, tempfile
        from app import broker as bk, engine as en
        with tempfile.TemporaryDirectory() as d:
            b = bk.Broker(os.path.join(d, "trades.db"))
            now = tl.pkt_day_start(tl.pkt_day(NOW)) + 12 * 3_600_000   # midday PKT, so the loss is today
            t = dict(account="B", symbol="TAIKOUSDT", closed=now - 3_600_000, net=D("-0.58"), opened=now - 7_200_000)
            t.update({k: None for k in bk.MONEY if k not in t})
            b.save(t); b.all.append(t)
            before = b.summary("B", now)
            self.assertEqual(before["today_pnl"], D("-0.58"))
            state = {**before, "losses_in_row": b.losses_in_row("B", "TAIKOUSDT", now)}
            self.assertEqual(en.block_reason("B", state, "BTCUSDT", D(2), 1.0, False, 0.0001), "daily loss limit")
            self.assertIsNone(b.reset_balances(now))
            after = b.summary("B", now + 1000)
            self.assertEqual(after["balance"], D(10))
            self.assertEqual(after["today_pnl"], D(0))
            self.assertEqual(b.losses_in_row("B", "TAIKOUSDT", now + 1000), 0)
            state = {**after, "losses_in_row": 0}
            self.assertIsNone(en.block_reason("B", state, "BTCUSDT", D(2), 1.0, False, 0.0001))
            self.assertEqual(len(b.all), 1)   # history kept


if __name__ == "__main__":
    unittest.main()
