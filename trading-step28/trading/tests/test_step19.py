"""Step 19 tests: (1) the history of a coin by strategy, (2) the predicted trade length from real closed trades, (3) the Upcoming card wrapping.
Nothing here may change trading: the shown length is display data and the time limit of a trade is still worked out the old way."""
import json, math, os, random, re, subprocess, time, unittest
from decimal import Decimal as D
from unittest import mock

from fastapi.testclient import TestClient

from app import coinstats, lengths, main, reports, signals as sg, timers as tm, tradelog, viewers, learndb
from tests.test_history_api import Step8Base, MIN, COIN
from tests.test_runner import RunnerBase, RES, S, RULES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def source(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f: return f.read()


def trade(strategy="S1", tf="5m", opened=0, secs=600, net=1, reason="target", **k):
    t = {"strategy": strategy, "tf": tf, "opened": opened, "closed": opened + int(secs * 1000), "net": D(net), "reason": reason}
    t.update(k); return t


# ------------------------------------------------------------------------------------------ part 1: the history by strategy

def row(id, strategy, net, symbol="BTCUSDT", closed=1000, side="long"):
    return {"id": id, "symbol": symbol, "strategy": strategy, "net": net, "closed": closed, "side": side, "reason_text": "x", "tf": "5m"}


class CoinStatsTests(unittest.TestCase):
    def test_numbers_per_strategy_come_from_the_rows(self):
        rows = [row(1, "S1", 5.0, closed=10), row(2, "S1", -2.0, closed=20), row(3, "S1", 1.5, closed=30), row(4, "S3", -4.0, closed=40), row(5, "S3", 0.0, closed=50)]
        out = coinstats.by_strategy("BTCUSDT", "A", rows)
        self.assertEqual([x["strategy"] for x in out["strategies"]], ["S1", "S3"])
        s1, s3 = out["strategies"]
        self.assertEqual((s1["trades"], s1["won"], s1["lost"], s1["flat"]), (3, 2, 1, 0))
        self.assertEqual((s1["profit"], s1["loss"], s1["net"]), (6.5, -2.0, 4.5))
        self.assertEqual((s1["best"]["id"], s1["best"]["net"], s1["worst"]["id"], s1["worst"]["net"]), (1, 5.0, 2, -2.0))
        self.assertAlmostEqual(s1["win_rate"], 2 / 3)
        self.assertEqual((s3["trades"], s3["won"], s3["lost"], s3["flat"], s3["net"]), (2, 0, 1, 1, -4.0))
        self.assertEqual(s1["name"], "Trend pullback")
        t = out["total"]
        self.assertEqual((t["trades"], t["won"], t["lost"], t["net"]), (5, 2, 2, 0.5))
        self.assertEqual(round(t["profit"] + t["loss"], 8), t["net"])
        self.assertEqual(sum(x["trades"] for x in out["strategies"]), t["trades"])

    def test_other_coins_are_ignored_and_a_trade_without_strategy_is_kept_apart(self):
        rows = [row(1, "S2", 3.0), row(2, "S2", 1.0, symbol="ETHUSDT"), row(3, None, -1.0), row(4, "S10", 2.0)]
        out = coinstats.by_strategy("BTCUSDT", "B", rows)
        self.assertEqual([x["strategy"] for x in out["strategies"]], ["S2", "S10", "n/a"])        # number order, no strategy last
        self.assertEqual(out["total"]["trades"], 3)
        self.assertEqual(out["account"], "B")

    def test_a_coin_without_trades_is_empty_not_an_error(self):
        out = coinstats.by_strategy("BTCUSDT", "A", [])
        self.assertEqual((out["strategies"], out["total"]["trades"], out["total"]["best"], out["total"]["win_rate"]), ([], 0, None, None))

    def test_one_winning_trade_is_both_the_best_and_the_worst(self):
        g = coinstats.group([row(1, "S1", 2.0)])
        self.assertEqual((g["best"]["net"], g["worst"]["net"], g["loss"]), (2.0, 2.0, 0.0))

    def test_every_strategy_name_is_the_name_the_strategy_uses(self):
        src = source("app", "strategies.py")
        for sid, name in coinstats.NAMES.items(): self.assertIn(f'"{sid}", "{name}"', src, sid)


class CoinHistoryApiTests(Step8Base):
    def test_the_numbers_are_the_real_closed_trades_of_the_coin_and_the_account(self):
        w = self.finished(opened_ago=50 * MIN)
        l = self.finished(why="stop", exit_bid=97.9, exit_ask=98.0, opened_ago=40 * MIN, extra={"strategy": "S3", "kind": "PRACTICE", "score": 62, "tf": "5m"})
        self.finished(account="B", opened_ago=20 * MIN)
        j = self.c.get("/api/coin/BTCUSDT/history?account=A").json()
        self.assertEqual((j["symbol"], j["account"], [x["strategy"] for x in j["strategies"]]), ("BTCUSDT", "A", ["S1", "S3"]))
        s1, s3 = j["strategies"]
        self.assertEqual((s1["trades"], s1["won"]), (1, 1)); self.assertAlmostEqual(s1["net"], float(w["net"]), places=7)
        self.assertEqual((s3["trades"], s3["won"], s3["lost"]), (1, 0, 1)); self.assertAlmostEqual(s3["loss"], float(l["net"]), places=7)
        self.assertAlmostEqual(j["total"]["net"], float(w["net"] + l["net"]), places=7)
        hist = self.c.get("/api/history?account=A").json()["summary"]                      # the same numbers as the History page
        self.assertAlmostEqual(j["total"]["net"], hist["net"], places=7)
        self.assertEqual(self.c.get("/api/coin/BTCUSDT/history?account=B").json()["total"]["trades"], 1)

    def test_open_trades_do_not_count_and_a_quiet_coin_is_empty(self):
        self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, self.now - 5 * MIN, extra={"strategy": "S1", "kind": "STRONG", "tf": "5m"})
        self.assertEqual(self.c.get("/api/coin/BTCUSDT/history?account=A").json()["total"]["trades"], 0)

    def test_bad_input(self):
        self.assertEqual(self.c.get("/api/coin/BTCUSDT/history?account=Z").status_code, 404)
        self.assertEqual(self.c.get("/api/coin/NOPEUSDT/history?account=A").status_code, 404)

    def test_the_coin_page_has_the_box_and_loads_the_data(self):
        html = main.page("coin").body.decode()
        self.assertIn('id="byStrat"', html)
        self.assertIn("/api/coin/${S}/history?account=${a}", html)
        for word in ("Total profit", "Total loss", "Best trade", "Worst trade", "Won / lost"): self.assertIn(word, html)
        self.assertNotIn("innerHTML", html[html.index("step 19: the closed trades"):html.index("step 6: signal")])
        self.assertIn('id="byStrat"', main.page("coin", {"accounts": ("A", "B")}).body.decode())          # a viewer gets the same page

    def test_a_viewer_may_read_it_for_the_accounts_it_may_see_and_nothing_else_is_opened(self):
        v = {"accounts": ("A",)}
        self.assertTrue(viewers.allowed(v, "GET", "/api/coin/BTCUSDT/history", {"account": "A"}))
        self.assertFalse(viewers.allowed(v, "GET", "/api/coin/BTCUSDT/history", {"account": "B"}))
        self.assertTrue(viewers.allowed({"accounts": ("B",)}, "GET", "/api/coin/BTCUSDT/history", {"account": "B"}))
        self.assertFalse(viewers.allowed(v, "GET", "/api/lengths", {}))                                  # the length report is the owner's


# ------------------------------------------------------------------------------------------ part 2: the predicted length

class LengthModelTests(unittest.TestCase):
    def test_the_range_is_the_10th_to_90th_percentile_and_the_middle_is_the_median(self):
        secs = sorted(range(100, 1100, 100))                     # 100 ... 1000
        r = lengths.make(secs, "x")
        self.assertEqual((r["lo"], r["hi"], r["mid"], r["n"]), (190, 910, 550, 10))
        self.assertLessEqual(r["lo"], r["mid"]); self.assertLessEqual(r["mid"], r["hi"])

    def test_a_strategy_and_chart_with_enough_real_trades_uses_only_those(self):
        trades = [trade("S1", "5m", secs=600 + i) for i in range(10)] + [trade("S2", "5m", secs=5000 + i) for i in range(10)]
        idx = lengths.index(trades)
        a, b = lengths.expected(idx, "S1", "5m"), lengths.expected(idx, "S2", "5m")
        self.assertTrue(a["hi"] < 700 and b["lo"] > 4900)
        self.assertEqual(a["source"], "real closed trades of this strategy and chart")

    def test_too_few_of_a_strategy_falls_back_to_the_chart_then_to_nothing(self):
        trades = [trade("S1", "5m", secs=300 + i) for i in range(12)] + [trade("S4", "5m", secs=9000)]
        idx = lengths.index(trades)
        r = lengths.expected(idx, "S4", "5m")
        self.assertEqual((r["source"], r["n"]), ("real closed trades on this chart", 13))
        self.assertIsNone(lengths.expected(idx, "S1", "15m"))                       # no real trade on that chart: the caller keeps the older estimate
        self.assertIsNone(lengths.expected(lengths.index([trade()] * 9), "S1", "5m"))

    def test_open_trades_resets_and_trades_without_facts_are_not_counted(self):
        bad = [dict(trade(), closed=None), dict(trade(), net=None), trade(reason="reset"), trade(strategy=None), trade(tf=None), {"opened": 1}, dict(trade(), closed=-5)]
        self.assertEqual(lengths.index(bad), {"key": {}, "tf": {}})

    def test_all_trades_equally_long_still_give_a_small_range_around_it(self):
        r = lengths.make([600.0] * 10, "x")
        self.assertTrue(r["lo"] < 600 < r["hi"] and r["lo"] >= 1)

    def test_a_range_never_goes_past_the_time_limit(self):
        r = lengths.fit({"lo": 100, "hi": 9000, "mid": 5000, "n": 10, "source": "x"}, 3600)
        self.assertEqual((r["lo"], r["hi"], r["mid"]), (100, 3600, 3600))
        self.assertEqual(lengths.fit({"lo": 1, "hi": 2, "mid": 1}, None), {"lo": 1, "hi": 2, "mid": 1})
        self.assertIsNone(lengths.fit(None, 100))

    def test_the_new_model_fits_real_lengths_far_better_than_an_estimate_from_other_trades(self):
        """Real trades last long (a skewed spread, many closed by rules other than a price touch); a range that came from other, shorter
        trades (the old shadow estimate) hits few of them, the walk forward range from the real trades hits about 8 in 10."""
        rnd = random.Random(7)
        trades, t = [], 0
        for i in range(400):
            secs = rnd.lognormvariate(7.5, 0.9)
            tr = trade("S1" if i % 2 else "S3", "5m", opened=t, secs=secs, expected_lo=300, expected_hi=900)     # the old, too short range
            trades.append(tr); t += 20 * 60_000
        old, new = lengths.stored(trades), lengths.walk_forward(trades)
        self.assertLess(old["pct"], 35)
        self.assertGreater(new["pct"], 70)
        self.assertGreater(new["checked"], 300)

    def test_a_trade_is_predicted_only_from_trades_that_closed_before_it_opened(self):
        trades = [trade(opened=i * 1000, secs=0.5) for i in range(9)]               # all closed long before
        trades.append(trade(opened=20_000, secs=10_000))                             # the 10th: only 9 earlier ones, so it is not counted
        self.assertEqual(lengths.walk_forward(trades)["checked"], 0)
        trades.append(trade(opened=20_000_000, secs=1))                                  # now 10 earlier trades
        self.assertEqual(lengths.walk_forward(trades)["checked"], 1)

    def test_the_report_is_plain_json(self):
        rep = lengths.report([trade(secs=300 + i) for i in range(12)] + [trade("S2", "15m")])
        json.dumps(rep)
        g = {(x["strategy"], x["tf"]): x for x in rep["groups"]}
        self.assertTrue(g[("S1", "5m")]["enough"] and not g[("S2", "15m")]["enough"])
        self.assertEqual(rep["closed"], 13)



class ShownLengthInTheEngineTests(RunnerBase):
    def real_trades(self, n=14, secs=2400, strategy="S1", tf="5m"):
        base = self.clock() - 30 * 24 * 3_600_000
        for i in range(n): self.broker.all.append(trade(strategy, tf, opened=base + i * 3_600_000, secs=secs + i * 10, account="A", symbol="ETHUSDT"))

    async def make_signal(self):
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock())
        return self.e.active_signal(S)

    async def test_without_enough_real_trades_nothing_changes(self):
        sig = await self.make_signal()
        self.assertEqual(sig["expected"], sg.expected_length([], "S1", "5m"))
        self.assertNotIn("mid", sig["expected"])

    async def test_the_shown_length_comes_from_the_real_trades_but_the_time_limit_does_not_change(self):
        before = sg.max_hold_ms(sg.expected_length([], "S1", "5m"))
        self.real_trades()
        sig = await self.make_signal()
        self.assertEqual(sig["expected"]["source"], "real closed trades of this strategy and chart")
        self.assertTrue(2400 <= sig["expected"]["lo"] <= sig["expected"]["mid"] <= sig["expected"]["hi"] <= 2600)
        self.assertEqual(sig["max_hold_ms"], before)                                    # the engine still closes at the old time limit
        self.assertLessEqual(sig["expected"]["hi"], sig["max_hold_ms"] / 1000)
        self.assertEqual(self.e.public(sig)["expected_text"], sg.human_range(sig["expected"]["lo"], sig["expected"]["hi"]) + " (estimate)")

    async def test_the_shown_range_is_cut_at_the_time_limit(self):
        self.real_trades(secs=40_000)                                                    # real trades lasted longer than this limit allows
        sig = await self.make_signal()
        self.assertEqual(sig["expected"]["hi"], sig["max_hold_ms"] // 1000)

    async def test_the_trade_and_the_chip_use_the_new_numbers_and_the_median(self):
        self.real_trades()
        sig = await self.make_signal()
        await self.e.tick(self.clock())
        t = [x for x in self.broker.live if x["account"] == "A"][0]
        self.assertEqual((t["expected_lo"], t["expected_hi"], t["expected_mid"]), (sig["expected"]["lo"], sig["expected"]["hi"], sig["expected"]["mid"]))
        chip = self.e.cards("A", self.clock())[S]["timers"]
        self.assertEqual(chip["close_at"], t["opened"] + sig["expected"]["mid"] * 1000)
        self.assertTrue(chip["close_lo_at"] <= chip["close_at"] <= chip["close_hi_at"] <= chip["limit_at"])

    async def test_a_forming_setup_shows_the_real_length_too(self):
        self.real_trades()
        self.run_with(self.fresh(triggered=False, trigger=None, need="a bullish candle"), dict(RES, total=66))
        await self.e.evaluate(S, self.clock())
        t = self.e.upcoming(self.clock())["items"][0]["timers"]
        self.assertTrue(2400 <= t["len_lo"] and t["len_hi"] <= 2600)

    async def test_an_error_in_the_new_code_falls_back_to_the_old_estimate(self):
        legacy = {"lo": 1, "hi": 2, "n": 0, "source": "x"}
        with mock.patch.object(lengths, "index", side_effect=RuntimeError("boom")):
            self.assertEqual(self.e.shown_expected("S1", "5m", legacy), legacy)

    async def test_showing_the_length_changes_nothing_in_the_engine(self):
        self.real_trades()
        sig = await self.make_signal()
        await self.e.tick(self.clock())
        n = [len(self.broker.all), len(self.broker.live), len(self.e.book.shadows), sig["status"], sig["max_hold_ms"]]
        for _ in range(3): self.e.upcoming(self.clock()); self.e.detail(S, "A", self.clock()); self.e.cards("A", self.clock())
        self.assertEqual(n, [len(self.broker.all), len(self.broker.live), len(self.e.book.shadows), sig["status"], sig["max_hold_ms"]])

    def test_the_time_limit_is_still_worked_out_from_the_old_estimate_only(self):
        src = source("app", "signals.py")
        self.assertNotIn("lengths", src)
        self.assertIn("def max_hold_ms(expected)", src)
        runner_src = source("app", "runner.py")
        self.assertIn("sg.new_signal(s, c, r[\"res\"], r[\"kind\"], now, legacy,", runner_src)


class ChipMiddleTests(unittest.TestCase):
    def test_the_median_is_used_when_it_is_inside_the_range_else_the_middle_of_the_range(self):
        t = tm.for_trade({"opened": 1000, "expected_lo": 100, "expected_hi": 900, "expected_mid": 200})
        self.assertEqual(t["close_at"], 1000 + 200_000)
        for bad in (None, 50, 1000, "x", True):
            self.assertEqual(tm.for_trade({"opened": 1000, "expected_lo": 100, "expected_hi": 900, "expected_mid": bad})["close_at"], 1000 + 500_000, bad)
        g = tm.for_signal({"created": 0, "expires": 1, "expected": {"lo": 100, "hi": 900, "mid": 300}})
        self.assertEqual(g["close_at"], 300_000)


class LengthsApiTests(Step8Base):
    def test_the_owner_gets_the_report(self):
        for i in range(11): self.finished(opened_ago=(300 - i * 20) * MIN, length=(10 + i) * MIN)
        j = self.c.get("/api/lengths").json()
        self.assertEqual(j["closed"], 11)
        self.assertEqual(j["groups"][0]["strategy"], "S1"); self.assertTrue(j["groups"][0]["enough"])
        self.assertIn("pct", j["walk_forward"]); self.assertIn("pct", j["stored"])
        self.assertEqual(self.c.get("/api/lengths", headers={"x-forwarded-for": "1.2.3.4"}).status_code, 401)          # not without the owner's login


# ------------------------------------------------------------------------------------------ part 3: the Upcoming card

class UpcomingCardTests(unittest.TestCase):
    html = source("app", "static", "upcoming.html")

    def test_a_value_is_one_line_and_never_broken_inside_a_number(self):
        self.assertNotIn("overflow-wrap:anywhere", self.html)
        self.assertRegex(self.html, r"\.sc-v b\{[^}]*white-space:nowrap")
        self.assertRegex(self.html, r"\.sc-px\{white-space:nowrap\}")
        self.assertRegex(self.html, r"\.sc-row\{display:flex;flex-wrap:wrap")                 # a value that does not fit goes under its name, it does not break
        self.assertRegex(self.html, r"\.sc-v b\{font-size:14px")                              # a little smaller than the 15px before

    def test_the_two_liquidation_values_are_two_lines(self):
        # step 28: the slim signal box has no Liquidation row; a list value is still one <b> (one line) each
        self.assertNotIn('row("Liquidation"', self.html)
        self.assertIn("for(const t of [].concat(v))b.append(E(\"b\",t,cls))", self.html)

    def test_entry_and_key_price_lines_stay_whole(self):
        self.assertIn('"entry price "+p(x.entry),"",true', self.html)
        self.assertIn('"key price "+p(x.key_price):"","",true', self.html)
        self.assertIn("small.one{white-space:nowrap}", self.html)

    def test_two_columns_depend_on_the_card_width_not_the_screen(self):
        self.assertIn("@container sc (min-width:520px)", self.html)
        self.assertIn("container:sc/inline-size", self.html)
        self.assertNotIn("@media (min-width:520px){.sc-grid.two", self.html)

    def test_the_content_and_the_order_of_the_card_are_the_same(self):
        # step 28 slim box: entry zone, leverage, target, stop loss, profit/loss; the removed parts stay gone
        labels = re.findall(r'row\("([^"]+)"', self.html[self.html.index("a.append(grid(["):self.html.index("],true));")])
        self.assertEqual(labels, ["Entry zone", "Entry (if it triggers)", "Leverage", "Target", "Stop loss", "Profit / Loss"])
        for gone in ('"Entry window"', '"Expected trade length"', '"What triggered it"', "sc-ladder", "sc-ring", "More detail"): self.assertNotIn(gone, self.html)
        self.assertIn("sc-need", self.html)

    @unittest.skipUnless(__import__("shutil").which("node"), "node is not installed")
    def test_numbers_are_kept_whole_by_the_text_helper(self):
        m = re.search(r"const rich=.*?;\n", self.html, re.S).group(0)
        js = ("const E=(t,x,c)=>({tag:t,text:x,cls:c});const document={createTextNode:t=>({node:t})};" + m +
              "const into={items:[],append(x){this.items.push(x)}};rich('after fees · 2.10 before fees, +12.5% from 0.0000123',into);"
              "console.log(JSON.stringify(into.items.filter(i=>i.cls).map(i=>i.text)))")
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), '["2.10","+12.5%","0.0000123"]', out.stderr)


class LengthCheckScriptTests(Step8Base):
    def run_check(self, fn):
        import lengthcheck
        def ours(path, raw=False):
            r = self.c.get(path); self.assertEqual(r.status_code, 200, path)
            return r.text if raw else r.json()
        problems, lines = [], []
        with mock.patch.object(lengthcheck, "ours", ours): fn(lengthcheck)(problems, lines.append)
        return problems, lines

    def test_the_server_check_agrees_with_the_app(self):
        for i in range(12): self.finished(opened_ago=(500 - i * 30) * MIN, length=(5 + i) * MIN, why="stop" if i % 3 == 0 else "target", exit_bid=97.9 if i % 3 == 0 else 103.9, exit_ask=98.0 if i % 3 == 0 else 104.0)
        self.finished(account="B", opened_ago=20 * MIN, extra={"strategy": "S3", "kind": "PRACTICE", "score": 62, "tf": "5m"})
        problems, lines = self.run_check(lambda m: m.check_history)
        self.assertEqual(problems, [])
        self.assertTrue(any("BTCUSDT Account A: 12 trades in 1 strategies" in l for l in lines), lines)
        problems, lines = self.run_check(lambda m: m.check_lengths)
        self.assertEqual(problems, [])
        self.assertTrue(any("inside the predicted range" in l for l in lines), lines)

    def test_the_server_check_notices_a_wrong_number(self):
        self.finished()
        real = main.coinstats.by_strategy
        def wrong(*a):
            out = real(*a); out["total"]["trades"] += 1; return out
        with mock.patch.object(main.coinstats, "by_strategy", wrong):
            problems, _ = self.run_check(lambda m: m.check_history)
        self.assertTrue(problems)


class DocsTests(unittest.TestCase):
    def test_no_trading_or_signal_file_mentions_the_new_modules_but_the_runner(self):
        for name in sorted(os.listdir(os.path.join(ROOT, "app"))):
            if name.endswith(".py") and name not in ("runner.py", "main.py", "lengths.py", "coinstats.py"):
                text = source("app", name)
                self.assertNotRegex(text, r"(?m)^from \. import .*\blengths\b", name)
                self.assertNotIn("coinstats", text, name)


if __name__ == "__main__":
    unittest.main()
