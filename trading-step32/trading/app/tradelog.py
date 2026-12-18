"""The trade log (brief 13.4 History, 11.2 steps 5 and 6). Pure functions, no network.

Turns the finished paper trades of the broker into plain rows (numbers, not Decimals) for the History page, the CSV file, the reports
and the Knowledge page. Every number comes from the trade itself:

  gross   = (exit - entry) x quantity for a long, (entry - exit) x quantity for a short
  fees    = (entry + exit) x quantity x taker fee   (a liquidation pays the entry fee only, the whole margin is lost)
  net     = gross - fees - funding                  (the same number the broker saved when the trade closed)
  r       = net / risk, where risk = |entry - stop| x quantity   (1R = what the stop would have cost)

Mistake tags (B11) describe the setup, from the facts saved with the trade. They never block anything. Facts that were not saved
(trades from before step 8 have no ATR, no checklist) simply give no tag for that check."""
import csv, io, math, re
from datetime import datetime, timedelta, timezone
from . import engine as e

PKT_MS = 5 * 3_600_000
DAY = 86_400_000
LATE_ATR, NOISE_ATR, COSTS_R, FALSE_BREAK_MFE = 1.5, 0.5, 0.25, 0.5      # the same numbers as mistakes.py (B11)

TEXT = {
    "late_entry": "Late entry: the trade was opened more than 1.5 ATR away from the planned entry price.",
    "against_trend": "Against the higher timeframe trend.",
    "weak_volume": "Weak volume on the trigger candle.",
    "stop_in_noise": "Stop inside normal noise: it was closer than half an ATR.",
    "false_breakout": "False breakout: the move failed before it reached half of the risk.",
    "fees_too_large": "Fees and slippage took more than a quarter of the risk.",
    "news_shock": "News shock: the trade was closed because of bad news and lost.",
}
REASON_TEXT = {
    "stop": "Stop loss hit", "target": "Take profit hit", "liquidation": "Liquidated", "time limit": "Time limit reached",
    "opposite signal": "Closed: a strong opposite signal", "bad news": "Closed: bad news",
    "break-even": "Stopped at the entry price (break-even)", "trailing stop": "Trailing stop hit",
    "trend break": "Closed: the trend broke (EMA 20 crossed EMA 50 against the trade)",   # step 21, Trend Momentum only
}

def reason_text(reason):
    if reason is None: return "n/a"
    if reason.startswith("setup broke"): return "Closed: the setup broke (structure turned against the trade)"
    return REASON_TEXT.get(reason, reason)

# ---------------------------------------------------------------- time (Pakistan Standard Time, UTC+5, no daylight saving)

def pkt_day(ms): return (ms + PKT_MS) // DAY
def pkt_day_start(day): return day * DAY - PKT_MS
def day_text(day): return (datetime(1970, 1, 1) + timedelta(days=int(day))).strftime("%Y-%m-%d")
def day_label(day): return (datetime(1970, 1, 1) + timedelta(days=int(day))).strftime("%d %b %Y")
def pkt_text(ms): return (datetime.fromtimestamp(ms / 1000, timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M:%S") if ms else ""

# ---------------------------------------------------------------- one trade -> one row

def _f(x): return None if x is None else float(x)

def fees(t):
    """Trading fees paid in USDT (both sides, taker fee on the filled price; liquidation: entry fee only). Step 20: a trade
    that sold half pays the fees of the sold half as well as the fees of the half that ran on."""
    fee = float(t["notional"] * e.TAKER) if t.get("reason") == "liquidation" else float((t["entry"] + t["exit"]) * t["qty"] * e.TAKER)
    if t.get("partial"): fee += float(t["partial"]["fees"])
    return fee

def excursion(t):
    """(best, worst) move of the price during the trade as multiples of the risk per unit: positive = in our favour.
    None when the best / worst price was not recorded (trades from before step 8). Step 20: the risk is the plan's risk."""
    risk = abs(float(t["entry"]) - float(t.get("stop0") or t["stop"]))
    if not risk or t.get("best") is None or t.get("worst") is None: return None, None
    d, entry = e.sign(t["side"]), float(t["entry"])
    return d * (t["best"] - entry) / risk, d * (t["worst"] - entry) / risk

def tags(t):
    """Mistake tags (B11) of one finished trade, from the facts saved with it. Returns a list of keys of TEXT."""
    out, entry, stop, net = [], float(t["entry"]), float(t["stop"]), float(t["net"])
    risk_u = abs(entry - stop)
    risk = risk_u * float(t["qty"])
    atr, planned = t.get("atr"), t.get("sig_entry")
    if atr and planned and abs(entry - planned) > LATE_ATR * atr: out.append("late_entry")
    checks = {c["label"]: c["ok"] for c in (t.get("checklist") or [])}
    trend = next((ok for label, ok in checks.items() if label.startswith("Higher timeframe trend")), None)
    if trend is False: out.append("against_trend")
    if checks.get("Volume supports the move") is False: out.append("weak_volume")
    stopped = t.get("reason") == "stop"
    if stopped and atr and risk_u / atr < NOISE_ATR: out.append("stop_in_noise")
    best, _ = excursion(t)
    if stopped and t.get("strategy") in ("S2", "S6") and best is not None and best < FALSE_BREAK_MFE: out.append("false_breakout")
    if risk and fees(t) > COSTS_R * risk: out.append("fees_too_large")
    if t.get("reason") == "bad news" and net < 0: out.append("news_shock")
    return out

def row(t):
    """One finished trade (broker dict with Decimals) as a plain row."""
    entry, qty = float(t["entry"]), float(t["qty"])
    net, fee, fund = float(t["net"]), fees(t), float(t["funding"])
    risk = abs(entry - float(t.get("stop0") or t["stop"])) * float(t.get("qty0") or t["qty"])   # step 20: R is counted on the plan's risk, not on the half that ran on
    best, worst = excursion(t)
    mistakes = tags(t)
    return {"id": t["id"], "account": t["account"], "symbol": t["symbol"], "coin": t["symbol"].replace("USDT", ""), "side": t["side"],
            "kind": t.get("kind"), "strategy": t.get("strategy"), "tf": t.get("tf"), "score": t.get("score"),
            "opened": t["opened"], "closed": t["closed"], "duration_s": (t["closed"] - t["opened"]) / 1000,
            "entry": entry, "exit": _f(t["exit"]), "stop": float(t["stop"]), "target": float(t["target"]), "qty": qty,
            "margin": float(t["margin"]), "leverage": t["leverage"], "notional": float(t["notional"]), "liquidation": float(t["liquidation"]),
            "risk_usdt": round(risk, 4),      # step 20: the risk per trade in USDT, on the plan's own risk (|entry - stop0| x qty0)
            "gross": net + fee + fund, "fees": fee, "funding": fund, "net": net,
            "roe": net / (float(t.get("qty0") or t["qty"]) * entry / t["leverage"]) * 100,   # step 20: return on the margin the trade opened with
            "r": net / risk if risk else None, "result": "win" if net > 0 else "loss" if net < 0 else "flat",
            "reason": t["reason"], "reason_text": reason_text(t["reason"]), "tags": mistakes,
            "mistake": "; ".join(TEXT[k] for k in mistakes) if net < 0 else "",
            "best_r": best, "worst_r": worst, "best": t.get("best"), "worst": t.get("worst"), "has_snapshot": bool(t.get("snap")),
            "partial": t.get("partial"), "lock_note": t.get("lock_note"), "trail": t.get("trail") or [], "reset": bool(t.get("reset"))}   # step 29: pre-reset trades, kept in History, out of the balance chain

def closed_rows(trades, account=None):
    """Finished trades as rows, newest first. Trades that are still open or still unfinished (no net) are left out."""
    rows = [row(t) for t in trades if t.get("closed") is not None and t.get("net") is not None and (account is None or t["account"] == account)]
    return sorted(rows, key=lambda r: (-r["closed"], -r["id"]))

def detail(t):
    """Everything saved about one finished trade, for the History detail view."""
    r = row(t)
    r.update(name=t.get("name"), why=t.get("reason_signal"), parts=t.get("parts"), checklist=t.get("checklist"), snap=t.get("snap"),
             atr=t.get("atr"), planned_entry=t.get("sig_entry"), expected_lo=t.get("expected_lo"), expected_hi=t.get("expected_hi"),
             partial=t.get("partial"), trail=t.get("trail") or [], tag_text={k: TEXT[k] for k in r["tags"]})
    return r

# ---------------------------------------------------------------- numbers for a set of rows

def stats(rows, base=0.0):
    """n, wins, losses, win rate, profit factor (None without a losing trade), net, fees, funding, average length and R, best and worst trade,
    and the maximum drawdown. `base` is the balance when the period started (it only scales the drawdown percentage). Rows in any order."""
    rows = sorted(rows, key=lambda r: (r["closed"], r["id"]))
    n = len(rows)
    if n == 0:
        return {"n": 0, "wins": 0, "losses": 0, "win_rate": None, "pf": None, "net": 0.0, "fees": 0.0, "funding": 0.0, "avg_s": None, "avg_r": None,
                "best": None, "worst": None, "max_dd": 0.0, "max_dd_pct": 0.0}
    wins, losses = [r for r in rows if r["net"] > 0], [r for r in rows if r["net"] < 0]
    gw, gl = math.fsum(r["net"] for r in wins), -math.fsum(r["net"] for r in losses)
    peak = cum = dd = dd_pct = 0.0
    for r in rows:
        cum += r["net"]
        if cum > peak: peak = cum
        if peak - cum > dd: dd = peak - cum
        eq = base + peak
        if eq > 0: dd_pct = max(dd_pct, (peak - cum) / eq * 100)
    rs = [r["r"] for r in rows if r["r"] is not None]
    return {"n": n, "wins": len(wins), "losses": len(losses), "win_rate": len(wins) / n, "pf": gw / gl if gl > 0 else None,
            "net": round(math.fsum(r["net"] for r in rows), 8), "fees": round(math.fsum(r["fees"] for r in rows), 8),
            "funding": round(math.fsum(r["funding"] for r in rows), 8), "avg_s": math.fsum(r["duration_s"] for r in rows) / n,
            "avg_r": math.fsum(rs) / len(rs) if rs else None, "best": max(r["net"] for r in rows), "worst": min(r["net"] for r in rows),
            "max_dd": round(dd, 8), "max_dd_pct": dd_pct}

def tag_table(rows):
    """For every mistake tag: how many losing and winning trades had it. Only tags that appear at least once."""
    losses, wins = [r for r in rows if r["result"] == "loss"], [r for r in rows if r["result"] == "win"]
    out = []
    for k, text in TEXT.items():
        kl, kw = sum(1 for r in losses if k in r["tags"]), sum(1 for r in wins if k in r["tags"])
        if kl or kw:
            out.append({"tag": k, "text": text, "n_loss": kl, "n_win": kw, "loss_share": kl / len(losses) if losses else None,
                        "win_share": kw / len(wins) if wins else None})
    return sorted(out, key=lambda x: (-x["n_loss"], x["tag"]))

# ---------------------------------------------------------------- filters (History page and CSV)

def pick(rows, now_ms, coin="", side="", result="", kind="", reason="", strategy="", days=0):
    """Filter rows. days: 0 = all, 1 = today (Pakistan day), 7 = the last 7 Pakistan days including today, and so on."""
    coin = coin.strip().upper().replace("USDT", "")
    since = pkt_day_start(pkt_day(now_ms) - days + 1) if days > 0 else None
    out = []
    for r in rows:
        if coin and coin not in r["coin"]: continue
        if side and r["side"] != side: continue
        if result and r["result"] != result: continue
        if kind and r["kind"] != kind: continue
        if strategy and r["strategy"] != strategy: continue
        if reason and not (r["reason"] or "").startswith(reason): continue
        if since is not None and r["closed"] < since: continue
        out.append(r)
    return out

# ---------------------------------------------------------------- CSV

CSV_HEAD = ["id", "account", "closed_pkt", "opened_pkt", "coin", "side", "kind", "strategy", "chart", "score", "entry", "exit", "length_seconds", "margin_usdt",
            "leverage", "quantity", "gross_usdt", "fees_usdt", "funding_usdt", "net_usdt", "net_pkr_approx", "roe_percent", "r", "result", "closed_by", "mistakes"]

def _csv_safe(x):
    """A spreadsheet runs a cell that starts with = + - @ as a formula. Our text never should, but keep the file safe anyway."""
    return "'" + x if isinstance(x, str) and x[:1] in ("=", "+", "@") else x

def _num(x, n=8):
    if x is None: return ""
    return format(round(x, n), "f").rstrip("0").rstrip(".") if isinstance(x, float) else x

def csv_text(rows, rate):
    """The rows as a CSV file. Times are Pakistan time. PKR is approximate (current rate, not the rate at that time)."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CSV_HEAD)
    for r in rows:
        w.writerow([_csv_safe(x) for x in (r["id"], r["account"], pkt_text(r["closed"]), pkt_text(r["opened"]), r["coin"], r["side"],
                    r["kind"] or "", r["strategy"] or "", r["tf"] or "", "" if r["score"] is None else r["score"], _num(r["entry"]), _num(r["exit"]),
                    round(r["duration_s"]), _num(r["margin"]), r["leverage"], _num(r["qty"]), _num(r["gross"]), _num(r["fees"]), _num(r["funding"]),
                    _num(r["net"]), round(r["net"] * rate, 2), _num(r["roe"], 2), _num(r["r"], 3), r["result"], r["reason_text"], "; ".join(r["tags"]))])
    return out.getvalue()
