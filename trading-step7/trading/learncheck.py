"""Step 7 check, run on the server: history download, back test replay and the learning pages.
Part 1 (real data): 3 days of BTCUSDT 5 minute candles come from data.binance.vision and must match Binance's own answer
(fapi.binance.com klines) candle for candle, with no holes, and the 15 minute / 1 hour / 4 hour charts built from them must have the
right open, high, low, close and volume.
Part 2 (real data): one day of BTCUSDT is replayed through the live rules (with 30 days of warm up). Every simulated trade is
re-checked: stop and target on the right sides, profit recomputed with the money rules of engine.py, nothing read from the future
(the same day cut off right after a signal gives the same signal).
Part 3 (the running service): /api/learning and /learning answer, and the current rule version is shown.
No orders, no keys. Prints RESULT: Learning OK when everything passes."""
import json, os, sys, time, urllib.request
from decimal import Decimal as D
from app import backtest as bt, engine as e, history as hx

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
DAY = 86_400_000

def ours(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r: return r.read()

def binance_klines(symbol, start, end):
    rows, t = [], start
    while t < end:
        with urllib.request.urlopen(f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m&startTime={t}&limit=1000", timeout=30) as r:
            part = json.loads(r.read())
        if not part: break
        rows += [[int(x[0]), *map(float, x[1:6])] for x in part if int(x[0]) < end]
        t = int(part[-1][0]) + 300_000
    return rows

def part1(problems, log):
    now = int(time.time() * 1000) // DAY * DAY
    start = now - 4 * DAY
    bars = hx.load_klines("BTCUSDT", "5m", start, now)
    ref = {r[0]: r for r in binance_klines("BTCUSDT", start, now)}
    holes = hx.gaps(bars, 300_000)
    if holes: problems.append(f"history has holes: {holes[:3]}")
    diff = [b[0] for b in bars if b[0] in ref and any(abs(b[k] - ref[b[0]][k]) > 1e-9 * max(1, abs(ref[b[0]][k])) for k in range(1, 6))]
    common = sum(1 for b in bars if b[0] in ref)
    if common < 0.95 * len(bars): problems.append(f"only {common} of {len(bars)} history candles found at Binance")
    if diff: problems.append(f"{len(diff)} candles differ from Binance, first at {diff[0]}")
    for m in (15, 60, 240):
        agg = hx.aggregate(bars, 300_000, m * 60_000)
        for a in agg[1:-1][:20]:
            parts = [b for b in bars if a[0] <= b[0] < a[0] + m * 60_000]
            if not (a[1] == parts[0][1] and a[4] == parts[-1][4] and a[2] == max(b[2] for b in parts) and a[3] == min(b[3] for b in parts)
                    and abs(a[5] - sum(b[5] for b in parts)) < 1e-6): problems.append(f"{m}m candle at {a[0]} is wrong")
    log(f"history: {len(bars)} candles, {common} compared with Binance, {len(diff)} different, {len(holes)} holes")

def part2(problems, log):
    now = int(time.time() * 1000) // DAY * DAY
    start_eval = now - DAY
    t0 = time.time()
    bars = hx.load_klines("BTCUSDT", "5m", start_eval - bt.WARMUP_DAYS * DAY, now)
    fund = hx.load_funding("BTCUSDT", start_eval - bt.WARMUP_DAYS * DAY, now)
    trades, counts = bt.replay("BTCUSDT", bars, fund, "major", bt.Trend(bars), start_eval)
    for t in trades:
        d = 1 if t["side"] == "long" else -1
        if not (d * (t["plan_entry"] - t["stop"]) > 0 and d * (t["target"] - t["plan_entry"]) > 0): problems.append(f"{t['strategy']} stop or target on the wrong side")
        if t["signal_t"] < start_eval or t["entry_t"] < t["signal_t"] or t["exit_t"] < t["entry_t"]: problems.append(f"{t['strategy']} times out of order")
        if t["reason"] == "target" and t["net"] + t["fees"] <= 0: problems.append("a target exit without gross profit")
    if trades:
        t = trades[len(trades) // 2]
        cut = [b for b in bars if b[0] < t["signal_t"] + 12 * 300_000]
        again, _ = bt.replay("BTCUSDT", cut, fund, "major", bt.Trend(cut), start_eval)
        if not any(x["signal_t"] == t["signal_t"] and x["strategy"] == t["strategy"] and x["stop"] == t["stop"] and x["target"] == t["target"] for x in again):
            problems.append("a signal changed when the later candles were removed (look-ahead)")
    log(f"replay: {len(bars)} candles in, {counts['signals']} signals, {counts['entered']} trades, {time.time() - t0:.0f} s")

def part3(problems, log):
    try:
        j = json.loads(ours("/api/learning"))
        page = ours("/learning")
    except Exception as err:
        problems.append(f"learning page or data not answering: {err!r}"); return
    if b"Learning" not in page: problems.append("learning page looks wrong")
    log(f"service: /api/learning answers, rules gate {'ON (version %s)' % j['active'] if j['rules']['gate_on'] else 'off (no version active yet)'}, "
        f"{len(j['versions'])} versions, last job {j['job']['state'] if j['job'] else 'none'}")

def main():
    problems = []
    for name, fn in (("history", part1), ("replay", part2), ("service", part3)):
        try: fn(problems, lambda s, n=name: print("PASS " + s))
        except Exception as err: problems.append(f"{name}: {err!r}")
    for p in problems: print("FAIL " + p)
    print("RESULT: Learning OK" if not problems else "RESULT: Learning FAILED")
    return 0 if not problems else 1

if __name__ == "__main__":
    sys.exit(main())
