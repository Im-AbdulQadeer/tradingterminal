"""Step 20, part 8: the B13 rules. Hypotheses that must pass the crypto back tests before they count. They are checks
on the signal, not hard trading rules by themselves: they never block a trade on their own. They are part of the
grand checklist's evidence (part 6), and each rule's pass/fail is shown on the signal.

  1. candle size 0.5 to 2.5 ATR   the newest closed candle is neither tiny nor wild
  2. zones with at least 3 touches   the zone at the entry was tested, where a zone applies
  3. a volume reading   the volume rises with the move (at or above its recent average)
  4. RRR at least 1.5   the reward to risk after fees
  5. the risk per trade in USDT before entry   worked out from the plan's size, shown, never hidden

`candle_range` is the newest closed candle's high minus low (the runner reads it from its candles); `risk_usdt` is
the risk in USDT for the account that would take the trade (the runner works it out from the same sizing the trade
would use). Either may be None, and then the rule passes as 'not available'.
"""
from .checklist import entry_zone, MIN_RRR, MIN_TOUCHES

CANDLE_MIN_ATR, CANDLE_MAX_ATR = 0.5, 2.5


def rules(ctx, cand, risk_usdt=None, candle_range=None):
    """The 5 B13 rules for one candidate, each {name, ok, detail}."""
    f = ctx["f"].get(cand["tf"]) or {}
    atr = f.get("atr")
    out = []
    if candle_range is None or atr is None or atr <= 0:
        out.append({"name": "Candle size 0.5 to 2.5 ATR", "ok": True, "detail": "candle size not available"})
    else:
        size = candle_range / atr
        out.append({"name": "Candle size 0.5 to 2.5 ATR", "ok": CANDLE_MIN_ATR <= size <= CANDLE_MAX_ATR,
                    "detail": f"candle {size:.2f} ATR"})
    zone = entry_zone(ctx, cand)
    if zone is None: out.append({"name": "Zone with at least 3 touches", "ok": True, "detail": "no zone at the entry"})
    else: out.append({"name": "Zone with at least 3 touches", "ok": zone["touches"] >= MIN_TOUCHES,
                      "detail": f"{zone['side']} zone, {zone['touches']} touches"})
    vol = f.get("vol_ratio")
    if vol is None: out.append({"name": "Volume rising with the move", "ok": True, "detail": "volume not available"})
    else: out.append({"name": "Volume rising with the move", "ok": vol >= 1.0, "detail": f"volume {vol:.2f}x the recent average"})
    rr = cand.get("rr_net")
    if rr is None: out.append({"name": "RRR at least 1.5", "ok": True, "detail": "RRR not available"})
    else: out.append({"name": "RRR at least 1.5", "ok": rr >= MIN_RRR, "detail": f"RRR {rr:.2f} after fees"})
    if risk_usdt is None: out.append({"name": "Risk per trade in USDT", "ok": True, "detail": "risk not available"})
    else: out.append({"name": "Risk per trade in USDT", "ok": True, "detail": f"{risk_usdt:.2f} USDT at the stop"})
    return out
