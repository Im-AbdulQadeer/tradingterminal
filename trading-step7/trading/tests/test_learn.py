import random, unittest
from app import learn, mistakes

DAY = 86_400_000
T0 = 1_767_225_600_000

def trade(i=0, net=1.0, r=None, strategy="S1", tf="5m", cond="trend", group="major", score=70, reason=None, t=None, length=3600_000, **k):
    t = T0 + i * 3_600_000 if t is None else t
    row = {"symbol": "XUSDT", "group": group, "side": "long", "strategy": strategy, "tf": tf, "cond": cond, "score": score, "signal_t": t,
           "exit_t": t + length, "net": net, "r": net if r is None else r, "reason": reason or ("target" if net > 0 else "stop"), "duration_s": length / 1000,
           "pf": [0.5] * 7, "rr_net": 2.0, "hour": (t // 3_600_000) % 24, "atr_pct": 0.5, "tags": [], "feat": {}}
    row.update(k)
    return row

class StatsTests(unittest.TestCase):
    def test_numbers_by_hand(self):
        s = learn.stats([trade(0, 3.0), trade(1, -1.0), trade(2, -1.0), trade(3, 2.0)])
        self.assertEqual((s["n"], s["wins"]), (4, 2)); self.assertAlmostEqual(s["win_rate"], 0.5)
        self.assertAlmostEqual(s["pf"], 5 / 2); self.assertAlmostEqual(s["net"], 3.0); self.assertAlmostEqual(s["avg_r"], 0.75)
        self.assertAlmostEqual(s["max_dd"], 2.0)                                   # 3 -> 1 after two losses
        self.assertAlmostEqual(s["max_dd_pct"], 2.0 / 1003.0 * 100)

    def test_no_loss_gives_no_profit_factor_and_empty_is_safe(self):
        self.assertIsNone(learn.stats([trade(0, 1.0)])["pf"])
        e = learn.stats([]); self.assertEqual(e["n"], 0); self.assertIsNone(e["win_rate"])

    def test_drawdown_follows_the_order_trades_ended(self):
        a = trade(0, 5.0, length=10_000_000); b = trade(1, -4.0, length=1_000_000)       # b ends first
        self.assertAlmostEqual(learn.stats([a, b])["max_dd"], 4.0)

class SplitTests(unittest.TestCase):
    def test_time_split_with_purging(self):
        c1, c2 = T0 + 100 * 3_600_000, T0 + 200 * 3_600_000
        rows = [trade(50), trade(99, length=5 * 3_600_000), trade(120), trade(199, length=5 * 3_600_000), trade(250)]
        train, valid, test = learn.split(rows, c1, c2)
        self.assertEqual([t["signal_t"] for t in train], [rows[0]["signal_t"]])          # the trade that ends after the cut is dropped, not leaked
        self.assertEqual([t["signal_t"] for t in valid], [rows[2]["signal_t"]])
        self.assertEqual([t["signal_t"] for t in test], [rows[4]["signal_t"]])

    def test_cuts_are_sixty_and_eighty_percent(self):
        self.assertEqual(learn.cuts(0, 1000), (600, 800))

def make_period(n_train, n_valid, n_test, win_train, win_valid, **k):
    """Trades laid out so the first 60% / next 20% / last 20% of a 100 hour window hold the given counts."""
    rows = []
    for i in range(n_train): rows.append(trade(i % 55, (2.0 if i % 10 < win_train else -1.0), length=60_000, **k))
    for i in range(n_valid): rows.append(trade(61 + i % 18, (2.0 if i % 10 < win_valid else -1.0), length=60_000, **k))
    for i in range(n_test): rows.append(trade(81 + i % 18, (2.0 if i % 2 else -1.0), length=60_000, **k))
    return rows

class DecideTests(unittest.TestCase):
    c1, c2 = T0 + 60 * 3_600_000, T0 + 80 * 3_600_000

    def verdict(self, rows):
        return {g["key"]: g for g in learn.decide(rows, self.c1, self.c2)["groups"]}

    def test_good_group_is_approved(self):
        v = self.verdict(make_period(40, 15, 10, 6, 6))
        self.assertEqual(v["S1|5m|trend|major"]["status"], "approved")
        self.assertIsNotNone(v["S1|5m|trend|major"]["test"])

    def test_losing_group_is_rejected(self):
        v = self.verdict(make_period(40, 15, 10, 3, 6))
        self.assertEqual(v["S1|5m|trend|major"]["status"], "rejected"); self.assertIn("training", v["S1|5m|trend|major"]["why"])

    def test_good_on_training_but_not_on_newer_data_is_rejected(self):
        v = self.verdict(make_period(40, 15, 10, 6, 2))
        self.assertEqual(v["S1|5m|trend|major"]["status"], "rejected"); self.assertIn("newer", v["S1|5m|trend|major"]["why"])

    def test_too_few_trades_is_not_approved(self):
        self.assertEqual(self.verdict(make_period(20, 15, 5, 8, 8))["S1|5m|trend|major"]["status"], "too few")
        self.assertEqual(self.verdict(make_period(40, 5, 5, 8, 8))["S1|5m|trend|major"]["status"], "too few")

    def test_final_test_never_decides_approval(self):
        a = learn.decide(make_period(40, 15, 10, 6, 6), self.c1, self.c2)["approved"]
        rows = make_period(40, 15, 10, 6, 6)
        for t in rows:
            if t["signal_t"] >= self.c2: t["net"], t["r"] = -9.0, -9.0                 # make the final period terrible
        self.assertEqual(learn.decide(rows, self.c1, self.c2)["approved"], a)

    def test_low_scores_do_not_count(self):
        v = self.verdict(make_period(40, 15, 10, 6, 6, score=57))
        self.assertEqual(v, {})

    def test_groups_are_judged_separately(self):
        rows = make_period(40, 15, 10, 6, 6) + make_period(40, 15, 10, 2, 2, strategy="S2")
        v = self.verdict(rows)
        self.assertEqual((v["S1|5m|trend|major"]["status"], v["S2|5m|trend|major"]["status"]), ("approved", "rejected"))

class ConsiderTests(unittest.TestCase):
    c1, c2 = T0 + 60 * 3_600_000, T0 + 80 * 3_600_000

    def rows(self, wins):
        return [trade(81 + i % 18, 2.0 if i % 10 < wins else -1.0, length=60_000) for i in range(40)]

    def test_first_version_needs_a_positive_final_test(self):
        ok, note, cs, _ = learn.consider({"approved": ["S1|5m|trend|major"]}, None, self.rows(6), self.c1, self.c2)
        self.assertTrue(ok); self.assertEqual(cs["n"], 40)
        self.assertFalse(learn.consider({"approved": ["S1|5m|trend|major"]}, None, self.rows(2), self.c1, self.c2)[0])

    def test_nothing_approved_or_too_few_test_trades(self):
        self.assertFalse(learn.consider({"approved": []}, None, self.rows(6), self.c1, self.c2)[0])
        self.assertFalse(learn.consider({"approved": ["S1|5m|trend|major"]}, None, self.rows(6)[:10], self.c1, self.c2)[0])

    def test_new_version_must_beat_the_active_one_on_the_same_trades(self):
        rows = self.rows(6) + [trade(81 + i % 18, 0.5, strategy="S2", length=60_000) for i in range(40)]
        better = {"approved": ["S1|5m|trend|major"]}
        worse_old = {"approved": ["S2|5m|trend|major"]}
        self.assertTrue(learn.consider(better, worse_old, rows, self.c1, self.c2)[0])
        ok, note, _, _ = learn.consider(worse_old, better, rows, self.c1, self.c2)
        self.assertFalse(ok); self.assertIn("Not better", note)

class ModelTests(unittest.TestCase):
    def data(self, n, seed):
        r = random.Random(seed); rows = []
        for i in range(n):
            q = r.random()
            win = r.random() < 0.2 + 0.6 * q                    # the first score part really matters
            rows.append(trade(i, 2.0 if win else -1.0, pf=[q, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]))
        return rows

    def test_model_learns_a_real_signal_and_is_accurate_on_unseen_data(self):
        train, test = self.data(1500, 1), self.data(700, 2)
        m = learn.fit(train, epochs=150)
        ev = learn.evaluate(m, test)
        self.assertLess(ev["brier"], ev["brier_base"])
        self.assertTrue(ev["reliable"], ev)
        hi = learn.predict(m, trade(0, pf=[0.95, .5, .5, .5, .5, .5, .5])); lo = learn.predict(m, trade(0, pf=[0.05, .5, .5, .5, .5, .5, .5]))
        self.assertGreater(hi, lo + 0.3)

    def test_too_few_test_samples_hides_the_win_chance(self):
        m = learn.fit(self.data(600, 3), epochs=60)
        ev = learn.evaluate(m, self.data(100, 4))
        self.assertFalse(ev["reliable"]); self.assertIn("500", ev["why"])
        self.assertIsNone(learn.win_chance({"model": m, "eval": ev}, trade(0)))
        self.assertIsNotNone(learn.win_chance({"model": m, "eval": dict(ev, reliable=True)}, trade(0)))

    def test_pure_noise_is_not_called_reliable_when_it_is_wrong(self):
        r = random.Random(9)
        noise = [trade(i, 2.0 if r.random() < 0.3 else -1.0) for i in range(800)]
        m = learn.fit(noise[:400], epochs=40)
        flipped = [dict(t, reason="stop" if t["reason"] == "target" else "target") for t in noise[400:]]
        self.assertFalse(learn.evaluate(m, flipped)["reliable"])

class OtherTests(unittest.TestCase):
    def test_coin_groups_by_volume(self):
        v = {f"C{i}USDT": 1000 - i for i in range(40)}
        g = learn.coin_groups(v)
        self.assertEqual((g["C0USDT"], g["C9USDT"], g["C10USDT"], g["C29USDT"], g["C30USDT"]), ("major", "major", "large", "large", "other"))

    def test_bands_and_part_lift(self):
        rows = [trade(i, 1.0, score=s) for i, s in enumerate((56, 61, 72, 80, 90))]
        b = {x["band"]: x["n"] for x in learn.bands(rows)}
        self.assertEqual(b, {"55 to 59": 1, "60 to 69": 1, "70 to 74": 1, "75 and up": 2})
        hi = [trade(i, 2.0, pf=[1.0] * 7) for i in range(5)]; lo = [trade(10 + i, -1.0, pf=[0.0] * 7) for i in range(5)]
        lift = learn.parts_lift(hi + lo)
        self.assertEqual(len(lift), 5); self.assertAlmostEqual(lift[0]["lift_r"], 3.0)

    def test_readiness_needs_every_condition(self):
        now = T0 + 60 * DAY
        strong = [{"net": 1.0, "opened": T0 + i * 3_600_000, "closed": T0 + i * 3_600_000 + 1000, "kind": "STRONG"} for i in range(400)]
        for i in range(0, 400, 4): strong[i]["net"] = -1.0
        r = learn.readiness(strong, now)
        self.assertEqual(r["status"], "TRAINED"); self.assertTrue(all(c["ok"] for c in r["checks"]))
        self.assertEqual(learn.readiness(strong[:100], now)["status"], "LEARNING")                     # 100 trades only
        self.assertEqual(learn.readiness(strong, T0 + 10 * DAY)["status"], "LEARNING")                 # only 10 days
        practice = [dict(t, kind="PRACTICE") for t in strong]
        self.assertEqual(learn.readiness(practice, now)["status"], "LEARNING")                         # counted on STRONG only
        losing = [dict(t, net=-1.0 if i % 2 else 0.5) for i, t in enumerate(strong)]
        self.assertEqual(learn.readiness(losing, now)["status"], "LEARNING")                           # not profitable

    def test_readiness_drawdown_limit(self):
        now = T0 + 60 * DAY
        rows = [{"net": -31.0, "opened": T0, "closed": T0 + 1000 * i, "kind": "STRONG"} for i in range(1, 6)] + \
               [{"net": 3.0, "opened": T0, "closed": T0 + 10_000_000 + i, "kind": "STRONG"} for i in range(300)]
        r = learn.readiness(rows, now)
        self.assertFalse(next(c for c in r["checks"] if c["name"].startswith("Maximum drawdown"))["ok"])     # 155 USDT lost in a row = more than 15% of 1000

class MistakeTests(unittest.TestCase):
    def test_tags(self):
        t = trade(0, -1.0, reason="stop", strategy="S2", mfe=0.1, feat={"late_atr": 2.0, "range_atr": 3.5, "trend1h": -1, "recovered": True,
                                                                           "vol_ratio": 0.6, "blocked": True, "cost_r": 0.4, "risk_atr": 0.3})
        self.assertEqual(set(mistakes.tag(t)), {"late_entry", "chased_candle", "against_trend", "stop_in_noise", "weak_volume", "false_breakout", "target_blocked", "fees_too_large"})
        self.assertEqual(mistakes.tag(trade(0, 1.0, feat={"late_atr": 0.5, "range_atr": 1.0, "trend1h": 1, "vol_ratio": 2.0, "cost_r": 0.1, "risk_atr": 1.5})), [])
        self.assertEqual(mistakes.tag(trade(0, 1.0)), [])                                           # missing facts never invent a mistake

    def test_lessons_compare_with_and_without(self):
        rows = [trade(i, -1.0, tags=["weak_volume"]) for i in range(30)] + [trade(100 + i, 1.0, tags=[]) for i in range(30)]
        les = mistakes.lessons(rows)
        self.assertEqual(les[0]["tag"], "weak_volume"); self.assertAlmostEqual(les[0]["worse_by"], 2.0); self.assertEqual(les[0]["n"], 30)
        self.assertEqual(mistakes.lessons(rows[:10] + rows[30:]), [])                              # under 20 trades with the tag: not listed

if __name__ == "__main__":
    unittest.main()
