"""Paper accounts in SQLite. open() is for the signal system (step 6) only; there are no order buttons."""
import asyncio, json, logging, sqlite3, time
from decimal import Decimal as D
from websockets.asyncio.client import connect
from . import engine as e
from .market import get

MONEY = ("entry", "stop", "target", "qty", "margin", "notional", "liquidation", "funding", "tick", "exit", "net")
HEAVY = ("snap", "parts", "checklist")   # facts kept with a trade for the History page; too big to send every second
log = logging.getLogger("uvicorn.error")

def pkt_day(ms): return (ms + 5 * 3_600_000) // 86_400_000

class Broker:
    def __init__(self, path="data/trades.db"):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, data TEXT)")
        self.all = []
        for i, data in self.db.execute("SELECT id, data FROM trades ORDER BY id"):
            t = json.loads(data)
            t.update({k: D(t[k]) for k in MONEY if t[k] is not None}, id=i)
            self.all.append(t)
        self.live = [t for t in self.all if t["closed"] is None]
        self.quotes = {}  # symbol -> (bid, ask, time ms), only for coins with an open trade

    def save(self, t):
        data = json.dumps({k: v for k, v in t.items() if k != "id"}, default=str)
        t["id"] = self.db.execute("INSERT OR REPLACE INTO trades VALUES(?,?)", (t.get("id"), data)).lastrowid
        self.db.commit()

    def summary(self, account, now):
        done = [t for t in self.all if t["account"] == account and t["closed"] is not None and not t.get("reset")]
        mine = [t for t in self.live if t["account"] == account]
        return dict(balance=e.ACCOUNTS[account]["start"] + sum(t["net"] for t in done),
                    today_pnl=sum((t["net"] for t in self.all if t["account"] == account and t["closed"] is not None and pkt_day(t["closed"]) == pkt_day(now)), D(0)),
                    used_margin=sum((t["margin"] for t in mine), D(0)), open={t["symbol"] for t in mine})

    def losses_in_row(self, account, symbol, now):
        n = 0
        for t in sorted((t for t in self.all if t["closed"] is not None), key=lambda t: -t["closed"]):
            if (t["account"], t["symbol"]) != (account, symbol) or pkt_day(t["closed"]) != pkt_day(now): continue
            if t["net"] >= 0: break
            n += 1
        return n

    def open(self, account, symbol, side, stop, target, score, bid, ask, rules, coin, now, extra=None):
        state = {**self.summary(account, now), "losses_in_row": self.losses_in_row(account, symbol, now)}
        margin = e.planned_margin(account, score)
        why = e.block_reason(account, state, symbol, margin, coin.get("change"), coin.get("delayed", True),
                             (ask - bid) / ((ask + bid) / 2))
        if why: raise e.Skip(why)
        t = e.open_trade(side, bid, ask, stop, target, margin, e.ACCOUNTS[account]["leverage"], rules, now)
        t.update(account=account, symbol=symbol, tick=rules["tick"], closed=None, net=None, exit=None, reason=None, settled=False)
        t.update(extra or {})   # signal_id, strategy, kind (STRONG / PRACTICE), score, max_hold_ms: why this trade exists
        self.save(t)
        self.all.append(t)
        self.live.append(t)
        return t

    def coin_view(self, account, symbol, now):
        """Open trade (with profit if closed right now) and the latest closed trades of one coin, for the coin page."""
        num = lambda t: {k: float(v) if isinstance(v, D) else v for k, v in t.items() if k not in HEAVY}   # snapshots are for the History page only
        mine = [t for t in self.all if t["account"] == account and t["symbol"] == symbol]
        out = {"open": None, "trades": [num(t) for t in reversed(mine) if t["closed"] is not None][:50]}
        for t in (t for t in mine if t["closed"] is None):
            out["open"], q = num(t), self.quotes.get(symbol)
            if q and now - q[2] <= 3000:
                r = e.close_trade(t, "now", q[0], q[1], t["tick"])
                out["open"].update(pnl_now=float(r["net"]), roe_now=float(r["roe"]))
        return out

    def on_price(self, symbol, bid, ask, mark, now):
        self.quotes[symbol] = (bid, ask, now)
        for t in [t for t in self.live if t["symbol"] == symbol]:
            self.track(t, bid, ask)
            why = e.exit_reason(t, bid, ask, mark, now)
            if why: self.close_now(t, why, bid, ask, now)

    @staticmethod
    def track(t, bid, ask):
        """Best and worst price an exit would have got while the trade was open (brief 11.2 step 5): the bid for a long, the ask for a short.
        Kept in memory and saved when the trade closes (a restart forgets the part before it)."""
        long = t["side"] == "long"
        px = float(bid if long else ask)
        good, bad = (max, min) if long else (min, max)
        t["best"], t["worst"] = good(t.get("best", px), px), bad(t.get("worst", px), px)

    def close_now(self, t, why, bid, ask, now):
        """Close an open trade at the live bid / ask (used for stop, target, liquidation and for the signal system's own exits)."""
        r = e.close_trade(t, why, bid, ask, t["tick"])
        t.update(exit=r["exit"], reason=why, net=r["net"], closed=now)
        self.live.remove(t)
        self.save(t)
        return t

    def reset_balances(self, now):
        """Close every open trade at its live price, then count balances from the start amount again. History is kept."""
        stale = [t["symbol"] for t in self.live if t["symbol"] not in self.quotes or now - self.quotes[t["symbol"]][2] > 3000]
        if stale: return "No live price for " + ", ".join(sorted(set(stale))) + ". Nothing was changed, try again."
        for t in list(self.live): self.close_now(t, "reset", *self.quotes[t["symbol"]][:2], now)
        for t in self.all:
            t["reset"] = True
            self.save(t)
        return None

    def opened_times(self, account):
        return [t["opened"] for t in self.all if t["account"] == account]

    def open_trades(self, account=None):
        return [t for t in self.live if account is None or t["account"] == account]

    def apply_funding(self, t, events, now):
        t["funding"] = e.funding_paid(t, [x for x in events if x.get("markPrice")], t["closed"] or now)
        if t["closed"] is not None:
            if t["reason"] != "liquidation":
                t["net"] = e.net_pnl(t["side"], t["entry"], t["exit"], t["qty"], t["funding"])
            t["settled"] = now - t["closed"] > 120_000
        self.save(t)

async def book(broker, market, names):
    url = "wss://fstream.binance.com/public/stream?streams=" + "/".join(f"{s.lower()}@bookTicker" for s in names)
    while True:
        try:
            async with connect(url) as ws:
                while True:
                    d = json.loads(await asyncio.wait_for(ws.recv(), 30))["data"]
                    if d["s"] in market.marks:
                        broker.on_price(d["s"], float(d["b"]), float(d["a"]), market.marks[d["s"]], int(time.time() * 1000))
        except Exception as err:
            log.warning("book stream reconnect: %r", err)
            await asyncio.sleep(2)

async def run(broker, market):
    task, names, funded = None, [], 0
    try:
        while True:
            wanted = sorted({t["symbol"] for t in broker.live})
            if wanted != names:
                if task: task.cancel()
                names, task = wanted, asyncio.create_task(book(broker, market, wanted)) if wanted else None
            elif task is not None and task.done():       # the quote stream must never be silently gone while a trade is open
                log.error("quote stream of the open trades ended (%r); starting it again", None if task.cancelled() else task.exception())
                task = asyncio.create_task(book(broker, market, wanted))
            if time.time() - funded > 60:
                funded = time.time()
                for t in [t for t in broker.all if not t["settled"]]:
                    try:
                        events = await asyncio.to_thread(get, f"/fapi/v1/fundingRate?symbol={t['symbol']}&startTime={t['opened']}&limit=100")
                        broker.apply_funding(t, events, int(time.time() * 1000))
                    except Exception as err:
                        log.warning("funding %s: %r", t["symbol"], err)
            await asyncio.sleep(1)
    finally:
        if task: task.cancel()                           # a restart of this loop (supervisor) must not leave a second stream behind
