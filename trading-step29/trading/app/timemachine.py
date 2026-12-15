"""Step 20, part 9: the Time Machine. A reality check that never opens a trade.

A plan (coin, LONG/SHORT, entry, target, stop, leverage, margin) is replayed up to 10,000 times over the last 60 days
of real 5-minute Binance Futures candles, with a fixed seed so the run can be repeated. In each replay the plan is
entered at a random candle's close, with the stop, target and liquidation moved by the same amount, so the plan's
shape (the distances in percent) stays the same; what changes is the market that follows. Each following candle checks
liquidation first, then the stop, then the target. 0.05% fees plus funding apply (funding at the resting 0.01% per
8 hours). A replay that reaches no level in 24 hours times out and is valued at the last close.

The report shows target / stop / liquidation percentages, expectancy, median times to target and stop, a P&L
histogram, plus a real-history check over the same 60 days: every time the price actually touched the plan's entry,
the plan is followed from the next candle with the same checks. The report warns when the stop is beyond the
liquidation price (the trade would be liquidated before the stop could save it). Runs are saved and can be re-opened.
"""
import json, os, random, sqlite3, statistics, time
from decimal import Decimal as D
from . import engine as e

PATH = "data/timemachine.db"
DAYS = 60
MAX_REPLAYS = 10000
MAX_BARS = 288          # 24 hours of 5 minute candles: a replay that reaches no level in that time times out
TAKER = 0.0005          # 0.05% a side, the same fee the paper trades pay
FUNDING_RATE = 0.0001   # the resting funding rate, 0.01% per 8 hours


def qty_of(plan):
    return plan["margin"] * plan["leverage"] / plan["entry"]


def liquidation_of(plan):
    return float(e.liquidation(plan["side"], D(str(plan["entry"])), D(str(qty_of(plan))), D(str(plan["margin"]))))


def stop_beyond_liquidation(plan):
    """True when the stop is past the liquidation price: the trade would be liquidated before the stop could save it."""
    d = 1 if plan["side"] == "long" else -1
    return d * (plan["stop"] - liquidation_of(plan)) <= 0


def _outcome(plan, bars, i, stop, target, liq):
    """Follow one entry from candle i+1. Returns (result, bars_held, exit_price). Liquidation first, then stop, then target."""
    d = 1 if plan["side"] == "long" else -1
    for j in range(i + 1, min(len(bars), i + 1 + MAX_BARS)):
        _t, _o, h, l, c, _v = bars[j]
        if d > 0:
            if l <= liq: return "liquidation", j - i, liq
            if l <= stop: return "stop", j - i, stop
            if h >= target: return "target", j - i, target
        else:
            if h >= liq: return "liquidation", j - i, liq
            if h >= stop: return "stop", j - i, stop
            if l <= target: return "target", j - i, target
    return "timeout", min(MAX_BARS, len(bars) - 1 - i), bars[min(len(bars) - 1, i + MAX_BARS)][4]


def _net(plan, entry, exit_price, bars_held, qty):
    d = 1 if plan["side"] == "long" else -1
    hours = bars_held * 5 / 60
    funding = d * qty * entry * FUNDING_RATE * (hours / 8)     # longs pay when the rate is positive, shorts receive
    return d * (exit_price - entry) * qty - (entry + exit_price) * qty * TAKER - funding


def simulate(bars, plan, n=MAX_REPLAYS, seed=12345):
    """The random replays. Each replay enters at a random candle's close with the plan's levels moved by the same
    amount, so the plan's shape is the same and only the market that follows changes."""
    if len(bars) < 2: raise ValueError("not enough candles to replay")
    d = 1 if plan["side"] == "long" else -1
    qty = qty_of(plan)
    liq0 = liquidation_of(plan)
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        i = rng.randrange(0, len(bars) - 1)
        shift = bars[i][4] - plan["entry"]
        result, held, exit_price = _outcome(plan, bars, i, plan["stop"] + shift, plan["target"] + shift, liq0 + shift)
        rows.append({"result": result, "bars": held, "net": _net(plan, bars[i][4], exit_price, held, qty)})
    return _summarise(rows, n, seed)


def real_history(bars, plan):
    """The real-history check: every time the price actually touched the plan's entry, the plan is followed from the
    next candle with the same checks."""
    qty = qty_of(plan)
    liq = liquidation_of(plan)
    rows = []
    for i, b in enumerate(bars[:-1]):
        if b[3] <= plan["entry"] <= b[2]:      # the entry price was inside this candle's range
            result, held, exit_price = _outcome(plan, bars, i, plan["stop"], plan["target"], liq)
            rows.append({"result": result, "bars": held, "net": _net(plan, plan["entry"], exit_price, held, qty)})
    return _summarise(rows, len(rows), None)


def _summarise(rows, n, seed):
    def pct(result): return round(100 * sum(1 for r in rows if r["result"] == result) / len(rows), 1) if rows else 0.0
    def median_min(result):
        times = sorted(r["bars"] * 5 for r in rows if r["result"] == result)
        return statistics.median(times) if times else None
    nets = [r["net"] for r in rows]
    hist = []
    if nets:
        lo, hi = min(nets), max(nets)
        if hi > lo:
            w = (hi - lo) / 10
            hist = [{"lo": round(lo + k * w, 4), "hi": round(lo + (k + 1) * w, 4),
                     "n": sum(1 for x in nets if lo + k * w <= x < lo + (k + 1) * w or (k == 9 and x == hi))} for k in range(10)]
        else:
            hist = [{"lo": round(lo, 4), "hi": round(hi, 4), "n": len(nets)}]
    return {"n": n, "seed": seed, "target_pct": pct("target"), "stop_pct": pct("stop"),
            "liquidation_pct": pct("liquidation"), "timeout_pct": pct("timeout"),
            "expectancy": round(sum(nets) / len(nets), 4) if nets else None,
            "median_min_to_target": median_min("target"), "median_min_to_stop": median_min("stop"),
            "histogram": hist}


def run(bars, plan, n=MAX_REPLAYS, seed=12345):
    """One full Time Machine run: the random replays plus the real-history check, with the stop warning."""
    for k in ("coin", "side", "entry", "target", "stop", "leverage", "margin"):
        if plan.get(k) is None: raise ValueError(f"the plan needs {k}")
    d = 1 if plan["side"] == "long" else -1
    if d * (plan["entry"] - plan["stop"]) <= 0: raise ValueError("the stop is on the wrong side of the entry")
    if d * (plan["target"] - plan["entry"]) <= 0: raise ValueError("the target is on the wrong side of the entry")
    return {"plan": plan, "bars": len(bars), "warn_stop_beyond_liquidation": stop_beyond_liquidation(plan),
            "sim": simulate(bars, plan, n, seed), "real": real_history(bars, plan)}


def light_check(bars, plan, n=200):
    """Step 29 final: the Time Machine as a fast pre-trade check. Replays the plan shape 200 times over
    the 5 minute bars already in memory (no download, no 10,000 runs), so it costs milliseconds on the
    small server. Returns the simulate() summary, or None when there are not enough bars to judge -
    the caller then lets the trade through (no data is not a failed check)."""
    if not bars or len(bars) < 60: return None
    try:
        return simulate(bars, plan, n=n, seed=777)
    except (ValueError, ZeroDivisionError):
        return None

class Store:
    """Saved Time Machine runs (data/timemachine.db, not in the daily backup)."""

    def __init__(self, path=None):
        path = path or PATH
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, created INT, plan TEXT, stats TEXT, state TEXT)")
        self.db.commit()

    def new_run(self, plan, now=None):
        cur = self.db.execute("INSERT INTO runs(created, plan, stats, state) VALUES(?,?,?, 'running')",
                              (now or int(time.time() * 1000), json.dumps(plan), "{}"))
        self.db.commit()
        return cur.lastrowid

    def finish_run(self, rid, stats, state="done", now=None):
        self.db.execute("UPDATE runs SET stats=?, state=? WHERE id=?", (json.dumps(stats), state, rid))
        self.db.commit()

    def runs(self, limit=20):
        out = []
        for i, created, plan, stats, state in self.db.execute("SELECT id, created, plan, stats, state FROM runs ORDER BY id DESC LIMIT ?", (limit,)):
            out.append({"id": i, "created": created, "plan": json.loads(plan), "stats": json.loads(stats or "{}"), "state": state})
        return out

    def run(self, rid):
        row = self.db.execute("SELECT id, created, plan, stats, state FROM runs WHERE id=?", (rid,)).fetchone()
        if not row: return None
        i, created, plan, stats, state = row
        return {"id": i, "created": created, "plan": json.loads(plan), "stats": json.loads(stats or "{}"), "state": state}
