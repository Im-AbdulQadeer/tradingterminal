"""Step 5 check, run on the server: indicators, market structure, candlestick patterns and chart patterns on real Binance candles (no orders, no keys)."""
import sys, time
from collections import Counter
from app import indicators as ind, structure as st, candles as cd, chartpatterns as cpt
from app.chart import TF

def check(fetch, symbol, tf, now, gaps_ok=False):
    """(ok, line). fetch(symbol, tf) gives Binance kline rows. gaps_ok: the contract may pause (gold), so holes are only reported."""
    rows = fetch(symbol, tf)
    bars = ind.closed([[r[0], *map(float, r[1:6])] for r in rows], TF[tf] * 60_000, now)
    t, o, h, l, c, v = ind.cols(bars)
    s, k = ind.snapshot(bars), 50
    events, sw, trend = st.structure(bars)
    pats = cd.scan(bars)
    day = [b for b in bars if b[0] // 86_400_000 == bars[-1][0] // 86_400_000]
    problems = []
    bad = [i for i, b in enumerate(bars) if not (0 < b[3] <= min(b[1], b[4]) and b[2] >= max(b[1], b[4]))]
    holes = sum(1 for i in range(1, len(bars)) if bars[i][0] - bars[i - 1][0] != TF[tf] * 60_000)
    if bad: problems.append(f"{len(bad)} invalid candles, first at number {bad[0]}")
    if holes and not gaps_ok: problems.append(f"{holes} missing candles")
    if len(bars) < 300 or bars[-1][0] + TF[tf] * 60_000 > now: problems.append("candles missing or forming candle included")
    if any(x is None for x in s.values()): problems.append("an indicator has no value: " + ", ".join(n for n, x in s.items() if x is None))
    else:
        if not all(0 <= s[n] <= 100 for n in ("rsi", "kernel_rsi", "adx")): problems.append("RSI or ADX outside 0-100")
        if not (s["bb_lower"] < s["bb_mid"] < s["bb_upper"] and s["atr"] > 0): problems.append("Bollinger or ATR wrong")
        if TF[tf] < 1440 and not min(b[3] for b in day) <= s["vwap"] <= max(b[2] for b in day): problems.append("VWAP outside today's range")
        if (s["trend_dir"] == 1) != (s["trend_line"] < c[-1]): problems.append("Trend Levels line on the wrong side of price")
    cut = len(bars) - k                                  # no repaint: dropping the newest 50 candles must not change older values
    old = ind.snapshot(bars[:cut])
    same = (ind.rsi(c)[cut - 1] == ind.rsi(c[:cut])[-1] and ind.atr(h, l, c)[cut - 1] == ind.atr(h[:cut], l[:cut], c[:cut])[-1]
            and ind.supertrend(h, l, c)[0][cut - 1] == old["trend_line"] and ind.kernel_rsi(c)[cut - 1] == old["kernel_rsi"])
    e2, s2, _ = st.structure(bars[:cut])
    same = same and e2 == [e for e in events if e["i"] < cut] and s2 == [x for x in sw if x["known"] < cut]
    if not same: problems.append("a value changed when newer candles were removed (repaint)")
    if not sw: problems.append("no swing points found")
    if cd.scan(bars[:cut]) != [p for p in pats if p["i"] < cut]: problems.append("a candle pattern changed when newer candles were removed (repaint)")
    if not pats: problems.append("no candlestick patterns found")
    if any(not (0 <= p["i"] < len(bars) and p["t"] == bars[p["i"]][0] and p["low"] <= p["high"]) for p in pats): problems.append("a candle pattern points at a wrong candle")
    shapes = cpt.scan(bars)                                # step 5C: chart patterns
    if cpt.scan(bars[:cut]) != [p for p in shapes if p["i"] < cut]: problems.append("a chart pattern changed when newer candles were removed (repaint)")
    def sane(p):
        way = p["target"] < p["entry"] < p["stop"] if p["dir"] == "bear" else p["stop"] < p["entry"] < p["target"]
        return way and p["t"] == bars[p["i"]][0] and p["entry"] == bars[p["i"]][4] and 0 <= p["start"] < p["i"] < len(bars) and p["rr"] > 0
    if not all(sane(p) for p in shapes): problems.append("a chart pattern has wrong entry, stop, target or candle")
    last = f", last {events[-1]['type']} {events[-1]['dir']}" if events else ""
    top = Counter(p["name"] for p in pats).most_common(1)
    seen = f", {len(pats)} candle patterns (most common {top[0][0]} x{top[0][1]}, newest {pats[-1]['name']} {len(bars) - 1 - pats[-1]['i']} candles ago)" if pats else ""
    top2 = Counter(p["key"] for p in shapes).most_common(1)
    shown = (f", {len(shapes)} chart patterns (most common {top2[0][0].replace('_', ' ')} x{top2[0][1]}, newest {shapes[-1]['key'].replace('_', ' ')} "
             f"{len(bars) - 1 - shapes[-1]['i']} candles ago)") if shapes else \
            ", 0 chart patterns (none confirmed in these candles, which is normal)"
    text = (f"{len(bars)} closed candles, RSI {s['rsi']:.1f}, ADX {s['adx']:.1f}, ATR {s['atr']:.6g}, Hull slope {s['hull_slope']:+.3f} ATR, "
            f"Trend Levels {'up' if s['trend_dir'] == 1 else 'down'}, {len(sw)} swings, {len(events)} breaks{last}{seen}{shown}") if not any(x is None for x in s.values()) else "incomplete"
    return not problems, f"{'PASS' if not problems else 'FAIL'} {symbol} {tf}: " + (text if not problems else "; ".join(problems))

def main():
    from app.market import get
    fetch = lambda s, tf: get(f"/fapi/v1/klines?symbol={s}&interval={tf}&limit=499")
    ok, now = True, int(time.time() * 1000)
    for s in ("BTCUSDT", "ETHUSDT", "XAUUSDT"):
        for tf in ("15m", "1h", "4h"):
            try:
                good, line = check(fetch, s, tf, now, s == "XAUUSDT")
            except Exception as e:
                good, line = s == "XAUUSDT", f"{'SKIP' if s == 'XAUUSDT' else 'FAIL'} {s} {tf}: {e!r}"
            print(line); ok = ok and good
    print("RESULT: Detectors OK" if ok else "RESULT: Detectors FAIL")
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
