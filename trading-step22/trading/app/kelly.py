"""Step 20, part 5: the Kelly check. A check only, never a sizing rule.

On every signal, the Kelly fraction f = W - (1-W)/R is worked out, where W is the strategy's win rate from its real
closed trades and R is its average win divided by its average loss. If f is zero or below, the signal can never be
STRONG: a strategy that loses money on its own history does not get the strongest trades. The check never raises the
trade size; the size stays what it was. The Kelly value is shown on the signal, so the owner can see it.

With no closed trades yet there is nothing to judge, so the check passes (f is None). With no losing trade at all,
R is unbounded and f is the win rate itself. With no winning trade at all, R is zero and f is -1: the strategy has
only ever lost, so it can never be STRONG (step 21 fix: this case used to crash evaluate with a division by zero).
"""

def stats(trades):
    """{n, wins, win_rate, avg_win, avg_loss, r, f} for one strategy's real closed trades, or None when the strategy
    has no closed trade yet. `trades` are broker trades (net as a number or a Decimal)."""
    done = [t for t in trades if t.get("closed") is not None and t.get("net") is not None]
    if not done: return None
    wins = [float(t["net"]) for t in done if float(t["net"]) > 0]
    losses = [-float(t["net"]) for t in done if float(t["net"]) < 0]
    w = len(wins) / len(done)
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    r = avg_win / avg_loss if avg_loss > 0 else None
    f = w if r is None else (-1.0 if r == 0 else w - (1 - w) / r)   # no wins yet: R is 0, never divide by it
    return {"n": len(done), "wins": len(wins), "win_rate": w, "avg_win": avg_win, "avg_loss": avg_loss, "r": r, "f": f}


def passes(kelly):
    """True when the Kelly check does not block a STRONG signal: no history yet, or a positive fraction."""
    return kelly is None or kelly["f"] > 0
