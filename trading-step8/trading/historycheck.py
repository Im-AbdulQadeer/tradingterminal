"""Step 8 check, run on the server against the running service: History, Reports, Knowledge and the learning files.
No orders, no keys, no Binance request: it only reads what the service already holds and re-does the money maths.

  1. Pages /history /reports /knowledge answer.
  2. For both sub-terminals: the profit and the fees of every finished trade are recomputed from its entry, exit, quantity and funding
     (net = (exit - entry) x quantity - (entry + exit) x quantity x 0.05% - funding, mirrored for a short; a liquidation loses the margin
     and pays the entry fee only) and must equal the saved numbers; the summary net equals the sum of the rows; the CSV file has one line per trade.
  3. The live daily report of each sub-terminal has the same number of trades as the History page for today.
  4. Knowledge: all sources and rules are listed, every rule has automated tests, S8 is not shown as back tested.
  5. Learning: /api/learning/changes answers and the export file has one line per rule group.
  6. Backup: tells whether today's backup exists (it is made after 00:10 Pakistan time, 2 minutes after the service started).
Prints RESULT: History OK when everything passes."""
import csv, io, json, os, sys, time, urllib.request

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
TAKER = 0.0005
EPS = 1e-6

def ours(path, text=False):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        body = r.read()
    return body.decode() if text else json.loads(body)

def page(path, word):
    with urllib.request.urlopen(BASE + path, timeout=30) as r: return word.encode() in r.read()

def trade_rows(account, problems, log):
    j = ours(f"/api/history?account={account}&limit=500")
    rows = j["rows"]
    bad = 0
    for r in rows:
        d = 1 if r["side"] == "long" else -1
        if r["reason"] == "liquidation": want_fees, want = r["notional"] * TAKER, -r["margin"] - r["notional"] * TAKER
        else:
            want_fees = (r["entry"] + r["exit"]) * r["qty"] * TAKER
            want = d * (r["exit"] - r["entry"]) * r["qty"] - want_fees - r["funding"]
        if abs(want - r["net"]) > 1e-6 * max(1, r["notional"]) or abs(want_fees - r["fees"]) > 1e-6 * max(1, r["notional"]):
            bad += 1
            if bad <= 3: problems.append(f"account {account} trade {r['id']}: net {r['net']:.6f} and fees {r['fees']:.6f}, but entry, exit, quantity and funding give net {want:.6f} and fees {want_fees:.6f}")
    if j["total"] <= 500 and abs(j["summary"]["net"] - sum(r["net"] for r in rows)) > EPS:
        problems.append(f"account {account}: summary net {j['summary']['net']} is not the sum of the rows")
    lines = list(csv.reader(io.StringIO(ours(f"/api/history.csv?account={account}", text=True))))
    if len(lines) != j["total"] + 1: problems.append(f"account {account}: CSV has {len(lines) - 1} trades, History says {j['total']}")
    today = ours(f"/api/history?account={account}&days=1&limit=1")["total"]
    live = ours(f"/api/reports?account={account}&kind=daily")
    if live["live"]["all"]["n"] != today and abs(time.time() % 86400 - 19 * 3600) > 120:      # a trade closing during the check is not a fault
        problems.append(f"account {account}: today's live report counts {live['live']['all']['n']} trades, History counts {today}")
    log(f"history {account}: {j['total']} finished trades, {len(rows)} profits re-calculated from entry, exit and fees, CSV {len(lines) - 1} lines, "
        f"{len(live['list'])} stored daily reports")
    return j["total"]

def run(problems, log):
    for path, word in (("/history", "History"), ("/reports", "Reports"), ("/knowledge", "Knowledge")):
        if not page(path, word): problems.append(f"page {path} looks wrong")
    log("pages /history, /reports and /knowledge answer")
    for account in ("A", "B"): trade_rows(account, problems, log)
    k = ours("/api/knowledge")
    rules = [r for g in k["groups"] for r in g["rules"]]
    if len(k["sources"]) < 10 or len(rules) < 40: problems.append(f"knowledge list is short: {len(k['sources'])} sources, {len(rules)} rules")
    no_tests = [r["id"] for r in rules if r["tests"]["n"] == 0]
    if no_tests: problems.append("rules without automated tests: " + ", ".join(no_tests))
    s8 = next((r for r in rules if r["id"] == "S8"), None)
    if not s8 or s8["back"] is not None: problems.append("S8 must not be shown as back tested")
    log(f"knowledge: {len(k['sources'])} sources, {len(rules)} rules, {k['tests_total']} automated test checks, {k['n_back']} rules with back test numbers, "
        + (f"numbers from version {k['version']['id']}" if k["version"] else "no back test yet"))
    ch = ours("/api/learning/changes")["changes"]
    lines = None
    if ch:
        lines = list(csv.reader(io.StringIO(ours("/api/learning/export.csv", text=True))))
        groups = ours("/api/learning")["report"]["groups"]
        if len(lines) != len(groups) + 1: problems.append(f"rules export has {len(lines) - 1} lines, the report has {len(groups)} groups")
    log(f"learning: {len(ch)} versions listed with their changes" + ("" if lines is None else f", rules export {len(lines) - 1} lines"))
    data = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "backup")
    days = sorted(os.listdir(data)) if os.path.isdir(data) else []
    log("backup: " + (f"{len(days)} day(s) kept, newest {days[-1]}" if days else "none yet (made after 00:10 Pakistan time)"))

def main():
    problems = []
    try: run(problems, lambda s: print("PASS " + s))
    except Exception as err: problems.append(f"{err!r}")
    for p in problems: print("FAIL " + p)
    print("RESULT: History OK" if not problems else "RESULT: History FAILED")
    return 0 if not problems else 1

if __name__ == "__main__":
    sys.exit(main())
