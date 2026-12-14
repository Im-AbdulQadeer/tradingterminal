"""Live public data: coin list, 1m candles, mark price. No keys, no orders."""
import asyncio, json, logging, os, sqlite3, time, urllib.request
from websockets.asyncio.client import connect
from .engine import rules
from .filter import apply

REST, WS = "https://fapi.binance.com", "wss://fstream.binance.com/market/stream?streams="
log = logging.getLogger("uvicorn.error")

weight = {"used": 0, "limit": 2400, "at": 0}  # Binance request weight seen on the last answer

def get(path):
    with urllib.request.urlopen(REST + path, timeout=20) as r:
        used = r.headers.get("X-MBX-USED-WEIGHT-1M")
        if used: weight.update(used=int(used), at=time.time())
        return json.load(r)

class Market:
    def __init__(self, path="data/market.db"):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS candles(s TEXT,t INTEGER,o REAL,h REAL,l REAL,c REAL,v REAL,PRIMARY KEY(s,t))")
        self.coins, self.removed, self.group, self.alive, self.marks, self.rules, self.k = {}, {}, {}, {}, {}, {}, {}
        self.all = {}   # step 22: every USDT perpetual, display numbers only

    def save(self, s, t, o, h, l, c, v):
        self.db.execute("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?)", (s, t, o, h, l, c, v))

    def on_message(self, data, group=None):
        now = time.time()
        if isinstance(data, list):  # mark price or 24h mini ticker, all symbols
            for m in data:
                if "r" in m:
                    self.marks[m["s"]] = float(m["p"])
                a = self.all.get(m["s"])
                if a is not None and "r" not in m:
                    o = float(m["o"])
                    a.update(price=float(m["c"]), change=(float(m["c"]) / o - 1) * 100 if o else None, volume=float(m["q"]))
                c = self.coins.get(m["s"])
                if c is None:
                    continue
                if "r" in m:
                    c.update(mark=float(m["p"]), funding=float(m["r"] or 0), mark_ts=now,
                             index=float(m["i"]) if m.get("i") is not None else c.get("index"))   # step 20: the index price, for the basis (mark - index)
                else:
                    o = float(m["o"])
                    c.update(change=(float(m["c"]) / o - 1) * 100 if o else None, volume=float(m["q"]))
            return
        k, s = data["k"], data["s"]
        self.alive[group] = now
        self.coins[s]["price"] = float(k["c"])
        self.k[s] = (k["t"], *(float(k[x]) for x in "ohlcv"))  # forming (or just closed) 1m candle, for the chart
        if k["x"]:
            self.save(s, k["t"], *(float(k[x]) for x in "ohlcv"))
            self.db.commit()

    def status(self):
        now = time.time()
        coins = {s: {**c, "delayed": now - c.get("mark_ts", 0) > 3 or now - self.alive.get(self.group.get(s), 0) > 3}
                 for s, c in self.coins.items()}
        return {"app": "paper-trading", "coins": coins, "removed": self.removed}

    async def backfill(self, last):
        for s, t in last.items():
            now = int(time.time() * 1000)
            start = max(t + 60_000 if t else now - 499 * 60_000, now - 7 * 86_400_000)
            while start < now:
                try:
                    rows = await asyncio.to_thread(get, f"/fapi/v1/klines?symbol={s}&interval=1m&limit=499&startTime={start}")
                except Exception as e:
                    log.warning("backfill %s: %s", s, e)
                    await asyncio.sleep(60)
                    break
                for r in rows:
                    if r[6] < now: self.save(s, r[0], *map(float, r[1:6]))
                self.db.commit()
                await asyncio.sleep(0.3)
                if len(rows) < 499: break
                start = rows[-1][0] + 60_000

    async def stream(self, names, group=None, symbols=()):
        while True:
            task = None
            try:
                async with connect(WS + "/".join(names), max_size=None) as ws:
                    last = {s: self.db.execute("SELECT MAX(t) FROM candles WHERE s=?", (s,)).fetchone()[0] for s in symbols}
                    task = asyncio.create_task(self.backfill(last))
                    while True:
                        self.on_message(json.loads(await asyncio.wait_for(ws.recv(), 30))["data"], group)
            except Exception as e:
                log.warning("stream reconnect: %r", e)
            finally:
                if task: task.cancel()
            await asyncio.sleep(5)

    async def run(self):
        while True:
            try:
                info, tickers, books = [await asyncio.to_thread(get, p) for p in
                    ("/fapi/v1/exchangeInfo", "/fapi/v1/ticker/24hr", "/fapi/v1/ticker/bookTicker")]
                lists = {}
                if os.path.exists("data/lists.json"):
                    with open("data/lists.json") as f: lists = json.load(f)
                for r in info.get("rateLimits", []):
                    if (r["rateLimitType"], r["interval"], r["intervalNum"]) == ("REQUEST_WEIGHT", "MINUTE", 1): weight["limit"] = r["limit"]
                ok, self.removed = apply(info["symbols"], tickers, books, lists, int(time.time() * 1000))
            except Exception as e:
                log.warning("coin list refresh failed: %s", e)
                await asyncio.sleep(120)
                continue
            day = {t["symbol"]: t for t in tickers}
            self.all = {s["symbol"]: {"price": float(day[s["symbol"]]["lastPrice"]) if "lastPrice" in day.get(s["symbol"], {}) else None,
                                      "change": float(day[s["symbol"]]["priceChangePercent"]) if "priceChangePercent" in day.get(s["symbol"], {}) else None,
                                      "volume": float(day[s["symbol"]]["quoteVolume"]) if "quoteVolume" in day.get(s["symbol"], {}) else None}
                        for s in info["symbols"] if s.get("quoteAsset") == "USDT" and s.get("status") == "TRADING"
                        and s.get("contractType", "").endswith("PERPETUAL")}
            self.coins = {s: self.coins.get(s, {"price": None, "mark": None}) for s in ok}
            self.rules = {s["symbol"]: rules(s) for s in info["symbols"] if s["symbol"] in self.coins}
            self.group = {s: i // 100 for i, s in enumerate(ok)}
            self.db.execute("DELETE FROM candles WHERE t<?", (int(time.time() - 30 * 86400) * 1000,))
            self.db.commit()
            log.info("coins: %d kept, %d removed", len(ok), len(self.removed))
            tasks = [asyncio.create_task(self.stream(["!markPrice@arr@1s", "!miniTicker@arr"]))]
            for i in range(0, len(ok), 100):
                part = ok[i:i + 100]
                tasks.append(asyncio.create_task(self.stream([f"{s.lower()}@kline_1m" for s in part], i // 100, part)))
            try:
                await asyncio.sleep(86400)
            finally:
                for t in tasks: t.cancel()
