"""Admin records: devices (one per login session), revoke and audit log. Kept in data/admin.db."""
import hashlib, os, sqlite3, time

PATH = "data/admin.db"

def db():
    os.makedirs(os.path.dirname(PATH) or ".", exist_ok=True)
    c = sqlite3.connect(PATH)
    c.execute("CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, ip TEXT, agent TEXT, first REAL, seen REAL, revoked INTEGER DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS audit(t REAL, ip TEXT, device TEXT, what TEXT)")
    return c

def key(token): return hashlib.sha256(token.encode()).hexdigest()[:16]

def touch(token, ip, agent):
    """Record the device. False when it was revoked."""
    c, k, now = db(), key(token), time.time()
    with c:
        row = c.execute("SELECT revoked, seen, ip FROM devices WHERE id=?", (k,)).fetchone()
        if row is None: c.execute("INSERT INTO devices VALUES(?,?,?,?,?,0)", (k, ip, agent[:200], now, now))
        elif not row[0] and (now - row[1] > 30 or ip != row[2]): c.execute("UPDATE devices SET seen=?, ip=? WHERE id=?", (now, ip, k))
    c.close()
    return not (row and row[0])

def log(ip, token, what):
    c = db()
    with c:
        c.execute("INSERT INTO audit VALUES(?,?,?,?)", (time.time(), ip, key(token) if token else "", what))
        c.execute("DELETE FROM audit WHERE t<?", (time.time() - 90 * 86400,))
    c.close()

def revoke(device):
    c = db()
    with c: n = c.execute("UPDATE devices SET revoked=1 WHERE id=?", (device,)).rowcount
    c.close()
    return n == 1

def overview():
    c = db()
    d = c.execute("SELECT id, ip, agent, first, seen, revoked FROM devices WHERE seen>? ORDER BY seen DESC", (time.time() - 30 * 86400,)).fetchall()
    a = c.execute("SELECT t, ip, device, what FROM audit ORDER BY t DESC LIMIT 200").fetchall()
    c.close()
    return {"devices": [dict(zip(("id", "ip", "agent", "first", "seen", "revoked"), r)) for r in d],
            "audit": [dict(zip(("t", "ip", "device", "what"), r)) for r in a]}
