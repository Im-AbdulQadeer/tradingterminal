"""Mistake tags for finished trades (brief 11.2 step 6 "Review", B11). Pure rules on the facts saved with each trade.

A tag says what was wrong with the SETUP when the trade was taken, so it can be counted among losers and winners and compared:
a tag that is common among losers and rare among winners is a lesson. Tags only describe; they never block a trade by themselves.
Not measurable in a back test (no history exists): news shock, many linked positions. The live system tags those separately.
All numbers are editable."""

LATE_ATR = 1.5       # B11: entry more than 1.5 ATR from the level
HUGE_ATR = 3.0       # trigger candle taller than 3 ATR = chasing a huge candle
NOISE_ATR = 0.5      # stop closer than half an ATR sits inside normal noise
WEAK_VOLUME = 1.0    # trigger volume below its 20 candle average
COSTS_R = 0.25       # fees and slippage above a quarter of the risk
FALSE_BREAK_MFE = 0.5

TEXT = {
    "late_entry": "Late entry: price was more than 1.5 ATR away from the level when the trade opened.",
    "chased_candle": "Chasing a huge candle: the trigger candle was taller than 3 ATR.",
    "against_trend": "Against the 1 hour trend.",
    "stop_in_noise": "Stop inside normal noise: stopped out, then price still reached the target.",
    "weak_volume": "Weak volume on the trigger candle (below its average).",
    "false_breakout": "False breakout: the move failed before it reached half of the risk.",
    "target_blocked": "Target blocked: a zone against the trade sat in the way of the target.",
    "fees_too_large": "Fees and slippage took more than a quarter of the risk.",
}

def tag(trade):
    """List of tag keys for one trade dict (needs trade['feat'], trade['reason'], trade['strategy'], trade['mfe'])."""
    f, out = trade.get("feat") or {}, []
    if f.get("late_atr") is not None and f["late_atr"] > LATE_ATR: out.append("late_entry")
    if f.get("range_atr") is not None and f["range_atr"] >= HUGE_ATR: out.append("chased_candle")
    if f.get("trend1h") == -1: out.append("against_trend")
    if trade.get("reason") == "stop" and f.get("recovered"): out.append("stop_in_noise")
    if f.get("vol_ratio") is not None and f["vol_ratio"] < WEAK_VOLUME: out.append("weak_volume")
    if trade.get("reason") == "stop" and trade.get("strategy") in ("S2", "S6") and (trade.get("mfe") or 0) < FALSE_BREAK_MFE: out.append("false_breakout")
    if f.get("blocked"): out.append("target_blocked")
    if f.get("cost_r") is not None and f["cost_r"] > COSTS_R: out.append("fees_too_large")
    if f.get("risk_atr") is not None and f["risk_atr"] < NOISE_ATR and "stop_in_noise" not in out and trade.get("reason") == "stop": out.append("stop_in_noise")
    return out

def lessons(trades, min_count=20):
    """For every tag: how many trades had it, win rate and average R with and without it. Sorted by how much worse the tagged trades did.
    Only tags with at least `min_count` trades are listed (fewer is noise)."""
    out = []
    for key, text in TEXT.items():
        yes = [t for t in trades if key in t.get("tags", [])]
        no = [t for t in trades if key not in t.get("tags", [])]
        if len(yes) < min_count or not no: continue
        avg = lambda xs: sum(t["r"] for t in xs) / len(xs)
        win = lambda xs: sum(t["net"] > 0 for t in xs) / len(xs)
        out.append({"tag": key, "text": text, "n": len(yes), "win_rate": win(yes), "avg_r": avg(yes), "win_rate_without": win(no),
                    "avg_r_without": avg(no), "worse_by": avg(no) - avg(yes)})
    return sorted(out, key=lambda x: -x["worse_by"])
