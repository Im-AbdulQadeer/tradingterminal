"""Step 17: the data behind the entry and expected-close timer chips (trade rows, coin page, terminal and public viewer view).

Only DISPLAY data is made here. Nothing in this file opens, changes or closes a trade or a signal, nothing is saved, nothing is learned from it,
and the trading code never reads it back. It only turns facts that already exist (when a signal was made and when its entry window ends,
when a trade opened, the expected trade length of similar past trades) into the clock times the screens count down to.

Every time is a PREDICTION from the predicted trade length (a range: the middle half of how long similar trades lasted), not a promise:
  entry_at     end of the entry window of an active signal (the last moment to enter); None for an open trade and for a forming setup
  opened       when the trade opened; None until then
  close_at     the middle trade of the expected length (the middle of the range when no median is known), counted from the open (or, for a signal not yet traded, from the moment it was made)
  close_lo_at / close_hi_at   both ends of the expected length
  limit_at     the longest time the trade may stay open (the existing time limit): after it the trade is closed by the engine
A forming setup has no clock time yet (nobody knows when it will trigger), so it only carries the expected length."""
from .signals import human_range

STATES = ("entry", "open", "forming")


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def length_of(lo, hi):
    """(lo, hi) in seconds when both are real numbers with 0 < lo <= hi, else (None, None)."""
    return (lo, hi) if _num(lo) and _num(hi) and 0 < lo <= hi else (None, None)


def close_times(base_ms, lo, hi, max_hold_ms, mid=None):
    """The predicted close clock times counted from base_ms (all None when there is no base or no expected length).
    mid (step 19): the middle trade (median) of the real lengths, used for the expected close when it lies inside the range;
    without it the expected close is the middle of the range, as before."""
    lo, hi = length_of(lo, hi)
    out = {"close_at": None, "close_lo_at": None, "close_hi_at": None, "limit_at": None, "len_lo": lo, "len_hi": hi,
           "len_text": None if lo is None else human_range(lo, hi)}
    if not _num(base_ms):
        return out
    if lo is not None:
        centre = mid if _num(mid) and lo <= mid <= hi else (lo + hi) / 2
        out.update(close_at=base_ms + int(round(centre * 1000)), close_lo_at=base_ms + int(round(lo * 1000)),
                   close_hi_at=base_ms + int(round(hi * 1000)))
    if _num(max_hold_ms) and max_hold_ms > 0:
        out["limit_at"] = base_ms + int(max_hold_ms)
    return out


def for_trade(t):
    """Timers of an open paper trade (a dict as the broker keeps it): opened, expected_lo, expected_hi, max_hold_ms."""
    opened = t.get("opened")
    return {"state": "open", "estimate": True, "entry_at": None, "opened": opened,
            **close_times(opened, t.get("expected_lo"), t.get("expected_hi"), t.get("max_hold_ms"), t.get("expected_mid"))}


def for_signal(g):
    """Timers of an active signal that no trade was opened from (for this account): the entry window is counting down.
    The expected close counts from the moment the signal was made, because the paper trade opens at the signal."""
    ex = g.get("expected") or {}
    return {"state": "entry", "estimate": True, "entry_at": g.get("expires"), "opened": None,
            **close_times(g.get("created"), ex.get("lo"), ex.get("hi"), g.get("max_hold_ms"), ex.get("mid"))}


def for_forming(expected):
    """A forming setup has not triggered, so there is no clock time: only the expected length once it does."""
    ex = expected or {}
    return {"state": "forming", "estimate": True, "entry_at": None, "opened": None, **close_times(None, ex.get("lo"), ex.get("hi"), None)}
