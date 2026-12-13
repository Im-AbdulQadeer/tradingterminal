"""Step 16 check, run on the server against the running service: the live news (coin news and the breaking feed).
No key, no order, nothing written. The service reads free RSS feeds itself; this script only asks the service what it holds and holds the
answers against the rules of step 16:

  1. At least 3 news feeds were read (the service has been up for a minute or two; this script waits up to 90 seconds for the first read).
  2. The breaking feed is newest first, every headline has a title, an http(s) link, a source and a Pakistan time (PKT) that is really the
     headline's time plus 5 hours.
  3. The coin news of up to 6 coins (Bitcoin first) is newest first and every headline in it names that coin in its title.
(That the news never touches a signal, a score or a trade is proved by tests/test_livenews.py, which reads the source of the trading code.)
Prints RESULT: News OK when everything passes."""
import json, os, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import livenews, news as newsmod

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")

def ours(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r: return json.loads(r.read())

def wait_first_read(patience=90):
    end = time.time() + patience
    while True:
        got = ours("/api/news/breaking?limit=100")
        if got["updated"] or time.time() > end: return got
        time.sleep(3)

def check_items(items, label, problems):
    for a, b in zip(items, items[1:]):
        if a["t"] < b["t"]: problems.append(f"{label}: not newest first ('{a['title'][:40]}' is older than '{b['title'][:40]}')"); break
    for x in items:
        if not x["title"].strip() or not x["source"]: problems.append(f"{label}: a headline without title or source"); break
        if x["link"] and not x["link"].startswith(("http://", "https://")): problems.append(f"{label}: a link that is not http(s): {x['link'][:60]}"); break
        if x["pkt"] != livenews.pkt(x["t"]) or not x["pkt"].endswith(" PKT"): problems.append(f"{label}: the Pakistan time '{x['pkt']}' is not the headline time"); break

def run(problems, log):
    got = wait_first_read()
    if not got["updated"]:
        problems.append("no news feed was read yet (waited 90 seconds)"); return
    if got["sources_ok"] < 3: problems.append(f"only {got['sources_ok']} of {len(got['sources'])} news feeds could be read: " + "; ".join(f"{s['name']}: {s['error']}" for s in got["sources"] if not s["ok"]))
    if not got["items"]: problems.append("the breaking feed is empty")
    check_items(got["items"], "breaking feed", problems)
    log(f"breaking feed: {len(got['items'])} headlines from {got['sources_ok']} of {len(got['sources'])} feeds, newest first, newest at {got['items'][0]['pkt'] if got['items'] else 'none'}")
    symbols = list(ours("/api/coins")["coins"])
    pick = (["BTCUSDT"] if "BTCUSDT" in symbols else []) + [s for s in symbols if s != "BTCUSDT"][:5]
    total = 0
    for s in pick:
        d = ours(f"/api/news/coin/{s}")
        base = newsmod.base_of(s)
        check_items(d["items"], f"{base} news", problems)
        for x in d["items"]:
            if not livenews.mentions(x["title"], base): problems.append(f"{base} news: '{x['title'][:60]}' does not name the coin"); break
        total += len(d["items"])
    btc = ours("/api/news/coin/BTCUSDT") if "BTCUSDT" in symbols else None
    if btc is not None and not btc["items"]: problems.append("no news about BTC in the last 72 hours (very unusual: check the feeds)")
    log(f"coin news: {total} headlines for {len(pick)} coins, each one names its coin in the title and the times are Pakistan time")

def main():
    problems = []
    try: run(problems, lambda s: print("PASS " + s))
    except Exception as err: problems.append(f"{err!r}")
    for p in problems: print("FAIL " + p)
    print("RESULT: News OK" if not problems else "RESULT: News FAILED")
    return 0 if not problems else 1

if __name__ == "__main__":
    sys.exit(main())
