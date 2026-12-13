"""Compare one day of stored 1m candles with Binance, rewrite the wrong ones and say what differed. Trades and learning are not touched.
Usage: python3 repair1m.py ETHUSDT 2026-12-12"""
import sys, sqlite3, calendar, time, glob
from app.market import get, Market

def main(symbol, day):
    start = calendar.timegm(time.strptime(day, "%Y-%m-%d")) * 1000
    m = Market()
    rows = []
    for at in (start, start + 720 * 60_000):
        rows += get(f"/fapi/v1/klines?symbol={symbol}&interval=1m&limit=720&startTime={at}&endTime={at + 720 * 60_000 - 1}")
    bad = 0
    for r in rows:
        real = tuple(map(float, r[1:6]))
        old = m.db.execute("SELECT o,h,l,c,v FROM candles WHERE s=? AND t=?", (symbol, r[0])).fetchone()
        if old is None or any(abs(a - b) > 1e-9 * max(1, abs(b)) for a, b in zip(old, real)):
            bad += 1
            print(time.strftime("%H:%M", time.gmtime(r[0] / 1000)), "stored", old and tuple(old), "Binance", real)
            m.save(symbol, r[0], *real)
    m.db.commit()
    d = get(f"/fapi/v1/klines?symbol={symbol}&interval=1d&limit=1&startTime={start}")[0]
    built = (float(rows[0][1]), max(float(r[2]) for r in rows), min(float(r[3]) for r in rows), float(rows[-1][4]), sum(float(r[5]) for r in rows))
    print(f"{len(rows)} minutes checked, {bad} repaired")
    print("Binance 1d:", tuple(map(float, d[1:6])))
    print("Binance 1m added up:", built)

if __name__ == "__main__":
    main(*sys.argv[1:3])
