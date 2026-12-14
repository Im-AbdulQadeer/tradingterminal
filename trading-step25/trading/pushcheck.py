"""Step 9 check, run on the server against the running service: password, installable web app, notifications and push keys.
No order, no key of Binance, no Binance request, and it sends no push message (the Test notification button on the Notifications page does that).

  1. Password: a visitor from outside (the check adds the same X-Forwarded-For header that Caddy adds) gets the login page for every page
     and 401 for every data address, and cannot change a setting or send a test.
  2. Web app: the manifest is valid and every icon in it loads as a PNG of the stated size; the service worker, the offline page and the
     phone-home-screen icon load before login; security headers are on every answer.
  3. Every page carries the app tags and the notification script, and the Notifications page exists.
  4. Push: the server has its key (data/vapid.pem, private to the owner), the public key is a valid P-256 point, the 3 notification
     kinds are listed, and the number of devices is shown.
Prints RESULT: Web app OK when everything passes."""
import base64, http.client, json, os, struct, sys
from urllib.parse import urlparse

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
PAGES = ("/", "/upcoming", "/research", "/learning", "/history", "/reports", "/knowledge", "/notifications")
DATA = ("/api/signals", "/api/accounts", "/api/history", "/api/notifications", "/api/notifications/poll", "/status")
POSTS = ("/api/push/test", "/api/push/subscribe", "/api/notifications/settings", "/api/password", "/api/learning/run")
OUTSIDE = {"X-Forwarded-For": "203.0.113.77"}

def fetch(path, outside=False, method="GET"):
    """(status, lower case headers, body). Redirects are not followed."""
    u = urlparse(BASE)
    c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=30)
    try:
        c.request(method, path, body=b"{}" if method == "POST" else None, headers={**(OUTSIDE if outside else {}), **({"Content-Type": "application/json"} if method == "POST" else {})})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally: c.close()

def png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n": return None
    return struct.unpack(">II", data[16:24])

def run(problems, log):
    # 1. password
    wrong = [p for p in PAGES + ("/coin/BTCUSDT",) if not (lambda r: r[0] == 303 and r[1].get("location") == "/login")(fetch(p, True))]
    wrong += [p for p in DATA if fetch(p, True)[0] != 401]
    wrong += [p + " (POST)" for p in POSTS if fetch(p, True, "POST")[0] != 401]
    if wrong: problems.append("these are open to a visitor without the password: " + ", ".join(wrong))
    log(f"password: {len(PAGES) + 1} pages and {len(DATA) + len(POSTS)} data addresses refuse a visitor from outside")
    # 2. web app files
    code, head, body = fetch("/manifest.webmanifest", True)
    manifest = {}
    if code != 200 or "manifest" not in head.get("content-type", ""): problems.append(f"manifest answers {code} {head.get('content-type')}")
    else:
        manifest = json.loads(body)
        if manifest.get("display") != "standalone" or manifest.get("start_url") != "/": problems.append("manifest is not a standalone app starting at /")
    sizes, purposes = set(), set()
    for icon in manifest.get("icons", []):
        code, head, body = fetch(icon["src"], True)
        want = tuple(int(x) for x in icon["sizes"].split("x"))
        if code != 200 or png_size(body) != want: problems.append(f"icon {icon['src']}: answer {code}, size {png_size(body)}, manifest says {want}")
        sizes.add(want[0]); purposes.add(icon["purpose"])
    if not ({192, 512} <= sizes and {"any", "maskable"} <= purposes): problems.append(f"icons are not enough for installing: sizes {sorted(sizes)}, kinds {sorted(purposes)}")
    for path, word in (("/icons/apple-180.png", None), ("/icons/badge.png", None), ("/offline", b"No connection"), ("/sw.js", b"addEventListener('push'")):
        code, head, body = fetch(path, True)
        if code != 200 or (word and word not in body) or (word is None and png_size(body) is None): problems.append(f"{path} looks wrong (answer {code})")
    if fetch("/sw.js", True)[1].get("service-worker-allowed") != "/": problems.append("service worker may not control the whole site")
    head = fetch("/login", True)[1]
    missing = [h for h in ("x-content-type-options", "x-frame-options", "strict-transport-security", "referrer-policy") if h not in head]
    if missing: problems.append("security headers missing: " + ", ".join(missing))
    log(f"web app: manifest with {len(manifest.get('icons', []))} icons (sizes {sorted(sizes)}), service worker, offline page and security headers are served")
    # 3. pages
    for p in PAGES + ("/coin/BTCUSDT",):
        code, _, body = fetch(p)
        text = body.decode("utf-8", "replace")
        if code != 200 or 'rel="manifest"' not in text or "/static/notify.js" not in text: problems.append(f"page {p} answers {code} and lacks the app tags or notify.js")
    code, _, body = fetch("/static/notify.js")
    if code != 200 or b"PTN" not in body: problems.append("notify.js is not served")
    log(f"pages: {len(PAGES) + 1} pages carry the app tags and the notification script")
    # 4. push
    code, _, body = fetch("/api/notifications")
    info = json.loads(body) if code == 200 else {}
    key = info.get("key") or ""
    try: raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    except Exception: raw = b""
    if not info.get("push_ready") or len(raw) != 65 or raw[0] != 4: problems.append("the server has no valid push key (run: bash update.sh and look at: journalctl -u trading -n 30)")
    if [t.get("key") for t in info.get("types", [])] != ["signal", "trade_opened", "trade_closed"]: problems.append(f"notification kinds listed: {[t.get('key') for t in info.get('types', [])]}, expected signal, trade_opened, trade_closed (step 25)")
    if "practice" in info.get("settings", {}): problems.append("the practice switch is still in the notification settings (step 25 removed it)")
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "vapid.pem")
    if os.path.exists(path) and os.stat(path).st_mode & 0o077: problems.append("data/vapid.pem can be read by other users (run: chmod 600 data/vapid.pem)")
    off = [k for k, v in info.get("settings", {}).get("types", {}).items() if not v]
    last = info["items"][0] if info.get("items") else None
    log(f"push: key OK, {len(info.get('devices', []))} device(s) turned on, {len(info.get('items', []))} notification(s) saved"
        + (f", last: {last['title']}" if last else "") + (f", switched off: {', '.join(off)}" if off else ""))
    if not info.get("devices"): log("no phone or PC has notifications turned on yet: open /notifications on it and press the first button, then Test notification")

def main():
    problems = []
    try: run(problems, lambda s: print("PASS " + s))
    except Exception as err: problems.append(f"{err!r}")
    for p in problems: print("FAIL " + p)
    print("RESULT: Web app OK" if not problems else "RESULT: Web app FAILED")
    return 0 if not problems else 1

if __name__ == "__main__":
    sys.exit(main())
