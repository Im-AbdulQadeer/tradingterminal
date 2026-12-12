"""Step 4 check, run on the server: chart candles against Binance, and the coin page files."""
import json, os, sys, urllib.request
from app.market import get

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")

def ours(path, text=False):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        body = r.read()
    return body if text else json.loads(body)

def same(a, b): return all(abs(x - y) <= 1e-9 * max(1, abs(x)) for x, y in zip(a, b))

ok = True
names = [s for s in ("BTCUSDT", "ETHUSDT", "XAUUSDT") if s in ours("/status")["coins"]]
for s in names:
    for tf in ("1m", "15m", "1h", "4h", "1d", "1w"):
        try:
            bars = ours(f"/api/candles/{s}?tf={tf}")["bars"]
            live = ours(f"/api/coin/{s}?tf={tf}")
            real = {r[0]: [float(x) for x in r[1:6]] for r in get(f"/fapi/v1/klines?symbol={s}&interval={tf}&limit=499")}
            closed = [b for b in bars[:-1] if b[0] in real]
            wrong = [b[0] for b in closed if not same(b[1:], real[b[0]])]
            ref, last = real.get(bars[-1][0]), bars[-1]    # forming bar: Binance answered a moment later, so allow 0.3% on close
            forming = ref is not None and same(last[1:2], ref[:1]) and abs(last[4] - ref[3]) / ref[3] < 0.003
            moving = len(live["bars"]) == 2 and live["bars"][1][0] >= last[0] and (live["bars"][0][0] not in real or same(live["bars"][0][1:], real[live["bars"][0][0]]))
            good = not wrong and len(closed) >= len(bars) - 3 and forming and moving
            how = "built from our 1m data" if live["source"] == "1m" else "Binance snapshot, our 1m data is not complete yet"
            print(f"{'PASS' if good else 'FAIL'} {s} {tf}: {len(closed)} closed candles " + ("identical to Binance" if not wrong else f"DIFFERENT at {wrong[:3]}") + f", live candle {how}")
        except Exception as e:
            good = False
            print(f"FAIL {s} {tf}: {e!r}")
        ok = ok and good
page, lib = ours("/coin/BTCUSDT", True), ours("/static/lightweight-charts.js", True)
files = b"createChart" in page and b"tradingview.com" in page and len(lib) > 100_000 and b"Lightweight Charts" in lib
print(f"{'PASS' if files else 'FAIL'} coin page and chart library served ({len(lib) // 1000} KB)")
ok = ok and files and bool(names)
print("RESULT: Chart OK" if ok else "RESULT: Chart FAIL")
sys.exit(0 if ok else 1)
