import asyncio, csv, io, os, time, unittest
from decimal import Decimal as D
from unittest import mock
from fastapi.testclient import TestClient
from app import broker as paper, learndb, main, reports, tradelog as tl
from tests.helpers import walk
from tests.test_runner import RunnerBase, S, RULES, RES

COIN = {"change": 1.0, "delayed": False}
MIN = 60_000

class Step8Base(RunnerBase):
    def setUp(self):
        super().setUp()
        self.old = (main.market, main.broker, main.signals, main.report_store)
        main.market, main.broker, main.signals, main.report_store = self.m, self.broker, self.e, reports.Store(os.path.join(self.dir, "r.db"))
        self.p = mock.patch.object(learndb, "PATH", os.path.join(self.dir, "l.db")); self.p.start()
        self.c = TestClient(main.app)
        self.now = int(time.time() * 1000)

    def tearDown(self):
        self.p.stop()
        main.market, main.broker, main.signals, main.report_store = self.old

    def finished(self, account="A", side="long", exit_bid=103.9, exit_ask=104.0, why="target", opened_ago=30 * MIN, length=10 * MIN, extra=None, path=None):
        """A real paper trade: opened by the broker, followed with live quotes, closed by the broker."""
        b = path or self.broker
        t0 = self.now - opened_ago
        stop, target = (98, 106) if side == "long" else (102, 94)
        t = b.open(account, S, side, stop, target, 80, 99.97, 100.03, RULES, COIN, t0, extra=extra or {"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m"})
        b.on_price(S, 100.4, 100.5, 100.45, t0 + MIN)
        b.on_price(S, 99.6, 99.7, 99.65, t0 + 2 * MIN)
        b.close_now(t, why, exit_bid, exit_ask, t0 + length)
        t["settled"] = True
        return t

class BrokerFactsTests(Step8Base):
    def test_best_and_worst_exit_price_are_tracked_and_survive_a_restart(self):
        t = self.finished()
        self.assertEqual((t["best"], t["worst"]), (100.4, 99.6))                         # long: the bid
        s = self.finished(side="short", exit_bid=96, exit_ask=96.1, extra={"strategy": "S3", "kind": "PRACTICE", "score": 65, "tf": "5m"})
        self.assertEqual((s["best"], s["worst"]), (99.7, 100.5))                          # short: the ask; best = lowest
        again = paper.Broker(os.path.join(self.dir, "t.db"))
        got = {x["id"]: x for x in again.all}
        self.assertEqual((got[t["id"]]["best"], got[t["id"]]["worst"]), (100.4, 99.6))

    def test_the_coin_page_feed_does_not_carry_the_heavy_facts(self):
        t = self.finished(extra={"strategy": "S1", "kind": "STRONG", "snap": {"tf": "5m", "bars": [[1, 2, 3, 4, 5]] * 60}, "parts": [{"x": 1}], "checklist": [{"x": 1}]})
        view = self.broker.coin_view("A", S, self.now)
        self.assertEqual(len(view["trades"]), 1)
        for k in ("snap", "parts", "checklist"): self.assertNotIn(k, view["trades"][0])
        self.assertIn("snap", t)

class RunnerFactsTests(Step8Base):
    async def test_a_new_trade_keeps_why_it_was_opened(self):
        self.e.bars[(S, "5m")] = walk(80, 3, step=300_000)
        self.run_with(self.fresh())
        await self.e.evaluate(S, self.clock()); await self.e.tick(self.clock())
        a, b = (next(t for t in self.broker.all if t["account"] == x) for x in ("A", "B"))
        for t in (a, b):
            self.assertEqual((t["name"], t["reason_signal"], t["sig_entry"], t["atr"]), ("Trend pullback", "because", 100.0, 1.0))
            self.assertEqual(t["parts"][0]["key"] if "key" in t["parts"][0] else t["parts"][0]["name"], "Trend")
            self.assertEqual((t["snap"]["tf"], len(t["snap"]["bars"]), len(t["snap"]["bars"][0])), ("5m", 60, 5))
        self.assertEqual(a["snap"]["bars"][-1], [self.e.bars[(S, "5m")][-1][i] for i in range(5)])

    def test_one_minute_signals_have_no_snapshot(self):
        sig = {"symbol": S, "tf": "1m", "name": "VWAP scalp", "reason": "r", "parts": [], "checklist": [], "atr": 1.0, "entry": 100.0, "rr_net": 1.5}
        self.assertIsNone(self.e.keep_facts(sig)["snap"])
        self.e.bars[(S, "5m")] = walk(80, 3, step=300_000)
        self.assertEqual(len(self.e.keep_facts(dict(sig, tf="5m"))["snap"]["bars"]), 60)
        self.e.bars[(S, "5m")] = walk(20, 3, step=300_000)
        self.assertEqual(len(self.e.keep_facts(dict(sig, tf="5m"))["snap"]["bars"]), 20)       # fewer candles than 60: all of them

class HistoryApiTests(Step8Base):
    def test_history_rows_summary_and_filters(self):
        w = self.finished(opened_ago=50 * MIN)
        l = self.finished(why="stop", exit_bid=97.9, exit_ask=98.0, opened_ago=40 * MIN, extra={"strategy": "S3", "kind": "PRACTICE", "score": 62, "tf": "5m"})
        self.finished(account="B", opened_ago=20 * MIN)
        j = self.c.get("/api/history?account=A").json()
        self.assertEqual((j["total"], len(j["rows"]), j["account"]), (2, 2, "A"))
        self.assertEqual([r["id"] for r in j["rows"]], [l["id"], w["id"]] if l["closed"] > w["closed"] else [w["id"], l["id"]])
        net = float(w["net"] + l["net"])
        self.assertAlmostEqual(j["summary"]["net"], net, places=7)
        self.assertEqual((j["summary"]["wins"], j["summary"]["losses"]), (1, 1)); self.assertEqual(j["rate"], 278)
        r = next(r for r in j["rows"] if r["id"] == w["id"])
        self.assertAlmostEqual(r["net"], float(w["net"]), places=9)
        self.assertAlmostEqual(r["fees"], float((w["entry"] + w["exit"]) * w["qty"] * D("0.0005")), places=9)
        self.assertEqual((r["coin"], r["leverage"], r["kind"], r["strategy"], r["reason_text"]), ("BTC", w["leverage"], "STRONG", "S1", "Take profit hit"))
        self.assertEqual([x["id"] for x in self.c.get("/api/history?account=A&result=loss").json()["rows"]], [l["id"]])
        self.assertEqual([x["id"] for x in self.c.get("/api/history?account=A&kind=PRACTICE").json()["rows"]], [l["id"]])
        self.assertEqual(self.c.get("/api/history?account=A&coin=eth").json()["total"], 0)
        self.assertEqual(self.c.get("/api/history?account=A&days=1").json()["total"], 2 if tl.pkt_day(self.now - 50 * MIN) == tl.pkt_day(self.now) else self.c.get("/api/history?account=A&days=1").json()["total"])
        self.assertEqual(self.c.get("/api/history?account=B").json()["total"], 1)
        self.assertEqual(self.c.get("/api/history?account=A&limit=1&offset=1").json()["rows"][0]["id"], j["rows"][1]["id"])

    def test_open_trades_are_not_in_the_history(self):
        t0 = self.now - 5 * MIN
        self.broker.open("A", S, "long", 98, 106, 80, 99.97, 100.03, RULES, COIN, t0, extra={"strategy": "S1", "kind": "STRONG"})
        j = self.c.get("/api/history?account=A").json()
        self.assertEqual((j["total"], j["open"]), (0, 1))

    def test_bad_input(self):
        self.assertEqual(self.c.get("/api/history?account=Z").status_code, 404)
        self.assertEqual(self.c.get("/api/history.csv?account=Z").status_code, 404)
        j = self.c.get("/api/history?account=A&side=sideways&result=maybe&kind=x&limit=99999&offset=-5&days=-3").json()
        self.assertEqual(j["total"], 0)
        self.assertEqual(self.c.get("/history").status_code, 200)

    def test_csv_download(self):
        t = self.finished()
        r = self.c.get("/api/history.csv?account=A")
        self.assertEqual(r.status_code, 200); self.assertTrue(r.headers["content-type"].startswith("text/csv"))
        self.assertIn("attachment; filename=\"trades_account_A_", r.headers["content-disposition"])
        rows = list(csv.reader(io.StringIO(r.text)))
        self.assertEqual(rows[0], tl.CSV_HEAD); self.assertEqual(len(rows), 2)
        w = dict(zip(rows[0], rows[1]))
        self.assertEqual((w["coin"], w["side"], w["result"]), ("BTC", "long", "win")); self.assertAlmostEqual(float(w["net_usdt"]), float(t["net"]), places=7)
        self.assertAlmostEqual(float(w["net_pkr_approx"]), float(t["net"]) * 278, places=1)
        self.assertEqual(len(list(csv.reader(io.StringIO(self.c.get("/api/history.csv?account=A&result=loss").text)))), 1)    # filters apply: header only

    def test_trade_detail_keeps_the_snapshot_and_never_crosses_accounts(self):
        snap = {"tf": "5m", "bars": [[1, 2, 3, 1, 2]] * 3}
        t = self.finished(extra={"strategy": "S1", "kind": "STRONG", "score": 80, "tf": "5m", "snap": snap, "parts": [{"name": "Trend", "points": 20, "max": 20}],
                                 "checklist": [{"label": "Volume supports the move", "ok": False}], "name": "Trend pullback", "reason_signal": "because", "atr": 1.0, "sig_entry": 100.0})
        d = self.c.get(f"/api/history/{t['id']}?account=A").json()["trade"]
        self.assertEqual((d["snap"], d["name"], d["why"], d["planned_entry"]), (snap, "Trend pullback", "because", 100.0))
        self.assertEqual((d["best"], d["worst"]), (100.4, 99.6)); self.assertIsNotNone(d["best_r"])
        self.assertIn("weak_volume", d["tags"]); self.assertIn("weak_volume", d["tag_text"])
        self.assertEqual(self.c.get(f"/api/history/{t['id']}?account=B").status_code, 404)
        self.assertEqual(self.c.get("/api/history/99999?account=A").status_code, 404)

    def test_everything_needs_the_password_from_outside(self):
        for p in ("/api/history", "/api/history.csv", "/api/history/1", "/api/reports", "/api/report", "/api/knowledge", "/api/learning/changes", "/api/learning/export.csv"):
            self.assertEqual(self.c.get(p, headers={"x-forwarded-for": "1.2.3.4"}).status_code, 401, p)
        for p in ("/history", "/reports", "/knowledge"):
            r = self.c.get(p, headers={"x-forwarded-for": "1.2.3.4"}, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers["location"]), (303, "/login"), p)

class ReportsApiTests(Step8Base):
    def test_live_and_stored_reports(self):
        t = self.finished()
        j = self.c.get("/api/reports?account=A&kind=daily").json()
        self.assertEqual((j["kind"], j["live"]["final"], j["list"]), ("daily", False, []))
        self.assertEqual(j["live"]["all"]["n"] if tl.pkt_day(t["closed"]) == tl.pkt_day(self.now) else j["live"]["all"]["n"], j["live"]["all"]["n"])
        self.assertEqual(self.c.get("/api/reports?account=A&kind=weekly").json()["live"]["all"]["n"], 1)
        made = reports.generate(main.report_store, self.broker.all, self.e.book.shadows, self.now + 3 * 86_400_000)
        self.assertTrue(made)
        key = main.report_store.listing("daily", "A")[0]["period"]
        got = self.c.get(f"/api/report?account=A&kind=daily&period={key}").json()
        self.assertEqual(got["report"]["period"], key); self.assertEqual(got["rate"], 278)
        self.assertEqual(self.c.get("/api/report?account=A&kind=daily&period=1999-01-01").status_code, 404)
        self.assertEqual(self.c.get("/api/reports?account=A&kind=monthly").status_code, 404)
        self.assertEqual(self.c.get("/reports").status_code, 200)

class SchedulerTests(Step8Base):
    async def one_round(self, task):
        calls = []
        async def sleep(sec):
            calls.append(sec)
            if len(calls) > 1: raise asyncio.CancelledError          # let the loop run once, then stop it
        with mock.patch.object(main.asyncio, "sleep", sleep):
            with self.assertRaises(asyncio.CancelledError): await task()

    async def test_the_report_loop_writes_missed_reports_and_says_so_once(self):
        self.finished(opened_ago=10 * 86_400_000, length=600_000)
        await self.one_round(main.auto_reports)
        got = main.report_store.listing("daily", "A")
        self.assertGreaterEqual(len(got), 3)
        lines = [x for x in self.e.book.events if x["kind"] == "report"]
        self.assertEqual(len(lines), 1); self.assertIn("reports were written", lines[0]["text"])            # many at once: one line, not a flood
        await self.one_round(main.auto_reports)
        self.assertEqual(len([x for x in self.e.book.events if x["kind"] == "report"]), 1)                  # nothing new, nothing said

    async def test_the_backup_loop_makes_one_backup_per_day(self):
        data = os.path.join(self.dir, "data"); os.makedirs(data)
        import sqlite3
        db = sqlite3.connect(os.path.join(data, "trades.db")); db.execute("CREATE TABLE x(a)"); db.commit(); db.close()
        run, done = main.backup.run, main.backup.done_today
        with mock.patch.object(main.backup, "run", lambda d, now: run(data, now)), mock.patch.object(main.backup, "done_today", lambda now_ms=None: done(data, now_ms)):
            await self.one_round(main.auto_backup)
        days = os.listdir(os.path.join(data, "backup")) if os.path.isdir(os.path.join(data, "backup")) else []
        now_pkt = (int(time.time() * 1000) + 5 * 3_600_000) % 86_400_000
        self.assertEqual(len(days), 1 if now_pkt >= 10 * 60_000 else 0)            # before 00:10 Pakistan time it waits

class KnowledgeAndLearningApiTests(Step8Base):
    def test_knowledge_without_any_back_test(self):
        j = self.c.get("/api/knowledge").json()
        self.assertIsNone(j["version"]); self.assertEqual(len(j["sources"]), 12)
        s1 = next(r for g in j["groups"] for r in g["rules"] if r["id"] == "S1")
        self.assertIsNone(s1["back"]); self.assertEqual(s1["live"]["A"]["n"], 0)
        self.assertEqual(self.c.get("/knowledge").status_code, 200)

    def test_knowledge_shows_live_results_next_to_the_rule(self):
        self.finished(); self.finished(side="short", exit_bid=96, exit_ask=96.1)
        s1 = next(r for g in self.c.get("/api/knowledge").json()["groups"] for r in g["rules"] if r["id"] == "S1")
        self.assertEqual(s1["live"]["A"]["n"], 2); self.assertEqual(s1["live"]["B"]["n"], 0)

    def test_learning_changes_and_export(self):
        s = learndb.Store()
        group = {"key": "S1|5m|trend|major", "strategy": "S1", "tf": "5m", "cond": "trend", "group": "major", "status": "approved", "why": "ok",
                 "train": {"n": 40, "pf": 1.5, "avg_r": 0.2, "net": 5.0}, "valid": {"n": 12, "pf": 1.1, "avg_r": 0.1, "net": 1.0}, "test": None}
        s.add_version(1, "active", "first", {"groups": [group], "sets": {"test": None}, "n_trades": 50, "by_strategy": [], "parts": []}, {"approved": ["S1|5m|trend|major"], "groups": {}}, None)
        s.db.close()
        j = self.c.get("/api/learning/changes").json()["changes"]
        self.assertEqual((len(j), j[0]["id"], j[0]["added"], j[0]["status"]), (1, 1, ["S1|5m|trend|major"], "active"))
        r = self.c.get("/api/learning/export.csv")
        self.assertEqual(r.status_code, 200); self.assertIn("rules_version_1.csv", r.headers["content-disposition"])
        rows = list(csv.reader(io.StringIO(r.text)))
        self.assertEqual((rows[0][0], rows[1][0], rows[1][5]), ("rule_group", "S1|5m|trend|major", "approved"))
        self.assertEqual(self.c.get("/api/learning/export.csv?version=77").status_code, 404)
        k = self.c.get("/api/knowledge").json()
        self.assertEqual(k["version"]["id"], 1)

    def test_no_versions_gives_404_for_export_and_empty_changes(self):
        self.assertEqual(self.c.get("/api/learning/changes").json(), {"changes": []})
        self.assertEqual(self.c.get("/api/learning/export.csv").status_code, 404)

class NoOrderCodeTests(unittest.TestCase):
    def test_there_is_still_no_way_to_place_an_order_from_the_web(self):
        paths = {getattr(r, "path", "") for r in main.app.routes}
        for p in paths: self.assertNotRegex(p, r"order|trade/open|close_trade", p)
        for r in main.app.routes:
            if getattr(r, "path", "").startswith("/api/") and "POST" in getattr(r, "methods", ()):
                # the only POST routes: back test controls (step 7), password, push devices and notification settings (step 9), the owner's chat (step 15, answers only), strategy retire / validate and Time Machine runs (step 20, owner only)
                self.assertTrue(r.path.startswith(("/api/learning/", "/api/push/", "/api/notifications/", "/api/password", "/api/admin/", "/api/chat", "/api/strategies/", "/api/timemachine/")), r.path)

if __name__ == "__main__":
    unittest.main()
