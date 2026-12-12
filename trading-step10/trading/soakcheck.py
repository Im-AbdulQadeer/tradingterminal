"""Step 10: the report of the 7 day run. Reads data/ops.db (written every minute by the service) and data/watch.log, and says in plain lines
whether the platform ran well: continuity, restarts, crashes, memory / open file / task growth, stuck event loop, price delay, disk, trades, errors.

  bash soak.sh            (same thing, also saved to soak_result.txt)
  .venv/bin/python soakcheck.py --hours 24     (only the last 24 hours)

Last line: RESULT: Soak OK (7 days or more, nothing wrong) | Soak RUNNING (nothing wrong yet, less than 7 days) | Soak WARN | Soak FAIL | Soak WAIT (less than 1 hour of data).
Exit code 1 only for FAIL. Nothing here is a trading result: it is about the health of the service.
"""
import calendar, os, re, sqlite3, sys, time
from app import ops

NEED_HOURS = 168                    # 7 days
WARMUP_S = 3 * 3600                 # caches fill in the first hours: not counted as a leak
GAP_MS = 150_000                    # samples are 60 s apart: more than 150 s without one = the service was down or frozen
PKT_MS = 5 * 3_600_000
BENIGN = re.compile(r"reconnect|backfill|open interest|funding|coin list refresh|timed out|timeout|news|connection|ssl|temporar|rate limit", re.I)

def pkt(ms): return time.strftime("%Y-%m-%d %H:%M", time.gmtime((ms + PKT_MS) / 1000))

def slope_per_day(points):
    """Least squares slope of [(day, value)], value units per day (0 when there is nothing to fit)."""
    n = len(points)
    if n < 2: return 0.0
    mx, my = sum(x for x, _ in points) / n, sum(y for _, y in points) / n
    den = sum((x - mx) ** 2 for x, _ in points)
    return 0.0 if den == 0 else sum((x - mx) * (y - my) for x, y in points) / den

def hourly(points):
    """One median value per hour, so that one spike cannot decide the slope."""
    buckets = {}
    for x, y in points: buckets.setdefault(int(x * 24), []).append(y)
    out = []
    for h, ys in sorted(buckets.items()):
        ys.sort(); out.append(((h + 0.5) / 24, ys[len(ys) // 2]))
    return out

def trend(samples, key, warn, fail, min_growth):
    """(slope per day, growth over the window, hours) for the longest-running process, after the warm-up; None if the data is too short."""
    by_pid = {}
    for s in samples:
        if s.get(key) is not None and s.get("up", 0) >= WARMUP_S: by_pid.setdefault(s.get("pid"), []).append(s)
    if not by_pid: return None
    rows = max(by_pid.values(), key=len)
    hours = (rows[-1]["t"] - rows[0]["t"]) / 3_600_000
    if hours < 6: return None
    pts = hourly([(r["t"] / 86_400_000, r[key]) for r in rows])
    sl = slope_per_day(pts)
    growth = sl * hours / 24
    level = "PASS"
    if sl > fail and growth >= min_growth: level = "FAIL" if hours >= 12 else "WARN"
    elif sl > warn and growth >= min_growth: level = "WARN"
    return level, sl, growth, hours

def percentile(values, p):
    v = sorted(values)
    return v[min(len(v) - 1, int(len(v) * p))] if v else 0

def parse_watch(lines):
    out = []
    for line in lines:
        m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (.*)", line)
        if m: out.append((calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%SZ")) * 1000, m.group(2)))
    return out

def analyse(data, now_ms, watch=(), need_hours=NEED_HOURS):
    """data = ops.read_db(...) result. Returns (lines, verdict); lines = [(PASS|WARN|FAIL|INFO, text)]."""
    L = []
    add = lambda level, text: L.append((level, text))
    samples = data["samples"]
    if not samples:
        return [("INFO", "no samples yet: the service writes one a minute; run it for at least an hour")], "WAIT"
    first, last = samples[0]["t"], samples[-1]["t"]
    hours = (last - first) / 3_600_000
    add("INFO", f"{len(samples)} samples from {pkt(first)} to {pkt(last)} Pakistan time = {hours:.1f} hours ({hours / 24:.1f} days) of {need_hours} needed")
    if now_ms - last > 180_000:
        add("FAIL", f"the newest sample is {(now_ms - last) / 60000:.0f} minutes old: the service is not running or its monitor died (journalctl -u trading -n 50)")
    if hours < 1:
        return L + [("INFO", "less than 1 hour of data: wait and run this again")], "WAIT"

    # --- continuity
    gaps = [(a["t"], b["t"] - a["t"]) for a, b in zip(samples, samples[1:]) if b["t"] - a["t"] > GAP_MS]
    down = sum(g - 60_000 for _, g in gaps)
    span = max(1, last - first)
    pct = 100 * (1 - down / span)
    level = "PASS" if pct >= 99.5 else ("WARN" if pct >= 98 else "FAIL")
    add(level, f"running time: {pct:.2f}% of the minutes have a sample; {len(gaps)} gap(s) totalling {down / 60000:.0f} minutes"
               + (f", longest {max(g for _, g in gaps) / 60000:.0f} min at {pkt(max(gaps, key=lambda x: x[1])[0])}" if gaps else ""))

    # --- starts
    boots = [b for b in data["boots"] if b["t"] >= first - 60_000]
    unclean = [b for b in boots if b["clean"] == 0]
    level = "FAIL" if len(unclean) >= 3 else ("WARN" if unclean else "PASS")
    add(level, f"starts of the service: {len(boots)}, of them {len(unclean)} after an unclean stop (crash, kill, memory limit, power cut)"
               + "".join(f"\n      {pkt(b['t'])}: was down about {round((b['down_ms'] or 0) / 60000, 1)} min" for b in unclean[-5:]))

    # --- background loops that died
    crashes = data["crashes"]
    if crashes:
        names = {}
        for c in crashes: names.setdefault(c["task"], []).append(c)
        worst = max(len(v) for v in names.values())
        add("FAIL" if worst >= 3 or len(crashes) >= 5 else "WARN",
            f"{len(crashes)} background loop(s) died and were started again by the supervisor: "
            + "; ".join(f"{k} x{len(v)} (last {pkt(v[-1]['t'])}: {v[-1]['error'][:90]})" for k, v in names.items()))
    else:
        add("PASS", "no background loop died")

    # --- watchdog
    restarts = [(t, text) for t, text in watch if t >= first - 60_000 and text.startswith("RESTART")]
    if restarts:
        add("FAIL" if len(restarts) >= 3 else "WARN", f"the watchdog restarted the service {len(restarts)} time(s): " + "; ".join(f"{pkt(t)} {x[9:]}" for t, x in restarts[-4:]))
    else:
        add("PASS", "the watchdog never had to restart the service")

    # --- growth (leaks)
    for key, label, unit, warn, fail, grow in (("rss", "memory", "MB", 15, 40, 15), ("fds", "open files", "", 5, 20, 5),
                                               ("tasks", "async tasks", "", 5, 20, 5), ("threads", "threads", "", 2, 10, 3)):
        t = trend(samples, key, warn, fail, grow)
        vals = [s[key] for s in samples if s.get(key) is not None]
        if not vals: add("INFO", f"{label}: not measured"); continue
        top = f"now {vals[-1]}{unit}, highest {max(vals)}{unit}"
        if t is None: add("INFO", f"{label}: {top}; too little data after the {WARMUP_S // 3600} hour warm-up to judge a leak (needs 6 hours)")
        else: add(t[0], f"{label}: {top}; trend {t[1]:+.1f}{unit} a day ({t[2]:+.1f}{unit} over {t[3]:.0f} hours after warm-up)")
    top_rss = max((s["rss"] for s in samples if s.get("rss") is not None), default=0)
    if top_rss > 600: add("FAIL", f"memory reached {top_rss} MB; systemd stops the service at 700 MB")
    elif top_rss > 500: add("WARN", f"memory reached {top_rss} MB; systemd stops the service at 700 MB")

    # --- stuck event loop
    lags = [s["lag_ms"] for s in samples if s.get("lag_ms") is not None]
    if lags:
        slow = sum(1 for x in lags if x > 3000)
        level = "FAIL" if max(lags) > 15_000 else ("WARN" if slow / len(lags) > 0.01 else "PASS")
        add(level, f"event loop delay (worst each minute): 99% under {percentile(lags, 0.99)} ms, worst {max(lags)} ms, {slow} minute(s) over 3 s")

    # --- price feed
    rows = [s["delayed"] for s in samples if s.get("delayed") is not None]
    if rows:
        bad = sum(1 for x in rows if x > 0.2)
        share = 100 * bad / len(rows)
        add("PASS" if share <= 2 else ("WARN" if share <= 10 else "FAIL"),
            f"live prices: in {share:.1f}% of the minutes more than 20% of the coins were delayed (older than 3 s); coins tracked now {samples[-1].get('coins')}")

    # --- disk
    disk = [s for s in samples if s.get("data_mb") is not None]
    if disk:
        pts = hourly([(s["t"] / 86_400_000, s["data_mb"]) for s in disk])
        sl = slope_per_day(pts) if hours >= 6 else 0.0
        free = samples[-1].get("free_mb")
        days_left = None if (free is None or sl <= 0.01) else free / sl
        txt = f"disk: data folder {disk[-1]['data_mb']:.0f} MB, grows {sl:+.1f} MB a day, free space {free} MB" + (f", full in about {days_left:.0f} days" if days_left else "")
        add("FAIL" if (free is not None and free < 1000) or (days_left and days_left < 14) else ("WARN" if days_left and days_left < 60 else "PASS"), txt)

    # --- trades
    a, b = [s.get("opened_a") for s in samples], [s.get("opened_b") for s in samples]
    if a[-1] is not None:
        win = [s for s in samples if s["t"] >= last - 86_400_000] or samples
        da, db_ = a[-1] - (win[0].get("opened_a") or 0), (b[-1] or 0) - (win[0].get("opened_b") or 0)
        span_h = (last - win[0]["t"]) / 3_600_000
        add("INFO", f"trades opened in the last {span_h:.0f} hours: Account A {da} (target 30 a day), Account B {db_}; open now A {samples[-1].get('open_a')}, B {samples[-1].get('open_b')}")
        if span_h >= 23 and da == 0 and (samples[-1].get("coins") or 0) > 0:
            add("WARN", "Account A opened no trade in 24 hours although prices were flowing: look at the Research live page and the engine's skip reasons")

    # --- memory-held lists (bounded by pruning; shown so growth is visible)
    sizes = [(k, samples[-1].get(k)) for k in ("book_signals", "shadows", "trades_mem", "events") if samples[-1].get(k) is not None]
    if sizes: add("INFO", "kept in memory: " + ", ".join(f"{k} {v}" for k, v in sizes))

    # --- errors
    days = max(hours / 24, 1 / 24)
    errs = data["errors"]
    reconnects = sum(e["n"] for e in errs if "reconnect" in e["sig"])
    if reconnects:
        per_day = reconnects / days
        add("PASS" if per_day <= 100 else "WARN", f"stream reconnects: {reconnects} ({per_day:.1f} a day; a few a day are normal, Binance ends every connection after 24 hours)")
    errors_lvl = [e for e in errs if e["level"] in ("ERROR", "CRITICAL")]
    odd = [e for e in errs if e["level"] == "WARNING" and not BENIGN.search(e["sig"])]
    noise = sum(e["n"] for e in errs if e["level"] == "WARNING" and BENIGN.search(e["sig"]) and "reconnect" not in e["sig"])
    if noise: add("INFO", f"{noise} warning(s) of the expected network kind (a request to Binance or a news site failed and was tried again)")
    if errors_lvl:
        add("WARN", f"{len(errors_lvl)} kind(s) of ERROR logged, {sum(e['n'] for e in errors_lvl)} times in total (details below)")
        for e in errors_lvl[:8]: add("INFO", f"   ERROR x{e['n']} (first {pkt(e['first'])}, last {pkt(e['last'])}): {e['sig'][6:120]}\n      {e['sample'].splitlines()[0][:160]}")
    else:
        add("PASS", "no ERROR line was logged")
    if odd:
        add("WARN" if any(e["n"] >= 20 for e in odd) else "INFO", f"{len(odd)} kind(s) of unusual WARNING (not plain network trouble)")
        for e in odd[:8]: add("INFO", f"   WARNING x{e['n']} (first {pkt(e['first'])}, last {pkt(e['last'])}): {e['sig'][8:130]}")

    bad_level = [lv for lv, _ in L if lv == "FAIL"]
    warn_level = [lv for lv, _ in L if lv == "WARN"]
    if bad_level: verdict = "FAIL"
    elif warn_level: verdict = "WARN"
    elif hours >= need_hours: verdict = "OK"
    else: verdict = "RUNNING"
    return L, verdict

def load(path="data/ops.db", since=0):
    if not os.path.exists(path): return {"samples": [], "errors": [], "crashes": [], "boots": []}
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    try: return ops.read_db(db, since)
    finally: db.close()

def watch_lines(path="data/watch.log"):
    try:
        with open(path) as f: return parse_watch(f.read().splitlines())
    except OSError:
        return []

def main(argv=None, now_ms=None, path="data/ops.db", watch_path="data/watch.log", out=print):
    argv = sys.argv[1:] if argv is None else argv
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    hours = None
    if "--hours" in argv:
        try: hours = float(argv[argv.index("--hours") + 1])
        except (IndexError, ValueError): out("usage: soakcheck.py [--hours N]"); return 2
    since = int(now_ms - hours * 3_600_000) if hours else 0
    lines, verdict = analyse(load(path, since), now_ms, watch_lines(watch_path))
    for level, text in lines: out(f"{level} {text}")
    tail = {"OK": "Soak OK (7 days or more and nothing wrong)", "RUNNING": "Soak RUNNING (nothing wrong so far; keep it running to 7 days)",
            "WARN": "Soak WARN (it runs, but read the WARN lines above)", "FAIL": "Soak FAIL (read the FAIL lines above)", "WAIT": "Soak WAIT (not enough data yet)"}[verdict]
    out(f"RESULT: {tail}")
    return 1 if verdict == "FAIL" else 0

if __name__ == "__main__":
    sys.exit(main())
