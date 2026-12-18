"""Paper accounts in SQLite. open() is for the signal system (step 6) only; there are no order buttons."""
import asyncio, json, logging, sqlite3, time
from decimal import Decimal as D
from websockets.asyncio.client import connect
from . import engine as e, trail
from .market import get

MONEY = ("entry", "stop", "target", "qty", "margin", "notional", "liquidation", "funding", "tick", "exit", "net",
         "target1", "stop0", "qty0", "risk0", "realized", "lot_step", "min_qty")       # step 20: the original stop / size / risk, profit already taken. Step 32: target1 is the +1R price; the coin's lot step and smallest order, to split the half on the lot grid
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
            t.update({k: D(t[k]) for k in MONEY if t.get(k) is not None}, id=i)
            self.all.append(t)
        self.live = [t for t in self.all if t["closed"] is None]
        self.quotes = {}  # symbol -> (bid, ask, time ms), only for coins with an open trade

    def save(self, t):
        data = json.dumps({k: v for k, v in t.items() if k != "id"}, default=str)
        t["id"] = self.db.execute("INSERT OR REPLACE INTO trades VALUES(?,?)", (t.get("id"), data)).lastrowid
        self.db.commit()

    def summary(self, account, now):
        # step 29/30: account switching asked for this again and again; it is kept for one second per account.
        # A trade opening, closing, partial close, or live quote update changes the fingerprint immediately.
        q_finger = tuple((t["symbol"], self.quotes.get(t["symbol"]), t.get("realized") or D(0))
                         for t in self.live if t["account"] == account)
        finger = (account, now // 1000, len(self.all), len(self.live), q_finger)
        hit = getattr(self, "_summary_cache", {}).get(account)
        if hit and hit[0] == finger: return hit[1]
        out = self._summary(account, now)
        self._summary_cache = {**getattr(self, "_summary_cache", {}), account: (finger, out)}
        return out

    def _summary(self, account, now):
        start = e.ACCOUNTS[account]["start"]
        done = [t for t in self.all if t["account"] == account and t["closed"] is not None and not t.get("reset")]
        mine = [t for t in self.live if t["account"] == account]
        realized = sum((t.get("realized") or D(0)) for t in mine)      # step 20: a sold half counts straight away, before the trade closes
        realised = sum((t["net"] for t in done), D(0)) + realized
        balance = start + realised
        used_margin = sum((t["margin"] for t in mine), D(0))
        available = balance - used_margin
        today_real = sum((t.get("realized") or D(0)) for t in mine if t.get("partial") and pkt_day(t["partial"]["t"]) == pkt_day(now))
        today_pnl = sum((t["net"] for t in self.all if t["account"] == account and t["closed"] is not None and not t.get("reset") and pkt_day(t["closed"]) == pkt_day(now)), D(0)) + today_real   # step 29 fix: pre-reset trades are history only, so a same-day reset clears the daily loss limit
        unrealised = D(0)
        if mine:
            parts = []
            for t in mine:
                q = self.quotes.get(t["symbol"])
                if not q or now - q[2] > 3000:
                    unrealised = None
                    break
                parts.append(e.close_trade(t, "now", q[0], q[1], t["tick"])["net"])
            if unrealised is not None:
                unrealised = sum(parts, D(0))
        equity = None if unrealised is None else balance + unrealised
        return dict(balance=balance, today_pnl=today_pnl, used_margin=used_margin, open={t["symbol"] for t in mine},
                    starting=start, available=available, invested=used_margin, realised=realised,
                    unrealised=unrealised, equity=equity, closed=len(done))

    def losses_in_row(self, account, symbol, now):
        n = 0
        for t in sorted((t for t in self.all if t["closed"] is not None and not t.get("reset")), key=lambda t: -t["closed"]):   # step 29 fix: reset clears the coin cooldown too
            if (t["account"], t["symbol"]) != (account, symbol) or pkt_day(t["closed"]) != pkt_day(now): continue
            if t["net"] >= 0: break
            n += 1
        return n

    def open(self, account, symbol, side, stop, target, score, bid, ask, rules, coin, now, extra=None, margin=None, leverage=None):
        state = {**self.summary(account, now), "losses_in_row": self.losses_in_row(account, symbol, now)}
        margin = e.dec(margin) if margin is not None else e.planned_margin(account, score)   # step 21: Trend Momentum sizing overrides
        why = e.block_reason(account, state, symbol, margin, coin.get("change"), coin.get("delayed", True),
                             (ask - bid) / ((ask + bid) / 2))
        if why: raise e.Skip(why)
        t = e.open_trade(side, bid, ask, stop, target, margin, leverage or e.ACCOUNTS[account]["leverage"], rules, now)
        t.update(account=account, symbol=symbol, tick=rules["tick"], closed=None, net=None, exit=None, reason=None, settled=False)
        # step 20: the original size, stop and risk (the stop moves later, but R and the first target are counted on the plan);
        # the first target, the profit already taken (none yet) and the stop moves (none yet)
        t.update(qty0=t["qty"], stop0=t["stop"], risk0=abs(t["entry"] - t["stop"]),
                 target1=trail.lock_price(t["entry"], t["stop"], side), realized=D(0), partial=None, trail=[],
                 lot_step=rules["step"], min_qty=rules["min_qty"])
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
            # step 20: the risk, margin and liquidation numbers of the open trade, all from the live trade and market data
            entry, stop, qty = float(t["entry"]), float(t["stop"]), float(t["qty"])
            summ = self.summary(account, now)      # its balance already counts a half already sold
            out["open"].update(risk_usdt=round(abs(entry - stop) * qty, 4), locked_margin=float(t["margin"]),
                                free_margin=round(float(summ["balance"]) - float(summ["used_margin"]), 4),
                                liq_distance_pct=round(100 * abs(float(t["liquidation"]) - q[0]) / q[0], 2) if q and q[0] else None)
            if q and now - q[2] <= 3000:
                r = e.close_trade(t, "now", q[0], q[1], t["tick"])
                realized = float(t.get("realized") or 0)      # step 20: a half already sold counts in the profit shown now
                margin0 = float(t.get("qty0") or t["qty"]) * float(t["entry"]) / t["leverage"]
                out["open"].update(pnl_now=float(r["net"]) + realized, roe_now=(float(r["net"]) + realized) / margin0 * 100,
                                    equity=round(float(summ["balance"]) + float(r["net"]), 4))
        return out

    def on_price(self, symbol, bid, ask, mark, now):
        self.quotes[symbol] = (bid, ask, now)
        for t in [t for t in self.live if t["symbol"] == symbol]:
            self.track(t, bid, ask)
            self.maybe_partial(t, bid, ask, now)      # step 20: half the trade is sold at the first target
            why = e.exit_reason(t, bid, ask, mark, now)
            if why: self.close_now(t, self.close_reason(t, why), bid, ask, now)

    @staticmethod
    def close_reason(t, why):
        """What a stop exit is called in History and in notifications (step 20): a stop that was moved to the entry price
        is a break-even exit, a stop that was trailed behind a swing is a trailing stop exit, an untouched stop is a stop loss.
        The moves saved with the trade say which stop was hit; the tick tolerance covers the grid rounding of the entry price."""
        if why != "stop": return why
        reasons = [m.get("reason") for m in (t.get("trail") or [])]
        if "trailing stop" in reasons: return "trailing stop"
        if "break-even" in reasons: return "break-even"
        if abs(float(t["stop"]) - float(t["entry"])) <= float(t.get("tick") or 0): return "break-even"
        return "stop"

    def maybe_partial(self, t, bid, ask, now):
        """Step 32, profit lock. When the price reaches +1R (profit equal to the risk the trade opened with), sell half of the
        trade at market with the fees applied, and move the stop of the half that stays to the entry price (break-even).
        Once per trade, long and short, both accounts, every strategy. The sold half counts in the balance straight away
        and its margin is freed; the other half runs on with the same entry and target and the trailing and time exits.
        A trade too small to split on the coin's lot grid (half or the rest under the smallest order) only gets the
        break-even stop, and says so."""
        price = bid if t["side"] == "long" else ask
        if not trail.partial_due(t, price): return
        stop0 = t.get("stop0") or t["stop"]
        r_now = trail.r_multiple(price, t["entry"], stop0, t["side"])
        half = t["qty"] / 2
        step, min_qty = t.get("lot_step"), t.get("min_qty")
        if step:
            half = e.to_step(half, step)
            if half < (min_qty or step) or t["qty"] - half < (min_qty or step): half = D(0)
        if half <= 0:
            t["lock_done"] = True
            t["lock_note"] = "too small to split into two orders; the stop was moved to break-even only"
        else:
            exit_price = e.fill(t["side"], bid, ask, t["tick"], opening=False)
            net = e.net_pnl(t["side"], t["entry"], exit_price, half, D(0))
            t["partial"] = {"qty": float(half), "price": float(exit_price), "net": float(net), "r": round(r_now, 4), "lock": True,
                            "fees": float((t["entry"] + exit_price) * half * e.TAKER), "t": now}
            t["realized"] = (t.get("realized") or D(0)) + net
            t["qty"] = t["qty"] - half
            t["margin"] = t["qty"] * t["entry"] / t["leverage"]
            t["notional"] = t["qty"] * t["entry"]
            t["liquidation"] = e.liquidation(t["side"], t["entry"], t["qty"], t["margin"])
        d = 1 if t["side"] == "long" else -1
        if d * (t["entry"] - t["stop"]) > 0:        # only ever tighter: a stop already at the entry or beyond it stays where it is
            self.move_stop(t, t["entry"], "break-even", now)
        else:
            self.save(t)

    def move_stop(self, t, new_stop, reason, now):
        """Step 20: move the stop of an open trade and remember the move (time, old and new stop, plain reason). The stop
        is kept on the tick grid; the caller decides whether the move tightens it (trail.trail_actions)."""
        new_stop = e.to_step(D(new_stop), t["tick"], up=t["side"] == "short")
        t.setdefault("trail", []).append({"t": now, "old": float(t["stop"]), "new": float(new_stop), "reason": reason})
        t["stop"] = new_stop
        self.save(t)

    @staticmethod
    def track(t, bid, ask):
        """Best and worst price an exit would have got while the trade was open (brief 11.2 step 5): the bid for a long, the ask for a short.
        Kept in memory and saved when the trade closes (a restart forgets the part before it)."""
        long = t["side"] == "long"
        px = float(bid if long else ask)
        good, bad = (max, min) if long else (min, max)
        t["best"], t["worst"] = good(t.get("best", px), px), bad(t.get("worst", px), px)

    def close_now(self, t, why, bid, ask, now):
        """Close an open trade at the live bid / ask (used for stop, target, liquidation and for the signal system's own exits).
        Step 20: the profit of a half already sold is part of the trade's result, so the two halves add up to this net."""
        r = e.close_trade(t, why, bid, ask, t["tick"])
        total = (t.get("realized") or D(0)) + r["net"]
        t.update(exit=r["exit"], reason=why, net=total, closed=now, realized=D(0))
        self.live.remove(t)
        self.save(t)
        return t

    def reset_balances(self, now, accounts=None):
        """Close open trades at live price, then count balances from the start amount again. History is kept.
        Step 32+: accounts limits the reset to those accounts ("A", "B", or both when None);
        the other account's open trades, balance and today P&L are untouched."""
        accounts = set(accounts) if accounts else {"A", "B"}
        mine = [t for t in self.live if t["account"] in accounts]
        stale = [t["symbol"] for t in mine if t["symbol"] not in self.quotes or now - self.quotes[t["symbol"]][2] > 3000]
        if stale: return "No live price for " + ", ".join(sorted(set(stale))) + ". Nothing was changed, try again."
        for t in mine: self.close_now(t, "reset", *self.quotes[t["symbol"]][:2], now)
        for t in self.all:
            if t["account"] in accounts:
                t["reset"] = True
                self.save(t)
        self._summary_cache = {}
        return None

    def opened_times(self, account):
        return [t["opened"] for t in self.all if t["account"] == account]

    def open_trades(self, account=None):
        return [t for t in self.live if account is None or t["account"] == account]

    def apply_funding(self, t, events, now):
        t["funding"] = e.funding_paid(t, [x for x in events if x.get("markPrice")], t["closed"] or now)
        if t["closed"] is not None:
            if t["reason"] != "liquidation":
                # step 20: the net is the sold half (already counted, funding not split) plus the remaining half at the funding now
                base = e.net_pnl(t["side"], t["entry"], t["exit"], t["qty"], t["funding"])
                t["net"] = base + D(str(t["partial"]["net"])) if t.get("partial") else base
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
