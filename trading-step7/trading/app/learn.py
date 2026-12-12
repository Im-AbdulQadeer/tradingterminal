"""Learning maths (brief 11.2, 11.3, B12). Pure functions on lists of finished back test trades (see backtest.py); no network, no files.

A trade is a dict with at least: symbol, group, side, strategy, tf, cond, score, signal_t, exit_t, net (USDT after fees, slippage and
funding), r (net result in units of risk), reason ("target", "stop", "time", "liquidation"), duration_s, pf (the part fractions of the
score), rr_net, hour, parts, tags.

How a rule is approved (all numbers editable below). A rule = one group: strategy + chart + market condition + coin group.
  1. The test period is split by TIME, never at random: first 60% train, next 20% validate, last 20% final test. A trade is put in a
     period only if it also ended inside it (no trade straddles a cut, so nothing leaks).
  2. Train: at least 30 trades, profit factor 1.2 or more and positive average R, after all costs.
  3. Validate (data the rule was not chosen on): at least 10 trades, profit factor 1.0 or more and positive average R.
  4. The final test is only measured for the rules that passed 2 and 3. It never decides which rule is approved; it decides whether a
     new version replaces the old one (consider()), and it is compared with the old version on the very same trades.
Only approved groups may make STRONG signals. Everything else stays PRACTICE or shadow. If nothing passes, that is the result and it is shown."""
import math
from collections import defaultdict

MIN_TRAIN, MIN_VALID, MIN_TEST = 30, 10, 30
PF_TRAIN, PF_VALID = 1.2, 1.0
SPLIT = (0.6, 0.8)
MIN_SCORE_EVAL = 60            # trades scored 55 to 59 are kept for study but do not decide approval
START_BALANCE = 1000.0         # sub-terminal A, used to turn a drawdown into a percentage
MODEL_MIN_TEST = 500           # brief B12.6: "Win chance (estimate)" only after 500 test samples show it is accurate
MODEL_MAX_GAP = 0.08           # largest allowed gap between predicted and real win share in a bin with 30+ samples
STRATS = ("S1", "S2", "S3", "S4", "S5", "S6", "S7")
TFS = ("5m", "15m", "1h")
CONDS = ("trend", "range", "wild", "mixed")

# ---------------------------------------------------------------- numbers

def stats(trades):
    """n, wins, win_rate, avg_r, profit_factor (None when there is no losing trade), net, max_dd (USDT), max_dd_pct, avg_duration_s.
    Drawdown follows the trades in the order they ended."""
    n = len(trades)
    if n == 0: return {"n": 0, "wins": 0, "win_rate": None, "avg_r": None, "pf": None, "net": 0.0, "max_dd": 0.0, "max_dd_pct": 0.0, "avg_s": None}
    wins = [t for t in trades if t["net"] > 0]
    gw = sum(t["net"] for t in wins)
    gl = -sum(t["net"] for t in trades if t["net"] < 0)
    peak = cum = dd = 0.0
    for t in sorted(trades, key=lambda t: t["exit_t"]):
        cum += t["net"]
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return {"n": n, "wins": len(wins), "win_rate": len(wins) / n, "avg_r": sum(t["r"] for t in trades) / n,
            "pf": gw / gl if gl > 0 else None, "net": sum(t["net"] for t in trades), "max_dd": dd,
            "max_dd_pct": dd / (START_BALANCE + peak) * 100 if START_BALANCE + peak > 0 else 0.0,
            "avg_s": sum(t["duration_s"] for t in trades) / n}

def passes(s, min_n, min_pf):
    """Enough trades, profit factor high enough (no losing trade at all counts as passing) and a positive average R."""
    return s["n"] >= min_n and (s["pf"] is None or s["pf"] >= min_pf) and (s["pf"] is not None or s["net"] > 0) and s["avg_r"] > 0 and s["net"] > 0

def cuts(start_ms, end_ms):
    return tuple(int(start_ms + (end_ms - start_ms) * x) for x in SPLIT)

def split(trades, c1, c2):
    """(train, validate, test) by time. A trade belongs to the period it was signalled in and must also have ended in it."""
    train, valid, test = [], [], []
    for t in trades:
        if t["signal_t"] < c1:
            if t["exit_t"] <= c1: train.append(t)
        elif t["signal_t"] < c2:
            if t["exit_t"] <= c2: valid.append(t)
        else: test.append(t)
    return train, valid, test

def key_of(t):
    return f"{t['strategy']}|{t['tf']}|{t['cond']}|{t['group']}"

def by(trades, keyfn):
    out = defaultdict(list)
    for t in trades: out[keyfn(t)].append(t)
    return out

# ---------------------------------------------------------------- approval

def decide(trades, c1, c2):
    """Judge every group. Returns {"groups": [...], "approved": [keys], "sets": {"train", "valid", "test": stats of approved groups}}."""
    use = [t for t in trades if t["score"] >= MIN_SCORE_EVAL and t["cond"] is not None]
    train, valid, test = split(use, c1, c2)
    groups, approved = [], set()
    tr, va, te = by(train, key_of), by(valid, key_of), by(test, key_of)
    for k in sorted(set(tr) | set(va) | set(te)):
        a, b = stats(tr.get(k, [])), stats(va.get(k, []))
        s, tf, cond, grp = k.split("|")
        if a["n"] < MIN_TRAIN: status, why = "too few", f"only {a['n']} training trades, {MIN_TRAIN} needed"
        elif not passes(a, MIN_TRAIN, PF_TRAIN): status, why = "rejected", "loses or barely earns after costs on the training period"
        elif b["n"] < MIN_VALID: status, why = "too few", f"good on training, but only {b['n']} validation trades, {MIN_VALID} needed"
        elif not passes(b, MIN_VALID, PF_VALID): status, why = "rejected", "did not repeat on newer data it was not chosen on"
        else: status, why = "approved", "positive after costs on training and on newer validation data"
        if status == "approved": approved.add(k)
        groups.append({"key": k, "strategy": s, "tf": tf, "cond": cond, "group": grp, "status": status, "why": why, "train": a, "valid": b,
                       "test": stats(te.get(k, [])) if status == "approved" else None})
    pick = lambda rows: [t for t in rows if key_of(t) in approved]
    return {"groups": groups, "approved": sorted(approved),
            "sets": {"train": stats(pick(train)), "valid": stats(pick(valid)), "test": stats(pick(test))}, "n_use": len(use),
            "periods": {"train": len(train), "valid": len(valid), "test": len(test)}}

def test_trades(trades, c1, c2):
    return [t for t in trades if t["signal_t"] >= c2 and t["score"] >= MIN_SCORE_EVAL and t["cond"] is not None]

def evaluate_rules(approved, trades):
    """Stats of the trades that an approved key set would have allowed."""
    keys = set(approved)
    return stats([t for t in trades if key_of(t) in keys])

def consider(candidate, active, trades, c1, c2):
    """Should a new version replace the active one? (brief 11.2 step 7). Both are judged on the SAME final test trades.
    Returns (promote, note, cand_stats, active_stats)."""
    test = test_trades(trades, c1, c2)
    cs = evaluate_rules(candidate["approved"], test)
    if not candidate["approved"]: return False, "No rule passed the approval tests. Nothing is approved; STRONG signals stay limited.", cs, None
    if cs["n"] < MIN_TEST: return False, f"Final test has only {cs['n']} trades for the approved rules ({MIN_TEST} needed).", cs, None
    if cs["net"] <= 0 or (cs["pf"] is not None and cs["pf"] < 1.0): return False, "The approved rules lose money on the final test period.", cs, None
    if active is None: return True, "First version: positive after costs on the final test period.", cs, None
    as_ = evaluate_rules(active["approved"], test)
    if as_["n"] >= MIN_TEST and as_["avg_r"] is not None and cs["avg_r"] <= as_["avg_r"]:
        return False, f"Not better than the active version on the same final test (average R {cs['avg_r']:.3f} against {as_['avg_r']:.3f}).", cs, as_
    return True, "Better than the active version on the same final test trades.", cs, as_

# ---------------------------------------------------------------- what the score parts are worth

def bands(trades):
    """Results by score band, so it can be seen whether a higher score really means better trades."""
    out = []
    for lo, hi, name in ((55, 59, "55 to 59"), (60, 69, "60 to 69"), (70, 74, "70 to 74"), (75, 100, "75 and up")):
        out.append({"band": name, **stats([t for t in trades if lo <= t["score"] <= hi])})
    return out

PART_NAMES = ("Trend and structure", "Key levels", "ICT concepts", "Patterns", "Momentum")
PART_IDX = (0, 1, 2, 4, 5)      # position in the score's part list; volume (3) and news (6) are mostly unavailable in history

def parts_lift(trades, cut=0.75):
    """For each score part: results when the part earned at least 75% of its points, against when it did not. Evidence only:
    score weights are never changed by hand or by this table (brief 8, 11.2: only through the tested version process)."""
    out = []
    for name, ix in zip(PART_NAMES, PART_IDX):
        hi = [t for t in trades if t["pf"][ix] >= cut]
        lo = [t for t in trades if t["pf"][ix] < cut]
        a, b = stats(hi), stats(lo)
        out.append({"part": name, "high": a, "low": b, "lift_r": None if not a["n"] or not b["n"] else a["avg_r"] - b["avg_r"]})
    return out

# ---------------------------------------------------------------- win chance model (logistic regression, no libraries)

def feature_names():
    return ([f"part:{n}" for n in PART_NAMES] + ["long"] + [f"cond:{c}" for c in CONDS] + [f"strategy:{s}" for s in STRATS] +
            [f"tf:{t}" for t in TFS] + ["rr_net", "atr_pct", "hour_sin", "hour_cos"])

def vector(t):
    """Features of one signal (back test trade or live signal: both carry pf, side, cond, strategy, tf, rr_net, atr_pct, hour)."""
    pfv = t["pf"]
    x = [pfv[i] for i in PART_IDX] + [1.0 if t["side"] == "long" else 0.0] + [1.0 if t["cond"] == c else 0.0 for c in CONDS]
    x += [1.0 if t["strategy"] == s else 0.0 for s in STRATS] + [1.0 if t["tf"] == f else 0.0 for f in TFS]
    h = 2 * math.pi * (t["hour"] or 0) / 24
    return x + [min(max(t["rr_net"] or 0, 0), 5) / 5, t.get("atr_pct") if t.get("atr_pct") is not None else 0.5, math.sin(h), math.cos(h)]

def _sig(z): return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))

def fit(rows, epochs=200, lr=0.5, l2=0.005, cap=8000):
    """Logistic regression by gradient descent on standardised features. Label = the trade reached its target before its stop.
    Returns {"w", "b", "mu", "sd", "names", "base", "n_train"}."""
    rows = rows[-cap:] if len(rows) > cap else rows
    raw, y = [vector(t) for t in rows], [1.0 if t["reason"] == "target" else 0.0 for t in rows]
    n, m = len(raw), len(raw[0])
    mu = [sum(x[j] for x in raw) / n for j in range(m)]
    sd = [math.sqrt(sum((x[j] - mu[j]) ** 2 for x in raw) / n) or 1.0 for j in range(m)]
    X = [[(x[j] - mu[j]) / sd[j] for j in range(m)] for x in raw]
    base = sum(y) / n
    w, b = [0.0] * m, math.log(base / (1 - base)) if 0 < base < 1 else 0.0
    for _ in range(epochs):
        gw, gb = [0.0] * m, 0.0
        for xi, yi in zip(X, y):
            err = _sig(b + sum(a * c for a, c in zip(w, xi))) - yi
            gb += err
            for j in range(m): gw[j] += err * xi[j]
        b -= lr * gb / n
        w = [wj - lr * (g / n + l2 * wj) for wj, g in zip(w, gw)]
    return {"w": w, "b": b, "mu": mu, "sd": sd, "names": feature_names(), "base": base, "n_train": n}

def predict(model, t):
    x = vector(t)
    return _sig(model["b"] + sum(a * (c - u) / s for a, c, u, s in zip(model["w"], x, model["mu"], model["sd"])))

def evaluate(model, rows):
    """Accuracy of the predicted win chance on trades the model never saw: Brier score against always guessing the average,
    and 5 bins of predicted against real share. `reliable` follows brief B12.6."""
    n = len(rows)
    if n == 0: return {"n": 0, "reliable": False, "why": "no test trades", "bins": []}
    p = [predict(model, t) for t in rows]
    y = [1.0 if t["reason"] == "target" else 0.0 for t in rows]
    base = model["base"]
    brier = sum((a - b) ** 2 for a, b in zip(p, y)) / n
    brier0 = sum((base - b) ** 2 for b in y) / n
    order = sorted(range(n), key=lambda i: p[i])
    bins, gap = [], 0.0
    for k in range(5):
        ix = order[k * n // 5:(k + 1) * n // 5]
        if not ix: continue
        pr, ac = sum(p[i] for i in ix) / len(ix), sum(y[i] for i in ix) / len(ix)
        bins.append({"n": len(ix), "pred": pr, "actual": ac})
        if len(ix) >= 30: gap = max(gap, abs(pr - ac))
    why = None
    if n < MODEL_MIN_TEST: why = f"only {n} test trades, {MODEL_MIN_TEST} needed"
    elif gap > MODEL_MAX_GAP: why = f"predicted and real win share differ by {gap * 100:.0f} points in one group"
    elif brier >= brier0: why = "no better than guessing the average"
    return {"n": n, "brier": brier, "brier_base": brier0, "max_gap": gap, "bins": bins, "reliable": why is None, "why": why}

def win_chance(model_info, t):
    """Percent chance (0 to 100) that the signal reaches its target before its stop, or None when the model is not proven accurate."""
    if not model_info or not model_info.get("eval", {}).get("reliable"): return None
    return round(predict(model_info["model"], t) * 100)

# ---------------------------------------------------------------- readiness (brief 11.3)

def readiness(trades, now_ms, start=START_BALANCE):
    """TRAINED or LEARNING for one sub-terminal, counted on STRONG trades only. trades: closed trades with net (float), opened, closed, kind."""
    done = sorted((t for t in trades if t.get("closed") is not None and t.get("kind") == "STRONG"), key=lambda t: t["closed"])
    s = stats([{"net": t["net"], "r": 0.0, "exit_t": t["closed"], "duration_s": 0} for t in done]) if done else None
    first = min((t["opened"] for t in trades if t.get("opened")), default=None)
    days = 0.0 if first is None else (now_ms - first) / 86_400_000
    n = len(done)
    pf = s["pf"] if s else None
    dd = 0.0
    if done:
        peak = cum = 0.0
        for t in done:
            cum += t["net"]; peak = max(peak, cum)
            dd = max(dd, (peak - cum) / (start + peak) * 100)
    checks = [("30 days of live paper trading", days >= 30, f"{days:.1f} days"), ("300 closed STRONG trades", n >= 300, f"{n} trades"),
              ("Profit after all costs", bool(s) and s["net"] > 0, "none yet" if not s else f"{s['net']:+.2f} USDT"),
              ("Profit factor 1.3 or higher", bool(s) and (pf is None and s["net"] > 0 or pf is not None and pf >= 1.3), "none yet" if not s else ("no losing trade" if pf is None else f"{pf:.2f}")),
              ("Maximum drawdown 15% or lower", bool(s) and dd <= 15, "none yet" if not s else f"{dd:.1f}%")]
    return {"status": "TRAINED" if all(c[1] for c in checks) else "LEARNING",
            "checks": [{"name": a, "ok": b, "value": c} for a, b, c in checks]}

# ---------------------------------------------------------------- the whole report of one back test

def coin_groups(volumes):
    """symbol -> 'major' (10 most traded), 'large' (next 20) or 'other', from 24h volume."""
    order = sorted(volumes, key=lambda s: -(volumes[s] or 0))
    return {s: "major" if i < 10 else "large" if i < 30 else "other" for i, s in enumerate(order)}

def report(trades, counts, start_ms, end_ms, coins, with_model=True):
    """Everything the Learning page shows about one back test, as plain numbers. Also returns the model (or None)."""
    from . import mistakes
    c1, c2 = cuts(start_ms, end_ms)
    verdict = decide(trades, c1, c2)
    ev = [t for t in trades if t["score"] >= MIN_SCORE_EVAL]
    strat = []
    for s in STRATS:
        g = [x for x in verdict["groups"] if x["strategy"] == s]
        strat.append({"strategy": s, "all": stats([t for t in trades if t["strategy"] == s]), "groups": len(g),
                      "approved": sum(1 for x in g if x["status"] == "approved")})
    model = None
    if with_model:
        train, valid, test = split([t for t in ev if t["cond"] is not None], c1, c2)
        if len(train) >= 200:
            m = fit(train)
            model = {"model": m, "eval": evaluate(m, test), "eval_valid": evaluate(m, valid)}
    rep = {"start": start_ms, "end": end_ms, "c1": c1, "c2": c2, "coins": coins, "counts": counts, "n_trades": len(trades),
           "overall": stats(trades), "evaluated": stats(ev), "by_strategy": strat, "groups": verdict["groups"], "approved": verdict["approved"],
           "sets": verdict["sets"], "periods": verdict["periods"], "bands": bands(trades), "parts": parts_lift(ev),
           "lessons": mistakes.lessons(ev), "exits": {k: sum(1 for t in trades if t["reason"] == k) for k in ("target", "stop", "time", "liquidation")},
           "model": None if model is None else {"eval": model["eval"], "eval_valid": model["eval_valid"], "n_train": model["model"]["n_train"],
                                                "weights": dict(zip(model["model"]["names"], [round(x, 3) for x in model["model"]["w"]]))},
           "by_coin": sorted(({"symbol": s, **stats(v)} for s, v in by(trades, lambda t: t["symbol"]).items()), key=lambda x: -x["net"])}
    return rep, model
