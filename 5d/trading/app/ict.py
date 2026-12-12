"""ICT concepts (brief 9.4, B4). Pure Python, no extra library.
Give it closed candles only: [time_ms, open, high, low, close, volume], the same rows the chart and indicators use.
Market structure (higher highs and lows, break of structure, change of character) is in structure.py (step 5A).

Every result is known at its own candle and only reads candles up to it, so nothing repaints (tests cut off the newest
candles and compare). Directional detectors are written once for the bullish side and run on the chart and on the chart
turned upside down, so every bearish rule is exactly the mirror of the bullish one.

Results (dir is 'bull' or 'bear': the way the trade goes):
  sweeps()        liquidity sweep: a wick beyond a swing level that closes back inside (B4).
                  i, t, dir ('bull' = swing lows swept, buy side), level, count (swings taken), swing (candle of the swing),
                  wick (the extreme), depth_atr, low, high, close
  fvgs()          Fair Value Gap (9.4): bullish when candle 1 high < candle 3 low, bearish when candle 1 low > candle 3 high.
                  i (candle 3), start (candle 1), dir, low, high (the gap), mid, size, size_atr
  open_fvgs()     gaps not yet filled as of a candle, with state 'fresh' (never touched) or 'touched'
  order_blocks()  last opposite candle before a strong move that breaks structure (B4). i = candle of the structure break,
                  ob = the order block candle, low, high (its range), type (BOS / CHoCH), level (broken swing), disp_atr
  breakers()      an order block that failed (a close through it) after a liquidity sweep: it now acts from the other side.
                  i = the candle of the failing close, ob, e (the break that made the order block), sweep (candle), dir = way
                  the breaker pushes price, low, high
  unicorns()      sweep, structure shift, then a retest where breaker block and Fair Value Gap overlap (B4). i = retest candle,
                  entry (close), stop (beyond the breaker, raw), target (2R, B9 S5), rr, liquidity (nearest opposite swing or
                  None), zone_low / zone_high (the overlap), breaker (candle), sweep, shift, fvg (candles)
  golden_zone()   0.5 to 0.618 retracement of the latest strong move (B4), as of a candle.
Success rates per coin and timeframe are measured in step 7, the score is step 6."""
from . import indicators as ind, structure as st
from .priceaction import view, neg, way

# Editable settings. Numbers marked (B4) / (B9) come from the brief, the rest are my choices (see DECISIONS.md).
SWEEP_LOOK = 200      # a swing can be swept up to 200 candles after it formed
FVG_MIN_ATR = 0.1     # open_fvgs() ignores gaps smaller than 0.1 ATR (fvgs() reports all)
FVG_LOOK = 200        # open_fvgs() looks at gaps up to 200 candles old
DISPLACE = 2.0        # "strong move": from the leg's low to the breaking close at least 2 ATR
OB_LEG = 30           # the move from the leg's low to the break takes at most 30 candles
OB_BACK = 5           # the order block is the last opposite candle at, or at most 5 candles before, the leg's low
BREAKER_WAIT = 100    # a failed order block must fail within 100 candles of its structure break
UNI_WAIT = 30         # shift, Fair Value Gap and retest must follow within 30 candles
UNI_RR = 2.0          # Unicorn target 2R (B9 S5)
GOLD_LOW, GOLD_HIGH = 0.5, 0.618    # golden zone (B4)
IMPULSE_ATR = 2.0     # a "strong move" for the golden zone is at least 2 ATR

# ---------------------------------------------------------------- liquidity sweep

def sweeps(bars):
    """Wick beyond a swing level, then a close back inside, on the same candle (B4). A swing can be swept once; a close
    beyond it first means it was broken, not swept. One result per candle: `level` is the newest swing taken, `count` how many."""
    out = []
    for flip in (False, True):
        x = view(bars, flip)                                  # in the view we look for swing lows swept (bullish)
        known, alive = {}, []
        for s in x.sw:
            if s["kind"] == "low": known.setdefault(s["known"], []).append(s)
        for j in range(x.n):
            alive = [s for s in alive if j - s["i"] <= SWEEP_LOOK]
            taken, keep = [], []
            for s in alive:
                if x.c[j] < s["price"]: continue              # closed beyond: broken, no longer liquidity
                if x.l[j] < s["price"]: taken.append(s)       # wick beyond, close back inside
                else: keep.append(s)
            alive = keep + known.get(j, [])
            if not taken: continue
            s = max(taken, key=lambda q: q["i"])
            a = x.atr[j]
            r = {"i": j, "t": x.t[j], "dir": way("bull", flip), "level": s["price"], "count": len(taken), "swing": s["i"],
                 "wick": x.l[j], "depth_atr": (s["price"] - x.l[j]) / a if a else None, "low": x.l[j], "high": x.h[j], "close": x.c[j]}
            out.append(neg(r, ("level", "wick", "close"), (("low", "high"),)) if flip else r)
    out.sort(key=lambda r: (r["i"], r["dir"]))
    return out

# ---------------------------------------------------------------- fair value gap

def fvgs(bars):
    """Every Fair Value Gap, oldest first. Known when candle 3 closes."""
    _, _, h, l, c, _ = ind.cols(bars)
    atr = ind.atr(h, l, c, 14)
    out = []
    for i in range(2, len(bars)):
        if h[i - 2] < l[i]: d, lo, hi = "bull", h[i - 2], l[i]
        elif l[i - 2] > h[i]: d, lo, hi = "bear", h[i], l[i - 2]
        else: continue
        out.append({"i": i, "t": bars[i][0], "start": i - 2, "dir": d, "low": lo, "high": hi, "mid": (lo + hi) / 2,
                    "size": hi - lo, "size_atr": (hi - lo) / atr[i] if atr[i] else None})
    return out

def fvg_state(bars, g, at):
    """('fresh' | 'touched' | 'filled', first candle that touched, candle that filled) of gap g as of candle `at`.
    Touched: price came back into the gap. Filled: price traded all the way through it (a wick is enough)."""
    touched = filled = None
    for k in range(g["i"] + 1, at + 1):
        if g["dir"] == "bull": hit, full = bars[k][3] <= g["high"], bars[k][3] <= g["low"]
        else: hit, full = bars[k][2] >= g["low"], bars[k][2] >= g["high"]
        if hit and touched is None: touched = k
        if full: filled = k; break
    return ("filled" if filled is not None else "touched" if touched is not None else "fresh"), touched, filled

def open_fvgs(bars, at=None, min_atr=FVG_MIN_ATR, look=FVG_LOOK):
    """Gaps not yet filled as of candle `at` (default newest), oldest first, each with state and touched (candle or None)."""
    at = len(bars) - 1 if at is None else at
    out = []
    for g in fvgs(bars[:at + 1]):
        if g["i"] < at - look or (g["size_atr"] is not None and g["size_atr"] < min_atr): continue
        state, touched, _ = fvg_state(bars, g, at)
        if state != "filled": out.append(dict(g, state=state, touched=touched))
    return out

# ---------------------------------------------------------------- order block

def _order_blocks(x):
    """Bullish order blocks of one view. The break is a close above the last swing high (BOS or CHoCH). The leg is measured
    from its lowest low (between the broken swing and the break); it must be at least DISPLACE ATR up at the breaking close.
    The order block is the last bearish candle at or before that low (at most OB_BACK candles before, not before the broken swing)."""
    events, _, _ = st.structure(x.rows)
    out, seen = [], set()
    for e in events:
        if e["dir"] != "up": continue
        j, s = e["i"], e["swing"]
        a = x.atr[j]
        if not a: continue
        low_i = min(range(s, j), key=lambda k: (x.l[k], k))
        if j - low_i > OB_LEG or x.c[j] - x.l[low_i] < DISPLACE * a: continue
        k = next((k for k in range(low_i, max(s, low_i - OB_BACK) - 1, -1) if x.c[k] < x.o[k]), None)
        if k is None or k in seen: continue
        seen.add(k)
        out.append({"i": j, "t": x.t[j], "ob": k, "dir": "bull", "low": x.l[k], "high": x.h[k], "type": e["type"],
                    "level": e["level"], "leg": low_i, "disp_atr": (x.c[j] - x.l[low_i]) / a})
    return out

def order_blocks(bars):
    """Order blocks of both directions, oldest first. Known at the candle that breaks structure."""
    out = []
    for flip in (False, True):
        for r in _order_blocks(view(bars, flip)):
            r = dict(r, dir=way(r["dir"], flip))
            out.append(neg(r, ("level",), (("low", "high"),)) if flip else r)
    out.sort(key=lambda r: (r["i"], r["dir"]))
    return out

# ---------------------------------------------------------------- breaker block and Unicorn

def _breakers(x, obs, hi_sweeps):
    """Bearish breakers of one view, made from its bullish order blocks. The order block fails with the first close below its
    low (within BREAKER_WAIT candles); between its break and that close price must have swept a swing high
    (hi_sweeps: [(candle, level)] of sweeps of highs, in real prices). Without that sweep it is just a failed order block."""
    out = []
    for ob in obs:
        for f in range(ob["i"] + 1, min(ob["i"] + BREAKER_WAIT, x.n - 1) + 1):
            if x.c[f] < ob["low"]:
                swept = [(m, lv) for m, lv in hi_sweeps if ob["i"] < m <= f]
                if swept:
                    m, lv = swept[-1]
                    out.append({"i": f, "t": x.t[f], "ob": ob["ob"], "e": ob["i"], "dir": "bear", "low": ob["low"], "high": ob["high"],
                                "sweep": m, "sweep_level": lv, "type": ob["type"]})
                break
    return out

def _liquidity(x, r, entry):
    """Nearest swing low below entry that no close has broken yet, as of candle r (the next liquidity pool below), or None."""
    best = None
    for s in x.sw:
        if s["kind"] == "low" and s["known"] <= r and s["price"] < entry and all(x.c[k] >= s["price"] for k in range(s["known"], r + 1)):
            if best is None or s["price"] > best: best = s["price"]
    return best

def _unicorns(x, brk, events, gaps):
    """Bearish unicorns of one view. For each breaker: a structure shift down at or after the sweep, a bearish Fair Value Gap that
    starts at or after the sweep and overlaps the breaker, then the first retest: a candle that reaches up into the overlap, closes
    inside or below it and closes bearish. A close above the whole breaker first cancels it.
    Candle by candle: at candle k only the shift, gaps and candles before k are used, so the answer for k never depends on
    later candles (an earlier version picked a gap by looking ahead and repainted on real ETH candles)."""
    out = []
    for B in brk:
        m, end = B["sweep"], B["i"] + UNI_WAIT
        shift = next((e for e in events if e["dir"] == "down" and m <= e["i"] <= end), None)
        if shift is None: continue
        ready = []                                                    # (gap, overlap low, overlap high, first candle of the retest window)
        for g in gaps:
            if g["start"] < m or g["i"] > end: continue
            lo, hi = max(B["low"], g["low"]), min(B["high"], g["high"])
            if hi > lo: ready.append((g, lo, hi, max(B["i"], shift["i"], g["i"]) + 1))
        for r in range(B["i"] + 1, min(end + UNI_WAIT, x.n - 1) + 1):
            if x.c[r] > B["high"]: break                              # closed above the whole breaker: cancelled
            for g, lo, hi, first in ready:
                if first <= r < first + UNI_WAIT and x.h[r] >= lo and x.c[r] <= hi and x.c[r] < x.o[r] and x.c[r] < B["high"]:
                    entry, stop = x.c[r], B["high"]
                    out.append({"i": r, "t": x.t[r], "dir": "bear", "entry": entry, "stop": stop, "target": entry - UNI_RR * (stop - entry),
                                "rr": UNI_RR, "liquidity": _liquidity(x, r, entry), "zone_low": lo, "zone_high": hi,
                                "low": B["low"], "high": B["high"], "breaker": B["ob"], "breaker_i": B["i"], "sweep": m,
                                "shift": shift["i"], "fvg": g["i"]})
                    break
            else:
                continue
            break
    return out

def _chain(bars):
    """(order blocks, breakers, unicorns) of both directions in real prices."""
    sw_all = sweeps(bars)
    gaps_all = fvgs(bars)
    obs_out, brk_out, uni_out = [], [], []
    for flip in (False, True):
        x = view(bars, flip)
        obs = _order_blocks(x)
        hi = [(s["i"], s["level"]) for s in sw_all if s["dir"] == way("bear", flip)]     # sweeps of highs in this view
        brk = _breakers(x, obs, hi)
        events, _, _ = st.structure(x.rows)
        gaps = [{"i": g["i"], "start": g["start"], "low": -g["high"], "high": -g["low"]} if flip else g
                for g in gaps_all if g["dir"] == way("bear", flip)]
        uni = _unicorns(x, brk, events, gaps)
        for r in brk:
            r = dict(r, dir=way(r["dir"], flip))
            brk_out.append(neg(r, (), (("low", "high"),)) if flip else r)
        for r in uni:
            r = dict(r, dir=way(r["dir"], flip))
            uni_out.append(neg(r, ("entry", "stop", "target", "liquidity"), (("low", "high"), ("zone_low", "zone_high"))) if flip else r)
    for lst in (brk_out, uni_out): lst.sort(key=lambda r: (r["i"], r["dir"]))
    return order_blocks(bars), brk_out, uni_out

def breakers(bars):
    """Breaker blocks of both directions, oldest first. Known at the candle whose close fails the order block."""
    return _chain(bars)[1]

def unicorns(bars):
    """Unicorn setups of both directions, oldest first. Known at the retest candle."""
    return _chain(bars)[2]

# ---------------------------------------------------------------- golden zone

def _impulse(x, k, at):
    """Bullish impulse ending at swing high x.sw[k] (in the view), as of candle `at`, or None. The leg runs from the nearest
    earlier swing low. It must be at least IMPULSE_ATR ATR tall. Not valid once a close went beyond its start (broken) or
    beyond its end (the move is still running, no retracement to measure)."""
    H = x.sw[k]
    L = next((s for s in reversed(x.sw[:k]) if s["kind"] == "low"), None)
    a = x.atr[at]
    if L is None or not a or H["known"] > at: return None
    size = H["price"] - L["price"]
    if size < IMPULSE_ATR * a: return None
    if any(x.c[m] < L["price"] or x.c[m] > H["price"] for m in range(H["i"] + 1, at + 1)): return None
    lo, hi = H["price"] - GOLD_HIGH * size, H["price"] - GOLD_LOW * size
    touched = next((m for m in range(H["i"] + 1, at + 1) if x.l[m] <= hi), None)
    return {"dir": "bull", "start_i": L["i"], "end_i": H["i"], "start": L["price"], "end": H["price"], "size": size, "size_atr": size / a,
            "low": lo, "high": hi, "retrace": (H["price"] - x.c[at]) / size, "in_zone": lo <= x.c[at] <= hi, "touched": touched}

def _gold_out(r, flip):
    r = dict(r, dir=way(r["dir"], flip))
    return neg(r, ("start", "end"), (("low", "high"),)) if flip else r

def golden_zone(bars, at=None):
    """The golden zone (0.5 to 0.618 retracement, B4) of the latest strong move, as of candle `at` (default newest), or None.
    The latest move is the leg between the newest swing known by then and the nearest earlier swing of the other kind; it must be
    at least 2 ATR, and no close may have gone beyond its start or end since. dir is the trade the zone is for: 'bull' after a rise
    (buy the pullback), 'bear' after a fall. Returns dir, start_i, end_i, start, end, size, size_atr, low, high (the zone),
    retrace (how much of the move has been given back, 1.0 = all), in_zone (the close is inside), touched (first candle that
    reached the zone, or None)."""
    at = len(bars) - 1 if at is None else at
    if at < 0 or at >= len(bars): return None
    known = [s for s in st.swings(bars[:at + 1], 3)]
    if not known: return None
    flip = known[-1]["kind"] == "low"          # newest swing a low = a fall just ended = look at it mirrored
    x = view(bars[:at + 1], flip)
    k = len(x.sw) - 1
    r = _impulse(x, k, at)
    return None if r is None else _gold_out(r, flip)

def golden_zones(bars):
    """Every time price first reaches the golden zone of the latest strong move (the move stays 'latest' until a newer swing is
    known) and closes no further than its far edge. A move whose zone price already went through is skipped. One result per
    move, oldest first: the golden_zone() values on that candle plus i, t. Known at that candle."""
    out = []
    for flip in (False, True):
        x = view(bars, flip)
        for k, H in enumerate(x.sw):
            if H["kind"] != "high": continue
            nxt = next((s["known"] for s in x.sw[k + 1:]), x.n)
            for j in range(H["known"], nxt):
                r = _impulse(x, k, j)
                if r is None or r["retrace"] > GOLD_HIGH: break        # the move died, or price already went through the zone
                if r["touched"] is not None:
                    out.append(dict(_gold_out(r, flip), i=j, t=x.t[j]))
                    break
    out.sort(key=lambda r: (r["i"], r["dir"]))
    return out

# ---------------------------------------------------------------- everything

def scan(bars):
    """All ICT results for one chart over its history, plus the golden zone and open gaps now."""
    obs, brk, uni = _chain(bars)
    return {"sweeps": sweeps(bars), "fvgs": fvgs(bars), "open_fvgs": open_fvgs(bars), "order_blocks": obs, "breakers": brk,
            "unicorns": uni, "golden_zones": golden_zones(bars), "golden_zone": golden_zone(bars)}
