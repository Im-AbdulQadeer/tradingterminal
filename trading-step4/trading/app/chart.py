"""Chart candles (brief 5, 13.3). History from Binance REST; the live bars are built from stored 1m candles."""
import asyncio, time
from .market import get, weight

TF = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240, "6h": 360,
      "12h": 720, "1d": 1440, "1w": 10080}  # minutes
WEEK = 4 * 86_400_000  # Binance weeks open on Monday 00:00 UTC; 1970-01-01 was a Thursday
snap = {}                # (symbol, tf) -> (time, REST rows), used only when stored 1m candles have gaps

class Busy(Exception):
    """Binance request limit is nearly used up; the engine needs the rest."""

def period(t, tf):
    size = TF[tf] * 60_000
    shift = WEEK if tf == "1w" else 0
    return (t - shift) // size * size + shift

def check_weight():
    if time.time() - weight["at"] < 60 and weight["used"] > 0.6 * weight["limit"]: raise Busy()

def bar(db, s, start, end, k):
    """Bar for [start, end) from stored 1m candles plus the forming candle k; None if any minute is missing."""
    has_k = k[0] < end
    last = k[0] if has_k else end - 60_000
    if last < start: return None
    top = last - 60_000 if has_k else last  # last minute that must come from the database
    n, hi, lo, vol = db.execute("SELECT COUNT(*), MAX(h), MIN(l), TOTAL(v) FROM candles WHERE s=? AND t BETWEEN ? AND ?",
                                (s, start, top)).fetchone()
    if n != (top - start) // 60_000 + 1: return None
    first = db.execute("SELECT o FROM candles WHERE s=? AND t=?", (s, start)).fetchone()
    close = db.execute("SELECT c FROM candles WHERE s=? AND t=?", (s, last)).fetchone()
    o = k[1] if start == k[0] else first and first[0]
    c = k[4] if has_k else close and close[0]
    if o is None or c is None: return None
    if has_k: hi, lo, vol = max(hi or k[2], k[2]), min(lo or k[3], k[3]), vol + k[5]
    return [start, o, hi, lo, c, vol]

def recent(db, s, k, tf):
    """The previous and the forming bar of tf, or None when stored 1m candles do not cover them."""
    size = TF[tf] * 60_000
    now = period(k[0], tf)
    bars = [bar(db, s, p, p + size, k) for p in (now - size, now)]
    return None if None in bars else bars

def from_rest(rows, k, tf):
    """Binance snapshot of the last bars, with the newest 1m candle folded in (high, low, close)."""
    size, out = TF[tf] * 60_000, [[r[0], *map(float, r[1:6])] for r in rows]
    for b in out:
        if b[0] <= k[0] < b[0] + size: b[2], b[3], b[4] = max(b[2], k[2]), min(b[3], k[3]), k[4]
    return out

async def live(m, s, tf):
    """(last two bars, source). Source is '1m' (built from stored candles) or 'binance' (snapshot, volume up to 2 s old)."""
    k = m.k.get(s)
    if k is None: return None, None
    bars = recent(m.db, s, k, tf)
    if bars: return bars, "1m"
    if time.time() - snap.get((s, tf), (0,))[0] > 2:
        check_weight()
        snap[(s, tf)] = (time.time(), await asyncio.to_thread(get, f"/fapi/v1/klines?symbol={s}&interval={tf}&limit=2"))
    return from_rest(snap[(s, tf)][1], k, tf), "binance"

async def history(m, s, tf, end=None):
    """Up to 499 bars ending at `end` (ms), or the latest ones. The newest two come from live() so both agree."""
    check_weight()
    rows = await asyncio.to_thread(get, f"/fapi/v1/klines?symbol={s}&interval={tf}&limit=499" + (f"&endTime={end}" if end else ""))
    bars = [[r[0], *map(float, r[1:6])] for r in rows]
    if end is None:
        at = {b[0]: i for i, b in enumerate(bars)}
        for b in (await live(m, s, tf))[0] or []:
            if b[0] in at: bars[at[b[0]]] = b
    return bars
