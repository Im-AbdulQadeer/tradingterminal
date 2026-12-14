"""Admin records: devices (one per login session), revoke and audit log. Kept in data/admin.db."""
import hashlib, os, sqlite3, time

PATH = "data/admin.db"
TEST_IPS = ("203.0.113.5", "testclient")   # the check tests log in from here; never real visitors

def db():
    os.makedirs(os.path.dirname(PATH) or ".", exist_ok=True)
    c = sqlite3.connect(PATH)
    c.execute("CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, ip TEXT, agent TEXT, first REAL, seen REAL, revoked INTEGER DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS audit(t REAL, ip TEXT, device TEXT, what TEXT)")
    return c

def key(token): return hashlib.sha256(token.encode()).hexdigest()[:16]

def touch(token, ip, agent):
    """Record the device. False when it was revoked. Test logins are never recorded."""
    c, k, now = db(), key(token), time.time()
    with c:
        row = c.execute("SELECT revoked, seen, ip FROM devices WHERE id=?", (k,)).fetchone()
        if agent != "testclient":
            if row is None: c.execute("INSERT INTO devices VALUES(?,?,?,?,?,0)", (k, ip, agent[:200], now, now))
            elif not row[0] and (now - row[1] > 30 or ip != row[2]): c.execute("UPDATE devices SET seen=?, ip=? WHERE id=?", (now, ip, k))
    c.close()
    return not (row and row[0])

def log(ip, token, what, agent=""):
    if agent == "testclient": return   # test logins leave no audit trail
    c = db()
    with c:
        c.execute("INSERT INTO audit VALUES(?,?,?,?)", (time.time(), ip, key(token) if token else "", what))
        c.execute("DELETE FROM audit WHERE t<?", (time.time() - 90 * 86400,))
    c.close()

def cleanup():
    """Delete the rows the check tests recorded. Returns how many rows went."""
    c = db()
    with c:
        n = c.execute("DELETE FROM devices WHERE agent='testclient' OR ip IN (?,?)", TEST_IPS).rowcount
        m = c.execute("DELETE FROM audit WHERE ip IN (?,?)", TEST_IPS).rowcount
    c.close()
    return {"devices": n, "audit": m}

def friendly(agent):
    """'Chrome on Windows', 'Safari on iPhone' and the like; the raw string when it cannot be parsed."""
    a = agent or ""
    os = ""
    if "iPhone" in a: os = "iPhone"
    elif "iPad" in a: os = "iPad"
    elif "Android" in a: os = "Android"
    elif "Windows" in a: os = "Windows"
    elif "Mac OS X" in a or "Macintosh" in a: os = "Mac"
    elif "Linux" in a: os = "Linux"
    browser = ""
    if "Edg/" in a: browser = "Edge"
    elif "OPR/" in a or "Opera" in a: browser = "Opera"
    elif "Chrome/" in a: browser = "Chrome"
    elif "Firefox/" in a: browser = "Firefox"
    elif "Safari/" in a: browser = "Safari"
    if browser and os: return browser + " on " + os
    return a

def revoke(device):
    c = db()
    with c: n = c.execute("UPDATE devices SET revoked=1 WHERE id=?", (device,)).rowcount
    c.close()
    return n == 1

def overview(token=None):
    """The admin page's data. `devices` is the list (one row per login session, as before); `device_count` is the number of real devices (the
    same phone logging in again and again is one device: sessions of the same browser are counted once, revoked ones not at all). Every audit
    entry (logins and actions, newest first) carries the friendly name of its device and whether it is this device (step 24)."""
    c = db()
    mine = key(token) if token else ""
    d = c.execute("SELECT id, ip, agent, first, seen, revoked FROM devices WHERE seen>? ORDER BY seen DESC", (time.time() - 30 * 86400,)).fetchall()
    a = c.execute("SELECT t, ip, device, what FROM audit ORDER BY t DESC LIMIT 50").fetchall()
    known = {r[0]: (r[1], r[2]) for r in c.execute("SELECT id, agent, revoked FROM devices WHERE id IN (%s)" % ",".join("?" * len(a)), [r[2] for r in a])} if a else {}
    c.close()
    audit = []
    for t, ip, device, what in a:
        agent, revoked = known.get(device, (None, 0))
        audit.append({"t": t, "ip": ip, "device": device, "what": what, "id": device or None, "name": friendly(agent) if agent else "", "mine": bool(device) and device == mine, "revoked": bool(revoked)})
    return {"devices": [dict(zip(("id", "ip", "agent", "first", "seen", "revoked"), r), name=friendly(r[2]), mine=(r[0] == mine)) for r in d],
            "device_count": len({r[2] for r in d if not r[5]}),
            "audit": audit}
