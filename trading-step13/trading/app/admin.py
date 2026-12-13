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
    c = db()
    mine = key(token) if token else ""
    d = c.execute("SELECT id, ip, agent, first, seen, revoked FROM devices WHERE seen>? ORDER BY seen DESC", (time.time() - 30 * 86400,)).fetchall()
    a = c.execute("SELECT t, ip, device, what FROM audit ORDER BY t DESC LIMIT 50").fetchall()
    c.close()
    return {"devices": [dict(zip(("id", "ip", "agent", "first", "seen", "revoked"), r), name=friendly(r[2]), mine=(r[0] == mine)) for r in d],
            "audit": [dict(zip(("t", "ip", "device", "what"), r)) for r in a]}
