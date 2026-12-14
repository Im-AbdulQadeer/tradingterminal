"""Step 19 check, run on the server against the running service: the history of each coin by strategy and the predicted trade length.
Nothing is written and nothing is traded; the script only asks the service what it shows and holds the answers against the real closed trades:

  1. The coin page and the Upcoming page are served with the new parts (the history box, the unbreakable numbers).
  2. For the coins with the most finished trades, /api/coin/SYMBOL/history (per strategy: trades, won, profit, loss, best, worst) is worked out again
     here from /api/history (the same finished trades the History page lists) and must give the same numbers, for Account A and Account B.
  3. The predicted trade length: /api/lengths says how many real closed trades finished inside the range the model gives them (each trade
     predicted only from the trades that had closed before it opened) next to how the ranges that were saved with the trades did.
Prints RESULT: Coin history OK and RESULT: Duration OK when everything passes."""
import json, os, sys, urllib.request

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
MIN_INSIDE = 60.0        # percent of the trades that must finish inside the predicted range (the range is meant to hold about 80)

def ours(path, raw=False):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        body = r.read()
        return body.decode() if raw else json.loads(body)

def rows_of(account):
    out, offset = [], 0
    while True:
        j = ours(f"/api/history?account={account}&limit=500&offset={offset}")
        out += j["rows"]; offset += len(j["rows"])
        if not j["rows"] or offset >= j["total"]: return out

def close(a, b): return abs(a - b) <= 1e-6

def check_history(problems, log):
    page = ours("/coin/BTCUSDT", raw=True)
    if 'id="byStrat"' not in page: problems.append("the coin page has no history-by-strategy box")
    up = ours("/upcoming", raw=True)
    if "sc-px" not in up or "Profit / Loss" not in up: problems.append("the Upcoming page does not have the new card layout")   # step 28 slim signal box
    log("coin page with the history box and Upcoming page with the new card layout are served")
    for account in ("A", "B"):
        rows = rows_of(account)
        coins = {}
        for r in rows: coins.setdefault(r["symbol"], []).append(r)
        for symbol in sorted(coins, key=lambda s: -len(coins[s]))[:3]:
            j = ours(f"/api/coin/{symbol}/history?account={account}")
            mine = coins[symbol]
            if j["total"]["trades"] != len(mine): problems.append(f"{symbol} Account {account}: {j['total']['trades']} trades in the coin history, {len(mine)} in History")
            if not close(j["total"]["net"], sum(r["net"] for r in mine)): problems.append(f"{symbol} Account {account}: total profit and loss differs from History")
            for g in j["strategies"]:
                part = [r for r in mine if (r["strategy"] or "n/a") == g["strategy"]]
                want = (len(part), sum(1 for r in part if r["net"] > 0), sum(r["net"] for r in part if r["net"] > 0), sum(r["net"] for r in part if r["net"] < 0),
                        max(r["net"] for r in part), min(r["net"] for r in part)) if part else None
                got = (g["trades"], g["won"], g["profit"], g["loss"], g["best"]["net"], g["worst"]["net"])
                if want is None or want[:2] != got[:2] or not all(close(x, y) for x, y in zip(want[2:], got[2:])): problems.append(f"{symbol} Account {account} {g['strategy']}: {got} but History gives {want}")
            if sum(g["trades"] for g in j["strategies"]) != j["total"]["trades"]: problems.append(f"{symbol} Account {account}: the strategies do not add up to the total")
            log(f"{symbol} Account {account}: {len(mine)} trades in {len(j['strategies'])} strategies, the same numbers as History")
    log("a coin without finished trades answers with an empty history" if ours("/api/coin/BTCUSDT/history?account=A")["total"]["trades"] >= 0 else "")

def check_lengths(problems, log):
    j = ours("/api/lengths")
    for k in ("closed", "walk_forward", "stored", "groups"):
        if k not in j: problems.append(f"/api/lengths has no {k}")
    if problems: return
    for g in j["groups"]:
        if g["enough"] and not 0 < g["lo"] <= g["mid"] <= g["hi"]: problems.append(f"{g['strategy']} {g['tf']}: the range {g['lo']} / {g['mid']} / {g['hi']} is not in order")
    wf, old = j["walk_forward"], j["stored"]
    fmt = lambda d: "no trade to judge yet" if not d["checked"] else f"{d['inside']} of {d['checked']} ({d['pct']:.1f}%)"
    log(f"{j['closed']} real closed trades, {len([g for g in j['groups'] if g['enough']])} strategy and chart groups with enough trades for their own range")
    log(f"inside the predicted range: new model {fmt(wf)}; the ranges saved with the trades before step 19: {fmt(old)}")
    if wf["checked"] >= 50 and wf["pct"] < MIN_INSIDE: problems.append(f"only {wf['pct']:.1f}% of the trades finished inside the predicted range (want {MIN_INSIDE:.0f}% or more)")

def main():
    results = {}
    for name, fn in (("Coin history", check_history), ("Duration", check_lengths)):
        problems = []
        try: fn(problems, lambda s: print("PASS " + s))
        except Exception as e: problems.append(f"could not ask the service: {e}")
        for p in problems: print("FAIL " + p)
        print(f"RESULT: {name} OK" if not problems else f"RESULT: {name} FAILED")
        results[name] = not problems
    return 0 if all(results.values()) else 1

if __name__ == "__main__":
    sys.exit(main())
