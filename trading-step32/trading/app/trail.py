"""Step 20: trailing stop and partial profit. Pure functions, no network, nothing saved.

A trade has one original risk: the distance from its entry to the stop it opened with. Everything here is counted in that risk:
  1R  = the price has moved one risk in the trade's direction.

  profit lock (step 32): when the price reaches +1R, half of the trade is sold at market (fees applied) and the stop of the
                 other half moves to the entry price (break-even), once per trade, every strategy, both accounts, long and
                 short. The rest runs on with the trailing stop, the target and the time exits. Before step 32 the half
                 was sold at the point half way to the final target, and never for Trend Momentum (S10), the only
                 strategy that trades live, so no live trade ever had it; 27 of 30 losing trades on 15 to 17 Dec had
                 been in profit first.
  break-even:    when the price reaches 1R of profit, the stop moves to the entry price, so the trade can no longer lose
                 money (a stop at the entry still pays the exit fees, about 0.14%, so such a trade ends a hair under zero
                 unless its first half was already sold).
  trailing:      after that, the stop moves behind the newest swing that formed after the trade opened, with a 0.1 ATR
                 buffer (behind the swing low for a long, behind the swing high for a short). The stop only ever moves
                 to protect more profit; a move that would not tighten it is refused, and a stop is never moved past
                 the current price (the trade would close at once).

Swings are {"price": ..., "kind": "low" | "high", "t": ms | None}, newest last. A swing with no time is used as it
stands (the 1 minute chart has no candle list here); a swing with a time counts only when it formed after the trade
opened. Numbers may be floats or Decimals; the result keeps the kind it was given."""
BUFFER_ATR = 0.1


LOCK_R = 1      # step 32: the profit lock fires when the profit equals the risk the trade opened with


def lock_price(entry, stop, side):
    """The price at which a trade is exactly +1R in profit: the entry plus one initial risk in the trade's direction."""
    d = 1 if side == "long" else -1
    return entry + d * LOCK_R * abs(entry - stop)


def risk(entry, stop):
    return abs(float(entry) - float(stop))


def r_multiple(price, entry, stop, side):
    """How far the price has moved, in units of the original risk. Positive = in the trade's direction."""
    r = risk(entry, stop)
    if not r: return 0.0
    d = 1 if side == "long" else -1
    return d * (float(price) - float(entry)) / r


def partial_due(t, price):
    """Step 32 profit lock: the price (bid for a long, ask for a short) is at +1R of the plan's risk, and the lock has not
    been used yet. The 1R price is worked out from the entry and the ORIGINAL stop, so it does not depend on anything
    saved with older trades, and the stop having moved later changes nothing. Once per trade, whatever the strategy."""
    if t.get("partial") is not None or t.get("lock_done"): return False
    stop0 = t.get("stop0") or t["stop"]
    return r_multiple(price, t["entry"], stop0, t["side"]) >= LOCK_R - 1e-9      # float noise must not delay the lock


def trail_stop(side, entry, stop, swings, atr, price, risk0):
    """The new stop behind the newest swing, or None when there is no tighter stop to move to.

    `stop` is the stop now (already at the entry price once the trade reached 1R). `atr` may be None (an old trade
    that never saved one): then the buffer is 0.1 of the original risk instead."""
    d = 1 if side == "long" else -1
    want = "low" if d > 0 else "high"
    mine = [s for s in (swings or []) if s.get("kind") == want]
    if not mine: return None
    newest = mine[-1]
    buf = BUFFER_ATR * (float(atr) if atr else float(risk0))
    new = float(newest["price"]) - d * buf
    stop, price = float(stop), float(price)
    if d * (new - stop) <= 0: return None        # would not tighten the stop
    if d * (price - new) <= 0: return None       # already past the new stop: the trade would close at once
    return new


def trail_actions(t, price, swings, atr):
    """The stop moves for one open trade at one price: [] or [("stop", new, reason), ...]. Only for a trade that has
    reached 1R of profit; before that the stop stays where the plan put it."""
    stop0 = t.get("stop0") or t["stop"]
    r = r_multiple(price, t["entry"], stop0, t["side"])
    if r < 1: return []
    out = []
    stop = float(t["stop"])
    entry = float(t["entry"])
    tick = float(t.get("tick") or 0)
    d = 1 if t["side"] == "long" else -1
    if d * (entry - stop) > tick:        # the stop is still on the losing side of the entry: move it to the entry. At the entry (within one tick) or beyond it (trailed, or locked) it is never moved back (step 32)
        out.append(("stop", entry, "break-even"))
        stop = entry
    new = trail_stop(t["side"], entry, stop, swings, atr, price, risk(entry, stop0))
    if new is not None: out.append(("stop", new, "trailing stop"))
    return out
