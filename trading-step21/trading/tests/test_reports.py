import os, tempfile, unittest
from decimal import Decimal as D
from app import reports as rp, tradelog as tl
from tests.helpers import T0
from tests.test_tradelog import trade

HOUR, MIN, DAY = 3_600_000, 60_000, 86_400_000
D1 = tl.pkt_day(T0)                       # Thursday 1 January 2026, Pakistan time
START = tl.pkt_day_start(D1)              # its first millisecond: 31 Dec 2025 19:00 UTC

def t(id, net, at, account="A", symbol="BTCUSDT", **k):
    """A finished trade that closed at START + `at` and made exactly `net` USDT."""
    return trade(id=id, account=account, symbol=symbol, net=D(str(net)), closed=START + at, opened=START + at - 5 * MIN, **k)

class PeriodTests(unittest.TestCase):
    def test_week_starts_on_monday(self):
        self.assertEqual(tl.day_text(rp.week_start(D1)), "2025-12-29")            # 1 Jan 2026 is a Thursday
        for d in range(D1 - 6, D1 + 14):
            self.assertEqual((rp.week_start(d) + 3) % 7, 0)                        # day 0 (1 Jan 1970) was a Thursday, so Monday is (day + 3) % 7 == 0
            self.assertTrue(0 <= d - rp.week_start(d) <= 6)

    def test_daily_period_is_a_pakistan_day(self):
        key, label, a, b = rp.period("daily", D1)
        self.assertEqual((key, label, b - a), ("2026-01-01", "01 Jan 2026", DAY))
        self.assertEqual(a, T0 - 5 * HOUR)                                         # 00:00 PKT = 19:00 UTC the evening before

    def test_weekly_period_is_monday_to_sunday(self):
        key, label, a, b = rp.period("weekly", D1)
        self.assertEqual((key, label, b - a), ("2025-12-29", "Week 29 Dec 2025 to 04 Jan 2026", 7 * DAY))
        self.assertEqual(rp.period("weekly", D1 - 3)[0], "2025-12-29"); self.assertEqual(rp.period("weekly", D1 + 4)[0], "2026-01-05")

class BuildTests(unittest.TestCase):
    def setUp(self):
        self.trades = [
            t(1, 6, 1 * HOUR, symbol="ETHUSDT"), t(2, -2, 2 * HOUR, symbol="ETHUSDT"), t(3, 3, 3 * HOUR), t(4, -4, 4 * HOUR, symbol="SOLUSDT", kind="PRACTICE"),
            t(5, 1, 25 * HOUR, symbol="BTCUSDT"),                                  # the next day
            t(6, 10, -2 * HOUR, symbol="BTCUSDT"),                                 # the evening before: only changes the starting balance
            t(7, -1, 1 * HOUR, account="B"),
        ]
        self.rows = tl.closed_rows(self.trades, "A")

    def daily(self, shadows=()): return rp.build(self.rows, list(shadows), "A", "daily", D1, START + 30 * HOUR)

    def test_numbers_of_one_day(self):
        r = self.daily()
        self.assertEqual((r["period"], r["account"], r["final"]), ("2026-01-01", "A", True))
        a = r["all"]
        self.assertEqual((a["n"], a["wins"], a["losses"]), (4, 2, 2)); self.assertAlmostEqual(a["net"], 3.0)
        self.assertAlmostEqual(a["pf"], 9 / 6); self.assertAlmostEqual(a["win_rate"], 0.5)
        self.assertAlmostEqual(r["balance_start"], 1010.0); self.assertAlmostEqual(r["balance_end"], 1013.0)    # 1000 + the +10 of the evening before
        self.assertAlmostEqual(a["max_dd"], 4.0)                                                               # equity 6, 4, 7, 3
        self.assertEqual((r["strong"]["n"], r["practice"]["n"]), (3, 1))

    def test_accounts_stay_separate(self):
        b = rp.build(tl.closed_rows(self.trades, "B"), [], "B", "daily", D1, START + 30 * HOUR)
        self.assertEqual((b["all"]["n"], b["balance_start"]), (1, 10.0)); self.assertAlmostEqual(b["balance_end"], 9.0)

    def test_best_and_worst_coin(self):
        r = self.daily()
        self.assertEqual((r["best_coin"]["key"], r["best_coin"]["net"]), ("ETHUSDT", 4.0))
        self.assertEqual((r["worst_coin"]["key"], r["worst_coin"]["net"]), ("SOLUSDT", -4.0))
        self.assertEqual([c["key"] for c in r["by_coin"]], ["ETHUSDT", "BTCUSDT", "SOLUSDT"])

    def test_no_best_coin_when_nothing_won_and_no_worst_when_nothing_lost(self):
        r = rp.build(tl.closed_rows([t(1, -1, HOUR), t(2, -2, 2 * HOUR)]), [], "A", "daily", D1)
        self.assertIsNone(r["best_coin"]); self.assertEqual(r["worst_coin"]["key"], "BTCUSDT")
        r = rp.build(tl.closed_rows([t(1, 1, HOUR)]), [], "A", "daily", D1)
        self.assertIsNone(r["worst_coin"])

    def test_daily_loss_limit_flag(self):
        self.assertFalse(self.daily()["limit_hit"])
        r = rp.build(tl.closed_rows([t(1, -50, HOUR)]), [], "A", "daily", D1)
        self.assertTrue(r["limit_hit"]); self.assertEqual(r["daily_limit"], 30.0)      # step 21: 3% of the 1000 USDT start-of-day balance
        self.assertFalse(rp.build(tl.closed_rows([t(1, -50, HOUR)]), [], "A", "weekly", D1)["limit_hit"])
        self.assertTrue(rp.build(tl.closed_rows([t(1, -2, HOUR, account="B")], "B"), [], "B", "daily", D1)["limit_hit"])      # B's limit is 3% of 10 = 0.3 USDT

    def test_weekly_report_covers_seven_days_and_sums_them(self):
        r = rp.build(self.rows, [], "A", "weekly", D1, START + 30 * HOUR)
        self.assertEqual((r["period"], len(r["days"])), ("2025-12-29", 7))
        self.assertAlmostEqual(sum(d["net"] for d in r["days"]), r["all"]["net"])
        self.assertEqual({d["day"]: d["n"] for d in r["days"] if d["n"]}, {"2025-12-31": 1, "2026-01-01": 4, "2026-01-02": 1})
        self.assertAlmostEqual(r["all"]["net"], 14.0)

    def test_a_period_with_no_trades(self):
        r = rp.build(self.rows, [], "A", "daily", D1 + 5)
        self.assertEqual(r["all"]["n"], 0); self.assertIsNone(r["best_coin"]); self.assertEqual(r["lessons"], ["No closed trades in this period."])
        self.assertAlmostEqual(r["balance_start"], r["balance_end"])

    def test_exits_by_strategy_and_mistakes(self):
        trades = [t(1, -1, HOUR, reason="stop", exit="99", atr=3.0), t(2, -1, 2 * HOUR, reason="stop", exit="99", atr=3.0, strategy="S3"), t(3, 2, 3 * HOUR, reason="target")]
        r = rp.build(tl.closed_rows(trades), [], "A", "daily", D1)
        self.assertEqual({x["key"]: x["n"] for x in r["exits"]}, {"Stop loss hit": 2, "Take profit hit": 1})
        self.assertEqual({x["key"]: x["n"] for x in r["by_strategy"]}, {"S1": 2, "S3": 1})
        m = {x["tag"]: x for x in r["mistakes"]}
        self.assertEqual((m["stop_in_noise"]["n_loss"], m["stop_in_noise"]["n_win"]), (2, 0))
        self.assertTrue(any("Stop inside normal noise" in x and "2 of 2 losing trades" in x for x in r["lessons"]))

    def test_lessons_need_two_losses_and_a_tag_more_common_among_losers(self):
        row = lambda result, tags: {"result": result, "tags": tags}
        tag = ["stop_in_noise"]
        self.assertTrue(rp.lessons([row("loss", tag), row("win", [])])[0].startswith("No mistake stood out"))                  # only one loser has it
        self.assertTrue(rp.lessons([row("loss", tag), row("loss", tag), row("win", [])])[0].startswith("Stop inside normal noise"))
        self.assertTrue(rp.lessons([row("loss", tag), row("loss", tag), row("win", tag)])[0].startswith("No mistake stood out"))   # winners have it just as often
        self.assertEqual(rp.lessons([row("win", [])]), ["No losing trade in this period."])
        self.assertIn("and no winning trade had it", rp.lessons([row("loss", tag), row("loss", tag)])[0])

    def test_shadow_results_only_in_the_period_and_by_kind(self):
        sh = lambda kind, r, at: {"kind": kind, "r": r, "closed": START + at}
        r = self.daily([sh("STRONG", 1.5, HOUR), sh("STRONG", -1.0, 2 * HOUR), sh("PRACTICE", 2.0, 3 * HOUR), sh("STRONG", 9, 30 * HOUR), {"kind": "STRONG", "r": None, "closed": None}])
        self.assertEqual((r["shadow"]["STRONG"]["n"], r["shadow"]["STRONG"]["wins"]), (2, 1))
        self.assertAlmostEqual(r["shadow"]["STRONG"]["avg_r"], 0.25)
        self.assertEqual(r["shadow"]["PRACTICE"]["n"], 1)

    def test_live_report_is_not_final(self):
        r = rp.live(self.rows, [], "A", "daily", START + 2 * HOUR)
        self.assertFalse(r["final"]); self.assertEqual(r["period"], "2026-01-01")

class DueTests(unittest.TestCase):
    def test_a_day_is_due_five_minutes_after_midnight(self):
        end = START + DAY
        self.assertEqual(rp.due(end + 4 * MIN, D1, {}), [])
        self.assertEqual(rp.due(end + 5 * MIN, D1, {}), [("daily", "2026-01-01", D1)])

    def test_stored_reports_are_not_made_again_and_nothing_before_the_first_trade(self):
        now = START + 3 * DAY + 10 * MIN
        got = [(k, key) for k, key, _ in rp.due(now, D1 + 1, {"daily": {"2026-01-02"}})]
        self.assertEqual(got, [("daily", "2026-01-03")])           # 2 Jan stored; 1 Jan is before the first trade; 3 Jan is over; 4 Jan is today

    def test_the_week_is_due_after_sunday_midnight_plus_five_minutes(self):
        mon = rp.week_start(D1)
        end = tl.pkt_day_start(mon + 7)
        got = lambda now: [(k, key) for k, key, _ in rp.due(now, D1, {"daily": {tl.day_text(d) for d in range(D1, D1 + 30)}}) if k == "weekly"]
        self.assertEqual(got(end + 4 * MIN), []); self.assertEqual(got(end + 5 * MIN), [("weekly", "2025-12-29")])

    def test_only_the_last_31_days_are_filled_in(self):
        now = START + 100 * DAY + HOUR
        days = [key for k, key, _ in rp.due(now, D1, {}) if k == "daily"]
        self.assertEqual(len(days), rp.BACK_DAYS)

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = rp.Store(os.path.join(tempfile.mkdtemp(), "r.db"))

    def test_generate_writes_once_for_both_accounts(self):
        trades = [t(1, 5, HOUR), t(2, -1, 2 * HOUR, account="B")]
        now = START + DAY + 6 * MIN
        made = rp.generate(self.store, trades, [], now)
        self.assertEqual(sorted((k, a) for k, a, _ in made), [("daily", "A"), ("daily", "B")])
        self.assertEqual(rp.generate(self.store, trades, [], now + 120_000), [])                # nothing twice
        self.assertEqual(self.store.listing("daily", "A"), [{"period": "2026-01-01", "label": "01 Jan 2026", "created": now, "n": 1, "net": 5.0}])
        self.assertEqual(self.store.get("daily", "B", "2026-01-01")["all"]["n"], 1)
        self.assertIsNone(self.store.get("daily", "A", "2026-01-02"))

    def test_a_report_is_kept_as_it_was(self):
        trades = [t(1, 5, HOUR)]
        rp.generate(self.store, trades, [], START + DAY + 6 * MIN)
        trades.append(t(2, 100, 2 * HOUR))                                                      # a later change to history changes nothing stored
        rp.generate(self.store, trades, [], START + DAY + 7 * MIN)
        self.assertEqual(self.store.get("daily", "A", "2026-01-01")["all"]["n"], 1)

    def test_missed_reports_are_written_after_a_restart(self):
        trades = [t(1, 5, HOUR)]
        made = rp.generate(self.store, trades, [], START + 4 * DAY + HOUR)
        self.assertEqual([m[2] for m in made if m[0] == "daily"], ["01 Jan 2026", "02 Jan 2026", "03 Jan 2026", "04 Jan 2026"])
        self.assertEqual(self.store.get("daily", "A", "2026-01-03")["all"]["n"], 0)

    def test_no_trades_no_reports(self):
        self.assertEqual(rp.generate(self.store, [], [], START + 5 * DAY), [])

    def test_unsettled_funding_of_a_fresh_trade_holds_the_report_back_for_a_while(self):
        late = t(1, 5, DAY - 2 * MIN, settled=False)                                            # closed at 23:58 PKT, funding not added yet
        self.assertEqual(rp.generate(self.store, [late], [], START + DAY + 6 * MIN), [])
        self.assertTrue(rp.generate(self.store, [late], [], START + DAY + 15 * MIN))            # after 10 minutes it is written anyway

    def test_listing_is_newest_first(self):
        rp.generate(self.store, [t(1, 5, HOUR)], [], START + 3 * DAY + HOUR)
        self.assertEqual([x["period"] for x in self.store.listing("daily", "A")], ["2026-01-03", "2026-01-02", "2026-01-01"])

if __name__ == "__main__":
    unittest.main()
