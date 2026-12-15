"""Daily and weekly reports (brief 13.4). One report = one sub-terminal, one Pakistan-time period.

  daily   one Pakistan day (00:00 to 24:00 PKT), written at 00:05 PKT the next day
  weekly  Monday 00:00 to Sunday 24:00 PKT, written at 00:05 PKT on the next Monday

A report holds trades, wins, losses, win rate, profit factor, drawdown, net P/L, fees, best and worst coin, results by strategy and
by way of closing, the mistake counts, plain lessons, and the shadow results (setups no account traded). Numbers are USDT; the page
adds PKR (approximate). A report is written once and then kept as it was: if the service was down at 00:05, the missing reports are
written as soon as it is up again (only the last 31 days and 8 weeks are filled in). The same builder gives the live "so far"
report for today and this week. Nothing here sends anything anywhere: it only reads the finished trades.

Not measured here (said on the page): mistake tags need facts saved at entry, so older trades have fewer tags."""
import json, math, os, sqlite3, time
from . import engine as e, tradelog as tl

DUE_AFTER_MS = 5 * 60_000        # reports are written 5 minutes after the period ends (00:05 PKT)
BACK_DAYS, BACK_WEEKS = 31, 8
WAIT_FUNDING_MS = 10 * 60_000   # a trade closed less than this long ago, with funding not settled yet, holds its report back
MIN_LESSON = 2                   # a mistake needs at least this many losing trades to be called a lesson

def week_start(day): return day - (day + 3) % 7      # Monday of the Pakistan week (day 0, 1 Jan 1970, was a Thursday)

def period(kind, day):
    """(key, label, start_ms, end_ms) of the daily report of Pakistan day `day`, or of the weekly report of the week that contains it."""
    if kind == "daily":
        return tl.day_text(day), tl.day_label(day), tl.pkt_day_start(day), tl.pkt_day_start(day + 1)
    mon = week_start(day)
    return tl.day_text(mon), f"Week {tl.day_label(mon)} to {tl.day_label(mon + 6)}", tl.pkt_day_start(mon), tl.pkt_day_start(mon + 7)

def lessons(rows):
    """Plain sentences: which mistakes were more common among the losing trades than among the winning ones. Evidence is small in one day."""
    losses, wins = [r for r in rows if r["result"] == "loss"], [r for r in rows if r["result"] == "win"]
    if not rows: return ["No closed trades in this period."]
    if not losses: return ["No losing trade in this period."]
    out = []
    for x in tl.tag_table(rows):
        if x["n_loss"] < MIN_LESSON: continue
        ws = x["win_share"] or 0
        if x["loss_share"] > ws:
            out.append(f"{x['text']} It was found in {x['n_loss']} of {len(losses)} losing trades"
                       + (f" and in {x['n_win']} of {len(wins)} winning trades." if wins else ", and no winning trade had it."))
    if not out: out.append("No mistake stood out. Mistake tags need facts saved at entry, and a short period holds few trades.")
    return out[:4]

def by_key(rows, key):
    out = {}
    for r in rows: out.setdefault(r[key] or "n/a", []).append(r)
    return sorted(({"key": k, "n": len(v), "wins": sum(1 for r in v if r["net"] > 0), "net": round(sum(r["net"] for r in v), 8)} for k, v in out.items()),
                  key=lambda x: (-x["net"], x["key"]))

def shadow_part(shadows, start_ms, end_ms):
    """Setups nobody traded (shadow tracking, 7.5), finished inside the period, by kind. R already includes fees and slippage."""
    out = {}
    for kind in ("STRONG", "PRACTICE"):
        rows = [s for s in shadows if s.get("closed") is not None and start_ms <= s["closed"] < end_ms and s.get("kind") == kind and s.get("r") is not None]
        wins = sum(1 for s in rows if s["r"] > 0)
        out[kind] = {"n": len(rows), "wins": wins, "win_rate": wins / len(rows) if rows else None, "avg_r": sum(s["r"] for s in rows) / len(rows) if rows else None}
    return out

def build(rows, shadows, account, kind, day, now_ms=None, final=True):
    """The report of one account and period. rows: ALL finished rows of the account (the balance at the start needs the older ones)."""
    key, label, start, end = period(kind, day)
    cfg = e.ACCOUNTS[account]
    # step 29: trades from before a balance reset are history only. The dashboard balance counts from the
    # start amount again after a reset, so the report chain must do the same (it showed 941.57 while the
    # dashboard showed 997.10). Reset-flagged rows are left out of the base and of the period alike.
    rows = [r for r in rows if not r.get("reset")]
    before = [r for r in rows if r["closed"] < start]
    base = float(cfg["start"]) + sum(r["net"] for r in before)
    mine = [r for r in rows if start <= r["closed"] < end]
    st = tl.stats(mine, base)
    coins = by_key(mine, "symbol")
    days = []
    if kind == "weekly":
        mon = week_start(day)
        for d in range(mon, mon + 7):
            part = [r for r in mine if tl.pkt_day(r["closed"]) == d]
            days.append({"day": tl.day_text(d), "label": tl.day_label(d), "n": len(part), "net": round(sum(r["net"] for r in part), 8)})
    return {"kind": kind, "account": account, "period": key, "label": label, "start": start, "end": end, "created": now_ms or int(time.time() * 1000), "final": final,
            "balance_start": round(base, 8), "balance_end": round(base + st["net"], 8), "all": st,
            "strong": tl.stats([r for r in mine if r["kind"] == "STRONG"], base), "practice": tl.stats([r for r in mine if r["kind"] == "PRACTICE"], base),
            "best_coin": next((c for c in coins if c["net"] > 0), None), "worst_coin": next((c for c in reversed(coins) if c["net"] < 0), None),
            "by_coin": coins, "by_strategy": by_key(mine, "strategy"), "exits": by_key(mine, "reason_text"), "days": days,
            "mistakes": tl.tag_table(mine), "lessons": lessons(mine), "shadow": shadow_part(shadows, start, end),
            "worst": worst_five(mine) if kind == "daily" else [],      # step 20: the worst 5% of the day's closed trades, so the owner sees what hurt most
            # step 21: the daily loss limit is 3% of the balance at the start of the day
            "daily_limit": float(e.daily_loss_limit(account, base)), "limit_hit": kind == "daily" and st["net"] <= -float(e.daily_loss_limit(account, base))}

def worst_five(mine):
    """The worst 5% of a day's closed trades (step 20, part 11): the losing trades sorted from the worst net up,
    at least one when there is any loss, with the reason each one lost and the mistake tag where one applies."""
    losses = sorted((r for r in mine if r["net"] < 0), key=lambda r: r["net"])
    if not losses: return []
    return [{"id": r["id"], "symbol": r["symbol"], "side": r["side"], "net": round(r["net"], 8), "reason": r["reason"],
             "reason_text": r["reason_text"], "tags": r["tags"], "mistake": r["tags"][0] if r["tags"] else None}
            for r in losses[:max(1, math.ceil(len(losses) * 0.05))]]

def live(rows, shadows, account, kind, now_ms):
    """The same report for the period that is running now (not stored, changes every minute)."""
    return build(rows, shadows, account, kind, tl.pkt_day(now_ms), now_ms, final=False)

# ---------------------------------------------------------------- what is due

def due(now_ms, first_day, have):
    """Periods that are over for at least 5 minutes and not stored yet, oldest first: [(kind, key, any day inside the period)].
    first_day: Pakistan day of the first trade (nothing before it). have: set of (kind, account, key) already stored (the account is checked by the caller)."""
    today, out = tl.pkt_day(now_ms), []
    for d in range(max(first_day, today - BACK_DAYS), today + 1):
        key, _, _, end = period("daily", d)
        if now_ms >= end + DUE_AFTER_MS and key not in have.get("daily", ()): out.append(("daily", key, d))
    for mon in sorted({week_start(d) for d in range(max(first_day, today - 7 * BACK_WEEKS), today + 1)}):
        key, _, _, end = period("weekly", mon)
        if mon + 7 > first_day and now_ms >= end + DUE_AFTER_MS and key not in have.get("weekly", ()): out.append(("weekly", key, mon))
    return out

class Store:
    """data/reports.db, one row per (kind, account, period). Rows are never rewritten."""
    def __init__(self, path="data/reports.db"):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)     # used from the service's one event loop thread (and from tests)
        self.db.execute("CREATE TABLE IF NOT EXISTS reports(kind TEXT, account TEXT, period TEXT, created INT, label TEXT, n INT, net REAL, data TEXT, PRIMARY KEY(kind, account, period))")
        self.db.commit()

    def put(self, rep):
        self.db.execute("INSERT OR IGNORE INTO reports VALUES(?,?,?,?,?,?,?,?)", (rep["kind"], rep["account"], rep["period"], rep["created"], rep["label"],
                                                                                  rep["all"]["n"], rep["all"]["net"], json.dumps(rep, separators=(",", ":"))))
        self.db.commit()

    def get(self, kind, account, key):
        row = self.db.execute("SELECT data FROM reports WHERE kind=? AND account=? AND period=?", (kind, account, key)).fetchone()
        return json.loads(row[0]) if row else None

    def listing(self, kind, account, limit=60):
        return [{"period": p, "label": lb, "created": c, "n": n, "net": net} for p, c, lb, n, net in self.db.execute(
            "SELECT period, created, label, n, net FROM reports WHERE kind=? AND account=? ORDER BY period DESC LIMIT ?", (kind, account, limit))]

    def have(self, account):
        out = {"daily": set(), "weekly": set()}
        for kind, key in self.db.execute("SELECT kind, period FROM reports WHERE account=?", (account,)): out[kind].add(key)
        return out

def generate(store, trades, shadows, now_ms):
    """Write every report that is due, for both accounts. Returns the list of new reports (kind, account, label). Safe to call every minute."""
    made = []
    for account in ("A", "B"):
        rows = tl.closed_rows(trades, account)
        first = [t["opened"] for t in trades if t["account"] == account]
        if not first: continue
        for kind, key, day in due(now_ms, tl.pkt_day(min(first)), store.have(account)):
            _, _, start, end = period(kind, day)
            if any(not t.get("settled") and start <= t["closed"] < end and now_ms - t["closed"] < WAIT_FUNDING_MS
                   for t in trades if t["account"] == account and t.get("closed") is not None):
                continue                                    # funding of a trade that just closed is still being added: try again in a minute
            rep = build(rows, shadows, account, kind, day, now_ms)
            store.put(rep)
            made.append((kind, account, rep["label"]))
    return made
