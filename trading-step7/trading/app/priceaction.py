"""Price action (brief 9.3, B4). Pure Python, no extra library.
Give it closed candles only: [time_ms, open, high, low, close, volume], the same rows the chart and indicators use.

Everything is known at the candle that reports it: swing points need 3 closed candles after them (B4), zones are built
from swings known at that moment, and a result only reads candles up to its own candle. So nothing repaints
(tests cut off the newest candles and compare).

What is in here
  zones()         support / resistance zones: 2 or more swing points within 0.5 ATR (B4), ranked by touches and timeframe
  key_levels()    previous day and week high / low, major swings, round numbers
  breakouts()     first close beyond a zone, with the volume ratio
  retests()       breakout, return to the level, then a rejection candle (entry, stop, next zone as target)
  flagpoles()     strong, fast move (3 ATR or more in at most 15 candles) that ends at its extreme
  neckline()      the neckline of a reversal pattern found by chartpatterns.py
  locate()        adds the location (at support / at resistance) to candle and chart patterns (5B and 5C)
  scan()          everything above for one chart

Zone: low, high, mid, touches (swing points), highs / lows (how many of each), first_i, last_i (candles of the first and
last swing point), tf (minutes), strength (touches x timeframe weight), side ('support' = zone below the last close,
'resistance' = above, 'inside' = the close is in the zone).
The success rate of a level or pattern is measured in step 7, the score in step 6."""
import bisect, math
from types import SimpleNamespace as NS
from . import indicators as ind, structure as st

# Editable settings. Numbers marked (B4) / (B6) come from the brief, the rest are my choices (see DECISIONS.md).
SWING_N = 3           # swing = 3 candles on each side (B4)
ZONE_WIDTH = 0.5      # a zone is 2 or more swing points within 0.5 ATR (B4)
ZONE_LOOK = 300       # only swings from the last 300 candles build zones
TF_BASE = 15          # timeframe weight is 1.0 on 15m; weight = sqrt(minutes / 15)
AT_TOL = 0.25         # a pattern is "at" a zone when its extreme is inside the zone or within 0.25 ATR of it
BREAK_VOL = 1.5       # breakout volume 1.5 x the 20 candle average (B6)
VOL_N = 20
RETEST_WAIT = 20      # the return to the level must come within 20 candles of the breakout
RETEST_TOL = 0.25     # the retest candle reaches to within 0.25 ATR of the broken edge
POLE_ATR = 3.0        # flagpole: a move of at least 3 ATR (B6) ...
POLE_MAX = 15         # ... in at most 15 candles
MAJOR_N = 20          # a major swing has 20 candles on each side
DAY = 86_400_000
WEEK_LOOKBACK = 8     # how many calendar days / weeks to look back for a previous day / week that has candles

# ---------------------------------------------------------------- shared helpers (also used by ict.py)

def view(bars, flip=False):
    """Columns of the chart, turned upside down when flip is True (every price p becomes -p, highs and lows swap).
    Every directional detector is written once for the bullish side and run on both views, so the bearish rule is
    exactly the mirror of the bullish one (brief B: all short rules mirror the long rules)."""
    rows = [[b[0], -b[1], -b[3], -b[2], -b[4], b[5]] for b in bars] if flip else bars
    t, o, h, l, c, v = ind.cols(rows)
    return NS(rows=rows, t=t, o=o, h=h, l=l, c=c, v=v, n=len(rows), atr=ind.atr(h, l, c, 14), sw=st.swings(rows, SWING_N), flip=flip)

def neg(r, plain=(), swaps=()):
    """Turn a result found on the mirrored chart back into real prices. plain: keys holding one price.
    swaps: (low_key, high_key) pairs: both are negated and exchanged."""
    r = dict(r)
    for k in plain:
        if r.get(k) is not None: r[k] = -r[k]
    for a, b in swaps:
        r[a], r[b] = -r[b], -r[a]
    return r

def way(d, flip):
    """Direction in real prices of a 'bull' / 'bear' found in a view."""
    return d if not flip else ("bear" if d == "bull" else "bull")

def vol_ratio(x, j):
    """Volume of candle j divided by the average of the 20 candles before it (None when unknown)."""
    avg = sum(x.v[j - VOL_N:j]) / VOL_N if j >= VOL_N else 0
    return x.v[j] / avg if avg > 0 else None

def _weight(tf_min):
    return math.sqrt(max(tf_min, 1) / TF_BASE)

# ---------------------------------------------------------------- support and resistance zones

def _zones(sw, atr, at, close, tf_min=TF_BASE, look=ZONE_LOOK):
    """Zones as of candle `at`: swing points known by then (and at most `look` candles old), grouped when they lie within
    ZONE_WIDTH x ATR of the lowest point of their group. Groups need 2 or more points. Strongest first."""
    if not atr: return []
    pts = sorted((s for s in sw if s["known"] <= at and s["i"] >= at - look), key=lambda s: (s["price"], s["i"]))
    groups, cur = [], []
    for s in pts:
        if cur and s["price"] - cur[0]["price"] > ZONE_WIDTH * atr:
            groups.append(cur); cur = []
        cur.append(s)
    if cur: groups.append(cur)
    out = []
    for g in groups:
        if len(g) < 2: continue
        lo, hi = g[0]["price"], g[-1]["price"]
        side = "support" if hi < close else "resistance" if lo > close else "inside"
        out.append({"low": lo, "high": hi, "mid": (lo + hi) / 2, "touches": len(g),
                    "highs": sum(1 for s in g if s["kind"] == "high"), "lows": sum(1 for s in g if s["kind"] == "low"),
                    "first_i": min(s["i"] for s in g), "last_i": max(s["i"] for s in g), "tf": tf_min,
                    "strength": len(g) * _weight(tf_min), "side": side})
    out.sort(key=lambda z: (-z["strength"], -z["last_i"], z["low"]))
    return out

def zones(bars, at=None, tf_min=TF_BASE, sw=None, atr=None):
    """Support / resistance zones as of candle `at` (default: the newest candle), strongest first.
    sw and atr may be given when the caller already has them for the whole chart (always the whole history, not a slice)."""
    n = len(bars)
    at = n - 1 if at is None else at
    if at < 0 or at >= n: return []
    if sw is None: sw = st.swings(bars, SWING_N)
    if atr is None:
        _, _, h, l, c, _ = ind.cols(bars)
        atr = ind.atr(h, l, c, 14)
    return _zones(sw, atr[at], at, bars[at][4], tf_min)

def rank(zs):
    """Order zones from several timeframes together: strength = touches x sqrt(minutes / 15), so a 4h zone with 2 touches
    counts like a 15m zone with 8."""
    return sorted(zs, key=lambda z: (-z["strength"], -z["last_i"], z["low"]))

# ---------------------------------------------------------------- key levels

def _bucket_levels(bars, at, size, label):
    """High and low of the most recent earlier calendar bucket (day or week) that has candles and is covered from its start."""
    off = size_offset(label)
    cur = (bars[at][0] + off) // size
    for back in range(1, WEEK_LOOKBACK + 1):
        b = cur - back
        if b * size - off < bars[0][0]: return []                       # the data starts after this bucket began: not complete
        rows = [r for r in bars[:at + 1] if (r[0] + off) // size == b]
        if rows:
            hi, lo = max(r[2] for r in rows), min(r[3] for r in rows)
            return [{"kind": f"prev_{label}_high", "price": hi, "i": None}, {"kind": f"prev_{label}_low", "price": lo, "i": None}]
    return []

def size_offset(label):
    """Binance weekly candles open Monday 00:00 UTC; the Unix epoch was a Thursday, so weeks are shifted by 3 days."""
    return 3 * DAY if label == "week" else 0

def round_numbers(price):
    """The nearest round number below and above price (both strictly beyond it). Step = a power of ten, one digit below the
    price: 65 432 -> (65 000, 66 000); a price exactly on a round number gives the round numbers one step either side."""
    if price <= 0: return None, None
    step = 10 ** (math.floor(math.log10(price)) - 1)
    base = math.floor(price / step + 1e-9) * step
    lo = base - step if math.isclose(base, price, rel_tol=1e-12) else base
    return round(lo, 12), round(lo + (2 * step if math.isclose(base, price, rel_tol=1e-12) else step), 12)

def key_levels(bars, at=None, tf_min=None):
    """Levels price often reacts to, as of candle `at`: previous day high / low, previous week high / low, the latest major
    swing high / low (20 candles on each side), and the round numbers just below and above the close.
    Each level: kind, price, i (candle of a swing, else None). Day levels need candles of one day or shorter,
    week levels one week or shorter. A previous day / week counts only when the data covers it from its start."""
    n = len(bars)
    at = n - 1 if at is None else at
    if n == 0 or at < 0 or at >= n: return []
    step = tf_min * 60_000 if tf_min else (min(bars[k + 1][0] - bars[k][0] for k in range(min(n - 1, 50))) if n > 1 else DAY)
    out = []
    if step <= DAY: out += _bucket_levels(bars, at, DAY, "day")
    if step <= 7 * DAY: out += _bucket_levels(bars, at, 7 * DAY, "week")
    for s in reversed([s for s in st.swings(bars[:at + 1], MAJOR_N)]):
        if all(o["kind"] != f"major_{s['kind']}" for o in out):
            out.append({"kind": f"major_{s['kind']}", "price": s["price"], "i": s["i"]})
    below, above = round_numbers(bars[at][4])
    if below is not None:
        out += [{"kind": "round_below", "price": below, "i": None}, {"kind": "round_above", "price": above, "i": None}]
    return out

# ---------------------------------------------------------------- breakout and retest

def _break_scan(bars, tf_min, fast=True):
    """(breakouts, retests) for both directions. Zones are those known at the candle before the breakout.
    fast=True skips the zone search on candles whose close change does not pass any swing price: a zone edge is always a swing price,
    so no zone can be crossed there and the answer is exactly the same (tests compare fast=True with fast=False). About 4 times faster."""
    raw = view(bars, False)
    cache = {}
    def zs(at):
        if at not in cache: cache[at] = _zones(raw.sw, raw.atr[at], at, raw.c[at], tf_min)
        return cache[at]
    breaks, retests = [], []
    for flip in (False, True):
        x = raw if not flip else view(bars, True)
        tr = (lambda z: (-z["high"], -z["low"])) if flip else (lambda z: (z["low"], z["high"]))
        spent = []                                                           # zones already broken: (low, high) in the view
        edges = sorted(-s["price"] if flip else s["price"] for s in raw.sw)  # every zone edge is one of these prices
        for j in range(1, x.n):
            if not x.atr[j - 1]: continue
            spent = [q for q in spent if x.c[j] >= q[0]]                     # a close below the whole zone re-arms it
            crossed = []
            can = not fast or (x.c[j] > x.c[j - 1] and bisect.bisect_left(edges, x.c[j - 1]) < bisect.bisect_left(edges, x.c[j]))
            for Z in (zs(j - 1) if can else ()):                             # strongest zone first
                lo, hi = tr(Z)
                if x.c[j] > hi and x.c[j - 1] <= hi and not any(lo <= q[1] and q[0] <= hi for q in spent):   # first close above the top edge, not the same area again
                    crossed.append((Z, lo, hi))
            spent += [(lo, hi) for _, lo, hi in crossed]
            for Z, lo, hi in crossed[:1]:                                    # one breakout per candle: the strongest zone it crossed
                vr = vol_ratio(x, j)
                edge = -hi if flip else hi
                breaks.append({"i": j, "t": x.t[j], "dir": way("bull", flip), "zone": Z, "level": edge, "close": bars[j][4],
                               "vol": vr, "vol_ok": vr is not None and vr >= BREAK_VOL})
                for k in range(j + 1, min(j + RETEST_WAIT, x.n - 1) + 1):
                    a = x.atr[k]
                    if x.c[k] < lo: break                                    # closed back through the whole zone: failed breakout
                    body, wick = x.c[k] - x.o[k], x.o[k] - x.l[k]
                    if a and x.l[k] <= hi + RETEST_TOL * a and x.c[k] > hi and body > 0 and wick >= body:
                        stop = min(x.l[j + 1:k + 1])                         # below the retest low (B9 S2)
                        up = [tr(q)[0] for q in zs(k) if tr(q)[0] > x.c[k]]
                        target = min(up) if up else None                     # the next zone's near edge
                        r = {"i": k, "t": x.t[k], "dir": way("bull", flip), "zone": Z, "level": edge, "break_i": j,
                             "break_vol": vr, "vol_ok": vr is not None and vr >= BREAK_VOL, "entry": bars[k][4],
                             "stop": -stop if flip else stop, "target": None if target is None else (-target if flip else target)}
                        r["rr"] = None if target is None or x.c[k] <= stop else (target - x.c[k]) / (x.c[k] - stop)
                        retests.append(r)
                        break
    breaks.sort(key=lambda r: (r["i"], r["dir"]))
    retests.sort(key=lambda r: (r["i"], r["dir"]))
    return breaks, retests

def breakouts(bars, tf_min=TF_BASE):
    """Every first close beyond a zone edge (up through a resistance edge, down through a support edge), oldest first.
    A zone is reported once: it counts again only after a close beyond its other edge (price left it on the far side).
    Each: i, t, dir ('bull' up / 'bear' down), zone, level (the edge that was broken), close, vol (volume / 20 candle average),
    vol_ok (vol 1.5 or more, B6). Not filtered by volume: scoring (step 6) decides how much it counts."""
    return _break_scan(bars, tf_min)[0]

def retests(bars, tf_min=TF_BASE):
    """Breakout, return to the level, rejection. The rejection candle (long wick back out of the zone, closes beyond the
    broken edge in the breakout direction) confirms it. A close back through the whole zone first cancels it.
    Each: i, t, dir, zone, level, break_i, break_vol, vol_ok, entry (close), stop (beyond the retest extreme, raw),
    target (near edge of the next zone, or None), rr (reward / risk before fees, or None)."""
    return _break_scan(bars, tf_min)[1]

# ---------------------------------------------------------------- flagpole

def flagpoles(bars):
    """Strong, fast moves that end at their extreme: a fall (rise) of at least 3 ATR in at most 15 candles ending at its
    lowest (highest) candle, the start of a flag or pennant (B6). Reported when the end swing is known (3 candles later).
    Each: i, t (candle that confirmed it), start, end (candles), dir ('bear' fall / 'bull' rise), start_price, end_price,
    size, size_atr, candles."""
    out = []
    for flip in (False, True):
        x = view(bars, flip)
        for S in x.sw:
            if S["kind"] != "low": continue
            q, atr = S["i"], x.atr[S["known"]]
            if not atr or q < 1: continue
            a = max(range(max(0, q - POLE_MAX), q), key=lambda k: x.h[k])
            size = x.h[a] - S["price"]
            if size < POLE_ATR * atr or x.l[q] > min(x.l[a:q]): continue
            sp, ep = (-x.h[a], -S["price"]) if flip else (x.h[a], S["price"])
            out.append({"i": S["known"], "t": x.t[S["known"]], "start": a, "end": q, "dir": way("bear", flip),
                        "start_price": sp, "end_price": ep, "size": size, "size_atr": size / atr, "candles": q - a})
    out.sort(key=lambda r: (r["i"], r["dir"]))
    return out

# ---------------------------------------------------------------- neckline and location

def neckline(p):
    """The neckline of a reversal pattern from chartpatterns.py (double / triple top and bottom, head and shoulders and its
    inverse), as {a, b, price, slope}: two points (candle, price), its value at the confirming candle and its slope per candle.
    None for patterns without a neckline."""
    for ln in p.get("lines", ()):
        if ln["name"] == "neckline":
            (i1, p1), (i2, p2) = ln["a"], ln["b"]
            return {"a": ln["a"], "b": ln["b"], "price": p2, "slope": (p2 - p1) / (i2 - i1) if i2 != i1 else 0.0}
    return None

def _at(z, lo, hi, tol):
    return z["low"] - tol <= hi and lo <= z["high"] + tol

def _short(z):
    return {k: z[k] for k in ("low", "high", "touches", "strength", "tf", "side")}

def locate(bars, patterns, tf_min=TF_BASE, sw=None, atr=None):
    """Adds the location to candle patterns (candles.py) or chart patterns (chartpatterns.py). Returns new dicts with:
      at_support      the strongest zone below the close that the pattern's lowest price is in (or within 0.25 ATR of), else None
      at_resistance   the strongest zone above the close that the pattern's highest price is in (or within 0.25 ATR of), else None
      fits_location   bull patterns: True at support; bear patterns: True at resistance; neutral patterns: None
    Zones are those known at the pattern's candle. For chart patterns only swings from before the pattern started are used,
    otherwise a double bottom would always sit on the support it made itself."""
    n = len(bars)
    if sw is None: sw = st.swings(bars, SWING_N)
    if atr is None:
        _, _, h, l, c, _ = ind.cols(bars)
        atr = ind.atr(h, l, c, 14)
    out = []
    for p in patterns:
        i = p["i"]
        first = p["start"] if "start" in p else i - p.get("n", 1) + 1
        use = [s for s in sw if s["i"] < first]
        a = atr[i]
        zs = _zones(use, a, i, bars[i][4], tf_min) if a else []
        tol = AT_TOL * a if a else 0.0
        sup = next((z for z in zs if z["high"] < bars[i][4] and _at(z, p["low"], p["low"], tol)), None)
        res = next((z for z in zs if z["low"] > bars[i][4] and _at(z, p["high"], p["high"], tol)), None)
        fit = sup is not None if p["dir"] == "bull" else res is not None if p["dir"] == "bear" else None
        out.append(dict(p, at_support=sup and _short(sup), at_resistance=res and _short(res), fits_location=fit))
    return out

# ---------------------------------------------------------------- everything

def scan(bars, tf_min=TF_BASE):
    """All price action results for one chart: zones and key levels now, breakouts, retests and flagpoles over the history."""
    b, r = _break_scan(bars, tf_min)
    return {"zones": zones(bars, tf_min=tf_min), "levels": key_levels(bars, tf_min=tf_min), "breakouts": b, "retests": r,
            "flagpoles": flagpoles(bars)}
