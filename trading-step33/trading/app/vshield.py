"""Step 33: what viewers and the public must never get from the server. Our techniques stay ours.

A viewer (and a visitor who is not logged in) sees the normal things a trading platform shows: coin, price, chart, open and closed
trades, profit and loss, balance, Buy / Sell / Hold and the score number of a trade or signal. They never get: strategy names and rules,
how a score is made up, why an entry was taken (the reasons, parts and checklists), what a setup still needs before it triggers, the mistake
tags, the learning and Time Machine details, the Research and Knowledge data, or the exit rules behind a close (profit lock, trailing stop,
time limit, trend break, structure break).

This file is the data side. It is pure Python (no network, no files, no trading). main.py calls shape() on the JSON answer of every request of
a viewer, so a field that is hidden here is not sent at all (hiding it on the page alone would not be enough). The page side is vpages.py.
The owner never goes through this file: the owner's answers are exactly what they were.

Two layers, both here:
  1. shape(path, data): the answers that carry trade, signal or report details are rebuilt from a short list of allowed fields (a whitelist),
     so a field added to the trade or the signal later is hidden from viewers until somebody decides to show it.
  2. drop(): every field named in HIDDEN_KEYS is removed at any depth of any answer, a second lock under the first."""
import re

# ---------------------------------------------------------------- the words a viewer reads instead of our exit rules

CLOSE_TEXT = {"target": "Take profit hit", "stop": "Stop loss hit", "liquidation": "Liquidated", "closed": "Closed"}

def close_group(reason):
    """The viewer's word for how a trade ended: target, stop, liquidation or closed. A trailing stop and a break-even stop are stop exits.
    Every other ending (time limit, opposite signal, setup or trend break, bad news, reset) is just 'closed': how we decide to leave stays ours."""
    if reason == "target": return "target"
    if reason in ("stop", "trailing stop", "break-even"): return "stop"
    if reason == "liquidation": return "liquidation"
    return "closed"

def close_group_of_text(text):
    """The same for the plain sentence the History and the reports keep ('Take profit hit', 'Trailing stop hit', 'Closed: bad news' ...)."""
    low = str(text or "").lower()
    if low.startswith("take profit"): return "target"
    if low.startswith(("stop loss", "trailing stop", "stopped at the entry")): return "stop"
    if low.startswith("liquidated"): return "liquidation"
    return "closed"

def pick_reason(rows, group):
    """History filter 'Closed by' for a viewer: the viewer's four words, not our raw reasons (so Stop loss also finds the trailing and break-even stops)."""
    if group not in CLOSE_TEXT: return rows
    return [r for r in rows if close_group(r.get("reason")) == group]

def plain_end(reason):
    """How a signal ended, in words that give no rule away."""
    return "Time over" if "time" in str(reason or "").lower() else "Signal ended"

# ---------------------------------------------------------------- layer 2: fields that never leave the server for a viewer

HIDDEN_KEYS = frozenset({
    # strategy names and rules
    "strategy", "strategies", "by_strategy", "strategy_name", "practice_only", "unproven", "shadow", "no_partial", "own_rules",
    # how the score is made and the entry reasons
    "parts", "checklist", "grand", "b13", "kelly", "sides", "reason_signal", "why_opened", "need", "expected", "expected_lo", "expected_hi",
    "expected_text", "max_hold_ms", "max_hold_text", "sig_entry", "planned_entry", "atr", "floor", "win_chance", "cond", "safety", "analysis", "patterns",
    "limit_at",
    # exit rules, profit lock, trailing stop
    "partial", "lock_note", "lock_done", "trail", "target1", "stop0", "qty0", "best_r", "worst_r", "avg_r", "risk_units",
    # mistakes, lessons, learning, Time Machine
    "tags", "mistake", "mistakes", "tag_text", "lessons", "learning", "gate_on", "timemachine", "time_machine", "has_snapshot",
    # practice / strong classes
    "practice", "strong", "fast",
})

def drop(data):
    """`data` without any HIDDEN_KEYS field, at every depth. Returns a new structure; the input is not changed."""
    if isinstance(data, dict): return {k: drop(v) for k, v in data.items() if k not in HIDDEN_KEYS}
    if isinstance(data, list): return [drop(v) for v in data]
    return data

def leaks(data, path="$"):
    """Where a HIDDEN_KEYS field is still present (used by the tests and by lifecheck.py). [] when clean."""
    out = []
    if isinstance(data, dict):
        for k, v in data.items():
            if k in HIDDEN_KEYS: out.append(f"{path}.{k}")
            out += leaks(v, f"{path}.{k}")
    elif isinstance(data, list):
        for i, v in enumerate(data): out += leaks(v, f"{path}[{i}]")
    return out

def only(d, keys):
    return {k: d[k] for k in keys if isinstance(d, dict) and k in d}

# ---------------------------------------------------------------- layer 1: whitelists

TRADE_KEYS = ("id", "account", "symbol", "side", "opened", "closed", "entry", "exit", "stop", "target", "qty", "margin", "leverage", "notional",
              "liquidation", "funding", "net", "score", "tick",
              "risk_usdt", "locked_margin", "free_margin", "liq_distance_pct", "pnl_now", "roe_now", "equity", "realized")
ROW_KEYS = ("id", "account", "symbol", "coin", "side", "opened", "closed", "duration_s", "entry", "exit", "stop", "target", "qty", "margin", "leverage",
            "notional", "liquidation", "risk_usdt", "gross", "fees", "funding", "net", "roe", "result", "score", "best", "worst", "reset")
SIGNAL_KEYS = ("id", "symbol", "side", "score", "created", "expires", "window_s", "zone_lo", "zone_hi", "entry", "stop", "target", "rr", "rr_net",
               "status", "ended", "leverage", "liquidation", "traded")
FORMING_KEYS = ("symbol", "side", "score", "key_price", "entry", "stop", "target", "rr_net", "leverage", "liquidation")
CARD_KEYS = ("w", "side", "score", "exp", "pnl", "trade")
TIMER_KEYS = ("state", "estimate", "entry_at", "opened", "close_at", "close_lo_at", "close_hi_at", "len_lo", "len_hi", "len_text")
REPORT_KEYS = ("kind", "account", "period", "label", "start", "end", "created", "final", "balance_start", "balance_end", "all", "best_coin", "worst_coin",
               "by_coin", "days", "daily_limit", "limit_hit")
STAT_KEYS = ("n", "wins", "losses", "win_rate", "pf", "net", "fees", "funding", "avg_s", "best", "worst", "max_dd", "max_dd_pct")
COIN_BEST_KEYS = ("id", "net", "side", "closed")
NOTE_KEYS = ("id", "t", "type", "title", "body", "url", "symbol", "account", "tag", "push", "label")

def timers(t):
    """The two timer chips (entry time left, expected close): the clock times only. The time limit of the trade is ours."""
    return only(t, TIMER_KEYS) if isinstance(t, dict) else t

def trade(t):
    """One trade of the coin page: the plan and the profit or loss, nothing about the rules behind it. How it ended is one of four words."""
    out = only(t, TRADE_KEYS)
    if "reason" in t: out["reason"] = close_group(t["reason"]) if t["reason"] is not None else None
    return out

def row(r):
    """One History row. Strategy, kind, chart, the R numbers, the mistake tags and the profit-lock / trailing-stop story are left out."""
    out = only(r, ROW_KEYS)
    group = close_group(r.get("reason"))
    out["reason"], out["reason_text"] = group, CLOSE_TEXT[group]
    return out

def detail(r):
    """The History detail of one trade: the row, plus the candles before the entry for the small chart (without the chart name)."""
    out = row(r)
    snap = r.get("snap")
    if isinstance(snap, dict) and snap.get("bars"): out["snap"] = {"bars": snap["bars"]}
    return out

def margins(sig):
    """The margin each account puts on this signal, so the plan box can show the profit and loss in USDT without knowing the strategy."""
    score = sig.get("score") or 0
    return {"A": 10, "B": 2 if sig.get("strategy") == "S10" or score >= 85 else 1}

def signal(s):
    """A signal as a viewer sees it: direction, score, entry zone, entry, target, stop, leverage, liquidation, the countdown. No strategy, no
    reasons, no kind, no why it was not traded."""
    if not isinstance(s, dict): return s
    out = only(s, SIGNAL_KEYS)
    out["margin"] = margins(s)
    out["word"] = s.get("word") if s.get("word") in ("BUY", "SELL") else "WAIT"
    out["timers"] = timers(s.get("timers"))
    if s.get("status") != "active" and ("end_reason" in s or "ended" in s):
        out["end_reason"], out["end_detail"] = plain_end(s.get("end_reason")), ""
    return out

def forming(f):
    if not isinstance(f, dict): return f
    out = only(f, FORMING_KEYS)
    out["timers"] = timers(f.get("timers"))
    return out

def card(c):
    """A Home box: the word, the side, the score number, the countdown, the profit or loss, the timers. The reason words are plain."""
    out = only(c, CARD_KEYS)
    out["timers"] = timers(c.get("timers"))
    out["why"] = "Trade is open." if c.get("w") == "HOLD" else "Trade closed." if c.get("w") == "CLOSE" else None
    if isinstance(c.get("ended"), dict): out["ended"] = {"reason": plain_end(c["ended"].get("reason")), "t": c["ended"].get("t")}
    return out

# ---------------------------------------------------------------- one function per answer

def _signals(d):
    out = {k: v for k, v in d.items() if k not in ("cards", "scan")}
    out["cards"] = {s: card(c) for s, c in (d.get("cards") or {}).items()}
    return out

def _signal_one(d):
    out = only(d, ("symbol", "ready", "server_now", "news", "news_ok"))
    out["signal"], out["ended"] = signal(d.get("signal")), signal(d.get("ended"))
    out["forming"] = [forming(f) for f in d.get("forming") or []]
    n = d.get("notice")
    out["notice"] = {"reason": "Trade closed", "price": n.get("price"), "until": n.get("until"), "net": n.get("net")} if isinstance(n, dict) else None
    t = d.get("trade")
    out["trade"] = {**only(t, ("seconds_in_trade", "expected_remaining_s")), "timers": timers(t.get("timers"))} if isinstance(t, dict) else None
    return out

def _upcoming(d):
    out = {k: v for k, v in d.items() if k not in ("practice",)}
    out["items"] = [forming(x) for x in d.get("items") or []]
    out["signals"] = [signal(x) for x in d.get("signals") or []]
    return out

def _market(d):
    out = {}
    for s, row_ in (d.get("coins") or {}).items():
        r = dict(row_)
        if r.get("eligible") is False: r["why"] = "not available for trading"
        out[s] = r
    return {**d, "coins": out}

def _coins(d):
    return {**d, "removed": {s: "not available for trading" for s in (d.get("removed") or {})}} if "removed" in d else d

def _coin(d):
    out = dict(d)
    if d.get("removed"): out["removed"] = "not available for trading"
    out["open"] = trade(d["open"]) if isinstance(d.get("open"), dict) else d.get("open")
    out["trades"] = [trade(t) for t in d.get("trades") or []]
    return out

def _coin_history(d):
    """The closed trades of one coin: only the totals. The split by strategy is ours."""
    total = dict(d.get("total") or {})
    for k in ("best", "worst"):
        if isinstance(total.get(k), dict): total[k] = only(total[k], COIN_BEST_KEYS)
    return {**only(d, ("now", "rate", "symbol", "account")), "total": total, "strategies": []}

def _overlays(d):
    """The chart drawings a viewer gets: the standard indicator lines and the support / resistance zones and key levels. The pattern, order
    block, structure and signal drawings are our reading of the chart and are sent empty."""
    if not isinstance(d, dict) or not d.get("ok"): return d
    zones = [only(z, ("low", "high", "side", "t0", "t1")) for z in d.get("zones") or []]
    out = {**only(d, ("ok", "n", "first", "last", "tf_min", "series", "levels")), "zones": zones}
    for k in ("gaps", "blocks", "breakers", "sweeps", "unicorns", "candles", "shapes", "breakouts", "retests", "poles"): out[k] = []
    out["golden"] = None
    out["structure"] = {"events": [], "swings": []}
    out["counts"] = {k: 0 for k in ("zones", "levels", "gaps", "blocks", "breakers", "sweeps", "unicorns", "candles", "shapes", "breakouts", "retests", "poles", "structure", "golden")}
    out["counts"]["zones"], out["counts"]["levels"] = len(zones), len(d.get("levels") or [])
    return out

def _history(d):
    out = dict(d)
    out["rows"] = [row(r) for r in d.get("rows") or []]
    out["summary"] = only(d.get("summary") or {}, STAT_KEYS)
    out.pop("mistakes", None)
    return out

def _history_one(d):
    return {**d, "trade": detail(d["trade"])} if isinstance(d.get("trade"), dict) else d

def _stats(s):
    return only(s, STAT_KEYS) if isinstance(s, dict) else s

def report(r):
    """One daily or weekly report: balance, trades, wins, profit and loss, fees, best and worst coin, the days. The split by strategy, the
    strong / practice tables, the mistakes, the lessons and the shadow results are ours."""
    out = only(r, REPORT_KEYS)
    out["all"] = _stats(r.get("all"))
    exits = {}
    for x in r.get("exits") or []:
        g = close_group_of_text(x.get("key"))
        e = exits.setdefault(g, {"key": CLOSE_TEXT[g], "n": 0, "wins": 0, "net": 0.0})
        e["n"] += x.get("n", 0); e["wins"] += x.get("wins", 0); e["net"] = round(e["net"] + x.get("net", 0.0), 8)
    out["exits"] = sorted(exits.values(), key=lambda x: (-x["net"], x["key"]))
    return out

def _reports(d):
    return {**d, "live": report(d["live"]) if isinstance(d.get("live"), dict) else d.get("live")}

def _report_one(d):
    return {**d, "report": report(d["report"])} if isinstance(d.get("report"), dict) else d

_NOTE_CLOSED = re.compile(r"(Closed another way: )([^.]*)\.")

def plain_note(n):
    """A notification as a viewer gets it. 'Closed another way: time limit' tells our exit rules, so only the four words are left."""
    out = only(n, NOTE_KEYS)
    def words(m):
        return CLOSE_TEXT[close_group(m.group(2).strip().replace("stopped at break-even", "break-even").replace("liquidated", "liquidation"))] + "."
    if isinstance(out.get("body"), str): out["body"] = _NOTE_CLOSED.sub(words, out["body"])
    return out

def _notes(d):
    out = dict(d)
    if isinstance(d.get("items"), list): out["items"] = [plain_note(n) for n in d["items"]]
    return out

ROUTES = {"/api/signals": _signals, "/api/upcoming": _upcoming, "/api/market": _market, "/api/coins": _coins, "/api/history": _history,
          "/api/reports": _reports, "/api/report": _report_one, "/api/notifications": _notes, "/api/notifications/poll": _notes}

def shape(path, data):
    """What a viewer gets for this answer. `path` is the URL path without the query. An unknown path still goes through drop()."""
    if not isinstance(data, (dict, list)): return data
    fn = ROUTES.get(path)
    if fn is None:
        if path.startswith("/api/signal/"): fn = _signal_one
        elif path.startswith("/api/overlays/"): fn = _overlays
        elif path.startswith("/api/history/"): fn = _history_one
        elif path.startswith("/api/coin/"): fn = _coin_history if path.endswith("/history") else _coin
    if fn is not None and isinstance(data, dict): data = fn(data)
    return drop(data)

# ---------------------------------------------------------------- notifications written for viewers

def note_for_viewers(note):
    """The notification text stored and pushed to viewers (push.emit_viewers): same as the owner's, with our exit words made plain."""
    return {**note, "body": plain_note(note)["body"]} if isinstance(note.get("body"), str) else dict(note)
