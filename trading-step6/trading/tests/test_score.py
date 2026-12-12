import unittest
from app import score as sc, strategies as st
from tests.facts_helpers import F, candle, ctx, mirror_ctx

def zone(low, high, side="support"): return {"low": low, "high": high, "side": side, "touches": 3, "strength": 3}

def rich():
    """A long S1 setup where every item of the score is true."""
    f1 = F(tf=60, close=105, ema200=100, trend="up")
    f4 = F(tf=240, trend="up")
    f15 = F(close=100, ema20=100.5, ema50=99.5, swing_lows=[98.0], swing_highs=[105.0, 106.0], adx=30.0, macd_hist=0.3, zones=[zone(99.5, 100.5, "inside")],
            levels=[{"kind": "prev_day_low", "price": 100.1}], golden={"dir": "bull", "low": 99.4, "high": 100.4, "in_zone": True, "retrace": 0.55},
            sweeps=[{"dir": "bull", "level": 99.0, "wick": 98.5, "ago": 4}], event={"type": "BOS", "dir": "up", "ago": 3, "level": 99.5},
            fvgs=[{"dir": "bull", "low": 99.8, "high": 100.4, "state": "touched", "ago": 3}],
            shapes=[{"key": "bull_flag", "name": "Bull Flag", "dir": "bull", "role": "continuation", "entry": 100.0, "stop": 98.0, "target": 106.0,
                     "rr": 3.0, "vol_ok": True, "low": 97.0, "high": 101.0, "at_zone": None, "ago": 1}])
    f5 = F(tf=5, close=100.2, atr=0.3, vol_ratio=2.0, rsi=55.0, candles=[candle()])
    return ctx(f1=f1, f4=f4, f15=f15, f5=f5)

EX = {"oi": {"oi_change": 0.01, "price_change": 0.005}, "funding": 0.0001, "book": {"bid": 600.0, "ask": 400.0},
      "news": {"bad": False, "good": True}, "macro": None, "spread": 0.0002}

def mirror_extras(x):
    return {"oi": {"oi_change": 0.01, "price_change": -0.005}, "funding": -0.0001, "book": {"bid": 400.0, "ask": 600.0},
            "news": x["news"], "macro": None, "spread": x["spread"]}

def points(res): return {p["key"]: p["points"] for p in res["parts"]}

class ScoreTests(unittest.TestCase):
    def test_a_perfect_long_setup_scores_100_with_every_part_full(self):
        c = rich(); cand = st.s1(c, 1)
        res = sc.score(c, cand, EX, 1)
        self.assertEqual(res["total"], 100)
        self.assertEqual(points(res), {"trend": 20, "levels": 20, "ict": 15, "volume": 15, "patterns": 10, "momentum": 10, "news": 10})
        self.assertTrue(all(x["ok"] for x in res["checklist"]), res["checklist"])
        self.assertEqual(len(res["checklist"]), 7)

    def test_the_part_maximums_are_the_brief_rubric(self):
        res = sc.score(rich(), None, {}, 1)
        self.assertEqual({p["key"]: p["max"] for p in res["parts"]}, {"trend": 20, "levels": 20, "ict": 15, "volume": 15, "patterns": 10, "momentum": 10, "news": 10})
        self.assertEqual(sum(p["max"] for p in res["parts"]), 100)

    def test_the_short_score_is_the_exact_mirror_of_the_long_score(self):
        c = rich(); m = mirror_ctx(c)
        long_cand, short_cand = st.s1(c, 1), st.s1(m, -1)
        self.assertIsNotNone(short_cand)
        a, b = sc.score(c, long_cand, EX, 1), sc.score(m, short_cand, mirror_extras(EX), -1)
        self.assertEqual(b["total"], 100); self.assertEqual(points(a), points(b))
        self.assertEqual([x["ok"] for x in a["checklist"]], [x["ok"] for x in b["checklist"]])

    def test_every_single_item_matters(self):
        cand = st.s1(rich(), 1)
        base = sc.score(rich(), cand, EX, 1)
        for label, edit, lost in [
            ("1h trend", lambda c: c["f"]["1h"].update(trend=None), 10), ("4h trend", lambda c: c["f"]["4h"].update(trend="down"), 6),
            ("ema200", lambda c: c["f"]["1h"].update(ema200=110.0), 4), ("sweep", lambda c: c["f"]["15m"].update(sweeps=[]), 5),
            ("golden", lambda c: c["f"]["15m"].update(golden=None), 3), ("shift", lambda c: c["f"]["15m"].update(event=None), 2),
            ("trigger volume", lambda c: c["f"]["5m"].update(vol_ratio=1.0), 7), ("rsi", lambda c: c["f"]["5m"].update(rsi=75.0), 3),
            ("adx", lambda c: c["f"]["15m"].update(adx=15.0), 3), ("prev level", lambda c: c["f"]["15m"].update(levels=[]), 4),
            ("chart pattern", lambda c: c["f"]["15m"].update(shapes=[]), 4)]:
            c = rich(); edit(c)
            self.assertEqual(base["total"] - sc.score(c, cand, EX, 1)["total"], lost, label)

    def test_unavailable_data_gives_no_points_and_is_said_so(self):
        c = rich(); res = sc.score(c, st.s1(c, 1), {}, 1)
        self.assertEqual(points(res)["news"], 2)                                        # only Bitcoin alignment is known
        self.assertEqual(points(res)["volume"], 7)                                      # only the candle volume is known
        labels = " ".join(i["label"] for p in res["parts"] for i in p["items"])
        self.assertIn("(unavailable)", labels); self.assertIn("news unavailable", labels)

    def test_bad_news_and_crowded_funding_cost_points(self):
        c = rich(); cand = st.s1(c, 1)
        bad = sc.score(c, cand, dict(EX, news={"bad": True, "good": False}, funding=0.002), 1)
        self.assertEqual(points(bad)["news"], 2); self.assertEqual(points(bad)["volume"], 13)
        self.assertFalse(bad["checklist"][6]["ok"])                                    # spread and funding

    def test_a_scheduled_release_fails_the_checklist_but_not_the_score(self):
        c = rich(); cand = st.s1(c, 1)
        r = sc.score(c, cand, dict(EX, macro={"name": "x"}), 1)
        self.assertEqual(r["total"], 100); self.assertFalse(r["checklist"][5]["ok"])

    def test_a_coin_with_no_setup_can_still_be_scored_on_both_sides(self):
        c = rich()
        up, down = sc.score(c, None, EX, 1), sc.score(c, None, EX, -1)
        self.assertGreater(up["total"], down["total"])
        self.assertFalse(up["checklist"][2]["ok"])                                      # no trigger candle without a setup

    def test_range_market_gives_the_trend_points_at_the_range_edge(self):
        c = ctx(f1=F(tf=60, trend=None, close=100, ema200=None), f4=F(tf=240), f15=F(zones=[zone(99.5, 100.5, "inside")]), f5=F(tf=5), cond="range")
        self.assertEqual(points(sc.score(c, None, {}, 1))["trend"], 20)
        c["cond"] = "trend"
        self.assertEqual(points(sc.score(c, None, {}, 1))["trend"], 0)

    def test_order_book_against_the_trade_loses_its_points(self):
        c = rich(); cand = st.s1(c, 1)
        r = sc.score(c, cand, dict(EX, book={"bid": 300.0, "ask": 700.0}), 1)
        self.assertEqual(points(r)["volume"], 13)

class ClassTests(unittest.TestCase):
    def cand(self, **k): return {"rr_net": 2.0, "triggered": True, "practice_only": False, **k}

    def test_kinds(self):
        self.assertEqual(sc.classify(80, self.cand()), "STRONG")
        self.assertEqual(sc.classify(75, self.cand()), "STRONG")
        self.assertEqual(sc.classify(74, self.cand()), "PRACTICE")
        self.assertEqual(sc.classify(60, self.cand()), "PRACTICE")
        self.assertIsNone(sc.classify(59, self.cand()))
        self.assertEqual(sc.classify(57, self.cand(), floor=56), "PRACTICE")          # the floor can be lowered to 55
        self.assertIsNone(sc.classify(54, self.cand(), floor=55))

    def test_not_triggered_is_forming_from_60(self):
        self.assertEqual(sc.classify(70, self.cand(triggered=False)), "FORMING")
        self.assertIsNone(sc.classify(59, self.cand(triggered=False)))
        self.assertEqual(sc.classify(90, self.cand(triggered=False)), "FORMING")       # no trigger, no trade, however high the score

    def test_fees_rule(self):
        self.assertEqual(sc.classify(90, self.cand(rr_net=1.2)), "PRACTICE")            # under 1.5R after fees: never strong
        self.assertEqual(sc.classify(90, self.cand(rr_net=0.5)), "PRACTICE")
        self.assertIsNone(sc.classify(90, self.cand(rr_net=0.49)))                      # fees eat the move: never traded
        self.assertIsNone(sc.classify(90, self.cand(rr_net=None)))
        self.assertIsNone(sc.classify(90, None))

    def test_practice_only_strategy_is_never_strong(self):
        self.assertEqual(sc.classify(95, self.cand(practice_only=True)), "PRACTICE")

    def test_words(self):
        self.assertEqual(sc.signal_word("STRONG", "long"), "BUY"); self.assertEqual(sc.signal_word("STRONG", "short"), "SELL")
        self.assertEqual(sc.signal_word("PRACTICE", "long"), "WAIT"); self.assertEqual(sc.signal_word("FORMING", "short"), "WAIT")
        self.assertEqual(sc.signal_word(None, "long"), "NO TRADE")

if __name__ == "__main__":
    unittest.main()
