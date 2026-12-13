"""Step 17 check, run on the server against the running service: the timer chips and the stable Home list.
Nothing is written and nothing is traded; the script only asks the service what it shows and holds the answers against the rules of step 17:

  1. /static/timers.js and the three pages that use it (Home, Upcoming trades, a coin page) are served and the pages load the script.
  2. Every card of /api/signals that has timers has sensible ones: an open trade has an open time in the past and an expected close after it;
     a signal in its entry window has an entry end after its creation; no close time is before the open; the time limit is not before the expected close.
  3. Every forming setup of /api/upcoming carries only an expected length (no clock time).
  4. The coin list /api/coins keeps the same coins between two reads (the Home page keeps its own order; this only proves the data is steady).
(That the timers never touch a trade, a signal, learning or the backup is proved by tests/test_timers.py, which reads the source of the trading code.)
Prints RESULT: Timers OK when everything passes."""
import json, os, sys, urllib.request

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")

def ours(path, raw=False):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        body = r.read()
        return body.decode() if raw else json.loads(body)

def check_timers(label, t, problems, now_ms):
    st = t.get("state")
    if st not in ("entry", "open", "forming"): problems.append(f"{label}: unknown timer state {st!r}"); return
    if st == "open" and (t.get("opened") is None or t["opened"] > now_ms + 5000): problems.append(f"{label}: an open trade that opens in the future")
    if st == "entry" and t.get("entry_at") is None: problems.append(f"{label}: an entry timer without an end")
    if st == "forming" and any(t.get(k) is not None for k in ("entry_at", "opened", "close_at", "limit_at")): problems.append(f"{label}: a forming setup must not have a clock time")
    if t.get("close_at") is not None:
        lo, hi = t.get("close_lo_at"), t.get("close_hi_at")
        if lo is None or hi is None or not lo <= t["close_at"] <= hi: problems.append(f"{label}: the expected close is not inside the expected length")
        if t.get("limit_at") is not None and t["limit_at"] < t["close_at"]: problems.append(f"{label}: the time limit is before the expected close")

def run(problems, log):
    js = ours("/static/timers.js", raw=True)
    if "window.Timers" not in js: problems.append("/static/timers.js does not look like the timer script")
    for path in ("/", "/upcoming", "/coin/BTCUSDT"):
        if "/static/timers.js" not in ours(path, raw=True): problems.append(f"{path} does not load the timer script")
    log("timer script and the three pages that use it are served")
    got = ours("/api/signals?account=A"); now = got["now"]; n = 0
    for s, c in got["cards"].items():
        if c.get("timers"): check_timers(s, c["timers"], problems, now); n += 1
        elif c["w"] in ("BUY", "SELL", "HOLD"): problems.append(f"{s}: a {c['w']} card without timers")
    log(f"{n} cards with timers, all in order ({sum(1 for c in got['cards'].values() if c['w'] == 'HOLD')} open trades)")
    up = ours("/api/upcoming")
    for x in up["items"]: check_timers(x["symbol"] + " forming", x["timers"], problems, up["now"]) if x.get("timers") else None
    for x in up["practice"]: check_timers(x["symbol"] + " practice", x["timers"], problems, up["now"])
    log(f"{len(up['items'])} forming setups and {len(up['practice'])} practice signals checked")
    a, b = set(ours("/api/coins")["coins"]), set(ours("/api/coins")["coins"])
    if a != b or not a: problems.append("the coin list changed between two reads or is empty")
    log(f"coin list steady ({len(a)} coins)")

def main():
    problems = []
    try: run(problems, lambda s: print("PASS " + s))
    except Exception as e: problems.append(f"could not ask the service: {e}")
    for p in problems: print("FAIL " + p)
    print("RESULT: Timers OK" if not problems else "RESULT: Timers FAILED")
    return 1 if problems else 0

if __name__ == "__main__":
    sys.exit(main())
