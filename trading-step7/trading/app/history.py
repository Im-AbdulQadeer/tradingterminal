"""Historical Binance Futures data for back tests (step 7). Real data only, from https://data.binance.vision (free, public).

  klines   data/futures/um/{monthly|daily}/klines/SYMBOL/INTERVAL/SYMBOL-INTERVAL-YYYY-MM[-DD].zip
  funding  data/futures/um/monthly/fundingRate/SYMBOL/SYMBOL-fundingRate-YYYY-MM.zip

Full months come from the monthly files, the running month from the daily files (the newest day is usually published the next
morning, so a missing newest file is normal). Nothing is cached on disk: a zip is read in memory, turned into bars and dropped,
so the server disk stays free. `fetch(url)` returns the zip bytes, or None when the file does not exist (HTTP 404); tests give it
a fake that serves zips built in memory, the job uses `download`."""
import io, urllib.error, urllib.request, zipfile
from datetime import datetime, timedelta, timezone

BASE = "https://data.binance.vision/data/futures/um"
DAY = 86_400_000
UA = {"User-Agent": "paper-terminal-backtest/1"}

def download(url, tries=3):
    """Zip bytes, or None when the file does not exist. Other errors are retried, then raised."""
    err = None
    for _ in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404): return None
            err = e
        except Exception as e:
            err = e
    raise err

def _utc(ms): return datetime.fromtimestamp(ms / 1000, timezone.utc)

def kline_url(symbol, tf, year, month, day=None):
    if day is None: return f"{BASE}/monthly/klines/{symbol}/{tf}/{symbol}-{tf}-{year:04d}-{month:02d}.zip"
    return f"{BASE}/daily/klines/{symbol}/{tf}/{symbol}-{tf}-{year:04d}-{month:02d}-{day:02d}.zip"

def funding_url(symbol, year, month):
    return f"{BASE}/monthly/fundingRate/{symbol}/{symbol}-fundingRate-{year:04d}-{month:02d}.zip"

def _csv(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return z.read(z.namelist()[0]).decode().splitlines()

def parse_klines(blob):
    """[[t, o, h, l, c, v], ...] from one zip. Header lines are skipped; microsecond times (newer files) are turned into milliseconds."""
    out = []
    for line in _csv(blob):
        p = line.split(",")
        if len(p) < 6 or not p[0].strip().isdigit(): continue
        t = int(p[0])
        if t > 10 ** 14: t //= 1000
        out.append([t, float(p[1]), float(p[2]), float(p[3]), float(p[4]), float(p[5])])
    return out

def parse_funding(blob):
    """[(time_ms, rate), ...] from one funding zip (columns calc_time, funding_interval_hours, last_funding_rate)."""
    out = []
    for line in _csv(blob):
        p = line.split(",")
        if len(p) < 3 or not p[0].strip().isdigit(): continue
        out.append((int(p[0]), float(p[2])))
    return out

def month_list(start_ms, end_ms):
    """[(year, month), ...] touched by [start, end]."""
    a, b, out = _utc(start_ms), _utc(end_ms), []
    y, m = a.year, a.month
    while (y, m) <= (b.year, b.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out

def load_klines(symbol, tf, start_ms, end_ms, fetch=download):
    """Sorted, de duplicated bars with start_ms <= open time < end_ms. Missing whole months in the middle are reported by the caller
    through `gaps`. Raises ValueError when nothing could be loaded at all."""
    now = _utc(end_ms)
    rows = {}
    for y, m in month_list(start_ms, end_ms):
        current = (y, m) == (now.year, now.month)
        if not current:
            blob = fetch(kline_url(symbol, tf, y, m))
            if blob:
                for r in parse_klines(blob): rows[r[0]] = r
                continue
        first = max(1, 1 if (y, m) != (_utc(start_ms).year, _utc(start_ms).month) else _utc(start_ms).day)
        last = now.day if current else 31
        for d in range(first, last + 1):
            try: day = datetime(y, m, d, tzinfo=timezone.utc)
            except ValueError: break
            if day.timestamp() * 1000 >= end_ms: break
            blob = fetch(kline_url(symbol, tf, y, m, d))
            if blob:
                for r in parse_klines(blob): rows[r[0]] = r
    bars = [rows[t] for t in sorted(rows) if start_ms <= t < end_ms]
    if not bars: raise ValueError(f"no {tf} history found for {symbol}")
    return bars

def load_funding(symbol, start_ms, end_ms, fetch=download):
    """[(time_ms, rate)] sorted. Months that are not published yet are simply missing (funding then counts as unavailable)."""
    rows = {}
    for y, m in month_list(start_ms, end_ms):
        blob = fetch(funding_url(symbol, y, m))
        if blob:
            for t, r in parse_funding(blob): rows[t] = r
    return [(t, rows[t]) for t in sorted(rows) if start_ms - 8 * 3_600_000 <= t < end_ms]

def gaps(bars, size_ms):
    """[(first_missing_open_time, count), ...] holes inside a bar list (maintenance, delisted days). Reported, never filled with made up bars."""
    out = []
    for a, b in zip(bars, bars[1:]):
        n = (b[0] - a[0]) // size_ms - 1
        if n > 0: out.append((a[0] + size_ms, n))
    return out

def aggregate(bars, base_ms, size_ms):
    """Bigger bars built from smaller ones, aligned to UTC (a 4h bar opens at 00:00, 04:00 ...). A bucket with a missing small bar is skipped."""
    k, out, cur = size_ms // base_ms, [], None
    for b in bars:
        t = b[0] // size_ms * size_ms
        if cur is None or cur[0] != t:
            if cur is not None and cur[6] == k: out.append(cur[:6])
            cur = [t, b[1], b[2], b[3], b[4], b[5], 1]
        else:
            cur[2], cur[3] = max(cur[2], b[2]), min(cur[3], b[3])
            cur[4], cur[5], cur[6] = b[4], cur[5] + b[5], cur[6] + 1
    if cur is not None and cur[6] == k: out.append(cur[:6])
    return out
