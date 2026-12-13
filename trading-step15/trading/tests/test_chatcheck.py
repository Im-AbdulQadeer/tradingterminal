import unittest
from unittest import mock
from fastapi.testclient import TestClient
import chatcheck as cc
from app import main
from tests.test_history_api import Step8Base

class ChatCheckTests(Step8Base):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)                       # no forwarded address: the server itself, like the check script
        self.old_cc = cc.ours
        cc.ours = lambda path: self.client.get(path).json()

    def tearDown(self):
        cc.ours = self.old_cc
        super().tearDown()

    def run_check(self):
        problems, lines = [], []
        cc.run(problems, lines.append)
        return problems, lines

    def test_a_healthy_service_passes(self):
        self.finished(); self.finished(side="short", exit_bid=96, exit_ask=96.1); self.finished(account="B")
        problems, lines = self.run_check()
        self.assertEqual(problems, [])
        self.assertTrue(any(l.startswith("chat: 8 questions answered from live data") and "3 finished trades" in l for l in lines), lines)

    def test_an_empty_service_passes_too(self):
        problems, lines = self.run_check()
        self.assertEqual(problems, []); self.assertTrue(any("0 finished trades" in l for l in lines))

    async def test_open_trades_are_counted(self):
        self.run_with(self.fresh())
        await self.e.evaluate("BTCUSDT", self.clock()); await self.e.tick(self.clock())
        problems, lines = self.run_check()
        self.assertEqual(problems, []); self.assertTrue(any("open trades A 1 and B 1" in l for l in lines), lines)

    def test_a_balance_the_other_pages_do_not_agree_with_is_caught(self):
        self.finished()
        real = cc.ours
        def lie(path):
            out = real(path)
            if path == "/api/accounts": out["A"]["balance"] += 5
            return out
        cc.ours = lie
        with mock.patch.object(cc.time, "sleep"): problems, _ = self.run_check()
        self.assertTrue(any("account A: the chat says balance" in p for p in problems), problems)

    def test_a_wrong_trade_count_is_caught(self):
        self.finished()
        real = cc.ours
        def lie(path):
            out = real(path)
            if path.startswith("/api/history?account=A"): out["total"] += 1
            return out
        cc.ours = lie
        with mock.patch.object(cc.time, "sleep"): problems, _ = self.run_check()
        self.assertTrue(any("finished trades" in p for p in problems), problems)
