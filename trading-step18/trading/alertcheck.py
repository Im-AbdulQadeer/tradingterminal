"""Step 18 check, run on the server against the running service: viewer notifications, the New signal alert and the Upcoming card.
Nothing is written, nothing is traded and no push message is sent; the script only asks the service what it shows:

  1. The viewer alert script (/static/valerts.js) is served and has no install prompt, no test message and no password call.
  2. The notifications of a viewer are closed to a visitor without a login: the page goes to the login page, the data and every change answer 401
     (the check adds the same X-Forwarded-For header that Caddy adds). The owner's own list still has all 8 kinds, New signal first,
     and its list of devices.
  3. The Upcoming page carries the new card code and every signal on /api/upcoming has the numbers the card draws:
     a practice signal has an entry zone, entry, target, stop, an entry end time, leverage and liquidation per account;
     a forming setup has entry, target, stop and what is still needed. Target and stop are on the right side of the entry for BUY and SELL.
(That a viewer only gets the accounts it may see, that a logged out or expired viewer gets nothing and that the card shows only the signal's own
numbers is proved by tests/test_viewer_alerts.py.)
Prints RESULT: Alerts OK when everything passes."""
import http.client, json, os, sys
from urllib.parse import urlparse

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
OUTSIDE = {"X-Forwarded-For": "203.0.113.78"}

def fetch(path, outside=False, method="GET"):
    """(status, lower case headers, body). Redirects are not followed."""
    u = urlparse(BASE)
    c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=30)
    try:
        c.request(method, path, body=b"{}" if method == "POST" else None, headers={**(OUTSIDE if outside else {}), **({"Content-Type": "application/json"} if method == "POST" else {})})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally: c.close()

def ours(path): return json.loads(fetch(path)[2])

def side_ok(x):
    """BUY: stop below entry, target above. SELL: the other way round."""
    up = x["side"] == "long"
    return (x["stop"] < x["entry"] < x["target"]) if up else (x["target"] < x["entry"] < x["stop"])

def run(problems, log):
    code, _, body = fetch("/static/valerts.js")
    js = body.decode("utf-8", "replace")
    if code != 200 or "window.VN" not in js: problems.append(f"/static/valerts.js answers {code} and does not look like the viewer alert script")
    for gone in ("beforeinstallprompt", "/api/push/test", "/api/password"):
        if gone in js: problems.append(f"the viewer alert script contains {gone}")
    log("viewer alert script is served and has no install prompt, test message or password call")

    wrong = []
    code, head, _ = fetch("/notifications", True)
    if code != 303 or head.get("location") != "/login": wrong.append(f"/notifications ({code})")
    wrong += [p for p in ("/api/notifications", "/api/notifications/poll") if fetch(p, True)[0] != 401]
    wrong += [p + " (POST)" for p in ("/api/push/subscribe", "/api/push/unsubscribe", "/api/notifications/settings", "/api/push/test") if fetch(p, True, "POST")[0] != 401]
    if wrong: problems.append("these are open to a visitor without a login: " + ", ".join(wrong))
    info = ours("/api/notifications")
    kinds = [t["key"] for t in info.get("types", [])]
    if len(kinds) != 8 or kinds[0] != "signal": problems.append(f"the owner's list has {len(kinds)} kinds, first {kinds[:1]} (want 8, signal first)")
    if "devices" not in info: problems.append("the owner's notification answer lost its list of devices")
    log("viewer notification addresses refuse a visitor without a login; the owner's list has 8 kinds and its devices")

    page = fetch("/upcoming")[2].decode("utf-8", "replace")
    for word in ("function card(x,live)", "Entry zone", "Reward to risk", "Liquidation", "/static/timers.js"):
        if word not in page: problems.append(f"the Upcoming page lacks {word!r}")
    up = ours("/api/upcoming")
    for x in up["practice"]:
        need = ("zone_lo", "zone_hi", "entry", "target", "stop", "expires", "leverage", "liquidation", "score", "tf")
        gap = [k for k in need if x.get(k) is None]
        if gap: problems.append(f"{x['symbol']} practice signal lacks {gap}")
        elif not side_ok(x): problems.append(f"{x['symbol']} practice signal has stop and target on the wrong sides of the entry")
        elif set(x["leverage"]) != {"A", "B"} or set(x["liquidation"]) != {"A", "B"}: problems.append(f"{x['symbol']} practice signal lacks leverage or liquidation for an account")
    for x in up["items"]:
        gap = [k for k in ("entry", "target", "stop", "need", "score", "tf") if x.get(k) is None]
        if gap: problems.append(f"{x['symbol']} forming setup lacks {gap}")
        elif not side_ok(x): problems.append(f"{x['symbol']} forming setup has stop and target on the wrong sides of the entry")
    log(f"Upcoming page has the card code; {len(up['practice'])} practice signals and {len(up['items'])} forming setups carry the numbers the card draws")

def main():
    problems = []
    try: run(problems, lambda s: print("PASS " + s))
    except Exception as e: problems.append(f"could not ask the service: {e}")
    for p in problems: print("FAIL " + p)
    print("RESULT: Alerts OK" if not problems else "RESULT: Alerts FAILED")
    return 1 if problems else 0

if __name__ == "__main__":
    sys.exit(main())
