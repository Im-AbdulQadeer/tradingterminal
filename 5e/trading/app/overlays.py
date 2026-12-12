"""Chart overlays (brief 13.3, step 5E). Turns the results of steps 5A to 5D into one answer the chart can draw.
Nothing new is detected here: every number comes from indicators.py, structure.py, candles.py, chartpatterns.py,
priceaction.py and ict.py. This file only picks what is worth drawing and turns candle numbers into candle times.

Closed candles only. build() drops the forming candle, so what is drawn never repaints: an arrow, line or box that is
on the chart now will still be there, in the same place, after the next candle closes. (Boxes that describe the state
"now", like open Fair Value Gaps, zones and order blocks that are still alive, can of course disappear once price
trades through them: that is the market moving, not a repaint.)

Every time is a candle open time in milliseconds (UTC), exactly like the chart bars. The page turns them into
Pakistan time. build() gives (all lists are oldest first):
  series       one list of times and one list per indicator (None where the value is not known yet)
  zones        nearest support / resistance zones now: low, high, side, touches, strength, t0 (first point), t1 (last point)
  levels       previous day / week high and low, latest major swings, round numbers: kind, price, t (None = no start)
  gaps         Fair Value Gaps not yet filled: t0 (first candle), t (candle 3), low, high, dir, state, size_atr
  blocks       order blocks still alive; breakers  breakers still alive; sweeps; unicorns; golden (or None)
  structure    events (BOS / CHoCH) and swings (HH, HL, LH, LL)
  candles      candlestick patterns with a direction: t, key, name, dir, loc (on a zone: True / False / None), fits (right trend), vol
  shapes       chart patterns with lines, points, entry, stop, target (B6)
  breakouts, retests, poles
  counts       how many of each, for the screen"""
import asyncio, math, time
from collections import OrderedDict
from . import indicators as ind, structure as st, candles as cd, chartpatterns as cpt, priceaction as pa, ict

# Editable settings (my choices where the brief is silent, see DECISIONS.md).
MIN_BARS = 60        # fewer closed candles than this: nothing is drawn
PAGE = 499           # candles per Binance request (same as the chart)
MAX_PAGES = 10       # the chart keeps at most 5000 candles
NEAR_ZONES = 4       # nearest zones drawn on each side of the price
KEEP = 60            # newest items kept for each long list (sweeps, gaps, blocks, breakouts ...), more on long charts (one sixth of the candles)
KEEP_CANDLES = 400   # newest candlestick patterns kept (at least as many as there are candles on long charts)
KEEP_SWINGS = 40
CACHE_MAX = 12       # finished answers kept in memory
RETRY = 5.0          # seconds an answer without the newest candle is kept

def _r(x):
    """A float with 10 significant digits, or None when it is missing or not a finite number (JSON cannot carry NaN)."""
    return None if x is None or not math.isfinite(x) else float(f"{x:.10g}")

def _col(xs):
    return [_r(x) for x in xs]

def _end(bars, after, low, high, way):
    """Open time of the first close after candle `after` that ends a block: below its low for a 'bull' block, above its
    high for a 'bear' block. None while the block is still alive."""
    for k in range(after + 1, len(bars)):
        c = bars[k][4]
        if (c < low) if way == "bull" else (c > high): return bars[k][0]
    return None

def build(bars, tf_min, now=None):
    """Everything to draw for these candles. `now` (ms): candles that have not finished by then are dropped.
    Always give the whole history you have (not a slice), so ATR and swings are the same as on the full chart."""
    bars = ind.closed(bars, tf_min * 60_000, now) if now is not None else list(bars)
    n = len(bars)
    if n < MIN_BARS: return {"ok": False, "n": n, "need": MIN_BARS}
    T = lambda i: bars[i][0]
    keep, keep_c, keep_s = max(KEEP, n // 6), max(KEEP_CANDLES, n), max(KEEP_SWINGS, n // 10)   # longer charts keep more
    t, o, h, l, c, v = ind.cols(bars)
    au, am, al, _ = ind.atr_bands(h, l, c)
    tl, td = ind.supertrend(h, l, c)
    hm, hs, _ = ind.hull_osc(h, l, c)
    series = {"t": t, "atr_upper": _col(au), "atr_mid": _col(am), "atr_lower": _col(al), "trend": _col(tl), "trend_dir": td,
              "hull": _col(hm), "hull_slope": _col(hs), "rsi": _col(ind.rsi(c)), "kernel_rsi": _col(ind.kernel_rsi(c))}

    events, sw, _ = st.structure(bars)
    pats, shapes = cd.scan(bars), cpt.scan(bars)
    located = pa.locate(bars, sorted(pats + shapes, key=lambda p: (p["i"], p["key"])), tf_min)
    action, ic = pa.scan(bars, tf_min), ict.scan(bars)

    sup = sorted((z for z in action["zones"] if z["side"] == "support"), key=lambda z: -z["high"])[:NEAR_ZONES]
    res = sorted((z for z in action["zones"] if z["side"] == "resistance"), key=lambda z: z["low"])[:NEAR_ZONES]
    ins = [z for z in action["zones"] if z["side"] == "inside"]
    zones = [{"low": _r(z["low"]), "high": _r(z["high"]), "side": z["side"], "touches": z["touches"], "strength": _r(z["strength"]),
              "t0": T(z["first_i"]), "t1": T(z["last_i"])} for z in sup + ins + res]
    levels = [{"kind": q["kind"], "price": _r(q["price"]), "t": None if q["i"] is None else T(q["i"])} for q in action["levels"]]

    gaps = [{"t0": T(g["start"]), "t": T(g["i"]), "low": _r(g["low"]), "high": _r(g["high"]), "dir": g["dir"], "state": g["state"],
             "size_atr": _r(g["size_atr"])} for g in ic["open_fvgs"]][-keep:]
    blocks = [{"t0": T(b["ob"]), "t": T(b["i"]), "low": _r(b["low"]), "high": _r(b["high"]), "dir": b["dir"], "type": b["type"]}
              for b in ic["order_blocks"] if _end(bars, b["i"], b["low"], b["high"], b["dir"]) is None][-keep:]
    breakers = [{"t0": T(b["ob"]), "t": T(b["i"]), "low": _r(b["low"]), "high": _r(b["high"]), "dir": b["dir"], "sweep_t": T(b["sweep"]),
                 "sweep_level": _r(b["sweep_level"])} for b in ic["breakers"] if _end(bars, b["i"], b["low"], b["high"], b["dir"]) is None][-keep:]
    sweeps = [{"t": T(s["i"]), "t0": T(s["swing"]), "dir": s["dir"], "level": _r(s["level"]), "wick": _r(s["wick"]),
               "depth_atr": _r(s["depth_atr"])} for s in ic["sweeps"]][-keep:]
    unicorns = [{"t": T(u["i"]), "t0": T(u["breaker"]), "dir": u["dir"], "entry": _r(u["entry"]), "stop": _r(u["stop"]), "target": _r(u["target"]),
                 "rr": _r(u["rr"]), "low": _r(u["low"]), "high": _r(u["high"]), "zone_low": _r(u["zone_low"]), "zone_high": _r(u["zone_high"])}
                for u in ic["unicorns"]][-keep:]
    g = ic["golden_zone"]
    golden = None if g is None else {"dir": g["dir"], "t0": T(g["start_i"]), "t1": T(g["end_i"]), "start": _r(g["start"]), "end": _r(g["end"]),
                                     "low": _r(g["low"]), "high": _r(g["high"]), "in_zone": g["in_zone"], "retrace": _r(g["retrace"])}

    structure = {"events": [{"t": T(e["i"]), "t0": T(e["swing"]), "type": e["type"], "dir": e["dir"], "level": _r(e["level"])} for e in events][-keep:],
                 "swings": [{"t": T(s["i"]), "tk": T(s["known"]), "kind": s["kind"], "price": _r(s["price"]), "label": s["label"]} for s in sw][-keep_s:]}

    candles = [{"t": p["t"], "key": p["key"], "name": p["name"], "dir": p["dir"], "loc": p["fits_location"], "fits": p["fits"], "vol": _r(p["vol"])}
               for p in located if p["key"] in cd.KINDS and p["dir"] != "neutral"][-keep_c:]
    drawn = [{"key": p["key"], "name": p["name"], "dir": p["dir"], "role": p["role"], "t": p["t"], "t0": T(p["start"]), "level": _r(p["level"]),
              "entry": _r(p["entry"]), "stop": _r(p["stop"]), "target": _r(p["target"]), "rr": _r(p["rr"]), "vol_ok": p["vol_ok"], "loc": p["fits_location"],
              "points": [{"t": T(q["i"]), "price": _r(q["price"]), "label": q["label"]} for q in p["points"]],
              "lines": [{"name": q["name"], "a": [T(q["a"][0]), _r(q["a"][1])], "b": [T(q["b"][0]), _r(q["b"][1])]} for q in p["lines"]]}
             for p in located if p["key"] in cpt.KINDS][-keep:]
    breakouts = [{"t": b["t"], "dir": b["dir"], "level": _r(b["level"]), "vol_ok": b["vol_ok"], "vol": _r(b["vol"])} for b in action["breakouts"]][-keep:]
    retests = [{"t": r["t"], "t0": T(r["break_i"]), "dir": r["dir"], "level": _r(r["level"]), "entry": _r(r["entry"]), "stop": _r(r["stop"]),
                "target": _r(r["target"]), "rr": _r(r["rr"]), "vol_ok": r["vol_ok"]} for r in action["retests"]][-keep:]
    poles = [{"t": p["t"], "t0": T(p["start"]), "t1": T(p["end"]), "p0": _r(p["start_price"]), "p1": _r(p["end_price"]), "dir": p["dir"],
              "atr": _r(p["size_atr"])} for p in action["flagpoles"]][-keep:]

    out = {"ok": True, "n": n, "first": bars[0][0], "last": bars[-1][0], "tf_min": tf_min, "series": series, "zones": zones, "levels": levels,
           "gaps": gaps, "blocks": blocks, "breakers": breakers, "sweeps": sweeps, "unicorns": unicorns, "golden": golden, "structure": structure,
           "candles": candles, "shapes": drawn, "breakouts": breakouts, "retests": retests, "poles": poles}
    out["counts"] = {k: len(out[k]) for k in ("zones", "levels", "gaps", "blocks", "breakers", "sweeps", "unicorns", "candles", "shapes", "breakouts", "retests", "poles")}
    out["counts"]["structure"] = len(structure["events"])
    out["counts"]["golden"] = 0 if golden is None else 1
    return out

# ---------------------------------------------------------------- server side: fetch, build, remember

_cache, _busy = OrderedDict(), {}

async def get(m, symbol, tf, count=PAGE, now=None):
    """build() for the newest candles of a coin. `count` is how many candles the page has loaded, so the drawing covers all of
    them (499 candles per Binance request, at most 5000). The answer is kept until the next candle closes. An answer that
    does not yet contain the newest closed candle (Binance publishes it a moment late) is kept only for a few seconds."""
    from . import chart
    now = int(time.time() * 1000) if now is None else now
    size = chart.TF[tf] * 60_000
    pages = min(MAX_PAGES, max(1, -(-int(count) // PAGE)))
    want = chart.period(now, tf) - size                    # open time of the newest closed candle
    key = (symbol, tf, pages, want)
    def fresh():
        hit = _cache.get(key)
        if hit and hit[0] > time.time():
            _cache.move_to_end(key)
            return hit[1]
    if fresh() is not None: return fresh()
    lock = _busy.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            if fresh() is not None: return fresh()          # another request just built it
            bars = await chart.history(m, symbol, tf)
            for _ in range(pages - 1):
                if not bars: break
                older = await chart.history(m, symbol, tf, bars[0][0] - 1)
                if not older: break
                bars = older + bars
            out = await asyncio.to_thread(build, bars, chart.TF[tf], now)
            _cache[key] = (math.inf if out.get("last") == want else time.time() + RETRY, out)
            while len(_cache) > CACHE_MAX: _cache.popitem(last=False)
            return out
    finally:
        _busy.pop(key, None)
