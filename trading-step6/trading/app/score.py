"""The 100 point score (brief 8, B10) and the BUY / SELL checklist. One function scores one side of one coin:
  score(ctx, cand, extras, d)  ->  {"total", "parts": [...], "checklist": [...]}
d = +1 long, -1 short (the short score is the exact mirror). cand is a strategy candidate or None (a coin with no strategy
setup is still scored, so the coin page can always show both scores). Points are whole numbers and every point is listed
with its reason, so a signal can always be explained. Only the safety rules of brief 7.5 block a trade: the score never does.

ctx     {"f": {tf: facts}, "price": live price, "cond": market condition (B3) or None, "btc": 'up' / 'down' / None}
extras  oi {"oi_change", "price_change"} (fractions over about 1 hour) or None, funding (rate per funding period) or None,
        book {"bid", "ask"} quantities near the price or None, news (news.verdict result) or None, macro (a blocking release) or None,
        spread (fraction) or None.  None = "Unavailable": no points are given for something that is not known."""
from .strategies import at_zone, word, trend_word

STRONG, PRACTICE, FORMING = 75, 60, 60
FUNDING_CROWDED = 0.0005     # B8: above 0.05% per period longs are crowded (below -0.05% shorts are)
OI_MIN, PRICE_MIN = 0.003, 0.001
BOOK_AGAINST = 0.4           # the book is "against" a long when bids are less than 40% of bids + asks
MAX_SPREAD = 0.001           # brief 7.5 / engine.block_reason
MIN_NET_RR = 0.5             # my choice: a plan whose reward after fees is under half its risk cannot even pay its costs (B11 "fees too large")

def _items(rows):
    return [{"label": l, "points": p if ok else 0, "max": p, "ok": ok} for l, p, ok in rows]

def _part(key, name, rows):
    items = _items(rows)
    return {"key": key, "name": name, "points": sum(i["points"] for i in items), "max": sum(i["max"] for i in items), "items": items}

def _ok(ctx, tf):
    f = ctx["f"].get(tf)
    return f if f and f.get("ok") else None

def _facts(ctx, *tfs):
    return [f for f in (_ok(ctx, t) for t in tfs) if f]

def score(ctx, cand, extras, d):
    px, W, up = ctx["price"], word(d), trend_word(d)
    extras = extras or {}
    f1, f4, f15, f5 = (_ok(ctx, t) for t in ("1h", "4h", "15m", "5m"))
    mid = _facts(ctx, "5m", "15m")                      # the setup charts
    tf = _ok(ctx, cand["tf"]) if cand else None         # the trigger chart
    side_zone = lambda f: f and any(at_zone(z, px, f["atr"], d) for z in f["zones"])
    in_range_edge = ctx.get("cond") == "range" and bool(side_zone(f15))

    # 1. trend and structure (20)
    t1 = bool(f1 and f1["trend"] == up) or in_range_edge
    t4 = bool(f4 and f4["trend"] == up) or in_range_edge
    te = bool(f1 and f1["ema200"] is not None and d * (f1["close"] - f1["ema200"]) > 0) or in_range_edge
    trend = _part("trend", "Higher timeframe trend and structure", [
        ("1 hour trend " + ("with the trade" if not in_range_edge else "(range edge counts)"), 10, t1),
        ("4 hour trend with the trade", 6, t4), ("Price on the right side of the 1 hour EMA 200", 4, te)])

    # 2. key levels and price action (20)
    zone = bool(side_zone(f15) or side_zone(f1))
    reject = bool((cand and cand["strategy"] == "S2" and cand["triggered"])
                  or any(r["dir"] == W for f in mid for r in f["retests"])
                  or any(c["ago"] == 0 and c["dir"] == W and c["at_zone"] for f in mid for c in f["candles"]))
    lv = f15["atr"] * 0.5 if f15 else 0
    prev = bool(f15 and any(q["kind"].startswith("prev_") and abs(px - q["price"]) <= lv for q in f15["levels"]))
    levels = _part("levels", "Key levels and price action", [
        ("Price is at a 15 minute or 1 hour zone", 10, zone), ("Retest or rejection candle at a level", 6, reject),
        ("Previous day or week high / low is near", 4, prev)])

    # 3. ICT (15)
    sweep = any(s["dir"] == W for f in mid for s in f["sweeps"])
    gap = any(g["dir"] == W and g["low"] - 0.25 * f["atr"] <= px <= g["high"] + 0.25 * f["atr"] for f in mid for g in f["fvgs"])
    brk = any(b["dir"] == W and b["low"] - 0.25 * f["atr"] <= px <= b["high"] + 0.25 * f["atr"] for f in mid for b in f["breakers"])
    gold = any(f["golden"] and f["golden"]["dir"] == W and f["golden"]["in_zone"] for f in mid)
    shift = any(f["event"] and f["event"]["dir"] == up and f["event"]["ago"] <= 20 for f in mid)
    ictp = _part("ict", "ICT concepts", [("Liquidity sweep", 5, sweep), ("Fair Value Gap or breaker block at price", 5, gap or brk),
                                        ("Golden zone (0.5 to 0.618)", 3, gold), ("Structure break or shift", 2, shift)])

    # 4. volume and derivatives (15)
    vol = bool(cand and cand["triggered"] and tf and tf["vol_ratio"] is not None and tf["vol_ratio"] >= 1.5)
    oi = extras.get("oi")
    oi_ok = bool(oi and oi["oi_change"] > OI_MIN and d * oi["price_change"] > PRICE_MIN)
    fund = extras.get("funding")
    fund_ok = fund is not None and (fund <= FUNDING_CROWDED if d > 0 else fund >= -FUNDING_CROWDED)
    book = extras.get("book")
    share = book["bid"] / (book["bid"] + book["ask"]) if book and book["bid"] + book["ask"] > 0 else None
    book_ok = share is not None and (share >= BOOK_AGAINST if d > 0 else share <= 1 - BOOK_AGAINST)
    deriv = _part("volume", "Volume, order book, funding, open interest", [
        ("Trigger candle volume 1.5 times the average", 7, vol), ("Open interest supports the move" + ("" if oi else " (unavailable)"), 4, oi_ok),
        ("Funding is not crowded" + ("" if fund is not None else " (unavailable)"), 2, fund_ok),
        ("Order book is not against the trade" + ("" if book else " (unavailable)"), 2, book_ok)])

    # 5. patterns (10)
    candle = any(c["ago"] == 0 and c["dir"] == W and c["fits"] is not False for f in ([tf] if tf else []) + mid for c in f["candles"])
    shape = any(p["dir"] == W for f in _facts(ctx, "5m", "15m", "1h") for p in f["shapes"])
    pats = _part("patterns", "Chart and candlestick patterns", [("Candlestick trigger on the setup chart", 6, candle), ("Chart pattern", 4, shape)])

    # 6. momentum (10)
    mom = bool(f15 and ((f15["macd_hist"] is not None and d * f15["macd_hist"] > 0) or (f15["hull_slope"] is not None and d * f15["hull_slope"] > 0)))
    rsi = bool(f5 and f5["rsi"] is not None and (f5["rsi"] < 70 if d > 0 else f5["rsi"] > 30))
    adx = bool(f15 and f15["adx"] is not None and f15["adx"] > 20)
    momp = _part("momentum", "Momentum and indicators", [("MACD or Hull average points our way", 4, mom), ("RSI is not stretched", 3, rsi),
                                                        ("ADX above 20 (a move has energy)", 3, adx)])

    # 7. news and market mood (10)
    news = extras.get("news")
    newsp = _part("news", "News and market mood", [
        (("No negative news" if d > 0 else "No positive news against the short") + ("" if news else " (news unavailable)"), 5, bool(news) and not news["bad"]),
        ("Supportive news", 3, bool(news) and news["good"]), ("Bitcoin points the same way", 2, ctx.get("btc") == up)])

    parts = [trend, levels, ictp, deriv, pats, momp, newsp]
    rr = cand["rr_net"] if cand else None
    crowded = fund is not None and not fund_ok
    spread = extras.get("spread")
    checklist = [
        {"label": "Higher timeframe trend is " + up + " (or a reversal is confirmed)", "ok": bool(t1 and t4 or shift and (t1 or t4))},
        {"label": "Price is at " + ("support" if d > 0 else "resistance") + ", a Fair Value Gap or the golden zone", "ok": bool(zone or gap or gold)},
        {"label": "Trigger candle has closed", "ok": bool(cand and cand["triggered"])},
        {"label": "Volume supports the move", "ok": vol},
        {"label": "Reward to risk is at least 1.5 after fees", "ok": None if rr is None else rr >= 1.5},
        {"label": "No major scheduled news in the next 15 minutes", "ok": extras.get("macro") is None},
        {"label": "Spread and funding are acceptable", "ok": None if spread is None and fund is None else
                   not ((spread is not None and spread > MAX_SPREAD) or crowded)}]
    return {"total": sum(p["points"] for p in parts), "parts": parts, "checklist": checklist}

def classify(total, cand, floor=PRACTICE):
    """'STRONG', 'PRACTICE', 'FORMING' or None for one scored candidate.
    triggered: 75+ and reward/risk 1.5+ after fees and a proven-enough strategy = STRONG; the practice floor (60, lowered by the
    activity rule down to 55) or more = PRACTICE. Not triggered yet: 60+ = FORMING (a WAIT item for Upcoming Trades).
    A plan whose reward after fees and slippage is under MIN_NET_RR (0.5) of its risk (fees eat the move, B11) is never traded;
    under 1.5 it can only be a PRACTICE trade."""
    if cand is None or cand["rr_net"] is None or cand["rr_net"] < MIN_NET_RR: return None
    if not cand["triggered"]: return "FORMING" if total >= FORMING else None
    if total >= STRONG and cand["rr_net"] >= 1.5 and not cand["practice_only"]: return "STRONG"
    return "PRACTICE" if total >= floor else None

def signal_word(kind, side):
    return {"STRONG": "BUY" if side == "long" else "SELL", "PRACTICE": "WAIT", "FORMING": "WAIT"}.get(kind, "NO TRADE")
