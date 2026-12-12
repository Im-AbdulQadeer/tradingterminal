"""Test-only helpers: hand made timeframe facts (the shape analysis.facts() returns) and their mirror image.
mirror() turns a chart upside down around a price (every price p becomes 2 x pivot - p, up becomes down, bull becomes bear), so a
strategy or the score must give the exact mirror answer for the short side. Made-up numbers exist only to test the logic."""
T = 1_767_225_600_000 + 86_400_000
PIVOT = 100.0

def F(**kw):
    f = {"ok": True, "n": 300, "tf": 15, "t": T, "close": 100.0, "atr": 1.0, "atr_pct": 0.5, "vol_ratio": 1.0, "trend": None, "closes": [100.0] * 6,
         "event": None, "swing_lows": [95.0, 97.0], "swing_highs": [103.0, 106.0], "recent_low": 98.0, "recent_high": 102.0,
         "ema20": 100.0, "ema50": 99.5, "ema200": 90.0, "rsi": 50.0, "adx": 22.0, "plus_di": 20.0, "minus_di": 20.0, "macd_hist": 0.0,
         "hull_slope": 0.0, "vwap": 100.0, "kernel_rsi": 50.0, "trend_dir": 1, "candles": [], "zones": [], "levels": [], "fvgs": [],
         "sweeps": [], "blocks": [], "breakers": [], "unicorns": [], "golden": None, "shapes": [], "retests": [], "breakouts": []}
    f.update(kw)
    return f

def candle(key="bullish_engulfing", dir="bull", ago=0, vol=2.0, fits=True, at_zone=True):
    return {"key": key, "name": key.replace("_", " ").title(), "dir": dir, "fits": fits, "vol": vol, "ago": ago, "at_zone": at_zone}

def ctx(f1=None, f15=None, f5=None, f4=None, f1m=None, price=100.2, cond="trend", btc="up"):
    f = {"1h": f1, "15m": f15, "5m": f5, "4h": f4, "1m": f1m}
    return {"f": {k: v for k, v in f.items() if v is not None}, "price": price, "cond": cond, "btc": btc}

# ---------------------------------------------------------------- mirror image
CANDLE = {"bullish_engulfing": "bearish_engulfing", "bullish_pin_bar": "bearish_pin_bar", "hammer": "shooting_star"}
SHAPE = {"bull_flag": "bear_flag", "bull_pennant": "bear_pennant", "double_bottom": "double_top", "triple_bottom": "triple_top",
         "inverse_head_and_shoulders": "head_and_shoulders"}
CANDLE.update({v: k for k, v in list(CANDLE.items())}); SHAPE.update({v: k for k, v in list(SHAPE.items())})
DIR = {"bull": "bear", "bear": "bull", "up": "down", "down": "up", None: None}

def fl(x): return None if x is None else 2 * PIVOT - x

def mirror_facts(f):
    g = dict(f)
    for k in ("close", "ema20", "ema50", "ema200", "vwap"): g[k] = fl(f[k])
    g["closes"] = [fl(c) for c in f["closes"]]
    g["swing_lows"], g["swing_highs"] = [fl(p) for p in f["swing_highs"]], [fl(p) for p in f["swing_lows"]]
    g["recent_low"], g["recent_high"] = fl(f["recent_high"]), fl(f["recent_low"])
    g["trend"] = DIR[f["trend"]]
    g["macd_hist"], g["hull_slope"] = -f["macd_hist"], -f["hull_slope"]
    g["rsi"] = 100 - f["rsi"]
    g["event"] = f["event"] and dict(f["event"], dir=DIR[f["event"]["dir"]], level=fl(f["event"].get("level")))
    g["candles"] = [dict(c, key=CANDLE.get(c["key"], c["key"]), dir=DIR[c["dir"]]) for c in f["candles"]]
    side = {"support": "resistance", "resistance": "support", "inside": "inside"}
    g["zones"] = [dict(z, low=fl(z["high"]), high=fl(z["low"]), side=side[z["side"]]) for z in f["zones"]]
    g["levels"] = [dict(q, price=fl(q["price"])) for q in f["levels"]]
    g["fvgs"] = [dict(x, dir=DIR[x["dir"]], low=fl(x["high"]), high=fl(x["low"])) for x in f["fvgs"]]
    g["sweeps"] = [dict(x, dir=DIR[x["dir"]], level=fl(x["level"]), wick=fl(x["wick"])) for x in f["sweeps"]]
    g["blocks"] = [dict(x, dir=DIR[x["dir"]], low=fl(x["high"]), high=fl(x["low"])) for x in f["blocks"]]
    g["breakers"] = [dict(x, dir=DIR[x["dir"]], low=fl(x["high"]), high=fl(x["low"])) for x in f["breakers"]]
    g["unicorns"] = [dict(x, dir=DIR[x["dir"]], entry=fl(x["entry"]), stop=fl(x["stop"]), target=fl(x["target"])) for x in f["unicorns"]]
    g["golden"] = f["golden"] and dict(f["golden"], dir=DIR[f["golden"]["dir"]], low=fl(f["golden"]["high"]), high=fl(f["golden"]["low"]))
    g["shapes"] = [dict(x, key=SHAPE.get(x["key"], x["key"]), dir=DIR[x["dir"]], entry=fl(x["entry"]), stop=fl(x["stop"]), target=fl(x["target"]),
                        low=fl(x["high"]), high=fl(x["low"])) for x in f["shapes"]]
    g["retests"] = [dict(x, dir=DIR[x["dir"]], level=fl(x["level"]), entry=fl(x["entry"]), stop=fl(x["stop"]), target=fl(x["target"])) for x in f["retests"]]
    g["breakouts"] = [dict(x, dir=DIR[x["dir"]], level=fl(x["level"])) for x in f["breakouts"]]
    return g

def mirror_ctx(c):
    return {"f": {k: mirror_facts(v) for k, v in c["f"].items()}, "price": fl(c["price"]), "cond": c["cond"], "btc": DIR[c["btc"]]}
