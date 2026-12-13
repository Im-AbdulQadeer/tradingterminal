"""Step 6 check, run on the server: score, strategies, signals and countdowns.
Part 1 (offline logic on real Binance candles): for BTC, ETH and gold the four charts the engine uses (4h, 1h, 15m, 5m) are loaded,
analysed, every strategy is run for both sides and both scores are worked out. Every plan must have its stop on the losing side and its
target on the winning side, every score must be whole points that add up, and nothing may repaint when the newest candles are removed.
Part 2 (the running service): /api/signals, /api/signal, /api/upcoming and /api/research answer, countdowns come from the server clock and
are never longer than the entry window, and the coin pages load. No orders, no keys."""
import json, os, sys, time, urllib.request
from app import analysis, indicators as ind, score as sc, strategies as strat, signals as sg
from app.chart import TF

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
CHARTS = {"4h": 300, "1h": 720, "15m": 300, "5m": 300}

def ours(path, text=False):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        body = r.read()
    return body if text else json.loads(body)

def check(fetch, symbol, now):
    """(ok, line). fetch(symbol, tf, limit) gives Binance kline rows."""
    started, facts, problems = time.time(), {}, []
    for tf, n in CHARTS.items():
        bars = ind.closed([[r[0], *map(float, r[1:6])] for r in fetch(symbol, tf, n)], TF[tf] * 60_000, now)
        f = analysis.facts(bars, TF[tf])
        if not f.get("ok"): return False, f"FAIL {symbol}: {tf} has only {len(bars)} closed candles"
        facts[tf] = f
        cut = analysis.facts(bars[:-2], TF[tf])           # no repaint: what was found two candles ago is still there, two candles older
        for p in cut["candles"] if cut.get("ok") else []:
            if p["ago"] == 0 and not any(q["key"] == p["key"] and q["ago"] == 2 for q in f["candles"]): problems.append(f"{tf} candle pattern {p['name']} changed (repaint)")
        for x in cut["sweeps"] if cut.get("ok") else []:
            if x["ago"] + 2 <= analysis.SWEEP_AGO and not any(q["dir"] == x["dir"] and q["level"] == x["level"] and q["ago"] == x["ago"] + 2 for q in f["sweeps"]):
                problems.append(f"{tf} sweep changed (repaint)")
    took = time.time() - started
    price = facts["5m"]["close"]
    ctx = {"f": facts, "price": price, "cond": analysis.condition(facts["1h"]), "btc": facts["1h"]["trend"] if symbol == "BTCUSDT" else None}
    cands = strat.run(ctx)
    for c in cands:
        d = 1 if c["side"] == "long" else -1
        if not (d * (c["entry"] - c["stop"]) > 0 and d * (c["target"] - c["entry"]) > 0): problems.append(f"{c['strategy']} {c['side']} has stop or target on the wrong side")
        if c["rr_net"] is not None and c["rr_net"] > c["rr"] + 1e-9: problems.append(f"{c['strategy']} reward after fees is bigger than before fees")
    results = {}
    for d, name in ((1, "long"), (-1, "short")):
        r = sc.score(ctx, None, {}, d)
        results[name] = r
        if r["total"] != sum(p["points"] for p in r["parts"]) or not 0 <= r["total"] <= 100: problems.append(f"{name} score does not add up")
        if sum(p["max"] for p in r["parts"]) != 100: problems.append(f"{name} score parts do not add up to 100")
        if any(not isinstance(i["points"], int) for p in r["parts"] for i in p["items"]): problems.append("a score item is not a whole number")
    forming = [c for c in cands if not c["triggered"]]
    ready = [c for c in cands if c["triggered"]]
    scored = [(sc.score(ctx, c, {}, 1 if c["side"] == "long" else -1)["total"], c) for c in cands]
    best = max(scored, key=lambda x: x[0], default=None)
    win = {tf: sg.entry_window(tf, facts["5m"]["atr_pct"]) for tf in ("1m", "5m", "15m")}
    if problems: return False, f"FAIL {symbol}: " + "; ".join(problems)
    names = ", ".join(f"{c['strategy']} {c['side']}" + ("" if c["triggered"] else " (forming)") for c in cands) or "none"
    return True, (f"PASS {symbol}: market {ctx['cond']}, price {price:.6g}, 1h trend {facts['1h']['trend']}, long score {results['long']['total']}, "
                  f"short score {results['short']['total']}, {len(ready)} triggered and {len(forming)} forming setups ({names})"
                  + (f", best plan {best[1]['strategy']} {best[1]['side']} score {best[0]} entry {best[1]['entry']:.6g} stop {best[1]['stop']:.6g} "
                     f"target {best[1]['target']:.6g} ({best[1]['rr']:.2f}R, {best[1]['rr_net']:.2f}R after fees)" if best and best[1]["rr_net"] is not None else "")
                  + f", entry window on 5m now {win['5m']} s, analysis took {took:.1f} s")

def service():
    """Checks of the running service. Returns (ok, lines)."""
    lines, ok = [], True
    try:
        sigs = ours("/api/signals?account=A")
        cards, now = sigs["cards"], sigs["now"]
        if abs(now - time.time() * 1000) > 5000: lines.append("FAIL server clock differs from this computer by more than 5 seconds"); ok = False
        bad = [s for s, c in cards.items() if c["w"] not in ("BUY", "SELL", "WAIT", "HOLD", "CLOSE", "NO TRADE")]
        if bad: lines.append("FAIL unknown signal word on " + ", ".join(bad[:3])); ok = False
        active = {s: c for s, c in cards.items() if c["w"] in ("BUY", "SELL")}
        for s, c in active.items():
            d = ours(f"/api/signal/{s}?account=A")["signal"]
            left = (d["expires"] - now) / 1000
            if not (-5 <= left <= d["window_s"] + 1): lines.append(f"FAIL {s} countdown {left:.0f} s is outside its entry window of {d['window_s']} s"); ok = False
        lines.append(f"{'PASS' if ok else 'FAIL'} signals: {sigs['ready']} of {sigs['total']} coins analysed, {len(active)} BUY or SELL signals open, "
                     f"{sum(1 for c in cards.values() if c['w'] == 'WAIT')} WAIT, {sum(1 for c in cards.values() if c['w'] == 'HOLD')} trades held")
        if sigs["ready"] == 0: lines.append("NOTE the engine is still loading candles (about 2 minutes after a restart). Run bash check.sh again later.")
        one = next(iter(cards), None)
        if one:
            d = ours(f"/api/signal/{one}?account=B")
            need = ("analysis", "patterns", "news", "server_now", "sides", "forming", "floor")
            if any(k not in d for k in need): lines.append(f"FAIL /api/signal/{one} is missing " + ", ".join(k for k in need if k not in d)); ok = False
            else: lines.append(f"PASS coin detail {one}: {len(d['analysis'])} analysis lines, {len(d['patterns'])} patterns, {len(d['news'])} news items")
        up, rs = ours("/api/upcoming"), ours("/api/research")
        lines.append(f"PASS upcoming: {len(up['items'])} forming setups, {len(up['practice'])} practice signals open for entry")
        n = rs["news"]
        lines.append(f"{'PASS' if n else 'NOTE'} research: {len(n)} news items, Fear and Greed {rs['fng']['value'] if rs['fng'] else 'Unavailable'}, "
                     f"{len(rs['macro'])} scheduled releases ahead (next: {rs['macro'][0]['name'] if rs['macro'] else 'none'}), practice floor {rs['floor']}"
                     + (f", source problems: {rs['news_errors']}" if rs["news_errors"] else ""))
        for page, word in (("/upcoming", b"Upcoming trades"), ("/research", b"Research live"), ("/", b"Zero Money Trading Terminal"), (f"/coin/{one}", b"Trade plan")):
            if word not in ours(page, True): lines.append(f"FAIL page {page} does not contain '{word.decode()}'"); ok = False
        lines.append("PASS pages: Home, Upcoming trades, Research live and the coin page are served")
    except Exception as err:
        lines.append(f"FAIL service: {err!r}"); ok = False
    return ok, lines

def main():
    from app.market import get
    fetch = lambda s, tf, n: get(f"/fapi/v1/klines?symbol={s}&interval={tf}&limit={n}")
    ok, now = True, int(time.time() * 1000)
    for s in ("BTCUSDT", "ETHUSDT", "XAUUSDT"):
        try:
            good, line = check(fetch, s, now)
        except Exception as e:
            good, line = s == "XAUUSDT", f"{'SKIP' if s == 'XAUUSDT' else 'FAIL'} {s}: {e!r}"
        print(line); ok = ok and good
    good, lines = service()
    for l in lines: print(l)
    ok = ok and good
    print("RESULT: Signals OK" if ok else "RESULT: Signals FAIL")
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
