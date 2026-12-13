"""Historical back test (brief 11.2 step 2, B12). It replays real Binance Futures candles through the SAME code the live engine uses:
analysis.facts -> strategies.run -> score.score -> score.classify -> signals.new_signal. Nothing is copied or re-invented here, so a
rule that is tested is the rule that trades.

Replay: at every 5 minute close the engine sees only candles that had closed by then (5m, 15m, 1h and 4h, the same lengths as live), so
nothing in the future leaks in. A signal is created once per trigger candle, one signal at a time per coin (like live), and every
signal is followed as a shadow trade with no balance (brief 7.5), sized like sub-terminal A (10 USDT margin, 3x).

Honest limits (written in DECISIONS.md): history has no order book, open interest or news, so those score points are "Unavailable" and
give nothing (a historical score is up to 16 points lower than a live one); funding history is real (data.binance.vision); candles are 5m
so the order of events inside one 5m candle is unknown: stop and target in the same candle count as the stop (brief 6). S8 needs 1m
candles and is not back tested.

Trade simulation `simulate` (pure, tested):
  entry   the first 5m candle inside the entry window whose open is in the entry zone fills at its open; a candle that opens beyond the
          zone on the chasing side fills at the zone edge only when price comes back to it; a candle that opens on the other side of the
          zone, or touches the stop first, cancels the signal; after the window it expires.
  costs   taker fee on both sides, 0.02% slippage against us on both sides, real funding at each funding time.
  exits   stop, target, liquidation (cautious 2% maintenance margin), or the maximum hold time of the signal."""
import bisect, math
from decimal import Decimal as D
from . import analysis, engine as e, history as hx, mistakes, score as sc, signals as sg, strategies as strat, structure as st

BASE_MS = 300_000
TFS = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
KEEP = {"5m": 300, "15m": 300, "1h": 720, "4h": 300}          # closed candles shown to the engine, same as live (runner.TFS)
WARMUP_DAYS = 30                                                # live keeps 30 days of 1h candles for the "wild" check (B3)
FRESH_MS = 60_000
FLOOR = sg.PRACTICE_MIN                                         # lowest score ever traded (55); the report groups by score later
MARGIN, LEVERAGE = 10.0, 3                                      # sub-terminal A
NOTIONAL = MARGIN * LEVERAGE
SLIP, TAKER, MMR = float(e.SLIPPAGE), float(e.TAKER), float(e.MMR)
RECOVER_BARS = 24                                               # "stop inside noise": target reached within 2 hours after a stop

# ---------------------------------------------------------------- series (what the engine could see at a given time)

class Series:
    """All charts of one coin, built from its 5m candles. `facts(tf, now)` only ever uses candles that had closed at `now`."""
    def __init__(self, bars5):
        self.bars = {"5m": bars5}
        for tf, m in TFS.items():
            if tf != "5m": self.bars[tf] = hx.aggregate(bars5, BASE_MS, m * 60_000)
        self.times = {tf: [b[0] for b in bs] for tf, bs in self.bars.items()}
        self._facts = {}

    def closed_count(self, tf, now):
        return bisect.bisect_right(self.times[tf], now - TFS[tf] * 60_000)

    def window(self, tf, now):
        n = self.closed_count(tf, now)
        return self.bars[tf][max(0, n - KEEP[tf]):n], n

    def facts(self, tf, now):
        win, n = self.window(tf, now)
        hit = self._facts.get(tf)
        if hit and hit[0] == n: return hit[1]
        f = analysis.facts(win, TFS[tf])
        self._facts[tf] = (n, f)
        return f

class Trend:
    """Trend of a reference coin (Bitcoin) on the 1h chart at any time, from closed candles only."""
    def __init__(self, bars5):
        self.s, self._c = Series(bars5), (None, None)

    def at(self, now):
        win, n = self.s.window("1h", now)
        if self._c[0] == n: return self._c[1]
        t = st.structure(win)[2] if len(win) >= analysis.MIN_BARS else None
        self._c = (n, t)
        return t

def rate_at(funding_times, funding_rates, now):
    """Latest funding rate known at `now` (within 9 hours), else None = unavailable."""
    i = bisect.bisect_right(funding_times, now) - 1
    return funding_rates[i] if i >= 0 and now - funding_times[i] <= 9 * 3_600_000 else None

# ---------------------------------------------------------------- one trade

def _funding_cost(d, qty, bars, t_in, t_out, funding_times, funding_rates):
    """Funding paid (positive = we paid) for every funding time in (t_in, t_out]; price = close of the 5m candle holding that time."""
    lo, hi = bisect.bisect_right(funding_times, t_in), bisect.bisect_right(funding_times, t_out)
    total = 0.0
    for j in range(lo, hi):
        k = (funding_times[j] - bars[0][0]) // BASE_MS
        if 0 <= k < len(bars): total += d * funding_rates[j] * qty * bars[k][4]
    return total

def simulate(sig, bars, k0, funding_times=(), funding_rates=(), notional=NOTIONAL, margin=MARGIN, lookahead=RECOVER_BARS):
    """Follow one signal over the 5m candles `bars` starting at index k0 (the candle that opens right after the signal).
    Returns {"status": "expired" | "cancelled" | "skipped" | "open", "why": ...} when no trade came out, or the finished trade dict
    {"status": "done", fill, exit, reason, net, fees, funding, r, mfe, mae, entry_t, exit_t, duration_s, recovered, ...}."""
    d = 1 if sig["side"] == "long" else -1
    stop, target, lo, hi = sig["stop"], sig["target"], sig["zone_lo"], sig["zone_hi"]
    window = max(1, math.ceil(sig["window_s"] * 1000 / BASE_MS))
    edge = hi if d > 0 else lo                           # the zone edge on the side price comes from
    fill = k = None
    for j in range(k0, min(k0 + window, len(bars))):
        _, o, h, l = bars[j][:4]
        if lo <= o <= hi: raw = o
        elif (o > hi) if d > 0 else (o < lo):             # price already ran away in our direction: wait for it to come back
            raw = edge if ((l <= hi) if d > 0 else (h >= lo)) else None
        else:
            return {"status": "cancelled", "why": "price left the entry zone"}
        if raw is not None: fill, k = raw, j; break
        if (l <= stop) if d > 0 else (h >= stop): return {"status": "cancelled", "why": "stop level touched before entry"}
    if fill is None:
        return {"status": "open", "why": "no data"} if k0 + window > len(bars) else {"status": "expired", "why": "entry time ran out"}
    entry = fill * (1 + d * SLIP)
    risk = d * (entry - stop)
    if risk <= 0 or d * (target - entry) <= 0: return {"status": "skipped", "why": "stop or target on the wrong side"}
    qty = notional / entry
    liq = (entry * qty - d * margin) / (qty * (1 - d * MMR))
    if d * (stop - liq) <= 0: return {"status": "skipped", "why": "stop is beyond liquidation"}
    worst = stop * (1 - d * SLIP)
    if -float(e.net_pnl("long" if d > 0 else "short", D(str(entry)), D(str(worst)), D(str(qty)))) > margin * float(e.MAX_LOSS):
        return {"status": "skipped", "why": "loss at stop over 30% of margin"}
    t_in, hold = bars[k][0], sig["max_hold_ms"]
    best = worst_px = entry
    exit_raw = reason = j_out = None
    for j in range(k, len(bars)):
        _, o, h, l, c = bars[j][:5]
        best = max(best, h) if d > 0 else min(best, l)
        worst_px = min(worst_px, l) if d > 0 else max(worst_px, h)
        gap = o if j > k else None                        # the fill candle itself has no earlier open to gap from
        if (l <= stop) if d > 0 else (h >= stop):
            exit_raw, reason = (min(stop, gap) if d > 0 else max(stop, gap)) if gap is not None else stop, "stop"
        elif (h >= target) if d > 0 else (l <= target):
            exit_raw, reason = target, "target"
        elif bars[j][0] + BASE_MS - t_in >= hold:
            exit_raw, reason = c, "time"
        if exit_raw is not None:
            if reason == "stop" and d * (exit_raw - liq) <= 0: exit_raw, reason = liq, "liquidation"
            j_out = j
            break
    if j_out is None: return {"status": "open", "why": "history ended before the trade closed"}
    t_out = bars[j_out][0] + BASE_MS
    px = exit_raw if reason == "liquidation" else exit_raw * (1 - d * SLIP)
    fund = _funding_cost(d, qty, bars, t_in, t_out, funding_times, funding_rates)
    side = "long" if d > 0 else "short"
    net = -D(str(margin)) - D(str(notional * TAKER)) if reason == "liquidation" else e.net_pnl(side, D(str(entry)), D(str(px)), D(str(qty)), D(str(fund)))
    fees = (entry + px) * qty * TAKER
    recovered = False
    if reason == "stop":
        seen = bars[j_out + 1:j_out + 1 + lookahead]
        recovered = any((b[2] >= target) if d > 0 else (b[3] <= target) for b in seen)
    return {"status": "done", "fill": entry, "exit": px, "reason": reason, "net": float(net), "fees": fees, "funding": fund,
            "r": float(net) / (risk * qty), "mfe": d * (best - entry) / risk, "mae": d * (entry - worst_px) / risk,
            "entry_t": t_in, "exit_t": t_out, "duration_s": (t_out - t_in) / 1000, "recovered": recovered, "qty": qty, "risk": risk}

# ---------------------------------------------------------------- one coin

def _blocked(f, d, fill, target):
    """A zone against the trade lies between the entry and 60% of the way to the target (B11 "target blocked by a nearby level")."""
    if not f or not f.get("zones"): return False
    reach = fill + 0.6 * (target - fill)
    for z in f["zones"]:
        if d > 0 and z["side"] == "resistance" and fill < z["low"] <= reach: return True
        if d < 0 and z["side"] == "support" and reach <= z["high"] < fill: return True
    return False

def _trade_row(symbol, group, sig, res, cand, ctx, sim, bars5, i):
    d = 1 if sig["side"] == "long" else -1
    f = ctx["f"][sig["tf"]]
    tf_ms = TFS[sig["tf"]] * 60_000
    tfbars = ctx["_bars"]
    last = tfbars[-1] if tfbars else None
    f1, f4 = ctx["f"].get("1h"), ctx["f"].get("4h")
    up = "up" if d > 0 else "down"
    aligned = lambda x: None if not x or x.get("trend") in (None, "none", "range", "flat") else (1 if x["trend"] == up else -1)
    atr = f["atr"]
    risk_money = sim["risk"] * sim["qty"]
    feat = {"atr_pct": f.get("atr_pct"), "vol_ratio": f.get("vol_ratio"), "adx": (ctx["f"]["15m"] or {}).get("adx"),
            "trend1h": aligned(f1), "trend4h": aligned(f4), "risk_atr": sim["risk"] / atr if atr else None,
            "cost_r": (sim["fees"] + 2 * SLIP * sim["fill"] * sim["qty"]) / risk_money if risk_money else None,
            "range_atr": (last[2] - last[3]) / atr if last and atr else None,
            "late_atr": abs(sim["fill"] - cand["key_price"]) / atr if cand.get("key_price") is not None and atr else None,
            "blocked": _blocked(f, d, sim["fill"], sig["target"]), "recovered": sim["recovered"]}
    row = {"symbol": symbol, "group": group, "side": sig["side"], "strategy": sig["strategy"], "tf": sig["tf"], "cond": ctx["cond"],
           "score": sig["score"], "kind": sig["kind"], "parts": {p["name"]: p["points"] for p in sig["parts"]},
           "pf": [q["points"] / q["max"] for q in res["parts"]], "atr_pct": f.get("atr_pct"),
           "signal_t": sig["created"], "entry_t": sim["entry_t"], "exit_t": sim["exit_t"], "plan_entry": sig["entry"], "fill": sim["fill"],
           "stop": sig["stop"], "target": sig["target"], "exit": sim["exit"], "reason": sim["reason"], "net": sim["net"], "fees": sim["fees"],
           "funding": sim["funding"], "r": sim["r"], "mfe": sim["mfe"], "mae": sim["mae"], "duration_s": sim["duration_s"],
           "rr_net": sig["rr_net"], "hour": (sig["created"] // 3_600_000) % 24, "feat": feat}
    row["tags"] = mistakes.tag(row)
    return row

def replay(symbol, bars5, funding=(), group="rest", btc=None, start_ms=None, progress=None, stop_check=None, cap=None, strategies=None):
    """Replay one coin. bars5: 5m candles (with the warm up before start_ms). funding: [(time, rate)]. btc: a Trend (or None).
    Returns (trades, counts). counts = how many signals were made, entered, expired, cancelled, skipped.
    `strategies` (step 20): only candidates of these strategies are replayed, so one strategy can be validated on its own."""
    series = Series(bars5)
    ftimes, frates = [x[0] for x in funding], [x[1] for x in funding]
    start_ms = start_ms or bars5[0][0] + WARMUP_DAYS * 86_400_000
    seen, busy_until, trades = set(), 0, []
    counts = {"signals": 0, "entered": 0, "expired": 0, "cancelled": 0, "skipped": 0, "open": 0}
    first = bisect.bisect_left(series.times["5m"], start_ms - BASE_MS)
    total = len(bars5) - first
    for i in range(first, len(bars5) - 1):
        if stop_check and i % 500 == 0 and stop_check(): raise InterruptedError("stopped")
        if progress and i % 500 == 0: progress((i - first) / max(1, total))
        now = bars5[i][0] + BASE_MS
        if now < start_ms or now < busy_until: continue
        if bars5[i + 1][0] != now: continue                   # a hole in the data: never trade across it
        f = {tf: series.facts(tf, now) for tf in TFS}
        if not all(x.get("ok") for x in f.values()): continue
        ctx = {"f": f, "price": bars5[i][4], "cond": analysis.condition(f["1h"]), "btc": btc.at(now) if btc else None, "s": symbol}
        ex = {"funding": rate_at(ftimes, frates, now), "oi": None, "book": None, "news": None, "macro": None, "spread": None}
        ready = []
        for c in strat.run(ctx):
            if strategies is not None and c["strategy"] not in strategies: continue      # step 20: one strategy only
            if not c["triggered"]: continue
            if now - (c["t"] + TFS[c["tf"]] * 60_000) > FRESH_MS: continue
            key = (c["side"], c["strategy"], c["t"])
            if key in seen: continue
            seen.add(key)
            d = 1 if c["side"] == "long" else -1
            res = sc.score(ctx, c, ex, d)
            kind = sc.classify(res["total"], c, FLOOR)
            if kind in ("STRONG", "PRACTICE"): ready.append((c, res, kind))
        if not ready: continue
        c, res, kind = max(ready, key=lambda r: (r[2] == "STRONG", r[1]["total"]))
        sig = sg.new_signal(symbol, c, res, kind, now, sg.expected_length([], c["strategy"], c["tf"]), f[c["tf"]].get("atr_pct"))
        counts["signals"] += 1
        busy_until = sig["expires"]
        sim = simulate(sig, bars5, i + 1, ftimes, frates)
        if sim["status"] != "done":
            counts[{"expired": "expired", "cancelled": "cancelled", "skipped": "skipped"}.get(sim["status"], "open")] += 1
            continue
        counts["entered"] += 1
        ctx["_bars"] = series.window(c["tf"], now)[0]
        trades.append(_trade_row(symbol, group, sig, res, c, ctx, sim, bars5, i))
        if cap and len(trades) >= cap: break
    return trades, counts
