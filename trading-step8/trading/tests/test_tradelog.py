import csv, io, unittest
from decimal import Decimal as D
from app import engine as e, tradelog as tl
from tests.helpers import T0

HOUR, DAY = 3_600_000, 86_400_000

def trade(side="long", entry="100", exit="101", qty="0.5", margin="10", lev=5, stop="99", target="103", reason="target", funding="0",
          opened=T0, closed=T0 + 600_000, account="A", symbol="BTCUSDT", id=1, **more):
    """A finished broker trade. net comes from the engine's own formula, like the broker saves it."""
    entry, exit_, qty, funding = D(entry), (None if exit is None else D(exit)), D(qty), D(funding)
    t = dict(id=id, account=account, symbol=symbol, side=side, entry=entry, exit=exit_, stop=D(stop), target=D(target), qty=qty, margin=D(margin),
             leverage=lev, notional=entry * qty, liquidation=D("50"), opened=opened, closed=closed, funding=funding, tick=D("0.1"),
             reason=reason, settled=True, kind="STRONG", strategy="S1", tf="15m", score=80)
    t["net"] = (-D(margin) - entry * qty * e.TAKER if reason == "liquidation" else e.net_pnl(side, entry, exit_, qty, funding)) if (exit_ is not None or reason == "liquidation") else None
    t.update(more)
    return t

class MoneyTests(unittest.TestCase):
    def test_the_brief_example_margin_10_leverage_5_price_up_1_percent(self):
        r = tl.row(trade())                    # 50 USDT position, +1%: gross +0.50, two taker fees 0.05% of about 50
        self.assertAlmostEqual(r["gross"], 0.5, places=9)
        self.assertAlmostEqual(r["fees"], 0.05025, places=9)      # (100 + 101) x 0.5 x 0.0005
        self.assertAlmostEqual(r["net"], 0.44975, places=9)
        self.assertAlmostEqual(r["roe"], 4.4975, places=9)         # on the margin
        self.assertEqual((r["result"], r["leverage"], r["margin"], r["notional"]), ("win", 5, 10.0, 50.0))

    def test_short_uses_entry_minus_exit_and_funding_is_subtracted(self):
        r = tl.row(trade(side="short", entry="100", exit="98", stop="101", funding="0.02"))
        self.assertAlmostEqual(r["gross"], 1.0, places=9)                                  # (100 - 98) x 0.5
        self.assertAlmostEqual(r["fees"], (100 + 98) * 0.5 * 0.0005, places=9)
        self.assertAlmostEqual(r["net"], 1.0 - 0.0495 - 0.02, places=9)
        self.assertAlmostEqual(r["funding"], 0.02)
        self.assertAlmostEqual(r["gross"] - r["fees"] - r["funding"], r["net"], places=9)   # the three parts always add up to the saved net

    def test_a_losing_long_and_funding_received_by_a_short(self):
        r = tl.row(trade(entry="100", exit="99", reason="stop"))
        self.assertAlmostEqual(r["gross"], -0.5, places=9)
        self.assertEqual(r["result"], "loss"); self.assertLess(r["net"], -0.5)
        s = tl.row(trade(side="short", entry="100", exit="99", stop="101", funding="-0.01"))   # negative funding paid = money received
        self.assertAlmostEqual(s["net"], 0.5 - (100 + 99) * 0.5 * 0.0005 + 0.01, places=9)

    def test_liquidation_loses_the_margin_and_pays_only_the_entry_fee(self):
        r = tl.row(trade(exit=None, reason="liquidation"))
        self.assertIsNone(r["exit"])
        self.assertAlmostEqual(r["fees"], 50 * 0.0005, places=9)
        self.assertAlmostEqual(r["net"], -10 - 0.025, places=9)
        self.assertAlmostEqual(r["gross"], -10.0, places=9)          # the whole margin
        self.assertEqual(r["reason_text"], "Liquidated")

    def test_r_is_net_over_the_risk_at_the_stop(self):
        r = tl.row(trade(entry="100", exit="101", stop="99", qty="0.5"))        # risk = 1 x 0.5 = 0.5
        self.assertAlmostEqual(r["r"], 0.44975 / 0.5, places=9)

    def test_length_and_times(self):
        r = tl.row(trade(opened=T0, closed=T0 + 90_000))
        self.assertEqual(r["duration_s"], 90)
        self.assertEqual(tl.pkt_text(T0), "2026-01-01 05:00:00")       # T0 is 00:00 UTC = 05:00 Pakistan time

    def test_open_or_unfinished_trades_are_not_rows(self):
        a = trade(); b = trade(id=2, closed=None, net=None, exit=None); c = trade(id=3, net=None)
        self.assertEqual([r["id"] for r in tl.closed_rows([a, b, c])], [1])

    def test_rows_are_newest_first_and_split_by_account(self):
        ts = [trade(id=1, closed=T0 + 1000), trade(id=2, closed=T0 + 3000), trade(id=3, closed=T0 + 2000, account="B")]
        self.assertEqual([r["id"] for r in tl.closed_rows(ts)], [2, 3, 1])
        self.assertEqual([r["id"] for r in tl.closed_rows(ts, "B")], [3])

    def test_a_trade_with_a_real_engine_open_and_close_adds_up(self):
        rules = {"tick": D("0.1"), "step": D("0.001"), "min_qty": D("0.001"), "max_qty": D("1000"), "min_notional": D("5")}
        o = e.open_trade("long", D("99.9"), D("100"), D("98"), D("104"), D("10"), 3, rules, T0)
        c = e.close_trade(o, "target", D("103.9"), D("104"), D("0.1"))
        t = dict(o, account="A", symbol="X1USDT", id=7, tick=D("0.1"), closed=T0 + 1000, net=c["net"], exit=c["exit"], reason="target")
        r = tl.row(t)
        self.assertAlmostEqual(r["gross"], float((c["exit"] - o["entry"]) * o["qty"]), places=9)
        self.assertAlmostEqual(r["net"], float(c["net"]), places=9)
        self.assertAlmostEqual(r["fees"], float((o["entry"] + c["exit"]) * o["qty"] * e.TAKER), places=9)

class TagTests(unittest.TestCase):
    def tags(self, **k): return tl.tags(trade(**k))

    def test_no_facts_no_tags_except_fees(self):
        self.assertEqual(self.tags(), [])

    def test_late_entry_needs_more_than_1_5_atr_from_the_plan(self):
        self.assertIn("late_entry", self.tags(atr=1.0, sig_entry=98.4))        # entry 100, plan 98.4: 1.6 ATR
        self.assertNotIn("late_entry", self.tags(atr=1.0, sig_entry=98.6))

    def test_checklist_gives_trend_and_volume_tags(self):
        cl = [{"label": "Higher timeframe trend is up (or a reversal is confirmed)", "ok": False}, {"label": "Volume supports the move", "ok": False}]
        self.assertEqual(sorted(self.tags(checklist=cl)), ["against_trend", "weak_volume"])
        ok = [dict(c, ok=True) for c in cl]
        self.assertEqual(self.tags(checklist=ok), [])
        self.assertEqual(self.tags(checklist=[{"label": "Volume supports the move", "ok": None}]), [])      # unknown is not a mistake

    def test_stop_inside_noise_only_when_stopped_out(self):
        self.assertIn("stop_in_noise", self.tags(reason="stop", exit="99", atr=3.0))      # risk 1 is a third of an ATR
        self.assertNotIn("stop_in_noise", self.tags(reason="target", atr=3.0))
        self.assertNotIn("stop_in_noise", self.tags(reason="stop", exit="99", atr=1.5))

    def test_false_breakout_needs_s2_or_s6_a_stop_and_a_small_best_move(self):
        base = dict(reason="stop", exit="99", strategy="S2", best=100.2, worst=99.0)      # best +0.2 of a risk of 1
        self.assertIn("false_breakout", self.tags(**base))
        self.assertNotIn("false_breakout", self.tags(**dict(base, best=100.6)))
        self.assertNotIn("false_breakout", self.tags(**dict(base, strategy="S1")))
        self.assertNotIn("false_breakout", self.tags(**{k: v for k, v in base.items() if k not in ("best", "worst")}))   # not recorded

    def test_fees_too_large_over_a_quarter_of_the_risk(self):
        self.assertIn("fees_too_large", self.tags(stop="99.9", exit="100.1", target="100.5"))   # risk 0.05, fees about 0.05
        self.assertNotIn("fees_too_large", self.tags(stop="95", target="110", exit="104"))

    def test_news_shock_only_for_a_loss(self):
        self.assertIn("news_shock", self.tags(reason="bad news", exit="99"))
        self.assertNotIn("news_shock", self.tags(reason="bad news", exit="103"))

    def test_the_mistake_column_shows_for_losses_only(self):
        loss = tl.row(trade(reason="stop", exit="99", atr=3.0))
        win = tl.row(trade(reason="target", exit="103", atr=3.0, stop="99.9"))
        self.assertIn("noise", loss["mistake"]); self.assertEqual(win["mistake"], "")

    def test_best_and_worst_move_in_risk_units(self):
        t = trade(best=100.5, worst=98.5)
        self.assertEqual(tl.excursion(t), (0.5, -1.5))
        s = trade(side="short", entry="100", exit="99", stop="101", best=98.0, worst=100.5)
        self.assertEqual(tl.excursion(s), (2.0, -0.5))
        self.assertEqual(tl.excursion(trade()), (None, None))

class StatsTests(unittest.TestCase):
    def rows(self, nets, step=1000):
        return [{"id": i, "closed": T0 + i * step, "net": n, "fees": 0.1, "funding": 0.0, "duration_s": 60.0, "r": n / 2, "result": "win" if n > 0 else "loss"} for i, n in enumerate(nets)]

    def test_numbers(self):
        s = tl.stats(self.rows([3, -1, 2, -2, -2, 4]), base=100)
        self.assertEqual((s["n"], s["wins"], s["losses"]), (6, 3, 3))
        self.assertAlmostEqual(s["win_rate"], 0.5); self.assertAlmostEqual(s["pf"], 9 / 5)
        self.assertAlmostEqual(s["net"], 4); self.assertAlmostEqual(s["fees"], 0.6)
        self.assertEqual((s["best"], s["worst"]), (4, -2))
        self.assertAlmostEqual(s["avg_r"], 4 / 6 / 2); self.assertEqual(s["avg_s"], 60)

    def test_drawdown_follows_the_order_the_trades_ended(self):
        s = tl.stats(self.rows([3, -1, 2, -2, -2, 4]), base=100)       # equity: 3, 2, 4, 2, 0, 4: peak 4 then 0
        self.assertAlmostEqual(s["max_dd"], 4)
        self.assertAlmostEqual(s["max_dd_pct"], 4 / 104 * 100)
        shuffled = list(reversed(self.rows([3, -1, 2, -2, -2, 4])))
        self.assertAlmostEqual(tl.stats(shuffled, 100)["max_dd"], 4)    # input order does not matter

    def test_no_loss_gives_no_profit_factor_and_empty_gives_none(self):
        self.assertIsNone(tl.stats(self.rows([1, 2]))["pf"])
        s = tl.stats([])
        self.assertEqual((s["n"], s["net"], s["win_rate"], s["max_dd"]), (0, 0.0, None, 0.0))

    def test_cents_do_not_drift(self):
        s = tl.stats(self.rows([0.1] * 10 + [-0.3]))
        self.assertEqual(s["net"], 0.7)

class FilterTests(unittest.TestCase):
    def setUp(self):
        now = T0 + 10 * DAY + 12 * HOUR
        self.now = now
        ts = [trade(id=1, symbol="BTCUSDT", closed=now - 1 * HOUR), trade(id=2, symbol="ETHUSDT", side="short", entry="100", exit="101", stop="102", closed=now - 2 * DAY),
              trade(id=3, symbol="SOLUSDT", kind="PRACTICE", strategy="S3", reason="stop", exit="99", closed=now - 40 * DAY, opened=now - 40 * DAY - 1000)]
        self.rows = tl.closed_rows(ts)

    def ids(self, **k): return sorted(r["id"] for r in tl.pick(self.rows, self.now, **k))

    def test_each_filter(self):
        self.assertEqual(self.ids(), [1, 2, 3])
        self.assertEqual(self.ids(coin="eth"), [2]); self.assertEqual(self.ids(coin="BTCUSDT"), [1])
        self.assertEqual(self.ids(side="short"), [2]); self.assertEqual(self.ids(result="loss"), [2, 3]); self.assertEqual(self.ids(result="win"), [1])
        self.assertEqual(self.ids(kind="PRACTICE"), [3]); self.assertEqual(self.ids(strategy="S3"), [3]); self.assertEqual(self.ids(reason="stop"), [3])

    def test_days_use_the_pakistan_day(self):
        self.assertEqual(self.ids(days=1), [1]); self.assertEqual(self.ids(days=7), [1, 2]); self.assertEqual(self.ids(days=30), [1, 2])
        self.assertEqual(self.ids(days=0), [1, 2, 3])

    def test_the_pakistan_day_starts_at_19_00_utc(self):
        self.assertEqual(tl.pkt_day_start(tl.pkt_day(T0)), T0 - 5 * HOUR)
        self.assertEqual(tl.pkt_day(T0 + 19 * HOUR - 1), tl.pkt_day(T0)); self.assertEqual(tl.pkt_day(T0 + 19 * HOUR), tl.pkt_day(T0) + 1)

class CsvTests(unittest.TestCase):
    def test_header_values_and_pkr(self):
        rows = tl.closed_rows([trade(), trade(id=2, side="short", entry="100", exit="101", stop="102", reason="stop", closed=T0 + 700_000)])
        out = list(csv.reader(io.StringIO(tl.csv_text(rows, 280))))
        self.assertEqual(out[0], tl.CSV_HEAD); self.assertEqual(len(out), 3)
        w = dict(zip(out[0], out[2]))
        self.assertEqual((w["coin"], w["side"], w["entry"], w["exit"], w["leverage"], w["margin_usdt"], w["length_seconds"]), ("BTC", "long", "100", "101", "5", "10", "600"))
        self.assertEqual((w["net_usdt"], w["net_pkr_approx"], w["result"], w["closed_by"]), ("0.44975", str(round(0.44975 * 280, 2)), "win", "Take profit hit"))
        self.assertEqual(w["closed_pkt"], "2026-01-01 05:10:00")
        self.assertTrue(all(len(r) == len(tl.CSV_HEAD) for r in out))

    def test_commas_and_formulas_cannot_break_or_run(self):
        rows = tl.closed_rows([trade()])
        rows[0]["strategy"] = "=1+1"; rows[0]["coin"] = "A,B"
        out = list(csv.reader(io.StringIO(tl.csv_text(rows, 280))))
        w = dict(zip(out[0], out[1]))
        self.assertEqual((w["strategy"], w["coin"]), ("'=1+1", "A,B"))

    def test_liquidation_has_an_empty_exit(self):
        rows = tl.closed_rows([trade(exit=None, reason="liquidation")])
        w = dict(zip(tl.CSV_HEAD, next(csv.reader(io.StringIO(tl.csv_text(rows, 280)).readlines()[1:]))))
        self.assertEqual((w["exit"], w["closed_by"]), ("", "Liquidated"))

class TagTableTests(unittest.TestCase):
    def test_counts_by_loss_and_win(self):
        rows = [{"result": "loss", "tags": ["weak_volume"]}, {"result": "loss", "tags": ["weak_volume", "late_entry"]}, {"result": "win", "tags": ["weak_volume"]}, {"result": "win", "tags": []}]
        t = {x["tag"]: x for x in tl.tag_table(rows)}
        self.assertEqual((t["weak_volume"]["n_loss"], t["weak_volume"]["n_win"]), (2, 1))
        self.assertAlmostEqual(t["weak_volume"]["loss_share"], 1.0); self.assertAlmostEqual(t["weak_volume"]["win_share"], 0.5)
        self.assertEqual(t["late_entry"]["n_loss"], 1); self.assertNotIn("against_trend", t)

if __name__ == "__main__":
    unittest.main()
