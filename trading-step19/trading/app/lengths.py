"""Step 19: the predicted trade length, worked out from how long REAL closed trades lasted. Pure functions, no network, nothing saved.

Why: the old prediction (signals.expected_length) learned from the shadow trades (simulated, forgotten after 14 days, followed with
plain price touches only), while a real trade can also end by the time limit, an opposite signal, a broken setup or bad news. Real
trades therefore lasted a different time than the prediction said, and only about 9% finished inside the predicted range.

Now, for a strategy and chart (for example S3 on the 5 minute chart), the range is taken from the real lengths of the closed trades
of that strategy and chart, both accounts together:

  lo   the length that 1 trade in 10 was shorter than   (10th percentile)
  hi   the length that 1 trade in 10 was longer than    (90th percentile)  -> about 8 of 10 trades end inside the range
  mid  the middle trade (median): the expected close clock time counts from this one, so it is not pulled up by a few very long trades

Fewer than MIN_TRADES real trades of that strategy and chart: all real trades of the same chart. Fewer than that too: the caller keeps
the older estimate. Trades closed by a balance reset are left out (a reset is not a natural end). Every number comes from the trades
themselves, nothing is invented.

This is DISPLAY data only (the expected length on the cards, the chips, the trade rows). The longest time a trade may stay open
(the time limit) is not worked out here and does not change."""
import bisect, math
from .signals import human_range

MIN_TRADES = 10
LOW_Q, HIGH_Q = 0.10, 0.90
SPREAD = (0.8, 1.25)             # when all trades lasted exactly the same time, the range is this share of that time on both sides


def quantile(values, q):
    """q (0 to 1) of an ascending list, linear between neighbours. None for an empty list."""
    if not values: return None
    pos = (len(values) - 1) * q
    lo = int(math.floor(pos)); hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def finished(t):
    """(strategy, chart, opened ms, closed ms, seconds) of a closed trade that ended naturally and has a strategy and a chart, else None."""
    try:
        if t.get("closed") is None or t.get("net") is None or t.get("reason") == "reset": return None
        strategy, tf, opened, closed = t.get("strategy"), t.get("tf"), t["opened"], t["closed"]
        if not strategy or not tf or closed < opened: return None
        return strategy, tf, opened, closed, (closed - opened) / 1000
    except (KeyError, TypeError): return None


def index(trades):
    """Real lengths grouped by (strategy, chart) and by chart: {"key": {(s, tf): [secs...]}, "tf": {tf: [secs...]}}, each list ascending."""
    key, tf = {}, {}
    for t in trades:
        f = finished(t)
        if f is None: continue
        key.setdefault((f[0], f[1]), []).append(f[4]); tf.setdefault(f[1], []).append(f[4])
    for d in (key, tf):
        for v in d.values(): v.sort()
    return {"key": key, "tf": tf}


def make(secs, source):
    """The range of an ascending list of lengths: {lo, hi, mid, n, source} (whole seconds, 1 <= lo <= mid <= hi)."""
    lo, hi, mid = quantile(secs, LOW_Q), quantile(secs, HIGH_Q), quantile(secs, 0.5)
    lo, hi = max(1, int(math.floor(lo))), int(math.ceil(hi))
    if hi <= lo:                                       # every trade lasted the same time: a small range around it
        lo, hi = max(1, int(math.floor(mid * SPREAD[0]))), max(lo + 1, int(math.ceil(mid * SPREAD[1])))
    return {"lo": lo, "hi": hi, "mid": min(max(int(round(mid)), lo), hi), "n": len(secs), "source": source}


def expected(idx, strategy, tf):
    """The predicted length from real closed trades (see the top of this file), or None when there are too few of them."""
    rows = idx["key"].get((strategy, tf), [])
    if len(rows) >= MIN_TRADES: return make(rows, "real closed trades of this strategy and chart")
    rows = idx["tf"].get(tf, [])
    if len(rows) >= MIN_TRADES: return make(rows, "real closed trades on this chart")
    return None


def fit(ex, limit_s):
    """The same range, never longer than the time limit of the trade (it cannot be expected to end after the engine closes it)."""
    if not ex or not limit_s or limit_s <= 0: return ex
    hi = min(ex["hi"], int(limit_s)); lo = min(ex["lo"], hi)
    return dict(ex, lo=lo, hi=hi, mid=min(max(ex.get("mid", (lo + hi) // 2), lo), hi))


# ---------------------------------------------------------------- proof: how often is the prediction right?

def _inside(secs, lo, hi): return lo <= secs <= hi


def walk_forward(trades):
    """Honest check of the model: every real trade is predicted ONLY from the real trades that had already closed when it opened
    (what the platform knew then), and the real length is held against that range. Trades with too few earlier trades are not counted.
    Returns {checked, inside, pct}."""
    rows = sorted((f for f in map(finished, trades) if f is not None), key=lambda f: f[3])
    by_key, by_tf = {}, {}
    for s, tf, _, closed, secs in rows:
        by_key.setdefault((s, tf), []).append((closed, secs)); by_tf.setdefault(tf, []).append((closed, secs))
    closes = {k: [c for c, _ in v] for k, v in by_key.items()}
    closes_tf = {k: [c for c, _ in v] for k, v in by_tf.items()}
    checked = inside = 0
    for s, tf, opened, _, secs in rows:
        known = [x for _, x in by_key[(s, tf)][:bisect.bisect_left(closes[(s, tf)], opened)]]
        if len(known) < MIN_TRADES:
            known = [x for _, x in by_tf[tf][:bisect.bisect_left(closes_tf[tf], opened)]]
        if len(known) < MIN_TRADES: continue
        r = make(sorted(known), "walk forward")
        checked += 1; inside += _inside(secs, r["lo"], r["hi"])
    return {"checked": checked, "inside": inside, "pct": inside / checked * 100 if checked else None}


def stored(trades):
    """How the ranges that were saved with the trades when they opened (the older estimate) did: {checked, inside, pct}."""
    checked = inside = 0
    for t in trades:
        f = finished(t)
        lo, hi = t.get("expected_lo"), t.get("expected_hi")
        if f is None or not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)): continue
        checked += 1; inside += _inside(f[4], lo, hi)
    return {"checked": checked, "inside": inside, "pct": inside / checked * 100 if checked else None}


def report(trades):
    """Everything the check needs: the range per strategy and chart now, and how well the old and the new model fit the real trades."""
    trades = list(trades)
    idx = index(trades)
    groups = []
    for (s, tf), secs in sorted(idx["key"].items()):
        ex = make(secs, "real") if len(secs) >= MIN_TRADES else None
        groups.append({"strategy": s, "tf": tf, "n": len(secs), "lo": ex and ex["lo"], "hi": ex and ex["hi"], "mid": ex and ex["mid"],
                       "text": ex and human_range(ex["lo"], ex["hi"]), "enough": ex is not None})
    return {"closed": sum(len(v) for v in idx["tf"].values()), "low_q": LOW_Q, "high_q": HIGH_Q, "min_trades": MIN_TRADES,
            "walk_forward": walk_forward(trades), "stored": stored(trades), "groups": groups}
