"""Step 20, part 6: the grand checklist. Every signal must pass 6 ticks before it can be STRONG:

  1. trend agrees       the 1 hour trend points the trade's way
  2. RSI not chased     not overbought for a long (RSI under 70), not oversold for a short (RSI over 30)
  3. volume confirms    the volume of the trigger chart is at or above its recent average
  4. RRR at least 1.5   the reward to risk after fees (rr_net)
  5. the zone was tested  the zone at the entry was touched at least 3 times, where a zone applies
  6. the Kelly check    part 5 passes (a positive Kelly fraction, or no closed trades yet)

Each tick is {name, ok, detail}. A tick that cannot be judged from the data passes as 'not available': the checklist
never blocks on missing data, only on a failed check. The 6 ticks are shown on the signal, so the owner can see
exactly which tick failed.
"""
from . import strategies as strat

RSI_OVERBOUGHT, RSI_OVERSOLD = 70, 30
MIN_RRR, MIN_TOUCHES = 1.5, 3


def entry_zone(ctx, cand):
    """The support zone at the entry for a long, the resistance zone at the entry for a short, or None when no zone
    applies. `at_zone` is the same rule the score uses: the price is in the zone or within 0.25 ATR of it."""
    f = ctx["f"].get(cand["tf"]) or {}
    zones, atr = f.get("zones") or [], f.get("atr")
    if not zones or atr is None: return None
    d = 1 if cand["side"] == "long" else -1
    near = [z for z in zones if strat.at_zone(z, cand["entry"], atr, d)]
    if not near: return None
    return min(near, key=lambda z: abs(cand["entry"] - (z["low"] + z["high"]) / 2))


def grand(ctx, cand, kelly_f):
    """The 6 ticks for one candidate. `kelly_f` is the Kelly fraction from part 5 (None when the strategy has no
    closed trades yet)."""
    f1 = ctx["f"].get("1h") or {}
    f = ctx["f"].get(cand["tf"]) or {}
    d = 1 if cand["side"] == "long" else -1
    ticks = []
    trend = f1.get("trend")
    ticks.append({"name": "Trend agrees", "ok": trend == ("up" if d > 0 else "down"),
                  "detail": f"1h trend is {trend or 'unknown'}"})
    rsi = f.get("rsi")
    if rsi is None: ticks.append({"name": "RSI not chased", "ok": True, "detail": "RSI not available"})
    elif d > 0: ticks.append({"name": "RSI not chased", "ok": rsi < RSI_OVERBOUGHT, "detail": f"RSI {rsi:.0f} (overbought above {RSI_OVERBOUGHT})"})
    else: ticks.append({"name": "RSI not chased", "ok": rsi > RSI_OVERSOLD, "detail": f"RSI {rsi:.0f} (oversold below {RSI_OVERSOLD})"})
    vol = f.get("vol_ratio")
    if vol is None: ticks.append({"name": "Volume confirms", "ok": True, "detail": "volume not available"})
    else: ticks.append({"name": "Volume confirms", "ok": vol >= 1.0, "detail": f"volume {vol:.2f}x the recent average"})
    rr = cand.get("rr_net")
    if rr is None: ticks.append({"name": "RRR at least 1.5", "ok": True, "detail": "RRR not available"})
    else: ticks.append({"name": "RRR at least 1.5", "ok": rr >= MIN_RRR, "detail": f"RRR {rr:.2f} after fees"})
    zone = entry_zone(ctx, cand)
    if zone is None: ticks.append({"name": "Zone tested", "ok": True, "detail": "no zone at the entry"})
    else: ticks.append({"name": "Zone tested", "ok": zone["touches"] >= MIN_TOUCHES,
                        "detail": f"{zone['side']} zone {zone['low']:g} to {zone['high']:g}, {zone['touches']} touches"})
    if kelly_f is None: ticks.append({"name": "Kelly check", "ok": True, "detail": "no closed trades yet"})
    else: ticks.append({"name": "Kelly check", "ok": kelly_f > 0, "detail": f"Kelly f = {kelly_f:.2f}"})
    return ticks
