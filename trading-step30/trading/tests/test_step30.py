"""Step 30 tests: Home balance box info and mobile lag fix."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from decimal import Decimal as D
from unittest import mock

from fastapi.testclient import TestClient

from app import broker as bk, engine as e, kelly, main, viewers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = {"tick": D("0.01"), "step": D("0.001"), "min_qty": D("0.001"), "max_qty": D("1000"), "min_notional": D("5"), "max_notional": D("100000"), "max_leverage": 20}
COIN = {"change": 1.0, "delayed": False}
NOW = 1_760_000_000_000


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class BrokerSummaryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.b = bk.Broker(os.path.join(self.dir, "trades.db"))

    def test_fresh_account_summary_fields(self):
        s = self.b.summary("A", NOW)
        self.assertEqual(s["starting"], D(1000))
        self.assertEqual(s["balance"], D(1000))
        self.assertEqual(s["available"], D(1000))
        self.assertEqual(s["invested"], D(0))
        self.assertEqual(s["realised"], D(0))
        self.assertEqual(s["unrealised"], D(0))
        self.assertEqual(s["equity"], D(1000))
        self.assertEqual(s["closed"], 0)

    def test_open_trade_with_fresh_and_stale_quotes(self):
        t = self.b.open("A", "BTCUSDT", "long", 95, 110, 80, 99.95, 100.05, RULES, COIN, NOW)
        # No quote yet -> unrealised & equity are None (never invented)
        s0 = self.b.summary("A", NOW)
        self.assertEqual(s0["invested"], t["margin"])
        self.assertEqual(s0["available"], s0["balance"] - t["margin"])
        self.assertIsNone(s0["unrealised"])
        self.assertIsNone(s0["equity"])

        # Fresh quote -> unrealised matches close_trade net and equity = balance + unrealised
        self.b.on_price("BTCUSDT", 102.0, 102.1, 102.05, NOW + 500)
        s1 = self.b.summary("A", NOW + 1000)
        want = e.close_trade(t, "now", 102.0, 102.1, t["tick"])["net"]
        self.assertEqual(s1["unrealised"], want)
        self.assertEqual(s1["equity"], s1["balance"] + want)

        # Price moves within the SAME second -> summary cache invalidates immediately
        self.b.on_price("BTCUSDT", 103.0, 103.1, 103.05, NOW + 1000)
        s2 = self.b.summary("A", NOW + 1000)
        self.assertGreater(s2["unrealised"], s1["unrealised"])
        self.assertEqual(s2["equity"], s2["balance"] + s2["unrealised"])

        # Stale quote (> 3000ms) -> unrealised & equity become None again
        s3 = self.b.summary("A", NOW + 5000)
        self.assertIsNone(s3["unrealised"])
        self.assertIsNone(s3["equity"])

    def test_closed_and_reset_summary_counts(self):
        self.b.open("B", "ETHUSDT", "short", 101.5, 95, 80, 99.95, 100.05, RULES, COIN, NOW)
        self.b.on_price("ETHUSDT", 94.9, 95.0, 94.95, NOW + 1000)
        s = self.b.summary("B", NOW + 1000)
        self.assertEqual(s["closed"], 1)
        self.assertGreater(s["realised"], D(0))
        self.assertEqual(s["equity"], s["balance"])
        self.assertEqual(s["invested"], D(0))

        self.assertIsNone(self.b.reset_balances(NOW + 2000))
        sr = self.b.summary("B", NOW + 3000)
        self.assertEqual(sr["closed"], 0)
        self.assertEqual(sr["realised"], D(0))
        self.assertEqual(sr["balance"], D(10))
        self.assertEqual(sr["starting"], D(10))


class AccountsApiTests(unittest.TestCase):
    def test_api_accounts_exposes_verified_summary_fields(self):
        dir_ = tempfile.mkdtemp()
        b = bk.Broker(os.path.join(dir_, "trades.db"))
        t = b.open("A", "BTCUSDT", "long", 95, 110, 80, 99.95, 100.05, RULES, COIN, int(time.time() * 1000))
        now_ms = int(time.time() * 1000)
        b.on_price("BTCUSDT", 102.0, 102.1, 102.05, now_ms)
        with TestClient(main.app, raise_server_exceptions=False) as c:
            with mock.patch.object(main, "broker", b):
                r = c.get("/api/accounts")
                self.assertEqual(r.status_code, 200)
                data = r.json()
                a = data["A"]
                for k in ("balance", "today", "open", "closed", "starting", "available", "invested", "realised", "unrealised", "equity", "return_pct", "daily_loss_limit", "daily_loss_stopped"):
                    self.assertIn(k, a)
                self.assertEqual(a["open"], 1)
                self.assertEqual(a["closed"], 0)
                self.assertAlmostEqual(a["available"] + a["invested"], a["balance"], places=2)
                self.assertAlmostEqual(a["balance"] + a["unrealised"], a["equity"], places=2)
                self.assertAlmostEqual(a["return_pct"], (a["equity"] - a["starting"]) / a["starting"] * 100, places=2)

                # Viewer A-only still only sees A
                with mock.patch.object(main, "seen_accounts", return_value=("A",)):
                    ra = c.get("/api/accounts").json()
                    self.assertIn("A", ra)
                    self.assertNotIn("B", ra)


class HomeBalanceAndMobileSpeedNodeTests(unittest.TestCase):
    HARNESS = r"""
const fs = require("fs"), vm = require("vm");
class El {
  constructor(tag) {
    this.tag = tag; this.children = []; this.dataset = {}; this.style = {setProperty() {}};
    this.attrs = {}; this.className = ""; this._text = ""; this.textSets = 0;
    this.hidden = false; this.value = ""; this._h = "";
    this.classList = {toggle() {}, add() {}, remove() {}}; this.title = "";
  }
  get textContent() { return this._text; }
  set textContent(v) { this.textSets++; this._text = String(v); }
  append(...n) { this.children.push(...n); }
  appendChild(n) { if (n && n.isFrag) { this.children.push(...n.children); } else { this.children.push(n); } return n; }
  replaceChildren(...n) { this.children = n; }
  setAttribute(k, v) { this.attrs[k] = v; }
  insertAdjacentHTML() {}
  querySelector(sel) {
    if (!this._qs) this._qs = {};
    if (!this._qs[sel]) this._qs[sel] = new El(sel);
    return this._qs[sel];
  }
  get innerHTML() { return this._h; }
  set innerHTML(v) { this._h = v; this._qs = {}; }
}
const html = fs.readFileSync(process.env.HOME_HTML, "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
const byId = {};
const ids = ["dot","clock","A","B","mode","hero","bal","ret","hgrid","h-avail","hp-avail","h-inv","hp-inv","h-real","hp-real","h-unr","hp-unr","h-day","hp-day","h-start","hp-start","day","q","sort","resort","filters","ready","list","sentinel"];
for (const id of ids) byId[id] = new El(id);
const doc = {
  body: new El("body"),
  documentElement: new El("html"),
  hidden: false,
  getElementById(id) { return byId[id] || (byId[id] = new El(id)); },
  createElement(tag) { return new El(tag); },
  createDocumentFragment() {
    return { isFrag: true, children: [], appendChild(n) { this.children.push(n); } };
  },
};
const coinsPayload = {};
for (let i = 0; i < 100; i++) {
  coinsPayload["COIN" + String(i).padStart(3, "0") + "USDT"] = {price: 100 + i, change: 1.5, volume: 1000000 - i};
}
const accountsPayload = JSON.parse(process.env.ACCOUNTS_JSON);
const sigA = {now: 1760000000000, ready: 100, total: 100, cards: {COIN000USDT: {w: "HOLD", side: "long", pnl: 4.2, score: 80}}};
const sigB = {now: 1760000000000, ready: 100, total: 100, cards: {COIN000USDT: {w: "BUY", score: 85}}};
const ctx = {
  document: doc,
  window: { innerHeight: 900 },
  localStorage: {},
  location: "/",
  console, Date, Math, Set, Map, Object, Array, Number, String, Boolean, JSON, Promise, Infinity, NaN, AbortSignal: { timeout() { return {}; } },
  setTimeout() { return 0; },
  addEventListener() {},
  Timers: { off: 0, fill() {} },
  fetch: async (url) => {
    const p = url.split("?")[0];
    if (p === "/api/coins") return { ok: true, status: 200, json: async () => ({ coins: coinsPayload }) };
    if (p === "/api/accounts") return { ok: true, status: 200, json: async () => accountsPayload };
    if (p === "/api/signals") return { ok: true, status: 200, json: async () => (url.includes("account=B") ? sigB : sigA) };
    if (p === "/api/market") return { ok: true, status: 200, json: async () => ({ coins: {} }) };
    return { ok: false, status: 404 };
  },
};
vm.createContext(ctx);
vm.runInContext(script, ctx);
(async () => {
  await new Promise(r => setTimeout(r, 20));
  const initialCount = byId.list.children.length;
  const firstSets = byId.list.children[0]._r.price.textSets;
  ctx.paint();
  const afterUnchangedPaintSets = byId.list.children[0]._r.price.textSets;
  ctx.appendBatch();
  const afterOneBatch = byId.list.children.length;
  ctx.appendBatch(); ctx.appendBatch(); ctx.appendBatch();
  const afterAllBatches = byId.list.children.length;

  // Test instant cached Account B switch (after B cache is populated once)
  ctx.__sigB = sigB.cards; vm.runInContext("sigCache.B = __sigB;", ctx);
  byId.B.onclick();
  const switchedCardWord = byId.list.children[0]._r.word.textContent;
  const bRet = byId.ret.textContent;

  console.log(JSON.stringify({
    initialCount,
    afterOneBatch,
    afterAllBatches,
    firstSets,
    afterUnchangedPaintSets,
    aRet: accountsPayload.A ? byId.ret.textContent : null,
    switchedCardWord,
    bRet,
    balChildren: byId.bal.children.map(c => c.textContent),
    hAvail: byId["h-avail"].textContent,
    hpAvail: byId["hp-avail"].textContent,
    hInv: byId["h-inv"].textContent,
    hReal: byId["h-real"].textContent,
    hUnr: byId["h-unr"].textContent,
    hDay: byId["h-day"].textContent,
    hStart: byId["h-start"].textContent,
    dayFoot: byId.day.textContent,
    heroCls: byId.hero.className,
  }));
})();
"""

    def run_node(self, accounts_payload):
        if not shutil.which("node"):
            self.skipTest("node not installed on this machine")
        env = os.environ.copy()
        env["HOME_HTML"] = os.path.join(ROOT, "app", "static", "home.html")
        env["ACCOUNTS_JSON"] = json.dumps(accounts_payload)
        p = subprocess.run(["node", "-e", self.HARNESS], capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_balance_box_batching_diffing_and_instant_switch(self):
        payload = {
            "rate": 280.5,
            "A": {
                "balance": 1024.5, "today": 12.4, "open": 2, "closed": 14,
                "starting": 1000.0, "available": 1004.5, "invested": 20.0,
                "realised": 24.5, "unrealised": 4.2, "equity": 1028.7, "return_pct": 2.87,
                "daily_loss_limit": 30.735, "daily_loss_stopped": False,
            },
            "B": {
                "balance": 9.42, "today": -0.58, "open": 1, "closed": 3,
                "starting": 10.0, "available": 7.42, "invested": 2.0,
                "realised": -0.58, "unrealised": -0.2, "equity": 9.22, "return_pct": -7.8,
                "daily_loss_limit": 0.2826, "daily_loss_stopped": True,
            },
        }
        out = self.run_node(payload)
        self.assertEqual(out["initialCount"], 24)
        self.assertEqual(out["afterOneBatch"], 48)
        self.assertEqual(out["afterAllBatches"], 100)
        self.assertEqual(out["firstSets"], out["afterUnchangedPaintSets"])   # unchanged price never rewrites DOM
        self.assertIn("BUY", out["switchedCardWord"])                       # instant cached sigCache switch to B
        self.assertEqual(out["bRet"], "-7.80%")
        self.assertEqual(out["balChildren"], ["9.22", "USDT", "2,586 PKR (approx.)"])
        self.assertEqual(out["hAvail"], "7.42 USDT")
        self.assertEqual(out["hpAvail"], "2,081 PKR")
        self.assertEqual(out["hInv"], "2.00 USDT")
        self.assertEqual(out["hReal"], "-0.58 USDT")
        self.assertEqual(out["hUnr"], "-0.20 USDT")
        self.assertEqual(out["hDay"], "-0.58 USDT")
        self.assertEqual(out["hStart"], "10.00 USDT")
        self.assertIn("1 open · 3 closed · 1 USDT = 280.50 PKR · Daily loss limit reached", out["dayFoot"])
        self.assertEqual(out["heroCls"], "hero loss")

    def test_stale_quotes_and_minimal_payload_are_safe(self):
        payload = {
            "rate": 280.0,
            "A": {
                "balance": 1000.0, "today": 0.0, "open": 1, "closed": 0,
                "starting": 1000.0, "available": 990.0, "invested": 10.0,
                "realised": 0.0, "unrealised": None, "equity": None, "return_pct": None,
                "daily_loss_limit": 30.0, "daily_loss_stopped": False,
            },
            "B": {"balance": 10.0, "today": 0.0, "open": 0},
        }
        out = self.run_node(payload)
        # Switched to B at end of harness -> minimal legacy payload still renders safely
        self.assertEqual(out["bRet"], "0.00%")
        self.assertEqual(out["balChildren"], ["10.00", "USDT", "2,800 PKR (approx.)"])


class Step30LookAndIntegrityTests(unittest.TestCase):
    def test_theme_css_rules_and_no_hex_after_step26a(self):
        css = read("app", "static", "theme.css")
        step26a_tail = css[css.index("step 26a:"):]
        self.assertNotRegex(step26a_tail, r"#[0-9a-fA-F]{3,8}\b")
        step30_tail = css[css.index("step 30:"):]
        for want in (
            "--h-up:var(--up)",
            "grid-template-columns:repeat(4,minmax(0,1fr))",
            "@media(max-width:699px)",
            "grid-template-columns:repeat(2,minmax(0,1fr))",
            "background-attachment:scroll",
            "box-shadow:none",
            "-webkit-backdrop-filter:none;backdrop-filter:none",
        ):
            self.assertIn(want, step30_tail)

    def test_kelly_fix_is_untouched(self):
        src = read("app", "kelly.py")
        self.assertIn("f = w if r is None else (-1.0 if r == 0 else w - (1 - w) / r)", src)
        self.assertEqual(kelly.stats([{"closed": 1, "net": -1.0}, {"closed": 2, "net": -2.0}])["f"], -1.0)

    def test_lifecheck_step30_passes(self):
        import sys
        sys.path.insert(0, ROOT)
        import lifecheck as lc
        self.assertIn("theme.css?v=30", read("lifecheck.py"))
        self.assertIn("check_step30", read("lifecheck.py"))
        with TestClient(main.app, raise_server_exceptions=False) as c:
            old_ours = lc.ours
            lc.ours = lambda path, raw=False: c.get(path).text if raw else c.get(path).json()
            try:
                problems = []
                lc.check_step30(problems, lambda s: None)
                self.assertEqual(problems, [])
            finally:
                lc.ours = old_ours


if __name__ == "__main__":
    unittest.main()
