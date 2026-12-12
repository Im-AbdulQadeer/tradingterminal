"""Chart patterns (brief 9.2, B6). Pure Python, no extra library.
Give it closed candles only: [time_ms, open, high, low, close, volume], the same rows the chart and indicators use.

A pattern is reported once, on the first closed candle that closes beyond its confirmation line (neckline, trend line,
flag edge, handle). Everything it uses is known at that candle: swing points (they need 3 closed candles after them, B4)
and candles up to and including it. So it never repaints (tests cut off the newest candles and compare).

Every pattern found is a dict:
  i, t      candle that confirmed it (index, open time ms)         key, name   short id and text for the screen
  dir       'bull' or 'bear': the way the trade goes                 role        'reversal', 'continuation', 'bias' (wedge, triangle) or 'range'
  start     index of the first candle of the pattern                 n           candles from start to i
  level     the line that was broken (its value at candle i)         entry       close of candle i
  stop, target   B6 levels: stop is the raw B6 level (step 6 adds its own buffer), target is the B6 measured move from the break
  height    the measured height used for the target                   rr          reward / risk before fees
  vol       volume of candle i divided by the average of the 20 candles before it (None when unknown)
  vol_ok    True when vol is at least 1.5 (B6 breakout volume)       low, high   lowest and highest price from start to i
  points    the swing points that make the pattern: {i, price, label}
  lines     lines to draw: {name, a: (index, price), b: (index, price)}
Location (support / resistance) is added in step 5D, the real success rate per coin and timeframe in step 7."""
from types import SimpleNamespace as NS
from . import indicators as ind, structure as st

# Editable settings. Numbers marked (B6) come from the brief, the rest are my choices (see DECISIONS.md).
SWING_N = 3          # swing = 3 candles on each side (B4)
EQ_TOL = 0.5         # two tops / bottoms / support points are "equal" when within 0.5 ATR (B4 zone width)
MIN_HEIGHT = 1.5     # a pattern must be at least 1.5 ATR tall, so small noise is ignored
HEAD_MIN = 0.5       # the head is at least 0.5 ATR beyond both shoulders
SHOULDER_TOL = 0.5   # the shoulders differ by at most half the head height
PRIOR_MOVE = 2.0     # reversal patterns: price came in with a move of at least 2 ATR ...
PRIOR_LOOK = 40      # ... within the 40 candles before the pattern
MIN_APART = 5        # candles between two tops / bottoms
MIN_SPAN = 10        # triangles, wedges, rectangles: at least 10 candles long
MAX_SPAN = 120       # and at most 120 candles long
SLOPE_MIN = 0.5      # a sloping line moves at least 0.5 ATR between its two points
LINE_TOL = 0.3       # candle closes may sit 0.3 ATR outside the lines inside the pattern
FAIL_TOL = 0.5       # a close 0.5 ATR beyond the other side cancels the pattern
WAIT = 20            # a break counts only within 20 candles after the pattern is known
POLE_ATR = 3.0       # flagpole: a move of at least 3 ATR (B6) ...
POLE_MAX = 15        # ... in at most 15 candles
MIN_FLAG = 5         # flag: 5 to 25 candles
MAX_FLAG = 25
GIVE_BACK = 0.5      # the flag gives back less than half of the pole (B6)
MIN_BOUNCE = 0.1     # and at least a tenth of it (otherwise it is no flag, the fall just goes on)
PENNANT = 0.6        # pennant: the second half of the flag is at most 60% as tall as the first half
MIN_CUP, MAX_CUP = 20, 150     # cup: 20 to 150 candles wide
CUP_DEPTH = 3.0      # and at least 3 ATR deep
CUP_RIM = 0.25       # the two rims are within a quarter of the depth
CUP_ROUND = 0.6      # round, not V shaped: 60% of the cup's candles sit in the half nearest the rim
MIN_HANDLE, MAX_HANDLE = 0.1, 0.5   # handle gives back 10% to 50% of the cup depth
HANDLE_CANDLES = 20  # and lasts at most 20 candles
VOL_N = 20           # volume average length
BREAK_VOL = 1.5      # breakout volume 1.5 x the 20 candle average (B6)

# key: (name, direction, role). All detectors below are written for the bearish side (tops, breaks down).
# The bullish side is the same code run on a mirrored chart (prices turned upside down), which gives the key in BULL.
KINDS = {
    "double_top": ("Double Top", "bear", "reversal"),
    "triple_top": ("Triple Top", "bear", "reversal"),
    "head_and_shoulders": ("Head and Shoulders", "bear", "reversal"),
    "rising_wedge": ("Rising Wedge", "bear", "bias"),
    "bear_flag": ("Bear Flag", "bear", "continuation"),
    "bear_pennant": ("Bear Pennant", "bear", "continuation"),
    "descending_triangle": ("Descending Triangle", "bear", "bias"),
    "symmetrical_triangle": ("Symmetrical Triangle", "bear", "bias"),
    "rectangle": ("Rectangle", "bear", "range"),
    "inverse_cup_handle": ("Inverse Cup and Handle", "bear", "reversal"),
    "double_bottom": ("Double Bottom", "bull", "reversal"),
    "triple_bottom": ("Triple Bottom", "bull", "reversal"),
    "inverse_head_and_shoulders": ("Inverse Head and Shoulders", "bull", "reversal"),
    "falling_wedge": ("Falling Wedge", "bull", "bias"),
    "bull_flag": ("Bull Flag", "bull", "continuation"),
    "bull_pennant": ("Bull Pennant", "bull", "continuation"),
    "ascending_triangle": ("Ascending Triangle", "bull", "bias"),
    "cup_handle": ("Cup and Handle", "bull", "continuation"),
}
BULL = {"double_top": "double_bottom", "triple_top": "triple_bottom", "head_and_shoulders": "inverse_head_and_shoulders",
        "rising_wedge": "falling_wedge", "bear_flag": "bull_flag", "bear_pennant": "bull_pennant",
        "descending_triangle": "ascending_triangle", "symmetrical_triangle": "symmetrical_triangle",
        "rectangle": "rectangle", "inverse_cup_handle": "cup_handle"}

# ---------------------------------------------------------------- helpers

def _view(bars, flip):
    """Columns of the chart, turned upside down when flip is True (every price p becomes -p, highs and lows swap)."""
    rows = [[b[0], -b[1], -b[3], -b[2], -b[4], b[5]] for b in bars] if flip else bars
    t, o, h, l, c, v = ind.cols(rows)
    return NS(t=t, o=o, h=h, l=l, c=c, v=v, n=len(rows), atr=ind.atr(h, l, c, 14), sw=st.swings(rows, SWING_N), flip=flip)

def _confirm(x, first, known, level, bad):
    """First candle j (from `known` to known + WAIT) that closes below level(j).
    None when a close already went below the level before the pattern was known (candles first..known-1),
    when a close goes beyond bad(j) first, or when nothing happens in time. Only candles up to j are read."""
    last = min(known + WAIT, x.n - 1)
    for j in range(first, last + 1):
        if x.c[j] > bad(j): return None
        if x.c[j] < level(j): return j if j >= known else None
    return None

def _rose(x, i, atr):
    """Price rose at least PRIOR_MOVE ATR into candle i (looking back PRIOR_LOOK candles)."""
    if i < 1: return False
    return x.h[i] - min(x.l[max(0, i - PRIOR_LOOK):i]) >= PRIOR_MOVE * atr

def _line(p, q):
    """Value at candle j of the line through points p and q ((index, price) each)."""
    (i1, p1), (i2, p2) = p, q
    slope = (p2 - p1) / (i2 - i1)
    return lambda j: p1 + slope * (j - i1)

def _inside(x, a, b, up, low, tol):
    """Every close from candle a to b stays between the lines (with tolerance tol)."""
    return all(low(k) - tol <= x.c[k] <= up(k) + tol for k in range(a, b + 1))

def _make(x, key, j, start, level, stop, target, height, points, lines):
    """Build the result dict (in the view's prices). None when the trade levels make no sense."""
    entry = x.c[j]
    if not (target < entry < stop): return None            # a short needs the stop above and the target below
    avg = sum(x.v[j - VOL_N:j]) / VOL_N if j >= VOL_N else 0
    vol = x.v[j] / avg if avg > 0 else None
    lo, hi = min(x.l[start:j + 1]), max(x.h[start:j + 1])
    return {"i": j, "t": x.t[j], "key": key, "start": start, "n": j - start + 1, "level": level, "entry": entry, "stop": stop,
            "target": target, "height": height, "rr": (entry - target) / (stop - entry), "vol": vol,
            "vol_ok": vol is not None and vol >= BREAK_VOL, "low": lo, "high": hi, "points": points, "lines": lines}

def _pt(x, s, label):
    return {"i": s["i"], "price": s["price"], "label": label}

# ---------------------------------------------------------------- detectors (bearish side)

def _tops(x, S, highs):
    """Double and triple top: 2 or 3 equal highs, neckline under the dips between them, close below the neckline."""
    out, atr = [], x.atr[S["known"]]
    if not atr: return out
    for k, key in ((3, "triple_top"), (2, "double_top")):
        if len(highs) < k: continue
        pts = highs[-k:]
        prices = [p["price"] for p in pts]
        top = max(prices)
        if top - min(prices) > EQ_TOL * atr or pts[-1]["i"] - pts[0]["i"] > MAX_SPAN: continue
        if any(b["i"] - a["i"] < MIN_APART for a, b in zip(pts, pts[1:])): continue
        neck = min(min(x.l[a["i"]:b["i"] + 1]) for a, b in zip(pts, pts[1:]))
        height = top - neck
        if height < MIN_HEIGHT * atr or not _rose(x, pts[0]["i"], atr): continue
        j = _confirm(x, S["i"] + 1, S["known"], lambda j: neck, lambda j: top + EQ_TOL * atr)
        if j is None: continue
        r = _make(x, key, j, pts[0]["i"], neck, pts[-1]["price"], neck - height, height,
                  [_pt(x, p, "top") for p in pts],
                  [{"name": "neckline", "a": (pts[0]["i"], neck), "b": (j, neck)}])
        if r: out.append(r)
    return out

def _hs(x, S, highs):
    """Head and shoulders: three highs, the middle one highest; neckline through the two dips; close below it."""
    out, atr = [], x.atr[S["known"]]
    if not atr or len(highs) < 3: return out
    ls, hd, rs = highs[-3:]
    if min(hd["i"] - ls["i"], rs["i"] - hd["i"]) < MIN_APART or rs["i"] - ls["i"] > MAX_SPAN: return out
    if hd["price"] < max(ls["price"], rs["price"]) + HEAD_MIN * atr: return out
    t1 = min(range(ls["i"], hd["i"] + 1), key=lambda k: x.l[k])
    t2 = min(range(hd["i"], rs["i"] + 1), key=lambda k: x.l[k])
    if t1 == t2: return out
    neck = _line((t1, x.l[t1]), (t2, x.l[t2]))
    height = hd["price"] - neck(hd["i"])
    if height < MIN_HEIGHT * atr or abs(ls["price"] - rs["price"]) > SHOULDER_TOL * height: return out
    if not _rose(x, ls["i"], atr): return out
    j = _confirm(x, rs["i"] + 1, S["known"], neck, lambda j: hd["price"] + EQ_TOL * atr)
    if j is None: return out
    r = _make(x, "head_and_shoulders", j, ls["i"], neck(j), rs["price"], neck(j) - height, height,
              [_pt(x, ls, "left shoulder"), _pt(x, hd, "head"), _pt(x, rs, "right shoulder")],
              [{"name": "neckline", "a": (t1, x.l[t1]), "b": (j, neck(j))}])
    if r: out.append(r)
    return out

def _lines(x, S, highs, lows):
    """The last two highs and the last two lows as an upper and a lower line. None when they do not make a usable window."""
    atr = x.atr[S["known"]]
    if not atr or len(highs) < 2 or len(lows) < 2: return None
    hs, ls = highs[-2:], lows[-2:]
    start, end = min(hs[0]["i"], ls[0]["i"]), max(hs[1]["i"], ls[1]["i"])
    if not MIN_SPAN <= end - start <= MAX_SPAN: return None
    up = _line((hs[0]["i"], hs[0]["price"]), (hs[1]["i"], hs[1]["price"]))
    lo = _line((ls[0]["i"], ls[0]["price"]), (ls[1]["i"], ls[1]["price"]))
    return NS(atr=atr, hs=hs, ls=ls, start=start, end=end, up=up, lo=lo)

def _shapes(x, S, highs, lows):
    """Rising wedge, descending triangle, symmetrical triangle and rectangle, all broken downwards."""
    out, w = [], _lines(x, S, highs, lows)
    if not w: return out
    atr, hs, ls, up, lo, start = w.atr, w.hs, w.ls, w.up, w.lo, w.start
    dh, dl = hs[1]["price"] - hs[0]["price"], ls[1]["price"] - ls[0]["price"]    # how the two lines move
    flat_h, flat_l = abs(dh) <= EQ_TOL * atr, abs(dl) <= EQ_TOL * atr
    pts = [_pt(x, hs[0], "high"), _pt(x, hs[1], "high"), _pt(x, ls[0], "low"), _pt(x, ls[1], "low")]
    ok_in = lambda lo_f, up_f: _inside(x, start, S["known"], up_f, lo_f, LINE_TOL * atr)
    def add(key, j, level, stop, target, height, lines):
        r = _make(x, key, j, start, level, stop, target, height, pts, lines)
        if r: out.append(r)
    def drawn(j, upper, lower):
        return [{"name": "upper line", "a": (hs[0]["i"], upper(hs[0]["i"])), "b": (j, upper(j))},
                {"name": "lower line", "a": (ls[0]["i"], lower(ls[0]["i"])), "b": (j, lower(j))}]
    width0 = up(start) - lo(start)
    if dh > SLOPE_MIN * atr and dl > SLOPE_MIN * atr and dl > dh:           # rising wedge: both rise, the lower line rises faster
        w1 = up(w.end) - lo(w.end)
        if width0 >= MIN_HEIGHT * atr and 0 < w1 <= 0.8 * width0 and ok_in(lo, up):
            j = _confirm(x, w.end + 1, S["known"], lo, lambda j: up(j) + FAIL_TOL * atr if up(j) > lo(j) else -1e18)
            if j is not None:
                add("rising_wedge", j, lo(j), hs[1]["price"], ls[0]["price"], width0, drawn(j, up, lo))   # target: start of the wedge (B6)
    if dh < -SLOPE_MIN * atr and flat_l:                                       # descending triangle: lower highs on a flat floor
        floor = min(ls[0]["price"], ls[1]["price"])
        flat = lambda j: floor
        height = up(start) - floor
        if height >= MIN_HEIGHT * atr and ok_in(flat, up):
            j = _confirm(x, w.end + 1, S["known"], flat, lambda j: up(j) + FAIL_TOL * atr if up(j) > floor else -1e18)
            if j is not None:
                add("descending_triangle", j, floor, hs[1]["price"], floor - height, height,
                    [{"name": "upper line", "a": (hs[0]["i"], hs[0]["price"]), "b": (j, up(j))},
                     {"name": "floor", "a": (ls[0]["i"], floor), "b": (j, floor)}])
    if dh < -SLOPE_MIN * atr and dl > SLOPE_MIN * atr:                         # symmetrical triangle: lower highs, higher lows
        if width0 >= MIN_HEIGHT * atr and up(w.end) > lo(w.end) and ok_in(lo, up):
            j = _confirm(x, w.end + 1, S["known"], lo, lambda j: up(j) + FAIL_TOL * atr if up(j) > lo(j) else -1e18)
            if j is not None:
                add("symmetrical_triangle", j, lo(j), hs[1]["price"], lo(j) - width0, width0, drawn(j, up, lo))
    if flat_h and flat_l:                                                      # rectangle: flat top and flat floor
        top, floor = max(hs[0]["price"], hs[1]["price"]), min(ls[0]["price"], ls[1]["price"])
        height = top - floor
        if height >= MIN_HEIGHT * atr and ok_in(lambda j: floor, lambda j: top):
            j = _confirm(x, w.end + 1, S["known"], lambda j: floor, lambda j: top + FAIL_TOL * atr)
            if j is not None:
                add("rectangle", j, floor, top, floor - height, height,
                    [{"name": "top", "a": (hs[0]["i"], top), "b": (j, top)}, {"name": "floor", "a": (ls[0]["i"], floor), "b": (j, floor)}])
    return out

def _flags(x, S):
    """Bear flag and bear pennant. S is the swing low that ends the pole: the lowest point of a fall of 3 ATR or more
    in at most 15 candles. After it comes a small bounce (5 to 25 candles) that gives back at least 10% and less than
    half of the pole, built from at least one swing high and a later swing low. The break is the first close below the
    newest swing low of the flag (a break of the flag's structure). Pennant when the flag narrows, flag when it does not."""
    out, q, atr = [], S["i"], x.atr[S["known"]]
    if not atr or q < 1: return out
    a = max(range(max(0, q - POLE_MAX), q), key=lambda k: x.h[k])
    pole, bottom = x.h[a] - S["price"], S["price"]
    if pole < POLE_ATR * atr or x.l[q] > min(x.l[a:q]): return out
    after = [s for s in x.sw if s["i"] > q]
    for j in range(q + MIN_FLAG + 1, min(q + MAX_FLAG + 1, x.n)):
        fh, fl = max(x.h[q + 1:j]), min(x.l[q + 1:j])
        if fh - bottom >= GIVE_BACK * pole or fl < bottom - 0.25 * atr: return out
        known = [s for s in after if s["known"] <= j - 1]
        highs = [s for s in known if s["kind"] == "high"]
        lows = [s for s in known if s["kind"] == "low"]
        if not highs or not lows or lows[-1]["i"] < highs[0]["i"]: continue
        low = lows[-1]
        if x.c[j] < low["price"]:
            if fh - bottom < MIN_BOUNCE * pole: return out
            s0 = highs[0]["i"]
            mid = (s0 + j) // 2
            r1 = max(x.h[s0:mid]) - min(x.l[s0:mid]) if mid > s0 else 0
            r2 = max(x.h[mid:j]) - min(x.l[mid:j])
            key = "bear_pennant" if r1 > 0 and r2 <= PENNANT * r1 else "bear_flag"
            r = _make(x, key, j, a, low["price"], fh, x.c[j] - pole, pole,
                      [{"i": a, "price": x.h[a], "label": "pole top"}, _pt(x, S, "pole bottom")],
                      [{"name": "pole", "a": (a, x.h[a]), "b": (q, bottom)},
                       {"name": "flag high", "a": (q + 1, fh), "b": (j, fh)}, {"name": "flag low", "a": (low["i"], low["price"]), "b": (j, low["price"])}])
            if r: out.append(r)
            return out
    return out

def _cup(x, S, lows):
    """Inverse cup and handle. S is the right rim (a swing low). Left rim = an earlier swing low at about the same price,
    a round dome between them, then a small bounce (the handle) and a close below the handle's low."""
    out, c, atr = [], S, x.atr[S["known"]]
    if not atr: return out
    for A in reversed(lows[:-1]):
        width = c["i"] - A["i"]
        if width > MAX_CUP: break
        if width < MIN_CUP: continue
        rim = max(A["price"], c["price"])
        peak = max(range(A["i"], c["i"] + 1), key=lambda k: x.h[k])
        depth = x.h[peak] - rim
        if depth < CUP_DEPTH * atr or abs(A["price"] - c["price"]) > CUP_RIM * depth: continue
        if not 0.25 <= (peak - A["i"]) / width <= 0.75: continue
        if min(x.l[A["i"]:c["i"] + 1]) < min(A["price"], c["price"]) - 0.1 * depth: continue
        near = sum(1 for k in range(A["i"], c["i"] + 1) if x.c[k] >= x.h[peak] - depth / 2)
        if near / (width + 1) < CUP_ROUND: continue
        for j in range(c["known"], min(c["i"] + HANDLE_CANDLES, x.n - 1) + 1):
            hh, hl = max(x.h[c["i"]:j]), min(x.l[c["i"]:j])
            if hh - c["price"] > MAX_HANDLE * depth: break
            if x.c[j] < hl:
                if hh - c["price"] >= MIN_HANDLE * depth and j - c["i"] >= 4:
                    r = _make(x, "inverse_cup_handle", j, A["i"], hl, hh, x.c[j] - depth, depth,
                              [_pt(x, A, "left rim"), {"i": peak, "price": x.h[peak], "label": "dome top"}, _pt(x, c, "right rim")],
                              [{"name": "handle low", "a": (c["i"], hl), "b": (j, hl)}])
                    if r: out.append(r)
                break
        if out: return out
    return out

# ---------------------------------------------------------------- scan

def _run(x):
    """All bearish-side patterns of one view, in the order the swings became known."""
    out, highs, lows = [], [], []
    for S in x.sw:
        (highs if S["kind"] == "high" else lows).append(S)
        if S["kind"] == "high":
            out += _tops(x, S, highs) + _hs(x, S, highs)
        else:
            out += _flags(x, S) + _cup(x, S, lows)
        out += _shapes(x, S, highs, lows)
    return out

def _unflip(r, key):
    """Turn a result found on the mirrored chart back into real prices."""
    p = lambda a: (a[0], -a[1])
    r = dict(r, key=key, entry=-r["entry"], stop=-r["stop"], target=-r["target"], level=-r["level"],
             low=-r["high"], high=-r["low"])
    r["points"] = [dict(q, price=-q["price"]) for q in r["points"]]
    r["lines"] = [dict(q, a=p(q["a"]), b=p(q["b"])) for q in r["lines"]]
    return r

def scan(bars, first=0):
    """Every chart pattern confirmed by the candles from index `first` on, oldest first. Closed candles only.
    Always give the whole history (not a slice) so ATR and swings are the same as on the full chart."""
    found = []
    for flip in (False, True):
        x = _view(bars, flip)
        for r in _run(x):
            if flip: r = _unflip(r, BULL[r["key"]])
            found.append(r)
    latest_one = {}
    for r in found:                                         # one pattern per name and candle: the one built from the newest swings stays
        latest_one[(r["key"], r["i"])] = r
    out = list(latest_one.values())
    for r in out:
        name, way, role = KINDS[r["key"]]
        r.update(name=name, dir=way, role=role)
        if r["key"] in ("symmetrical_triangle", "rectangle"):   # these go the way they broke
            r["dir"] = "bear" if r["entry"] < r["level"] else "bull"
    triple = {(r["key"], r["i"]) for r in out if r["key"].startswith("triple")}
    out = [r for r in out if not (r["key"].startswith("double") and ("triple" + r["key"][6:], r["i"]) in triple)]   # a triple hides the double inside it
    out = [r for r in out if r["i"] >= first]
    out.sort(key=lambda r: (r["i"], r["key"]))
    return out

def latest(bars):
    """Patterns confirmed by the newest closed candle."""
    return scan(bars, len(bars) - 1)
