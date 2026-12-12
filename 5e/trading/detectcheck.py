"""Step 5 check, run on the server: indicators, market structure, candlestick patterns, chart patterns, price action, ICT and the chart overlays (5E) on real Binance candles (no orders, no keys)."""
import json, sys, time
from collections import Counter
from app import indicators as ind, structure as st, candles as cd, chartpatterns as cpt, priceaction as pa, ict, overlays as ov
from app.chart import TF

def detail5d(bars, tf, pats, shapes, cut):
    """Step 5D checks and summary text: support / resistance zones, key levels, breakouts, retests, flagpoles, pattern location,
    liquidity sweeps, Fair Value Gaps, order blocks, breakers, Unicorns and the golden zone. Returns (text, problems).
    `cut`: the check is repeated on the chart without its newest candles; nothing older may change (no repaint)."""
    tfm, bad = TF[tf], []
    t, o, h, l, c, v = ind.cols(bars)
    close = c[-1]
    zs = pa.zones(bars, tf_min=tfm)
    if pa.zones(bars, at=cut - 1, tf_min=tfm) != pa.zones(bars[:cut], tf_min=tfm): bad.append("zones changed when newer candles were removed (repaint)")
    if any(not (z["low"] <= z["high"] and z["touches"] >= 2 and z["strength"] > 0) for z in zs): bad.append("a zone is not valid")
    if any(z["side"] == "support" and not z["high"] < close or z["side"] == "resistance" and not z["low"] > close for z in zs): bad.append("a zone is on the wrong side of the price")
    sup, res = [z for z in zs if z["side"] == "support"], [z for z in zs if z["side"] == "resistance"]
    near_s, near_r = max(sup, key=lambda z: z["high"], default=None), min(res, key=lambda z: z["low"], default=None)
    lv = {q["kind"]: q["price"] for q in pa.key_levels(bars, tf_min=tfm)}
    if tfm < 1440 and "prev_day_high" not in lv: bad.append("no previous day high")
    if "prev_day_high" in lv and not lv["prev_day_low"] <= lv["prev_day_high"]: bad.append("previous day high is below its low")
    if not lv["round_below"] < close < lv["round_above"]: bad.append("round numbers are not around the price")
    brk, ret, pole = pa.breakouts(bars, tfm), pa.retests(bars, tfm), pa.flagpoles(bars)
    if pa.breakouts(bars[:cut], tfm) != [q for q in brk if q["i"] < cut]: bad.append("a breakout changed when newer candles were removed (repaint)")
    if pa.retests(bars[:cut], tfm) != [q for q in ret if q["i"] < cut]: bad.append("a retest changed when newer candles were removed (repaint)")
    if pa.flagpoles(bars[:cut]) != [q for q in pole if q["i"] < cut]: bad.append("a flagpole changed when newer candles were removed (repaint)")
    if any(not (q["t"] == bars[q["i"]][0] and (q["dir"] == "bull") == (q["close"] > q["level"])) for q in brk): bad.append("a breakout is on the wrong side of its level")
    if any(not (q["i"] > q["break_i"] and q["entry"] == bars[q["i"]][4] and (q["stop"] < q["entry"] if q["dir"] == "bull" else q["stop"] > q["entry"])) for q in ret): bad.append("a retest has a wrong entry or stop")
    if any(not (q["size_atr"] >= pa.POLE_ATR and q["candles"] <= pa.POLE_MAX and q["i"] == q["end"] + 3) for q in pole): bad.append("a flagpole is not 3 ATR in 15 candles")
    allp = sorted(pats + shapes, key=lambda p: (p["i"], p["key"]))
    loc = pa.locate(bars, allp, tfm)
    if pa.locate(bars, [p for p in allp if p["i"] < cut], tfm) != [p for p in loc if p["i"] < cut]: bad.append("pattern location is not the same for older patterns")
    if any(p["fits_location"] not in (True, False, None) or (p["dir"] == "neutral") != (p["fits_location"] is None) for p in loc): bad.append("pattern location is wrong")
    on_zone = sum(1 for p in loc if p["fits_location"])
    sw_, gp, og = ict.sweeps(bars), ict.fvgs(bars), ict.open_fvgs(bars)
    obs, brs, uni, gz = ict.order_blocks(bars), ict.breakers(bars), ict.unicorns(bars), ict.golden_zones(bars)
    for name, full, part in (("sweep", sw_, ict.sweeps(bars[:cut])), ("Fair Value Gap", gp, ict.fvgs(bars[:cut])), ("order block", obs, ict.order_blocks(bars[:cut])),
                             ("breaker", brs, ict.breakers(bars[:cut])), ("Unicorn", uni, ict.unicorns(bars[:cut])), ("golden zone", gz, ict.golden_zones(bars[:cut]))):
        if part != [q for q in full if q["i"] < cut]: bad.append(f"a {name} changed when newer candles were removed (repaint)")
    if any(not ((bars[q["i"]][3] < q["level"] <= bars[q["i"]][4]) if q["dir"] == "bull" else (bars[q["i"]][4] <= q["level"] < bars[q["i"]][2])) for q in sw_): bad.append("a sweep is not a wick beyond a swing that closes back inside")
    if any(not (q["low"] < q["high"] and ((q["dir"] == "bull") == (bars[q["start"]][2] < bars[q["i"]][3]))) for q in gp): bad.append("a Fair Value Gap does not match its three candles")
    if any(not (q["ob"] < q["i"] and q["low"] == bars[q["ob"]][3] and q["high"] == bars[q["ob"]][2]) for q in obs): bad.append("an order block does not match its candle")
    if any(not (q["ob"] < q["e"] < q["sweep"] <= q["i"]) for q in brs): bad.append("a breaker is out of order")
    if any(not ((q["target"] < q["entry"] < q["stop"]) if q["dir"] == "bear" else (q["stop"] < q["entry"] < q["target"])) or q["entry"] != bars[q["i"]][4] for q in uni): bad.append("a Unicorn has wrong entry, stop or target")
    g = ict.golden_zone(bars)
    if g and not g["low"] < g["high"]: bad.append("golden zone is wrong")
    if ict.golden_zone(bars, at=cut - 1) != ict.golden_zone(bars[:cut]): bad.append("golden zone changed when newer candles were removed (repaint)")
    zone = (f"{len(zs)} zones (" + (f"support {near_s['low']:.6g}-{near_s['high']:.6g} x{near_s['touches']}" if near_s else "no support") + ", "
            + (f"resistance {near_r['low']:.6g}-{near_r['high']:.6g} x{near_r['touches']})" if near_r else "no resistance)"))
    gold = f", golden zone {g['dir']} {'in zone' if g['in_zone'] else 'not in zone'}" if g else ", no golden zone now"
    text = (f", {zone}, {len(brk)} breakouts, {len(ret)} retests, {len(pole)} flagpoles, {on_zone} patterns fit their zone, {len(sw_)} sweeps, "
            f"{len(gp)} gaps ({len(og)} open), {len(obs)} order blocks, {len(brs)} breakers, {len(uni)} unicorns, {len(gz)} golden zone touches{gold}")
    return text, bad

def detail5e(bars, tf, cut):
    """Step 5E checks and summary text: what the chart will draw (overlays.build). Returns (text, problems).
    `cut`: the answer is built again without the newest candles; everything known at the cut must be exactly the same (no repaint)."""
    tfm, size, bad = TF[tf], TF[tf] * 60_000, []
    now, saved = bars[-1][0] + size + 1, (ov.KEEP, ov.KEEP_CANDLES, ov.KEEP_SWINGS)
    ov.KEEP = ov.KEEP_CANDLES = ov.KEEP_SWINGS = 10 ** 9              # compare complete lists, not the newest part of them
    try:
        full, part = ov.build(bars, tfm, now), ov.build(bars[:cut], tfm, bars[cut - 1][0] + size + 1)
    finally:
        ov.KEEP, ov.KEEP_CANDLES, ov.KEEP_SWINGS = saved
    out = ov.build(bars, tfm, now)
    if not (out["ok"] and full["ok"] and part["ok"]): return "", ["overlays could not be built"]
    try:
        text = json.dumps(out, allow_nan=False)
    except ValueError:
        return "", ["overlays contain a number that is not finite"]
    times = {b[0] for b in bars}
    if out["series"]["t"] != [b[0] for b in bars] or any(len(v) != len(bars) for v in out["series"].values()): bad.append("overlay lines do not match the candles")
    timed = [x for k in ("gaps", "blocks", "breakers", "sweeps", "unicorns", "candles", "shapes", "breakouts", "retests", "poles") for x in out[k]]
    if any(x["t"] not in times for x in timed) or any(z["t0"] not in times or z["t1"] not in times for z in out["zones"]): bad.append("an overlay points at a time without a candle")
    last = bars[cut - 1][0]
    for k in ("candles", "shapes", "sweeps", "unicorns", "breakouts", "retests", "poles"):
        if [x for x in full[k] if x["t"] <= last] != part[k]: bad.append(f"overlay {k} changed when newer candles were removed (repaint)")
    if [e for e in full["structure"]["events"] if e["t"] <= last] != part["structure"]["events"]: bad.append("overlay structure events changed when newer candles were removed (repaint)")
    if [q for q in full["structure"]["swings"] if q["tk"] <= last] != part["structure"]["swings"]: bad.append("overlay swings changed when newer candles were removed (repaint)")
    if any(v[:cut] != part["series"][n] for n, v in full["series"].items()): bad.append("an overlay line changed when newer candles were removed (repaint)")
    close = bars[-1][4]
    if any(z["side"] == "support" and not z["high"] < close or z["side"] == "resistance" and not z["low"] > close for z in out["zones"]): bad.append("an overlay zone is on the wrong side of the price")
    if any(not g["low"] < g["high"] for g in out["gaps"]): bad.append("an overlay gap is not valid")
    c = out["counts"]
    drawn = sum(c[k] for k in ("zones", "levels", "gaps", "blocks", "breakers", "sweeps", "unicorns", "golden", "structure", "shapes", "breakouts", "retests"))
    return (f", chart overlays {drawn} drawings + {c['candles']} candle patterns ready ({len(text) // 1000} KB: {c['zones']} zones, {c['gaps']} open gaps, "
            f"{c['blocks']} order blocks, {c['sweeps']} sweeps, {c['shapes']} chart patterns, {c['structure']} structure breaks)"), bad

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
    extra, bad5d = detail5d(bars, tf, pats, shapes, cut)                 # step 5D: price action and ICT
    problems += bad5d
    extra_e, bad5e = detail5e(bars, tf, cut)                          # step 5E: what the chart draws
    problems += bad5e
    last = f", last {events[-1]['type']} {events[-1]['dir']}" if events else ""
    top = Counter(p["name"] for p in pats).most_common(1)
    seen = f", {len(pats)} candle patterns (most common {top[0][0]} x{top[0][1]}, newest {pats[-1]['name']} {len(bars) - 1 - pats[-1]['i']} candles ago)" if pats else ""
    top2 = Counter(p["key"] for p in shapes).most_common(1)
    shown = (f", {len(shapes)} chart patterns (most common {top2[0][0].replace('_', ' ')} x{top2[0][1]}, newest {shapes[-1]['key'].replace('_', ' ')} "
             f"{len(bars) - 1 - shapes[-1]['i']} candles ago)") if shapes else \
            ", 0 chart patterns (none confirmed in these candles, which is normal)"
    text = (f"{len(bars)} closed candles, RSI {s['rsi']:.1f}, ADX {s['adx']:.1f}, ATR {s['atr']:.6g}, Hull slope {s['hull_slope']:+.3f} ATR, "
            f"Trend Levels {'up' if s['trend_dir'] == 1 else 'down'}, {len(sw)} swings, {len(events)} breaks{last}{seen}{shown}{extra}{extra_e}") if not any(x is None for x in s.values()) else "incomplete"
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
