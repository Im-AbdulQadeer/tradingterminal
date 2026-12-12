"""Indicators (brief B7, 9.5). Pure Python, no extra library. Give it closed candles only.
Every function returns a list as long as its input, with None where the value cannot be known yet.
Value i uses candles 0..i only, so a new candle never changes an old value (no repaint).
Bars are [time_ms, open, high, low, close, volume], the same rows the chart uses."""
import math

def cols(bars):
    """(times, opens, highs, lows, closes, volumes) as six lists."""
    return [[b[k] for b in bars] for k in range(6)]

def closed(bars, size_ms, now_ms):
    """Only bars that have finished. The forming bar must never reach a detector."""
    return [b for b in bars if b[0] + size_ms <= now_ms]

def _first(x):
    return next((i for i, v in enumerate(x) if v is not None), len(x))

def sma(x, n):
    out, s, a = [None] * len(x), 0.0, _first(x)
    for i in range(a, len(x)):
        s += x[i]
        if i - a >= n: s -= x[i - n]
        if i - a >= n - 1: out[i] = s / n
    return out

def ema(x, n):
    """Starts with the simple average of the first n values, then k = 2 / (n + 1) (same as TradingView)."""
    out, a, k = [None] * len(x), _first(x), 2 / (n + 1)
    if len(x) - a < n: return out
    out[a + n - 1] = sum(x[a:a + n]) / n
    for i in range(a + n, len(x)): out[i] = out[i - 1] + k * (x[i] - out[i - 1])
    return out

def wma(x, n):
    out, a, d = [None] * len(x), _first(x), n * (n + 1) / 2
    for i in range(a + n - 1, len(x)):
        out[i] = sum((j + 1) * x[i - n + 1 + j] for j in range(n)) / d
    return out

def hma(x, n=21):
    """Hull average: WMA(2 x WMA(n/2) - WMA(n), round(sqrt(n)))."""
    half, full = wma(x, n // 2), wma(x, n)
    return wma([None if p is None or q is None else 2 * p - q for p, q in zip(half, full)], round(math.sqrt(n)))

def _rsi(g, l):
    return 50.0 if g + l == 0 else 100 * g / (g + l)

def rsi(x, n=14):
    """Wilder RSI. A series with no movement at all gives 50."""
    out = [None] * len(x)
    if len(x) <= n: return out
    d = [x[i] - x[i - 1] for i in range(1, len(x))]
    g, l = sum(max(v, 0) for v in d[:n]) / n, sum(max(-v, 0) for v in d[:n]) / n
    out[n] = _rsi(g, l)
    for i in range(n + 1, len(x)):
        g, l = (g * (n - 1) + max(d[i - 1], 0)) / n, (l * (n - 1) + max(-d[i - 1], 0)) / n
        out[i] = _rsi(g, l)
    return out

def macd(x, fast=12, slow=26, signal=9):
    """(macd line, signal line, histogram)."""
    f, s = ema(x, fast), ema(x, slow)
    line = [None if p is None or q is None else p - q for p, q in zip(f, s)]
    sig = ema(line, signal)
    return line, sig, [None if m is None or g is None else m - g for m, g in zip(line, sig)]

def true_range(h, l, c):
    return [None] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]

def atr(h, l, c, n=14):
    """Wilder ATR. First value needs n + 1 candles."""
    tr, out = true_range(h, l, c), [None] * len(c)
    if len(c) <= n: return out
    out[n] = sum(tr[1:n + 1]) / n
    for i in range(n + 1, len(c)): out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out

def bbands(x, n=20, k=2.0):
    """(upper, middle, lower). Standard deviation of the n values (divided by n)."""
    mid, up, lo = sma(x, n), [None] * len(x), [None] * len(x)
    for i, m in enumerate(mid):
        if m is None: continue
        sd = math.sqrt(sum((v - m) ** 2 for v in x[i - n + 1:i + 1]) / n)
        up[i], lo[i] = m + k * sd, m - k * sd
    return up, mid, lo

def dmi(h, l, c, n=14):
    """(+DI, -DI, ADX), Wilder. ADX needs 2 x n candles."""
    N = len(c)
    pdi, mdi, adx, dx = [None] * N, [None] * N, [None] * N, [None] * N
    if N <= n: return pdi, mdi, adx
    tr, pdm, mdm = true_range(h, l, c), [0.0] * N, [0.0] * N
    for i in range(1, N):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm[i] = up if up > dn and up > 0 else 0.0
        mdm[i] = dn if dn > up and dn > 0 else 0.0
    st, sp, sm = sum(tr[1:n + 1]), sum(pdm[1:n + 1]), sum(mdm[1:n + 1])
    for i in range(n, N):
        if i > n: st, sp, sm = st - st / n + tr[i], sp - sp / n + pdm[i], sm - sm / n + mdm[i]
        pdi[i], mdi[i] = (100 * sp / st, 100 * sm / st) if st else (0.0, 0.0)
        t = pdi[i] + mdi[i]
        dx[i] = 100 * abs(pdi[i] - mdi[i]) / t if t else 0.0
    if N >= 2 * n:
        a = sum(dx[n:2 * n]) / n
        adx[2 * n - 1] = a
        for i in range(2 * n, N):
            a = (a * (n - 1) + dx[i]) / n
            adx[i] = a
    return pdi, mdi, adx

def adx(h, l, c, n=14):
    return dmi(h, l, c, n)[2]

def vwap(bars):
    """Volume weighted price, restarting every day at 00:00 UTC (typical price = (high + low + close) / 3).
    Only meaningful below the 1d timeframe."""
    out, day, pv, vol = [], None, 0.0, 0.0
    for t, o, h, l, c, v in (b[:6] for b in bars):
        if t // 86_400_000 != day: day, pv, vol = t // 86_400_000, 0.0, 0.0
        pv, vol = pv + (h + l + c) / 3 * v, vol + v
        out.append(pv / vol if vol else None)
    return out

def kernel(x, h=8.0, lookback=25):
    """Gaussian kernel smoothing over the last `lookback` values only (weight exp(-lag^2 / (2 h^2)))."""
    w = [math.exp(-j * j / (2 * h * h)) for j in range(lookback)]
    out = [None] * len(x)
    for i in range(lookback - 1, len(x)):
        win = x[i - lookback + 1:i + 1]
        if None not in win: out[i] = sum(w[j] * win[-1 - j] for j in range(lookback)) / sum(w)
    return out

def kernel_rsi(x, n=14, h=8.0, lookback=25):
    return kernel(rsi(x, n), h, lookback)

def hull_osc(h, l, c, n=21, atr_n=14):
    """(Hull average, slope, distance). Slope = Hull change per candle and distance = close minus Hull, both in ATR units."""
    m, a = hma(c, n), atr(h, l, c, atr_n)
    slope, dist = [None] * len(c), [None] * len(c)
    for i in range(len(c)):
        if m[i] is None or not a[i]: continue
        dist[i] = (c[i] - m[i]) / a[i]
        if i and m[i - 1] is not None: slope[i] = (m[i] - m[i - 1]) / a[i]
    return m, slope, dist

def atr_bands(h, l, c, n=14, mult=2.0, mid=20):
    """(upper, middle, lower, extension). Middle = EMA, bands = middle +/- mult x ATR.
    Extension = (close - middle) / ATR: beyond +/- mult the price is over-extended."""
    m, a = ema(c, mid), atr(h, l, c, n)
    up, lo, ext = [None] * len(c), [None] * len(c), [None] * len(c)
    for i in range(len(c)):
        if m[i] is None or not a[i]: continue
        up[i], lo[i], ext[i] = m[i] + mult * a[i], m[i] - mult * a[i], (c[i] - m[i]) / a[i]
    return up, m, lo, ext

def supertrend(h, l, c, n=10, mult=3.0):
    """Trend Levels band: (line, direction). Direction +1 = up (line under price), -1 = down (line over price).
    The first direction is up when the close is above (high + low) / 2."""
    a, N = atr(h, l, c, n), len(c)
    line, way = [None] * N, [None] * N
    fu = fl = None
    for i in range(N):
        if a[i] is None: continue
        mid = (h[i] + l[i]) / 2
        bu, bl = mid + mult * a[i], mid - mult * a[i]
        if fu is None:
            fu, fl, d = bu, bl, 1 if c[i] > mid else -1
        else:
            fu = bu if bu < fu or c[i - 1] > fu else fu
            fl = bl if bl > fl or c[i - 1] < fl else fl
            d = way[i - 1]
            if d == -1 and c[i] > fu: d = 1
            elif d == 1 and c[i] < fl: d = -1
        way[i], line[i] = d, fl if d == 1 else fu
    return line, way

def snapshot(bars):
    """Latest value of every indicator, for the checks and for scoring later. None when there are too few candles."""
    t, o, h, l, c, v = cols(bars)
    last = lambda x: x[-1] if x else None
    ml, ms, mh = macd(c)
    pdi, mdi, ax = dmi(h, l, c)
    bu, bm, bl = bbands(c)
    hm, hs, hd = hull_osc(h, l, c)
    au, am, al, ae = atr_bands(h, l, c)
    st, sd = supertrend(h, l, c)
    return {"ema20": last(ema(c, 20)), "ema50": last(ema(c, 50)), "ema200": last(ema(c, 200)), "rsi": last(rsi(c)),
            "macd": last(ml), "macd_signal": last(ms), "macd_hist": last(mh), "atr": last(atr(h, l, c)),
            "bb_upper": last(bu), "bb_mid": last(bm), "bb_lower": last(bl), "adx": last(ax), "plus_di": last(pdi),
            "minus_di": last(mdi), "vwap": last(vwap(bars)), "vol_avg": last(sma(v, 20)), "hull": last(hm),
            "hull_slope": last(hs), "hull_dist": last(hd), "kernel_rsi": last(kernel_rsi(c)),
            "trend_line": last(st), "trend_dir": last(sd), "atr_upper": last(au), "atr_lower": last(al),
            "atr_ext": last(ae)}
