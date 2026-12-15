"""The eight starter strategies S1 to S8 (brief B9), S9 Trend pullback (step 20) and S10 Trend Momentum (6T) (step 21:
the Six Terminals futures logic). Each one is written once with a direction number d (+1 = long, -1 = short)
and runs for both sides, so every short rule is the exact mirror of its long rule (brief Part B).
A strategy reads the facts of analysis.py and returns a candidate trade plan or None:
  strategy, name, side, tf (the chart the trigger is on), entry, stop, target, rr (before fees), rr_net (after fees and slippage),
  triggered (the trigger candle or break has closed), trigger (what happened), need (what is still missing when not triggered),
  key_price (the price to watch), reason (one simple line), atr (of tf), t (open time of the trigger candle), practice_only.
Stops and targets follow B9. They are starting rules, not proven winners: step 7 measures them. Until then S1 to S7 may make strong
signals (APPROVED) and S8 is practice only (B9: "Practice only until proven"). All numbers below are editable."""
from . import engine as e

STOP_BUFFER = 0.25      # S1: stop is 0.25 ATR beyond the swing (B9)
PAD = 0.1               # other stops sit 0.1 ATR beyond the level the brief names, so a wick that only touches it does not stop the trade
BAND_DEEP, BAND_SHALLOW = 0.5, 0.25   # S1: how far past the EMA 20-50 band price may be (ATR)
AT_ZONE = 0.25          # "at a zone": inside it or within 0.25 ATR
SWEEP_WINDOW = 12       # S4: sweep, shift and gap come within 12 candles
BREAK_WINDOW = 12       # S2: waiting for the retest after a breakout, up to 12 candles
MIN_RR, DEFAULT_RR = 1.5, 2.0
SCALP_RR = 1.5
APPROVED = {"S1", "S2", "S3", "S4", "S5", "S6", "S7", "S10"}   # may make STRONG signals; step 7 will keep only those that pass back tests
OWN_RULES = {"S10"}   # step 21: trades on its own conditions like in the Six Terminals (no score threshold, Kelly, checklist or BTC-trend gate; the checks are still shown)
TF_NAME = {"1m": "1 minute", "5m": "5 minute", "15m": "15 minute", "1h": "1 hour", "4h": "4 hour"}
TF_MIN = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240}

def word(d): return "bull" if d > 0 else "bear"
def trend_word(d): return "up" if d > 0 else "down"
def side_name(d): return "long" if d > 0 else "short"

def net_rr(d, entry, stop, target):
    """Reward to risk after both taker fees and both slippages (the fees B11 warns about)."""
    cost = float(2 * (e.TAKER + e.SLIPPAGE)) * entry
    risk, reward = d * (entry - stop), d * (target - entry)
    return (reward - cost) / (risk + cost) if risk > 0 else None

def plan(d, entry, stop, target, min_rr=None):
    """(stop, target) checked. Stop must be on the losing side. A missing, wrong-side or too near target becomes 2R (or min_rr)."""
    risk = d * (entry - stop)
    if risk <= 0: return None
    if target is None or d * (target - entry) <= 0 or (min_rr and d * (target - entry) < min_rr * risk):
        target = entry + d * (min_rr or DEFAULT_RR) * risk
    return stop, target

def trigger_candle(f, d, keys):
    """The pattern on the newest closed candle of this timeframe that points our way, or None."""
    return next((p for p in f["candles"] if p["ago"] == 0 and p["dir"] == word(d) and p["key"] in keys), None)

def swing_ref(f, d, entry):
    """Nearest swing below the entry for a long (above for a short); else the extreme of the last 10 candles."""
    pts = f["swing_lows"] if d > 0 else f["swing_highs"]
    ok = [p for p in pts if d * (entry - p) > 0]
    return ok[-1] if ok else (f["recent_low"] if d > 0 else f["recent_high"])

def ahead(f, d, entry):
    """Nearest swing in the trade direction (the previous high for a long)."""
    pts = [p for p in (f["swing_highs"] if d > 0 else f["swing_lows"]) if d * (p - entry) > 0]
    return min(pts, key=lambda p: d * (p - entry)) if pts else None

def cand(sid, name, d, tf, f, entry, stop, target, triggered, trigger, need, key_price, reason, min_rr=None, ago=0, max_hold_ms=None):
    p = plan(d, entry, stop, target, min_rr)
    if p is None: return None
    stop, target = p
    risk = d * (entry - stop)
    return {"strategy": sid, "name": name, "side": side_name(d), "tf": tf, "entry": entry, "stop": stop, "target": target,
            "rr": d * (target - entry) / risk, "rr_net": net_rr(d, entry, stop, target), "triggered": bool(triggered),
            "trigger": trigger if triggered else None, "need": None if triggered else need, "key_price": key_price,
            "reason": reason, "atr": f["atr"], "t": f["t"] - ago * TF_MIN[tf] * 60_000,   # t = open time of the trigger candle
            "practice_only": sid not in APPROVED, "max_hold_ms": max_hold_ms}

def ok(ctx, *tfs):
    return all(ctx["f"].get(t, {}).get("ok") for t in tfs)

def at_zone(z, px, atr, d):
    """Price is in (or within 0.25 ATR of) a zone that can act as support for a long / resistance for a short."""
    return z["side"] in ("inside", "support" if d > 0 else "resistance") and z["low"] - AT_ZONE * atr <= px <= z["high"] + AT_ZONE * atr

REVERSAL = {"bull": {"bullish_engulfing", "bullish_pin_bar", "hammer"}, "bear": {"bearish_engulfing", "bearish_pin_bar", "shooting_star"}}

def s1(ctx, d):
    """S1 Trend pullback: 1h trend and EMA 200 with us, 15m pullback to EMA 20-50 or the golden zone, 5m engulfing or pin bar."""
    if not ok(ctx, "1h", "15m", "5m"): return None
    f1, f15, f5, px = ctx["f"]["1h"], ctx["f"]["15m"], ctx["f"]["5m"], ctx["price"]
    if f1["ema200"] is None or f15["ema20"] is None or f15["ema50"] is None: return None
    if not (d * (f1["close"] - f1["ema200"]) > 0 and f1["trend"] == trend_word(d)): return None
    a = f15["atr"]
    lo, hi = sorted((d * f15["ema20"], d * f15["ema50"]))
    g = f15["golden"]
    gold = bool(g and g["dir"] == word(d) and g["in_zone"])
    if not (lo - BAND_DEEP * a <= d * px <= hi + BAND_SHALLOW * a or gold): return None
    t = trigger_candle(f5, d, REVERSAL[word(d)])
    entry = f5["close"]
    stop = swing_ref(f15, d, entry) - d * STOP_BUFFER * a
    prev = ahead(f15, d, entry)
    risk = d * (entry - stop)
    target = prev if prev is not None and 1.5 * risk <= d * (prev - entry) <= 2 * risk else entry + d * 2 * risk
    where = "the golden zone" if gold else "the 15 minute EMA 20-50 area"
    return cand("S1", "Trend pullback", d, "5m", f5, entry, stop, target, t, t and t["name"] + " on the 5 minute chart",
                "a " + ("bullish" if d > 0 else "bearish") + " engulfing or pin bar candle on the 5 minute chart",
                (f15["ema20"] + f15["ema50"]) / 2, f"The 1 hour trend is {trend_word(d)} and price pulled back to {where}.")

def s2(ctx, d):
    """S2 Breakout retest: close beyond a key level with volume, price returns to it and a rejection candle holds it."""
    if not ok(ctx, "15m"): return None
    f, px = ctx["f"]["15m"], ctx["price"]
    a = f["atr"]
    r = next((r for r in f["retests"] if r["dir"] == word(d)), None)
    if r:
        entry = r["entry"]
        stop = r["stop"] - d * PAD * a
        return cand("S2", "Breakout retest", d, "15m", f, entry, stop, r["target"], True, "retest of the broken level held", None, r["level"],
                    "Price broke a key level, came back to it and the level held.", min_rr=MIN_RR, ago=r["ago"])
    b = next((b for b in reversed(f["breakouts"]) if b["dir"] == word(d) and b["vol_ok"] and b["ago"] <= BREAK_WINDOW), None)
    if b and d * (px - b["level"]) <= 0.75 * a and d * (px - b["level"]) >= -0.75 * a:
        entry = b["level"]
        stop = b["level"] - d * 0.75 * a
        return cand("S2", "Breakout retest", d, "15m", f, entry, stop, None, False, None,
                    "a rejection candle at the broken level on the 15 minute chart", b["level"],
                    "Price broke a key level with strong volume and is coming back to test it.")
    return None

def s3(ctx, d):
    """S3 Range bounce: range market (15m ADX under 20), price at the near edge, hammer / engulfing there."""
    if not ok(ctx, "15m", "5m"): return None
    f15, f5, px = ctx["f"]["15m"], ctx["f"]["5m"], ctx["price"]
    if f15["adx"] is None or f15["adx"] >= 20: return None
    a = f15["atr"]
    sup = [z for z in f15["zones"] if z["side"] in ("support", "inside")]
    res = [z for z in f15["zones"] if z["side"] in ("resistance", "inside")]
    near, far = (max(sup, key=lambda z: z["high"], default=None), min(res, key=lambda z: z["low"], default=None)) if d > 0 else \
                (min(res, key=lambda z: z["low"], default=None), max(sup, key=lambda z: z["high"], default=None))
    if near is None or far is None or near is far or not at_zone(near, px, a, d): return None
    t = trigger_candle(f5, d, REVERSAL[word(d)])
    entry = f5["close"]
    stop = (near["low"] if d > 0 else near["high"]) - d * STOP_BUFFER * a
    top = far["low"] if d > 0 else far["high"]
    mid = (entry + top) / 2
    risk = d * (entry - stop)
    target = mid if risk > 0 and d * (mid - entry) >= MIN_RR * risk else top
    return cand("S3", "Range bounce", d, "5m", f5, entry, stop, target, t, t and t["name"] + " at the edge of the range",
                "a hammer, pin bar or engulfing candle on the 5 minute chart", near["low"] if d > 0 else near["high"],
                "Price is moving sideways and touched the " + ("bottom" if d > 0 else "top") + " of its range.")

def s4(ctx, d):
    """S4 Sweep and shift: a low (high) is swept, structure shifts, entry in the new Fair Value Gap, stop beyond the sweep wick."""
    if not ok(ctx, "5m"): return None
    f, px = ctx["f"]["5m"], ctx["price"]
    a = f["atr"]
    sw = next((s for s in f["sweeps"] if s["dir"] == word(d) and s["ago"] <= SWEEP_WINDOW), None)
    ev = f["event"]
    if not sw or not ev or ev["dir"] != trend_word(d) or ev["ago"] > sw["ago"]: return None
    edges = lambda g: (g["high"], g["low"]) if d > 0 else (g["low"], g["high"])   # (top, bottom): top = the edge price comes from
    gaps = [g for g in f["fvgs"] if g["dir"] == word(d) and g["ago"] <= sw["ago"]
            and d * (px - edges(g)[1]) >= -PAD * a and d * (px - edges(g)[0]) <= 3 * a]
    if not gaps: return None
    g = gaps[-1]
    top, bottom = edges(g)
    inside = d * (f["close"] - top) <= 0 and d * (f["close"] - bottom) >= -PAD * a
    entry = f["close"] if inside else top
    stop = sw["wick"] - d * PAD * a
    liq = ahead(f, d, entry)
    return cand("S4", "Sweep and shift", d, "5m", f, entry, stop, liq, inside, "price is back inside the new Fair Value Gap",
                "price to come back into the Fair Value Gap", top,
                "Price grabbed the " + ("lows" if d > 0 else "highs") + ", then turned. Entry is in the gap the turn left behind.", min_rr=MIN_RR)

def s5(ctx, d):
    """S5 Unicorn: sweep, structure shift, then a retest where the breaker block and a Fair Value Gap overlap."""
    for tf in ("15m", "5m"):
        if not ok(ctx, tf): continue
        f = ctx["f"][tf]
        u = next((u for u in f["unicorns"] if u["dir"] == word(d)), None)
        if u:
            return cand("S5", "Unicorn", d, tf, f, u["entry"], u["stop"] - d * PAD * f["atr"], u["target"], True,
                        "Unicorn retest on the " + tf + " chart", None, u["entry"],
                        "A sweep, a turn and a retest where a breaker block and a gap overlap.", ago=u["ago"])
    return None

FLAGS = {"bull": {"bull_flag", "bull_pennant"}, "bear": {"bear_flag", "bear_pennant"}}
REVERSALS = {"bull": {"double_bottom", "triple_bottom", "inverse_head_and_shoulders"}, "bear": {"double_top", "triple_top", "head_and_shoulders"}}

def s6(ctx, d):
    """S6 Flag continuation: strong pole, small flag, break of the flag. Volume decides how many points it earns (B10)."""
    for tf in ("15m", "5m"):
        if not ok(ctx, tf): continue
        f = ctx["f"][tf]
        p = next((p for p in f["shapes"] if p["key"] in FLAGS[word(d)]), None)
        if p:
            return cand("S6", "Flag continuation", d, tf, f, p["entry"], p["stop"] - d * PAD * f["atr"], p["target"], True,
                        p["name"] + " broke on the " + tf + " chart", None, p["entry"],
                        "A strong move, a small pause, and price has now broken out of the pause.", ago=p["ago"])
    return None

def s7(ctx, d):
    """S7 Reversal at a big level: 1h or 4h zone, and a double / triple bottom or inverse head and shoulders on the 15m chart."""
    if not ok(ctx, "15m"): return None
    f, px = ctx["f"]["15m"], ctx["price"]
    p = next((p for p in f["shapes"] if p["key"] in REVERSALS[word(d)]), None)
    if p is None: return None
    big = next((tf for tf in ("1h", "4h") if ok(ctx, tf) and any(at_zone(z, px, ctx["f"][tf]["atr"], d) for z in ctx["f"][tf]["zones"])), None)
    if big is None: return None
    return cand("S7", "Reversal at a big level", d, "15m", f, p["entry"], p["stop"] - d * PAD * f["atr"], p["target"], True,
                p["name"] + " on the 15 minute chart", None, p["entry"],
                f"A {p['name']} formed at a strong {big} " + ("support" if d > 0 else "resistance") + " area.", ago=p["ago"])

def s8(ctx, d):
    """S8 VWAP momentum scalp (practice only): 1m and 5m close back on our side of the daily VWAP, volume 1.5 x the average."""
    if not ok(ctx, "1m", "5m"): return None
    f1, f5 = ctx["f"]["1m"], ctx["f"]["5m"]
    v1, v5 = f1["vwap"], f5["vwap"]
    if v1 is None or v5 is None: return None
    side = lambda x, v: d * (x - v) > 0
    reclaim = lambda f, v: side(f["closes"][-1], v) and any(not side(x, v) for x in f["closes"][:-1])
    if not (side(f5["close"], v5) and reclaim(f1, v1) or reclaim(f5, v5) and side(f1["close"], v1)): return None
    vol = f1["vol_ratio"] is not None and f1["vol_ratio"] >= 1.5
    entry = f1["close"]
    stop = swing_ref(f1, d, entry) - d * PAD * f1["atr"]
    risk = d * (entry - stop)
    return cand("S8", "VWAP momentum scalp", d, "1m", f1, entry, stop, entry + d * SCALP_RR * risk if risk > 0 else None,
                vol, "price took back the daily VWAP with strong volume", "strong volume (1.5 times the average) on the 1 minute chart", v1,
                "Price took back the daily average price (VWAP) on the 1 and 5 minute charts.")

def s9(ctx, d):
    """S9 Trend pullback (step 20, params aligned to the Six Terminals in step 21; NOT S1: S1 uses the EMA band and a
    candle pattern on the 5 minute chart; this one uses the RSI on the 1 hour chart). In an uptrend the price pulls
    back, the RSI falls to between 40 and 60 and then turns up; in a downtrend it is the exact mirror. The turn itself,
    on the newest closed 1 hour candle, is the trigger. Stop 1.3 ATR, target 2.6 ATR (2R), longest hold 24 hours (the owner's step 21 cap: in the Six Terminals, holds past a day lost money),
    trailing stop after 1R like every trade. Shadow only until it earns its way live."""
    if not ok(ctx, "1h"): return None
    f, px = ctx["f"]["1h"], ctx["price"]
    if f["trend"] != trend_word(d): return None
    rsi = f.get("rsi3") or []
    if len(rsi) < 2: return None
    last, prev = rsi[-1], rsi[-2]
    if not (40 <= last <= 60): return None
    turned = (last > prev) if d > 0 else (last < prev)
    entry = f["close"]
    word = "up" if d > 0 else "down"
    return cand("S9", "Trend pullback", d, "1h", f, entry, entry - d * 1.3 * f["atr"], entry + d * 2.6 * f["atr"], turned,
                f"RSI turned {word} from 40-60 on the 1 hour chart",
                "the RSI to fall to between 40 and 60 and turn " + word + " on the 1 hour chart", entry,
                f"The 1 hour trend is {trend_word(d)} and the 1 hour RSI pulled back to 40-60 and turned {word}.",
                max_hold_ms=24 * 3_600_000)

def s10(ctx, d):
    """S10 Trend Momentum (6T) (step 21: the Six Terminals futures workhorse, brought over with its own rules).
    1 hour chart. Long: price above EMA 50, EMA 20 above EMA 50 above EMA 200, MACD above zero, RSI 48 to 70.
    Short is the exact mirror: price below EMA 50, EMA 20 below EMA 50 below EMA 200, MACD below zero, RSI 30 to 52.
    Stop 1.2 ATR (step 29: tightened from 1.5 so one loss is smaller, like the Six Terminals average loss), target 3.3 ATR (2.75R), trailing stop after 1R, no partial profit, longest hold 24 hours (the owner's
    cap from the Six Terminals evidence: trades closing under a day made the money, longer holds lost it), and an
    early exit when EMA 20 crosses back through EMA 50 against the trade (runner.exit_why). It trades on these
    conditions alone: no score threshold, Kelly, checklist or BTC-trend gate (the checks are still shown)."""
    if not ok(ctx, "1h"): return None
    f = ctx["f"]["1h"]
    if any(f.get(k) is None for k in ("ema20", "ema50", "ema200", "macd", "rsi")): return None
    lo, hi = (48, 70) if d > 0 else (30, 52)
    if not (d * (f["close"] - f["ema50"]) > 0 and d * (f["ema20"] - f["ema50"]) > 0 and d * (f["ema50"] - f["ema200"]) > 0
            and d * f["macd"] > 0 and lo <= f["rsi"] <= hi): return None
    entry = f["close"]
    stack = "EMA 20 above EMA 50 above EMA 200" if d > 0 else "EMA 20 below EMA 50 below EMA 200"
    return cand("S10", "Trend Momentum (6T)", d, "1h", f, entry, entry - d * 1.2 * f["atr"], entry + d * 3.3 * f["atr"], True,
                f"{stack}, MACD {'above' if d > 0 else 'below'} zero, RSI {f['rsi']:.0f} on the 1 hour chart", None, f["ema50"],
                f"The 1 hour trend is established ({stack}), MACD agrees and RSI {f['rsi']:.0f} is healthy, not stretched.",
                max_hold_ms=24 * 3_600_000)

STRATEGIES = (s1, s2, s3, s4, s5, s6, s7, s8, s9, s10)

def run(ctx):
    """Every candidate of every strategy, both sides. ctx: {"f": {tf: facts}, "price": live price}."""
    return [c for d in (1, -1) for s in STRATEGIES for c in [s(ctx, d)] if c]
