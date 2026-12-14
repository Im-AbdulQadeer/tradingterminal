"""Signals, countdowns and their memory (brief 7). Pure rules plus a small SQLite store. No network, no orders.

A signal is created ONCE for one trigger candle (symbol, side, strategy, candle time). It has a server side expiry time that is
never moved: the countdown is `expires - server now`, so a wrong phone clock changes nothing (7.2). It ends early when price
leaves the entry zone, the stop level is touched, the setup breaks or major news comes. When it ends, a new chance is a NEW signal.
Every signal is also followed as a "shadow" trade without any balance, so the outcome of every setup is known, including the ones
no account took (7.5). The shadow durations also give the "expected trade length" of later signals (7.2)."""
import json, os, sqlite3, statistics, time
from . import engine as e
from .score import signal_word

DAY = 86_400_000
PKT = 5 * 3_600_000
WINDOWS = {"1m": (60, 120), "5m": (180, 300), "15m": (300, 900), "1h": (900, 2700)}      # entry time in seconds (7.2 starting values)
DEFAULT_LENGTH = {"1m": (40, 90), "5m": (600, 1500), "15m": (1800, 5400), "1h": (10800, 18000)}   # expected trade length, seconds (estimate)
FAST_BELOW = 60          # entry time under 60 s = FAST: only paper traded and logged
MIN_WINDOW = 20
MIN_SAMPLES = 10         # similar past trades needed before history replaces the default length
MAX_HOLD = 48 * 3_600_000
STRONG_MIN = 75
PRACTICE_BASE, PRACTICE_MIN, STEP_POINTS, STEP_HOURS = 60, 55, 2, 2
DAILY_TARGET = 30
B_IDLE_MS, B_FALLBACK_SCORE = 6 * 3_600_000, 70
SAME_SIDE = {"A": 12, "B": 3}   # at most this many open trades the same way (linked coins, brief 12)
KEEP_SIGNALS_MS = 3 * DAY
KEEP_SHADOW_MS = 14 * DAY
EVENT_KEEP = 500

def pkt_day_start(now_ms):
    """00:00 Pakistan time of the current Pakistan day, in UTC milliseconds."""
    return (now_ms + PKT) // DAY * DAY - PKT

# ---------------------------------------------------------------- timing

def entry_window(tf, atr_pct=None, tune=1.0):
    """Seconds this trade can still be opened (7.2). Calm market: the long end of the range; volatile (ATR percentile 1): the short end;
    above the 80th percentile it shrinks further, down to half, because the chance goes quickly. `tune` is for the step 7 tuning."""
    lo, hi = WINDOWS[tf]
    v = 0.5 if atr_pct is None else min(max(atr_pct, 0.0), 1.0)
    secs = hi - (hi - lo) * v
    if v > 0.8: secs *= 1 - (v - 0.8) * 2.5
    return max(MIN_WINDOW, int(round(secs * tune)))

def entry_zone(d, entry, stop, atr):
    """(low, high) of the price range in which this trade may still be opened: a little deeper than the plan entry (a better price)
    and at most a quarter ATR beyond it (chasing). Never deeper than half the distance to the stop."""
    risk = abs(entry - stop)
    deeper, chase = min(0.5 * risk, 0.5 * atr), min(0.25 * risk, 0.25 * atr)
    return (entry - deeper, entry + chase) if d > 0 else (entry - chase, entry + deeper)

def quantile_range(values):
    if len(values) < 2: return None
    q = statistics.quantiles(sorted(values), n=4)
    return q[0], q[2]

def expected_length(shadows, strategy, tf):
    """Typical length of similar past trades: the middle half (25% to 75%) of how long shadow trades of this strategy and chart lasted.
    Falls back to the same chart, then to the starting table. Always an estimate."""
    done = [s for s in shadows if s.get("duration_s") is not None]
    for key, rows in (("strategy", [s for s in done if s["strategy"] == strategy and s["tf"] == tf]), ("chart", [s for s in done if s["tf"] == tf])):
        if len(rows) >= MIN_SAMPLES:
            r = quantile_range([s["duration_s"] for s in rows])
            if r and r[1] > r[0]: return {"lo": int(r[0]), "hi": int(r[1]), "n": len(rows), "source": "history of similar " + key}
    lo, hi = DEFAULT_LENGTH[tf]
    return {"lo": lo, "hi": hi, "n": 0, "source": "starting table"}

def human_range(lo, hi):
    """'40 to 90 seconds', '10 to 25 minutes', '3 to 5 hours'."""
    if hi < 150: a, b, u = round(lo), round(hi), "seconds"
    elif hi < 7200: a, b, u = round(lo / 60), round(hi / 60), "minutes"
    else: a, b, u = lo / 3600, hi / 3600, "hours"
    f = lambda x: str(int(x)) if float(x).is_integer() else f"{x:.1f}"
    return f"{f(a)} to {f(b)} {u}" if f(a) != f(b) else f"about {f(a)} {u}"

def max_hold_ms(expected):
    """Longest the trade may stay open: four times the long end of the expected length, at least 30 minutes, never more than 48 hours."""
    return int(min(MAX_HOLD, max(1_800_000, 4 * expected["hi"] * 1000)))

# ---------------------------------------------------------------- creating and ending a signal

def new_signal(symbol, cand, result, kind, now_ms, expected, atr_pct, tune=1.0):
    """result = score.score() output. Returns the signal dict (not yet stored)."""
    d = 1 if cand["side"] == "long" else -1
    secs = entry_window(cand["tf"], atr_pct, tune)
    lo, hi = entry_zone(d, cand["entry"], cand["stop"], cand["atr"])
    return {"id": None, "symbol": symbol, "side": cand["side"], "strategy": cand["strategy"], "name": cand["name"], "tf": cand["tf"],
            "score": result["total"], "kind": kind, "fast": secs < FAST_BELOW, "practice_only": cand["practice_only"],
            "created": now_ms, "window_s": secs, "expires": now_ms + secs * 1000, "zone_lo": lo, "zone_hi": hi,
            "entry": cand["entry"], "stop": cand["stop"], "target": cand["target"], "rr": cand["rr"], "rr_net": cand["rr_net"],
            "trigger_t": cand["t"], "trigger": cand["trigger"], "reason": cand["reason"], "expected": expected,
            "max_hold_ms": cand.get("max_hold_ms") or max_hold_ms(expected),   # step 21: S9/S10 carry their own longest hold (24 hours)
            "own_max_hold_ms": cand.get("max_hold_ms"),
            "parts": [{"name": p["name"], "points": p["points"], "max": p["max"]} for p in result["parts"]],
            "checklist": result["checklist"], "status": "active", "end_reason": None, "end_detail": None, "ended": None,
            "trades": {}, "blocked": {}, "atr": cand["atr"], "word": signal_word(kind, cand["side"])}

def check(sig, price, now_ms, setup_ok=True, macro=None):
    """(reason, detail) when an active signal must end now, else None. reason is 'expired', 'price moved' or 'cancelled' (7.2)."""
    if sig["status"] != "active": return None
    d = 1 if sig["side"] == "long" else -1
    if now_ms >= sig["expires"]: return "expired", "The entry time ran out."
    if price is not None:
        if d * (price - sig["stop"]) <= 0: return "cancelled", "Price touched the stop level."
        if price > sig["zone_hi"]: return "price moved", "Price moved up out of the entry zone."
        if price < sig["zone_lo"]: return "price moved", "Price moved down out of the entry zone."
    if not setup_ok: return "cancelled", "The setup broke."
    if macro: return "cancelled", "Major news is due: " + macro["name"] + "."
    return None

def end(sig, reason, detail, now_ms):
    sig.update(status="ended", end_reason=reason, end_detail=detail, ended=now_ms)

# ---------------------------------------------------------------- shadow tracking (7.5)

def shadow_from_candidate(symbol, cand, now_ms):
    """A shadow trade of a candidate that makes no live signal (step 20: a strategy in the shadow stage, like S9).
    Followed with live prices exactly like the shadow of a signal, so its outcome is known."""
    return {"id": None, "signal_id": None, "symbol": symbol, "side": cand["side"], "strategy": cand["strategy"], "tf": cand["tf"],
            "score": None, "kind": "SHADOW", "entry": cand["entry"], "stop": cand["stop"], "target": cand["target"],
            "opened": now_ms, "closed": None, "result": None, "r": None, "duration_s": None, "trigger_t": cand["t"],
            "max_hold_ms": cand.get("max_hold_ms")}

def shadow_new(sig):
    return {"id": None, "signal_id": sig["id"], "symbol": sig["symbol"], "side": sig["side"], "strategy": sig["strategy"], "tf": sig["tf"],
            "score": sig["score"], "kind": sig["kind"], "entry": sig["entry"], "stop": sig["stop"], "target": sig["target"],
            "opened": sig["created"], "closed": None, "result": None, "r": None, "duration_s": None,
            "max_hold_ms": sig.get("own_max_hold_ms")}   # S9/S10 shadows use their own 24 hour cap

def shadow_step(sh, price, now_ms):
    """Follow one shadow trade with a live price. Returns True when it just finished. R includes fees and slippage (both ways)."""
    if sh["closed"] is not None or price is None: return False
    d = 1 if sh["side"] == "long" else -1
    result = "stop" if d * (price - sh["stop"]) <= 0 else "target" if d * (price - sh["target"]) >= 0 else \
             "time" if now_ms - sh["opened"] >= (sh.get("max_hold_ms") or MAX_HOLD) else None   # step 21: S9/S10 shadows cap at 24 hours
    if result is None: return False
    cost = float(2 * (e.TAKER + e.SLIPPAGE)) * sh["entry"]
    sh.update(closed=now_ms, result=result, exit=price, duration_s=(now_ms - sh["opened"]) / 1000,
              r=(d * (price - sh["entry"]) - cost) / (d * (sh["entry"] - sh["stop"])))
    return True

def shadow_stats(shadows, strategy=None, tf=None, kind=None):
    rows = [s for s in shadows if s["closed"] is not None and (strategy is None or s["strategy"] == strategy) and (tf is None or s["tf"] == tf)
            and (kind is None or s["kind"] == kind)]
    if not rows: return {"n": 0, "wins": 0, "win_rate": None, "avg_r": None}
    wins = sum(1 for s in rows if s["r"] > 0)
    return {"n": len(rows), "wins": wins, "win_rate": wins / len(rows), "avg_r": sum(s["r"] for s in rows) / len(rows)}

# ---------------------------------------------------------------- who may trade a signal (7.5)

def practice_floor(now_ms, opened_ms, target=DAILY_TARGET):
    """Lowest score A trades as PRACTICE today. Starts at 60. At each 2 hour mark of the Pakistan day, if A has opened fewer trades than
    its pace (30 a day), the floor drops by 2, never below 55. Starts again at 60 the next day. opened_ms: A's trade open times."""
    start = pkt_day_start(now_ms)
    steps = 0
    for k in range(1, 13):
        mark = start + k * STEP_HOURS * 3_600_000
        if mark > now_ms: break
        if sum(1 for t in opened_ms if start <= t <= mark) < target * k * STEP_HOURS / 24: steps += 1
    return max(PRACTICE_MIN, PRACTICE_BASE - STEP_POINTS * steps)

def b_idle(now_ms, last_open_ms, started_ms):
    """B has not opened any trade for 6 hours (counted from the last trade, or from when the service started)."""
    return now_ms - max(last_open_ms or 0, started_ms) >= B_IDLE_MS

def takes(account, sig, floor, idle):
    """Does this account trade this signal? A: STRONG, and PRACTICE from the (moving) floor. B: STRONG only, plus a score of 70 or more
    when B has been idle for 6 hours (1 USDT margin, never a practice-only strategy)."""
    if sig["status"] != "active": return False
    if account == "A": return sig["kind"] == "STRONG" or (sig["kind"] == "PRACTICE" and sig["score"] >= floor)
    if sig["kind"] == "STRONG": return True
    return bool(idle and sig["kind"] == "PRACTICE" and not sig["practice_only"] and sig["score"] >= B_FALLBACK_SCORE)

# ---------------------------------------------------------------- memory

class Book:
    """Signals, shadow trades and the event feed, kept in SQLite (JSON per row, like the trades). Active signals do not survive a restart:
    they are ended as 'cancelled' (the countdown is server side and a restart would have to restart it, which is not allowed)."""
    def __init__(self, path="data/signals.db", now_ms=None):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path)
        for t in ("signals", "shadow", "events"): self.db.execute(f"CREATE TABLE IF NOT EXISTS {t}(id INTEGER PRIMARY KEY, data TEXT)")
        now = int(time.time() * 1000) if now_ms is None else now_ms
        self.started = now
        self.signals, self.shadows, self.events, self.keys, self._live = [], [], [], set(), []
        for i, data in self.db.execute("SELECT id, data FROM signals ORDER BY id"):
            s = json.loads(data); s["id"] = i
            if s["created"] < now - KEEP_SIGNALS_MS: continue
            if s["status"] == "active": end(s, "cancelled", "The service restarted.", now); self._save("signals", s)
            self.signals.append(s); self.keys.add(self.key(s))
        for i, data in self.db.execute("SELECT id, data FROM shadow ORDER BY id"):
            s = json.loads(data); s["id"] = i
            if s["closed"] is None or s["closed"] > now - KEEP_SHADOW_MS: self.shadows.append(s)
        for i, data in self.db.execute("SELECT id, data FROM events ORDER BY id DESC LIMIT ?", (EVENT_KEEP,)):
            x = json.loads(data); x["id"] = i; self.events.insert(0, x)
        self.db.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT ?)", (EVENT_KEEP,))
        self.db.commit()

    @staticmethod
    def key(s): return (s["symbol"], s["side"], s["strategy"], s["trigger_t"])

    def _save(self, table, row):
        data = json.dumps({k: v for k, v in row.items() if k != "id"})
        row["id"] = self.db.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?)", (row.get("id"), data)).lastrowid
        self.db.commit()

    def seen(self, symbol, side, strategy, t): return (symbol, side, strategy, t) in self.keys

    def add(self, sig):
        self._save("signals", sig)
        self.signals.append(sig)
        self._live.append(sig)
        self.keys.add(self.key(sig))
        sh = shadow_new(sig)
        self._save("shadow", sh)
        self.shadows.append(sh)
        return sig

    def add_shadow(self, sh):
        """A shadow trade with no signal behind it (step 20). The trigger candle is marked seen, so one trigger makes one shadow."""
        self._save("shadow", sh)
        self.shadows.append(sh)
        self.keys.add((sh["symbol"], sh["side"], sh["strategy"], sh.get("trigger_t")))
        return sh

    def save(self, row):
        self._save("shadow" if "signal_id" in row else "signals", row)
        if row.get("status") and row["status"] != "active" and row in self._live: self._live.remove(row)

    def event(self, kind, text, now_ms, symbol=None, **more):
        x = {"id": None, "kind": kind, "text": text, "t": now_ms, "symbol": symbol, **more}
        self._save("events", x)
        self.events.append(x)
        del self.events[:-EVENT_KEEP]
        return x

    def active(self, symbol=None):
        return [s for s in self._live if s["status"] == "active" and (symbol is None or s["symbol"] == symbol)]

    def prune(self, now_ms):
        self.signals = [s for s in self.signals if s["created"] >= now_ms - KEEP_SIGNALS_MS or s["status"] == "active"]
        self.shadows = [s for s in self.shadows if s["closed"] is None or s["closed"] > now_ms - KEEP_SHADOW_MS]
        self.db.execute("DELETE FROM signals WHERE json_extract(data,'$.created') < ?", (now_ms - KEEP_SIGNALS_MS,))
        self.db.execute("DELETE FROM shadow WHERE json_extract(data,'$.closed') IS NOT NULL AND json_extract(data,'$.closed') < ?", (now_ms - KEEP_SHADOW_MS,))
        self.db.commit()
