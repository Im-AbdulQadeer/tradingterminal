"""Scheduled US news (brief 7.5, 10): Federal Reserve decisions, the US jobs report, and any dates the owner adds.
Safety rule (7.5): no new trade within 15 minutes before a major scheduled release (and 3 minutes after it, while price jumps).

Sources, all free and published by the institutions themselves:
  * FOMC rate decisions: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm (decision = last day of the meeting, 14:00 New York time).
    Dates below were read from that page for 2026 and 2027. Each meeting date stays tentative until the previous meeting confirms it.
  * US jobs report ("Employment Situation"): the Bureau of Labor Statistics normally publishes it on the first Friday of the month at 08:30
    New York time. BLS blocks automatic downloads, so this is only a RULE OF THUMB and is labelled "estimate" on screen.
  * US inflation (CPI) and anything else: BLS does not allow automatic reading either, so CPI dates are NOT built in.
    Add them in data/events.json, for example [{"name": "US CPI inflation", "time": "2027-01-13T13:30:00Z"}] (UTC), copied from
    https://www.bls.gov/schedule/news_release/cpi.htm . Nothing is invented: what is not in the file is not checked.
All times are UTC milliseconds inside this file."""
import datetime as dt, json, os

BEFORE_MS = 15 * 60_000     # block this long before a release (brief 7.5)
AFTER_MS = 3 * 60_000       # and this long after it

FOMC = {  # decision day (the last day of each meeting), from federalreserve.gov
    2026: ["01-28", "03-18", "04-29", "06-17", "07-29", "09-16", "10-28", "12-09"],
    2027: ["01-27", "03-17", "04-28", "06-09", "07-28", "09-15", "11-17"],
}

def _nth_weekday(year, month, weekday, n):
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
    return d

def ny_offset_hours(year, month, day):
    """New York is UTC-4 from the second Sunday of March to the first Sunday of November, otherwise UTC-5.
    (Changes happen at 02:00 local, so a release at 08:30 or 14:00 is never on the edge.)"""
    day0 = dt.date(year, month, day)
    start, end = _nth_weekday(year, 3, 6, 2), _nth_weekday(year, 11, 6, 1)
    return -4 if start <= day0 < end else -5

def ny_to_ms(year, month, day, hour, minute):
    off = ny_offset_hours(year, month, day)
    t = dt.datetime(year, month, day, hour, minute, tzinfo=dt.timezone.utc) - dt.timedelta(hours=off)
    return int(t.timestamp() * 1000)

def builtin(years):
    out = []
    for y in years:
        for md in FOMC.get(y, []):
            m, d = map(int, md.split("-"))
            out.append({"name": "US Federal Reserve rate decision", "t": ny_to_ms(y, m, d, 14, 0), "estimate": False,
                        "source": "federalreserve.gov"})
        for m in range(1, 13):
            d = _nth_weekday(y, m, 4, 1)
            out.append({"name": "US jobs report (usual first-Friday date)", "t": ny_to_ms(y, m, d.day, 8, 30), "estimate": True,
                        "source": "bls.gov, date is an estimate"})
    return out

def from_file(path="data/events.json"):
    """Owner's own dates. A bad entry is skipped, never guessed."""
    try:
        with open(path) as f: rows = json.load(f)
    except (FileNotFoundError, ValueError):
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        try:
            t = dt.datetime.fromisoformat(str(r["time"]).replace("Z", "+00:00"))
            if t.tzinfo is None: t = t.replace(tzinfo=dt.timezone.utc)
            out.append({"name": str(r["name"])[:80], "t": int(t.timestamp() * 1000), "estimate": False, "source": "data/events.json"})
        except (KeyError, ValueError, TypeError):
            continue
    return out

def all_events(now_ms, path="data/events.json"):
    year = dt.datetime.fromtimestamp(now_ms / 1000, dt.timezone.utc).year
    return sorted(builtin([year - 1, year, year + 1]) + from_file(path), key=lambda e: e["t"])

def upcoming(now_ms, count=5, path="data/events.json"):
    return [e for e in all_events(now_ms, path) if e["t"] >= now_ms - AFTER_MS][:count]

def blocking(now_ms, path="data/events.json"):
    """The release that blocks new trades right now (15 minutes before to 3 minutes after), or None."""
    for e in all_events(now_ms, path):
        if e["t"] - BEFORE_MS <= now_ms <= e["t"] + AFTER_MS: return e
    return None
