"""Candlestick patterns (brief 9.1, B5). Pure Python, no extra library.
Give it closed candles only: [time_ms, open, high, low, close, volume], the same rows the chart and indicators use.
A pattern is reported on the candle that completes it and uses only that candle and the ones before it, so it never repaints.

Every pattern found is a dict:
  i      index of the candle that completes the pattern      t      open time (ms) of that candle
  key    short id, name = text for the screen                  dir    'bull', 'bear' or 'neutral'
  n      how many candles the pattern uses
  trend  the market just before the pattern: 'up', 'down', 'flat', or None when there are too few candles
  fits   True when the pattern suits that trend (a reversal after the opposite trend, a continuation after the same one),
         False when it does not, None when unknown or when the pattern does not depend on trend
  vol    volume of the last candle divided by the average of the 20 candles before it (None when unknown)
  low, high   lowest and highest price of the pattern's candles (used later to match it with support / resistance zones)
Location (support / resistance) is added in step 5D, and the real success rate per coin and timeframe in step 7."""
from types import SimpleNamespace as NS
from . import indicators as ind

# Definitions from brief B5. Every value is editable.
DOJI = 0.10          # doji: body is 10% of the range or less
MARUBOZU = 0.90      # marubozu: body is 90% or more of the range
SMALL_WICK = 0.10    # "very small" wick: 10% of the range or less
PIN = 2 / 3          # pin bar: one wick is at least two thirds of the range
TAIL = 0.60          # dragonfly / gravestone: the long wick is at least 60% of the range
LEGS = 0.30          # long-legged doji: both wicks are at least 30% of the range
SPIN = 0.30          # spinning top: body is at most 30% of the range
LARGE = 0.50         # "large" first body of a harami, piercing line or dark cloud: 50% of its range
STRONG = 0.60        # strong candle in stars, soldiers, crows, three inside and abandoned baby: body 60% of its range
STAR = 0.30          # small middle candle of a star: body at most 30% of the first body
METHODS = 0.50       # resting candles of the three methods: body at most 50% of the first body
TWEEZER = 0.10       # tweezer: two highs (or lows) within 0.1 ATR
TREND_LOOKBACK = 8   # trend before a pattern: close change over this many candles ...
TREND_ATR = 1.0      # ... of at least this many ATR means up or down, anything smaller is flat
VOL_N = 20           # volume average length

# key: (name, direction, candles, role). role: rev = reversal, cont = continuation, none = does not depend on trend.
KINDS = {
    "doji": ("Doji", "neutral", 1, "none"),
    "long_legged_doji": ("Long-legged Doji", "neutral", 1, "none"),
    "dragonfly_doji": ("Dragonfly Doji", "bull", 1, "rev"),
    "gravestone_doji": ("Gravestone Doji", "bear", 1, "rev"),
    "bullish_marubozu": ("Bullish Marubozu", "bull", 1, "none"),
    "bearish_marubozu": ("Bearish Marubozu", "bear", 1, "none"),
    "hammer": ("Hammer", "bull", 1, "rev"),
    "hanging_man": ("Hanging Man", "bear", 1, "rev"),
    "inverted_hammer": ("Inverted Hammer", "bull", 1, "rev"),
    "shooting_star": ("Shooting Star", "bear", 1, "rev"),
    "bullish_pin_bar": ("Bullish Pin Bar", "bull", 1, "rev"),
    "bearish_pin_bar": ("Bearish Pin Bar", "bear", 1, "rev"),
    "spinning_top": ("Spinning Top", "neutral", 1, "none"),
    "bullish_engulfing": ("Bullish Engulfing", "bull", 2, "rev"),
    "bearish_engulfing": ("Bearish Engulfing", "bear", 2, "rev"),
    "bullish_harami": ("Bullish Harami", "bull", 2, "rev"),
    "bearish_harami": ("Bearish Harami", "bear", 2, "rev"),
    "bullish_harami_cross": ("Bullish Harami Cross", "bull", 2, "rev"),
    "bearish_harami_cross": ("Bearish Harami Cross", "bear", 2, "rev"),
    "piercing_line": ("Piercing Line", "bull", 2, "rev"),
    "dark_cloud_cover": ("Dark Cloud Cover", "bear", 2, "rev"),
    "tweezer_bottom": ("Tweezer Bottom", "bull", 2, "rev"),
    "tweezer_top": ("Tweezer Top", "bear", 2, "rev"),
    "inside_bar": ("Inside Bar", "neutral", 2, "none"),
    "outside_bar": ("Outside Bar", "neutral", 2, "none"),
    "bullish_kicking": ("Bullish Kicking", "bull", 2, "rev"),
    "bearish_kicking": ("Bearish Kicking", "bear", 2, "rev"),
    "morning_star": ("Morning Star", "bull", 3, "rev"),
    "evening_star": ("Evening Star", "bear", 3, "rev"),
    "three_white_soldiers": ("Three White Soldiers", "bull", 3, "rev"),
    "three_black_crows": ("Three Black Crows", "bear", 3, "rev"),
    "three_inside_up": ("Three Inside Up", "bull", 3, "rev"),
    "three_inside_down": ("Three Inside Down", "bear", 3, "rev"),
    "three_outside_up": ("Three Outside Up", "bull", 3, "rev"),
    "three_outside_down": ("Three Outside Down", "bear", 3, "rev"),
    "bullish_abandoned_baby": ("Bullish Abandoned Baby", "bull", 3, "rev"),
    "bearish_abandoned_baby": ("Bearish Abandoned Baby", "bear", 3, "rev"),
    "rising_three_methods": ("Rising Three Methods", "bull", 5, "cont"),
    "falling_three_methods": ("Falling Three Methods", "bear", 5, "cont"),
}

def _prep(bars):
    t, o, h, l, c, v = ind.cols(bars)
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": v, "atr": ind.atr(h, l, c, 14)}

def _shape(x, k):
    o, h, l, c = x["o"][k], x["h"][k], x["l"][k], x["c"][k]
    top, bot = max(o, c), min(o, c)
    return NS(o=o, h=h, l=l, c=c, rng=h - l, body=top - bot, top=top, bot=bot, up=h - top, lo=bot - l,
              bull=c > o, bear=c < o, mid=(o + c) / 2)

def _trend(x, s):
    """Market just before candle s: 'up', 'down', 'flat', or None when there is not enough history (ATR needs 15 candles)."""
    j = s - 1
    if j - TREND_LOOKBACK < 0 or not x["atr"][j]: return None
    move = (x["c"][j] - x["c"][j - TREND_LOOKBACK]) / x["atr"][j]
    return "up" if move >= TREND_ATR else "down" if move <= -TREND_ATR else "flat"

def _full(s):
    return s.body >= MARUBOZU * s.rng

def _two(x, i, a, b, add):
    big = b.body >= LARGE * b.rng
    if b.bear and a.bull and a.o <= b.c and a.c >= b.o and a.body > b.body: add("bullish_engulfing")
    if b.bull and a.bear and a.o >= b.c and a.c <= b.o and a.body > b.body: add("bearish_engulfing")
    if big and a.body < b.body and a.top <= b.top and a.bot >= b.bot:
        if a.body <= DOJI * a.rng: add("bullish_harami_cross" if b.bear else "bearish_harami_cross")
        elif b.bear and a.bull: add("bullish_harami")
        elif b.bull and a.bear: add("bearish_harami")
    # No gap needed (B5): the candle opens in the lower (upper) half of the first body and closes beyond its middle.
    if big and b.bear and a.bull and a.o <= b.mid and b.mid < a.c < b.o: add("piercing_line")
    if big and b.bull and a.bear and a.o >= b.mid and b.o < a.c < b.mid: add("dark_cloud_cover")
    atr = x["atr"][i]
    if atr:
        if b.bull and a.bear and abs(a.h - b.h) <= TWEEZER * atr and _trend(x, i - 1) == "up": add("tweezer_top")
        if b.bear and a.bull and abs(a.l - b.l) <= TWEEZER * atr and _trend(x, i - 1) == "down": add("tweezer_bottom")
    if a.h <= b.h and a.l >= b.l and (a.h < b.h or a.l > b.l): add("inside_bar")
    if a.h > b.h and a.l < b.l: add("outside_bar")
    # Kicking needs a real gap, so it is rare in crypto.
    if b.bear and a.bull and _full(b) and _full(a) and a.l > b.h: add("bullish_kicking")
    if b.bull and a.bear and _full(b) and _full(a) and a.h < b.l: add("bearish_kicking")

def _three(x, i, a, add):
    s1, s2 = _shape(x, i - 2), _shape(x, i - 1)
    if s1.rng <= 0 or s2.rng <= 0: return
    strong1, mid1 = s1.body >= STRONG * s1.rng, s1.mid
    small2 = s2.body <= STAR * s1.body
    # Stars need no gap (B5): the small middle candle only has to sit in the lower (upper) half of the first body.
    if s1.bear and strong1 and small2 and s2.top <= mid1 and a.bull and a.c > mid1: add("morning_star")
    if s1.bull and strong1 and small2 and s2.bot >= mid1 and a.bear and a.c < mid1: add("evening_star")
    if all(q.body >= STRONG * q.rng for q in (s1, s2, a)):
        if s1.bull and s2.bull and a.bull and s1.c < s2.c < a.c and s1.o <= s2.o <= s1.c and s2.o <= a.o <= s2.c:
            add("three_white_soldiers")
        if s1.bear and s2.bear and a.bear and s1.c > s2.c > a.c and s1.c <= s2.o <= s1.o and s2.c <= a.o <= s2.o:
            add("three_black_crows")
    inside = s2.top <= s1.top and s2.bot >= s1.bot
    if s1.bear and strong1 and s2.bull and inside and a.bull and a.c > s1.o: add("three_inside_up")
    if s1.bull and strong1 and s2.bear and inside and a.bear and a.c < s1.o: add("three_inside_down")
    if s1.bear and s2.bull and s2.o <= s1.c and s2.c >= s1.o and s2.body > s1.body and a.bull and a.c > s2.c: add("three_outside_up")
    if s1.bull and s2.bear and s2.o >= s1.c and s2.c <= s1.o and s2.body > s1.body and a.bear and a.c < s2.c: add("three_outside_down")
    # Abandoned baby needs two real gaps, so it is rare in crypto.
    doji2 = s2.body <= DOJI * s2.rng
    if s1.bear and strong1 and doji2 and s2.h < s1.l and a.bull and a.l > s2.h: add("bullish_abandoned_baby")
    if s1.bull and strong1 and doji2 and s2.l > s1.h and a.bear and a.h < s2.l: add("bearish_abandoned_baby")

def _five(x, i, a, add):
    s = [_shape(x, k) for k in range(i - 4, i)]
    if any(q.rng <= 0 for q in s): return
    s1, rest = s[0], s[1:]
    if s1.body < STRONG * s1.rng: return
    held = all(q.body <= METHODS * s1.body and q.h <= s1.h and q.l >= s1.l for q in rest)
    if held and s1.bull and a.bull and a.c > s1.c: add("rising_three_methods")
    if held and s1.bear and a.bear and a.c < s1.c: add("falling_three_methods")

def _find(x, i):
    """Keys of every pattern completed by candle i."""
    out, a = [], _shape(x, i)
    if a.rng <= 0: return out
    add = out.append
    if a.body <= DOJI * a.rng:
        if a.up <= SMALL_WICK * a.rng and a.lo >= TAIL * a.rng: add("dragonfly_doji")
        elif a.lo <= SMALL_WICK * a.rng and a.up >= TAIL * a.rng: add("gravestone_doji")
        elif a.up >= LEGS * a.rng and a.lo >= LEGS * a.rng: add("long_legged_doji")
        else: add("doji")
    elif a.body >= MARUBOZU * a.rng:
        add("bullish_marubozu" if a.bull else "bearish_marubozu")
    else:
        trend = _trend(x, i)
        if a.lo >= 2 * a.body and a.up <= SMALL_WICK * a.rng:           # long lower wick: hammer after a fall, hanging man after a rise
            if trend == "down": add("hammer")
            elif trend == "up": add("hanging_man")
        elif a.up >= 2 * a.body and a.lo <= SMALL_WICK * a.rng:         # long upper wick: shooting star after a rise, inverted hammer after a fall
            if trend == "up": add("shooting_star")
            elif trend == "down": add("inverted_hammer")
        elif a.body <= SPIN * a.rng and a.up >= a.body and a.lo >= a.body: add("spinning_top")
    if a.lo >= PIN * a.rng: add("bullish_pin_bar")
    elif a.up >= PIN * a.rng: add("bearish_pin_bar")
    if i >= 1:
        b = _shape(x, i - 1)
        if b.rng > 0: _two(x, i, a, b, add)
    if i >= 2: _three(x, i, a, add)
    if i >= 4: _five(x, i, a, add)
    return out

def _pack(x, i, key):
    name, way, n, role = KINDS[key]
    s = i - n + 1
    trend, fits = _trend(x, s), None
    if trend is not None and role != "none":
        want = {"rev": {"bull": "down", "bear": "up"}, "cont": {"bull": "up", "bear": "down"}}[role][way]
        fits = trend == want
    vol = None
    if i >= VOL_N:
        avg = sum(x["v"][i - VOL_N:i]) / VOL_N
        vol = x["v"][i] / avg if avg > 0 else None
    return {"i": i, "t": x["t"][i], "key": key, "name": name, "dir": way, "n": n, "trend": trend, "fits": fits, "vol": vol,
            "low": min(x["l"][s:i + 1]), "high": max(x["h"][s:i + 1])}

def scan(bars, first=0):
    """Every pattern completed by the candles from index `first` on, oldest first. Closed candles only.
    Always give the whole history (not a slice) so ATR and trend are the same as on the full chart."""
    x, out = _prep(bars), []
    for i in range(max(first, 0), len(bars)):
        out += [_pack(x, i, key) for key in _find(x, i)]
    return out

def latest(bars):
    """Patterns completed by the newest closed candle."""
    return scan(bars, len(bars) - 1)
