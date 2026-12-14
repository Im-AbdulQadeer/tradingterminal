"""Facts about one timeframe of one coin (step 6). Everything here comes from the detectors of step 5 (indicators, structure,
candles, chartpatterns, priceaction, ict); nothing is detected twice and nothing new is invented.
Give it CLOSED candles only (the whole history you have, not a slice). Result: plain numbers and short lists that
strategies.py and score.py read, so those two files never touch candles. `ago` always means how many candles ago
(0 = the newest closed candle). The result is known at the newest closed candle, so it does not repaint."""
from . import indicators as ind, structure as st, candles as cd, chartpatterns as cpt, priceaction as pa, ict

MIN_BARS = 60
RECENT = 3          # a pattern or break completed in the last 3 candles counts as "just now"
SWEEP_AGO = 20      # sweeps and structure breaks up to 20 candles old are still part of the story
BREAK_AGO = 20
NEAR_ZONES = 3      # nearest zones kept on each side
RANGE_ADX, TREND_ADX, WILD_PCT = 20, 25, 0.80   # B3: range below ADX 20, trend above 25, wild = ATR in its top 20%

def _alive(bars, b):
    """An order block or breaker stays alive until a close beyond its far side (same rule as the chart drawing)."""
    for k in range(b["i"] + 1, len(bars)):
        c = bars[k][4]
        if (c < b["low"]) if b["dir"] == "bull" else (c > b["high"]): return False
    return True

def percentile(series, value):
    """Share of the known values that are at or below `value` (0 to 1)."""
    xs = [x for x in series if x is not None]
    return sum(x <= value for x in xs) / len(xs) if xs else None

def facts(bars, tf_min, light=False):
    """The facts of one timeframe. light=True skips the heavy detectors (zones, ICT, chart patterns): used for 1m candles."""
    n = len(bars)
    if n < MIN_BARS: return {"ok": False, "n": n, "need": MIN_BARS}
    t, o, h, l, c, v = ind.cols(bars)
    atr_s = ind.atr(h, l, c)
    a = atr_s[-1]
    if not a: return {"ok": False, "n": n, "need": MIN_BARS}
    s = ind.snapshot(bars)
    avg = sum(v[-21:-1]) / 20
    events, sw, trend = st.structure(bars)
    ev = events[-1] if events else None
    out = {"ok": True, "n": n, "tf": tf_min, "t": t[-1], "close": c[-1], "atr": a, "atr_pct": percentile(atr_s, a),
           "vol_ratio": v[-1] / avg if avg > 0 else None, "trend": trend, "closes": c[-6:],
           "rsi3": [x for x in ind.rsi(c) if x is not None][-3:],       # step 20 (S9): the last three RSI values, so a turn can be seen
           "event": None if ev is None else {"type": ev["type"], "dir": ev["dir"], "ago": n - 1 - ev["i"], "level": ev["level"]},
           "swing_lows": [q["price"] for q in sw if q["kind"] == "low"][-5:], "swing_highs": [q["price"] for q in sw if q["kind"] == "high"][-5:],
           "recent_low": min(l[-10:]), "recent_high": max(h[-10:]), **{k: s[k] for k in (
               "ema20", "ema50", "ema200", "rsi", "adx", "plus_di", "minus_di", "macd", "macd_hist", "hull_slope", "vwap", "kernel_rsi", "trend_dir")}}
    pats = cd.scan(bars, n - RECENT)
    if not light:
        pats = pa.locate(bars, sorted(pats, key=lambda p: (p["i"], p["key"])), tf_min, sw=sw, atr=atr_s) if pats else []
    out["candles"] = [{"key": p["key"], "name": p["name"], "dir": p["dir"], "fits": p["fits"], "vol": p["vol"], "ago": n - 1 - p["i"],
                       "at_zone": p.get("fits_location")} for p in pats if p["dir"] != "neutral"]
    if light: return dict(out, zones=[], levels=[], fvgs=[], sweeps=[], blocks=[], breakers=[], unicorns=[], golden=None, shapes=[],
                          retests=[], breakouts=[])
    zs = pa.zones(bars, tf_min=tf_min, sw=sw, atr=atr_s)
    sup = sorted((z for z in zs if z["side"] == "support"), key=lambda z: -z["high"])[:NEAR_ZONES]
    res = sorted((z for z in zs if z["side"] == "resistance"), key=lambda z: z["low"])[:NEAR_ZONES]
    ins = [z for z in zs if z["side"] == "inside"]
    out["zones"] = [{k: z[k] for k in ("low", "high", "side", "touches", "strength")} for z in sup + ins + res]
    out["levels"] = [{"kind": q["kind"], "price": q["price"]} for q in pa.key_levels(bars, tf_min=tf_min)]
    out["fvgs"] = [{"dir": g["dir"], "low": g["low"], "high": g["high"], "state": g["state"], "ago": n - 1 - g["i"]} for g in ict.open_fvgs(bars)]
    out["sweeps"] = [{"dir": q["dir"], "level": q["level"], "wick": q["wick"], "ago": n - 1 - q["i"]}
                     for q in ict.sweeps(bars) if n - 1 - q["i"] <= SWEEP_AGO]
    obs, brk, uni = ict._chain(bars)
    out["blocks"] = [{"dir": b["dir"], "low": b["low"], "high": b["high"]} for b in obs if _alive(bars, b)][-6:]
    out["breakers"] = [{"dir": b["dir"], "low": b["low"], "high": b["high"], "ago": n - 1 - b["i"]} for b in brk if _alive(bars, b)][-6:]
    out["unicorns"] = [{k: u[k] for k in ("dir", "entry", "stop", "target", "rr")} | {"ago": n - 1 - u["i"]}
                       for u in uni if n - 1 - u["i"] <= RECENT]
    g = ict.golden_zone(bars)
    out["golden"] = None if g is None else {k: g[k] for k in ("dir", "low", "high", "in_zone", "retrace")}
    shapes = [p for p in cpt.scan(bars, n - RECENT) if p["key"] in cpt.KINDS]
    shapes = pa.locate(bars, shapes, tf_min, sw=sw, atr=atr_s) if shapes else []
    out["shapes"] = [{"key": p["key"], "name": p["name"], "dir": p["dir"], "role": p["role"], "entry": p["entry"], "stop": p["stop"],
                      "target": p["target"], "rr": p["rr"], "vol_ok": p["vol_ok"], "low": p["low"], "high": p["high"],
                      "at_zone": p.get("fits_location"), "ago": n - 1 - p["i"]} for p in shapes]
    breaks, retests = pa._break_scan(bars, tf_min)
    out["retests"] = [{k: r[k] for k in ("dir", "level", "entry", "stop", "target", "rr", "vol_ok")} | {"ago": n - 1 - r["i"]}
                      for r in retests if n - 1 - r["i"] <= RECENT]
    out["breakouts"] = [{"dir": b["dir"], "level": b["level"], "vol_ok": b["vol_ok"], "vol": b["vol"], "ago": n - 1 - b["i"]}
                        for b in breaks if n - 1 - b["i"] <= BREAK_AGO]
    return out

def condition(f1h):
    """Market condition of a coin (B3) from its 1h facts: 'wild' (ATR in its top 20% of the loaded days), 'trend' (ADX above 25),
    'range' (ADX below 20) or 'mixed' (ADX 20 to 25). None when the facts are missing."""
    if not f1h or not f1h.get("ok") or f1h.get("adx") is None: return None
    if (f1h.get("atr_pct") or 0) >= WILD_PCT: return "wild"
    if f1h["adx"] > TREND_ADX: return "trend"
    if f1h["adx"] < RANGE_ADX: return "range"
    return "mixed"
