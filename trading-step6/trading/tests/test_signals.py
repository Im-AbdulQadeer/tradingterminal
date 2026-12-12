import os, tempfile, unittest
from app import signals as sg, score as sc

DAY = 86_400_000
MIDNIGHT = 1_767_225_600_000 - 5 * 3_600_000 + DAY        # 00:00 Pakistan time, 2026-01-02 (UTC 19:00 the day before)

def cand(**k):
    c = {"strategy": "S1", "name": "Trend pullback", "side": "long", "tf": "5m", "entry": 100.0, "stop": 98.0, "target": 104.0, "rr": 2.0,
         "rr_net": 1.8, "triggered": True, "trigger": "x", "need": None, "key_price": 100.0, "reason": "why", "atr": 1.0, "t": 1000, "practice_only": False}
    c.update(k); return c

RES = {"total": 80, "parts": [{"name": "Trend", "points": 20, "max": 20, "key": "trend", "items": []}], "checklist": []}
EXP = {"lo": 600, "hi": 1500, "n": 0, "source": "starting table"}

def mk(now=10_000_000, **k):
    return sg.new_signal("BTCUSDT", cand(**k), RES, "STRONG", now, EXP, 0.5)

class TimingTests(unittest.TestCase):
    def test_windows_follow_the_brief_and_shrink_when_volatile(self):
        self.assertEqual(sg.entry_window("1m", 0.0), 120); self.assertEqual(sg.entry_window("1m", 0.8), 72)
        self.assertEqual(sg.entry_window("5m", 0.0), 300); self.assertEqual(sg.entry_window("5m", 0.8), 204); self.assertEqual(sg.entry_window("5m", 1.0), 90)
        self.assertEqual(sg.entry_window("15m", 0.0), 900); self.assertEqual(sg.entry_window("15m", 0.8), 420)
        self.assertEqual(sg.entry_window("1h", 0.0), 2700); self.assertEqual(sg.entry_window("1h", 0.8), 1260)
        self.assertEqual(sg.entry_window("5m", None), 240)                              # unknown volatility: the middle
        self.assertLess(sg.entry_window("5m", 1.0), 180)                                  # wild market: shorter than the normal short end (brief 7.2 start values)
        self.assertEqual(sg.entry_window("1m", 1.0), 30)

    def test_fast_means_under_60_seconds(self):
        self.assertTrue(sg.new_signal("X", cand(tf="1m"), RES, "PRACTICE", 0, EXP, 1.0)["fast"])
        self.assertFalse(sg.new_signal("X", cand(tf="1m"), RES, "PRACTICE", 0, EXP, 0.5)["fast"])      # 90 seconds
        self.assertFalse(mk()["fast"])

    def test_the_expiry_time_is_server_time_plus_the_window_and_never_moves(self):
        s = mk(now=5_000_000)
        self.assertEqual(s["expires"], 5_000_000 + s["window_s"] * 1000)
        e0 = s["expires"]
        sg.check(s, 100.0, 5_100_000); sg.check(s, 100.0, 5_200_000)
        self.assertEqual(s["expires"], e0)

    def test_entry_zone(self):
        lo, hi = sg.entry_zone(1, 100.0, 98.0, 1.0)
        self.assertAlmostEqual(lo, 99.5); self.assertAlmostEqual(hi, 100.25)
        lo, hi = sg.entry_zone(-1, 100.0, 102.0, 1.0)                                      # the mirror
        self.assertAlmostEqual(lo, 99.75); self.assertAlmostEqual(hi, 100.5)
        lo, hi = sg.entry_zone(1, 100.0, 99.8, 1.0)                                        # a tight stop limits the zone
        self.assertAlmostEqual(lo, 99.9); self.assertAlmostEqual(hi, 100.05)

class EndingTests(unittest.TestCase):
    def test_a_signal_ends_for_exactly_the_reasons_in_the_brief(self):
        s = mk(now=0)
        self.assertIsNone(sg.check(s, 100.0, 1000))
        self.assertEqual(sg.check(s, 100.0, s["expires"])[0], "expired")
        self.assertEqual(sg.check(s, 101.0, 1000)[0], "price moved")                      # ran away above the zone
        self.assertEqual(sg.check(s, 99.0, 1000)[0], "price moved")                       # fell out of the zone
        self.assertEqual(sg.check(s, 98.0, 1000)[0], "cancelled")                         # stop touched
        self.assertEqual(sg.check(s, 100.0, 1000, setup_ok=False)[0], "cancelled")
        self.assertEqual(sg.check(s, 100.0, 1000, macro={"name": "US CPI"})[0], "cancelled")

    def test_short_side_mirror(self):
        s = mk(now=0, side="short", stop=102.0, target=96.0)
        self.assertIsNone(sg.check(s, 100.0, 1000))
        self.assertEqual(sg.check(s, 102.0, 1000)[0], "cancelled")
        self.assertEqual(sg.check(s, 99.0, 1000)[0], "price moved")
        self.assertEqual(sg.check(s, 101.0, 1000)[0], "price moved")

    def test_an_ended_signal_stays_ended(self):
        s = mk(now=0)
        sg.end(s, "expired", "x", 5)
        self.assertIsNone(sg.check(s, 100.0, 1))
        self.assertEqual((s["status"], s["ended"]), ("ended", 5))

class LengthTests(unittest.TestCase):
    def test_default_length_until_there_is_history(self):
        e = sg.expected_length([], "S1", "5m")
        self.assertEqual((e["lo"], e["hi"], e["n"]), (600, 1500, 0))
        self.assertEqual(sg.expected_length([], "S8", "1m")["hi"], 90)

    def test_history_of_similar_trades_replaces_the_default(self):
        rows = [{"strategy": "S1", "tf": "5m", "duration_s": 100 * (i + 1)} for i in range(12)]
        e = sg.expected_length(rows, "S1", "5m")
        self.assertEqual(e["n"], 12); self.assertLess(e["lo"], e["hi"]); self.assertTrue(300 <= e["lo"] <= 400 and 900 <= e["hi"] <= 1000, e)
        self.assertEqual(sg.expected_length(rows, "S2", "5m")["n"], 12)                   # another strategy on the same chart: chart history
        self.assertEqual(sg.expected_length(rows, "S1", "15m")["n"], 0)

    def test_human_text(self):
        self.assertEqual(sg.human_range(40, 90), "40 to 90 seconds")
        self.assertEqual(sg.human_range(600, 1500), "10 to 25 minutes")
        self.assertEqual(sg.human_range(10800, 18000), "3 to 5 hours")
        self.assertEqual(sg.human_range(1800, 5400), "30 to 90 minutes")
        self.assertEqual(sg.human_range(100, 100), "about 100 seconds")

    def test_max_hold_is_never_more_than_48_hours(self):
        self.assertEqual(sg.max_hold_ms({"hi": 90}), 1_800_000)
        self.assertEqual(sg.max_hold_ms({"hi": 1500}), 6_000_000)
        self.assertEqual(sg.max_hold_ms({"hi": 10 ** 9}), 48 * 3_600_000)

class ShadowTests(unittest.TestCase):
    def sh(self, **k):
        s = mk(now=0, **k); s["id"] = 1
        return sg.shadow_new(s)

    def test_target_gives_a_positive_r_after_costs(self):
        sh = self.sh()
        self.assertFalse(sg.shadow_step(sh, 101.0, 1000))
        self.assertTrue(sg.shadow_step(sh, 104.0, 60_000))
        self.assertEqual(sh["result"], "target"); self.assertEqual(sh["duration_s"], 60.0)
        self.assertAlmostEqual(sh["r"], (4.0 - 0.14) / 2.0, 6)                              # reward 4, costs 0.14, risk 2
        self.assertFalse(sg.shadow_step(sh, 90.0, 70_000))                                  # finished ones do not change

    def test_stop_is_a_loss_a_little_bigger_than_minus_one(self):
        sh = self.sh()
        self.assertTrue(sg.shadow_step(sh, 98.0, 30_000))
        self.assertEqual(sh["result"], "stop"); self.assertAlmostEqual(sh["r"], (-2.0 - 0.14) / 2.0, 6)

    def test_short_and_time_limit(self):
        sh = self.sh(side="short", stop=102.0, target=96.0)
        self.assertTrue(sg.shadow_step(sh, 96.0, 10_000)); self.assertEqual(sh["result"], "target"); self.assertGreater(sh["r"], 0)
        sh = self.sh()
        self.assertTrue(sg.shadow_step(sh, 100.5, 48 * 3_600_000)); self.assertEqual(sh["result"], "time")
        self.assertFalse(sg.shadow_step(self.sh(), None, 1000))

    def test_stats(self):
        a, b = self.sh(), self.sh()
        sg.shadow_step(a, 104.0, 1000); sg.shadow_step(b, 98.0, 1000)
        st = sg.shadow_stats([a, b, self.sh()])
        self.assertEqual((st["n"], st["wins"]), (2, 1)); self.assertAlmostEqual(st["win_rate"], 0.5)
        self.assertEqual(sg.shadow_stats([])["n"], 0)
        self.assertEqual(sg.shadow_stats([a, b], kind="STRONG")["n"], 2); self.assertEqual(sg.shadow_stats([a, b], kind="PRACTICE")["n"], 0)

class ActivityTests(unittest.TestCase):
    def test_floor_stays_at_60_when_a_keeps_pace_and_drops_when_it_falls_behind(self):
        at = lambda h: MIDNIGHT + int(h * 3_600_000)
        self.assertEqual(sg.practice_floor(at(1.9), []), 60)                            # no 2 hour mark yet
        self.assertEqual(sg.practice_floor(at(2.1), []), 58)
        self.assertEqual(sg.practice_floor(at(4.1), []), 56)
        self.assertEqual(sg.practice_floor(at(6.1), []), 55)                            # never below 55
        self.assertEqual(sg.practice_floor(at(23), []), 55)
        busy = [at(0.1 + i * 0.1) for i in range(100)]                                  # 30 trades a day pace is 2.5 per 2 hours
        self.assertEqual(sg.practice_floor(at(4.1), busy), 60)
        self.assertEqual(sg.practice_floor(at(24 + 1), []), 60)                         # next day starts again at 60

    def test_floor_counts_only_todays_trades(self):
        yesterday = [MIDNIGHT - 3_600_000] * 50
        self.assertEqual(sg.practice_floor(MIDNIGHT + 2 * 3_600_000 + 1000, yesterday), 58)

    def test_b_idle_after_6_hours(self):
        self.assertFalse(sg.b_idle(1000 + 5 * 3_600_000, 1000, 0)); self.assertTrue(sg.b_idle(1000 + 6 * 3_600_000, 1000, 0))
        self.assertFalse(sg.b_idle(6 * 3_600_000, None, 1000))                          # counted from the start when there is no trade yet
        self.assertTrue(sg.b_idle(6 * 3_600_000 + 1000, None, 1000))

    def test_who_takes_what(self):
        def sig(kind, score, **k): return {"status": "active", "kind": kind, "score": score, "practice_only": False, **k}
        self.assertTrue(sg.takes("A", sig("STRONG", 80), 60, False)); self.assertTrue(sg.takes("A", sig("PRACTICE", 60), 60, False))
        self.assertFalse(sg.takes("A", sig("PRACTICE", 59), 60, False)); self.assertTrue(sg.takes("A", sig("PRACTICE", 57), 56, False))
        self.assertTrue(sg.takes("B", sig("STRONG", 80), 60, False)); self.assertFalse(sg.takes("B", sig("PRACTICE", 72), 60, False))
        self.assertTrue(sg.takes("B", sig("PRACTICE", 72), 60, True)); self.assertFalse(sg.takes("B", sig("PRACTICE", 69), 60, True))
        self.assertFalse(sg.takes("B", sig("PRACTICE", 74, practice_only=True), 60, True))   # scalps never go to B
        self.assertFalse(sg.takes("A", sig("STRONG", 90, status="ended"), 60, False))

class BookTests(unittest.TestCase):
    def test_signals_survive_a_restart_but_active_ones_are_cancelled(self):
        path = os.path.join(tempfile.mkdtemp(), "s.db")
        b = sg.Book(path, now_ms=1_000_000)
        s = mk(now=1_000_000, t=777); b.add(s)
        self.assertTrue(b.seen("BTCUSDT", "long", "S1", 777)); self.assertFalse(b.seen("BTCUSDT", "long", "S1", 778))
        self.assertEqual(len(b.active()), 1); self.assertEqual(len(b.shadows), 1)
        b.event("signal", "hello", 1_000_001, "BTCUSDT")
        b2 = sg.Book(path, now_ms=1_100_000)
        self.assertEqual(len(b2.active()), 0)
        self.assertEqual(b2.signals[0]["end_reason"], "cancelled"); self.assertEqual(b2.signals[0]["end_detail"], "The service restarted.")
        self.assertTrue(b2.seen("BTCUSDT", "long", "S1", 777))                          # the same trigger never makes a second signal
        self.assertEqual(len(b2.shadows), 1); self.assertEqual(b2.events[-1]["text"], "hello")

    def test_events_are_kept_in_order_and_capped(self):
        b = sg.Book(os.path.join(tempfile.mkdtemp(), "s.db"), now_ms=0)
        for i in range(sg.EVENT_KEEP + 20): b.event("x", str(i), i)
        self.assertEqual(len(b.events), sg.EVENT_KEEP); self.assertEqual(b.events[-1]["text"], str(sg.EVENT_KEEP + 19))

    def test_open_shadow_trades_continue_after_a_restart(self):
        path = os.path.join(tempfile.mkdtemp(), "s.db")
        b = sg.Book(path, now_ms=1000); s = mk(now=1000); b.add(s)
        b2 = sg.Book(path, now_ms=2000)
        self.assertIsNone(b2.shadows[0]["closed"])
        sg.shadow_step(b2.shadows[0], 104.0, 5000); b2.save(b2.shadows[0])
        self.assertEqual(sg.Book(path, now_ms=6000).shadows[0]["result"], "target")

if __name__ == "__main__":
    unittest.main()
