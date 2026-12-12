"""Swing points and market structure (brief B4, 9.4). Closed candles only.
A swing needs n closed candles after it, so it is known n candles late and never changes after that (no repaint)."""

def swings(bars, n=3):
    """Swing highs and lows. A high is above the highs of the n candles on each side (strictly), a low is below their lows.
    Each swing: i (its candle), kind, price, known (the candle at whose close it became known), label.
    Labels compare with the previous swing of the same kind: HH or LH for highs, HL or LL for lows, EQ if equal (None for the first)."""
    out, prev = [], {}
    hs, ls = [b[2] for b in bars], [b[3] for b in bars]      # same rule as before (strictly above / below every neighbour), written with max / min: about 8 times faster
    for i in range(n, len(bars) - n):
        for kind, x, better in (("high", hs, True), ("low", ls, False)):
            p = x[i]
            if better:
                if not (p > max(x[i - n:i]) and p > max(x[i + 1:i + n + 1])): continue
            elif not (p < min(x[i - n:i]) and p < min(x[i + 1:i + n + 1])): continue
            q = prev.get(kind)
            if q is None: label = None
            elif p == q: label = "EQ"
            elif kind == "high": label = "HH" if p > q else "LH"
            else: label = "HL" if p > q else "LL"
            prev[kind] = p
            out.append({"i": i, "kind": kind, "price": p, "known": i + n, "label": label})
    return out

def structure(bars, n=3):
    """(events, swings, trend). An event is a close beyond the last unbroken swing:
    BOS = break of structure (with the trend, or the very first break), CHoCH = change of character (against the trend).
    Event: i (candle of the close), type, dir ('up' or 'down'), level, swing (index of the broken swing).
    A wick beyond a swing that closes back inside is not an event. Trend is 'up', 'down' or None (nothing broken yet)."""
    sw = swings(bars, n)
    when = {}
    for s in sw: when.setdefault(s["known"], []).append(s)
    events, trend, last = [], None, {"high": None, "low": None}
    for i, b in enumerate(bars):
        for s in when.get(i, ()): last[s["kind"]] = s
        for kind, way in (("high", "up"), ("low", "down")):
            s = last[kind]
            if s and (b[4] > s["price"] if way == "up" else b[4] < s["price"]):
                events.append({"i": i, "type": "CHoCH" if trend not in (None, way) else "BOS", "dir": way,
                               "level": s["price"], "swing": s["i"]})
                trend, last[kind] = way, None
                break
    return events, sw, trend
