"""Step 19: the history of one coin, grouped by strategy. Pure functions, no network, nothing saved.

The input is the finished trades of one account on one coin, as the trade log makes them (tradelog.closed_rows: the same rows the
History page shows). Every number is worked out from those rows:

  trades    how many finished trades
  won       net result above zero       lost   net result below zero      flat   exactly zero
  profit    the sum of the winning trades (USDT)      loss   the sum of the losing trades (USDT, a negative number)
  net       profit + loss, the total profit and loss of the strategy on this coin
  best      the trade with the highest net result      worst   the trade with the lowest net result

Trades that carry no strategy (very old ones) are kept together under "n/a" so the totals still add up to the whole history of the coin.
Nothing here is typed in by hand and nothing is estimated."""
import math

NAMES = {"S1": "Trend pullback", "S2": "Breakout retest", "S3": "Range bounce", "S4": "Sweep and shift", "S5": "Unicorn",
         "S6": "Flag continuation", "S7": "Reversal at a big level", "S8": "VWAP momentum scalp"}
NONE = "n/a"


def _one(r):
    """The few facts of a single trade that the best / worst lines show."""
    return {"id": r["id"], "net": r["net"], "side": r["side"], "closed": r["closed"], "reason": r["reason_text"], "tf": r.get("tf")}


def group(rows):
    """Numbers of a list of rows (any order)."""
    n = len(rows)
    if n == 0:
        return {"trades": 0, "won": 0, "lost": 0, "flat": 0, "win_rate": None, "profit": 0.0, "loss": 0.0, "net": 0.0, "best": None, "worst": None}
    won, lost = [r for r in rows if r["net"] > 0], [r for r in rows if r["net"] < 0]
    profit, loss = math.fsum(r["net"] for r in won), math.fsum(r["net"] for r in lost)
    best = max(rows, key=lambda r: (r["net"], r["closed"], r["id"]))
    worst = min(rows, key=lambda r: (r["net"], -r["closed"], -r["id"]))
    return {"trades": n, "won": len(won), "lost": len(lost), "flat": n - len(won) - len(lost), "win_rate": len(won) / n,
            "profit": round(profit, 8), "loss": round(loss, 8), "net": round(profit + loss, 8), "best": _one(best), "worst": _one(worst)}


def order(s):
    """S1, S2 ... S8 in number order, any other id after them, no strategy last."""
    if s == NONE: return (2, 0, s)
    digits = "".join(c for c in s if c.isdigit())
    return (0, int(digits), s) if s.startswith("S") and digits else (1, 0, s)


def by_strategy(symbol, account, rows):
    """{symbol, account, total, strategies: [{strategy, name, ...group}]} for the rows of one coin (rows of other coins are ignored)."""
    rows = [r for r in rows if r["symbol"] == symbol]
    groups = {}
    for r in rows: groups.setdefault(r.get("strategy") or NONE, []).append(r)
    out = [{"strategy": s, "name": NAMES.get(s, "Older trades without a strategy" if s == NONE else s), **group(v)}
           for s, v in sorted(groups.items(), key=lambda kv: order(kv[0]))]
    return {"symbol": symbol, "account": account, "total": group(rows), "strategies": out}
