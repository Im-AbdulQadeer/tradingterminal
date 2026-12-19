"""Viewer accounts (step 14): people the owner lets look at the platform, view only. Kept in data/viewers.db.

A viewer has an email, a password (scrypt, like the owner's), an expiry date and a visibility (Account A, Account B or both).
One device only: a new login ends the session of the older device, and the admin panel shows both devices.
The owner's own login (password only, full access, data/auth.json) is not touched by anything in this file."""
import hashlib, hmac, os, re, secrets, sqlite3, time
from datetime import date, datetime, timedelta, timezone
from . import auth

PATH = "data/viewers.db"
PKT = timezone(timedelta(hours=5))                  # the platform's day is the Pakistan day
SESSION_DAYS = 30                                   # the cookie lives as long as the owner's
LEVELS = {"A": ("A",), "B": ("B",), "AB": ("A", "B")}
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s.]{2,}$")
LOGIN_KEEP = 200                                    # login history rows kept per viewer
DUMMY_SALT = "00" * 16                              # an unknown email costs the same time as a wrong password
WHY = {"replaced": "You were logged out because this viewer account was opened on another device.",
       "expired": "Your viewer access has expired. Please contact the owner.",
       "password": "Your password was changed. Please log in again.",
       "gone": "Your viewer access is no longer active. Please contact the owner."}
STATE = {"replaced": "logged out by a login on another device", "expired": "expired", "logout": "logged out", "password": "password changed", "gone": "removed"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS viewers(id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, hash TEXT NOT NULL,
    visibility TEXT NOT NULL, expires REAL NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, viewer INTEGER NOT NULL, ip TEXT, agent TEXT, created REAL, seen REAL, ended REAL, end_reason TEXT);
CREATE TABLE IF NOT EXISTS logins(t REAL, viewer INTEGER, ip TEXT, agent TEXT, what TEXT);
CREATE INDEX IF NOT EXISTS sessions_viewer ON sessions(viewer);
CREATE INDEX IF NOT EXISTS logins_viewer ON logins(viewer, t);
"""

def db():
    os.makedirs(os.path.dirname(PATH) or ".", exist_ok=True)
    c = sqlite3.connect(PATH, timeout=10)
    c.executescript(SCHEMA)
    return c

def sid(token): return hashlib.sha256(token.encode()).hexdigest()

def clean_email(email):
    """The email in lower case, or None when it does not look like one."""
    e = str(email or "").strip().lower()
    return e if len(e) <= 254 and EMAIL.match(e) else None

def day_end(day):
    """The moment the given day (YYYY-MM-DD, Pakistan time) is over. ValueError when the text is not a date."""
    d = date.fromisoformat(str(day))
    return datetime(d.year, d.month, d.day, tzinfo=PKT).timestamp() + 86400

def day_of(ts):
    """The last day (Pakistan date) on which an expiry moment still lets a viewer in."""
    return datetime.fromtimestamp(ts - 1, PKT).date().isoformat()

def check_day(day, now):
    try: end = day_end(day)
    except ValueError: raise ValueError("Choose the expiry date.")
    if end <= now: raise ValueError("The expiry date is in the past.")
    if end > now + 5 * 366 * 86400: raise ValueError("The expiry date is too far away (5 years at most).")
    return end

def make_hash(password):
    salt = secrets.token_hex(16)
    return salt, auth.digest(password, salt)

def log_in(c, viewer, ip, agent, what, now):
    c.execute("INSERT INTO logins VALUES(?,?,?,?,?)", (now, viewer, ip, (agent or "")[:200], what))
    c.execute("DELETE FROM logins WHERE viewer=? AND rowid NOT IN (SELECT rowid FROM logins WHERE viewer=? ORDER BY t DESC, rowid DESC LIMIT ?)", (viewer, viewer, LOGIN_KEEP))

def end_sessions(c, viewer, reason, now):
    return c.execute("UPDATE sessions SET ended=?, end_reason=? WHERE viewer=? AND ended IS NULL", (now, reason, viewer)).rowcount

# ---------------------------------------------------------------- the owner manages viewers

def create(email, password, visibility, day, now=None):
    """Add a viewer. Returns the new id. ValueError (with a sentence for the owner) when something is wrong."""
    now = now or time.time()
    mail = clean_email(email)
    if not mail: raise ValueError("Enter a valid email address.")
    if len(str(password)) < 8: raise ValueError("The password needs at least 8 characters.")
    if visibility not in LEVELS: raise ValueError("Choose what the viewer may see: Account A, Account B or both.")
    end = check_day(day, now)
    salt, digest = make_hash(str(password))
    c = db()
    try:
        with c: return c.execute("INSERT INTO viewers(email, salt, hash, visibility, expires, created) VALUES(?,?,?,?,?,?)", (mail, salt, digest, visibility, end, now)).lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("A viewer with this email already exists.")
    finally: c.close()

def update(vid, visibility=None, day=None, password=None, now=None):
    """Change visibility, expiry date and / or password. A new password ends the viewer's session. False when the viewer does not exist."""
    now = now or time.time()
    fields, args = [], []
    if visibility is not None:
        if visibility not in LEVELS: raise ValueError("Choose what the viewer may see: Account A, Account B or both.")
        fields.append("visibility=?"); args.append(visibility)
    if day is not None:
        fields.append("expires=?"); args.append(check_day(day, now))
    if password is not None:
        if len(str(password)) < 8: raise ValueError("The password needs at least 8 characters.")
        salt, digest = make_hash(str(password))
        fields += ["salt=?", "hash=?"]; args += [salt, digest]
    c = db()
    try:
        with c:
            if not c.execute("SELECT 1 FROM viewers WHERE id=?", (vid,)).fetchone(): return False
            if fields: c.execute("UPDATE viewers SET " + ", ".join(fields) + " WHERE id=?", (*args, vid))
            if password is not None: end_sessions(c, vid, "password", now)
        return True
    finally: c.close()

def expire(vid, now=None):
    """Stop the access right now: the expiry moves to this moment and a logged in device is out with its next click."""
    now = now or time.time()
    c = db()
    try:
        with c:
            n = c.execute("UPDATE viewers SET expires=? WHERE id=?", (now, vid)).rowcount
            if n: end_sessions(c, vid, "expired", now)
        return n == 1
    finally: c.close()

def remove(vid):
    c = db()
    try:
        with c:
            n = c.execute("DELETE FROM viewers WHERE id=?", (vid,)).rowcount
            c.execute("DELETE FROM sessions WHERE viewer=?", (vid,))
            c.execute("DELETE FROM logins WHERE viewer=?", (vid,))
        return n == 1
    finally: c.close()

def email_of(vid):
    c = db()
    try:
        row = c.execute("SELECT email FROM viewers WHERE id=?", (vid,)).fetchone()
        return row[0] if row else None
    finally: c.close()

# ---------------------------------------------------------------- the viewer logs in, uses the site, logs out

def login(email, password, ip, agent, now=None):
    """{'ok': True, 'token', 'viewer'} or {'ok': False, 'error': 'wrong' | 'expired', 'viewer': id or None}.
    'expired' is only said after the right password, so nobody can find out which emails exist."""
    now = now or time.time()
    mail = clean_email(email)
    c = db()
    try:
        row = c.execute("SELECT id, email, salt, hash, visibility, expires FROM viewers WHERE email=?", (mail,)).fetchone() if mail else None
        if not row:
            auth.digest(str(password), DUMMY_SALT)
            return {"ok": False, "error": "wrong", "viewer": None}
        vid, mail, salt, digest, vis, expires = row
        if not hmac.compare_digest(auth.digest(str(password), salt), digest):
            with c: log_in(c, vid, ip, agent, "wrong password", now)
            return {"ok": False, "error": "wrong", "viewer": vid}
        if expires <= now:
            with c: log_in(c, vid, ip, agent, "refused: access expired", now)
            return {"ok": False, "error": "expired", "viewer": vid}
        token = secrets.token_urlsafe(32)
        with c:
            kicked = end_sessions(c, vid, "replaced", now)
            c.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,NULL,NULL)", (sid(token), vid, ip, (agent or "")[:200], now, now))
            log_in(c, vid, ip, agent, "logged in" + (", the other device was logged out" if kicked else ""), now)
            c.execute("DELETE FROM sessions WHERE ended IS NOT NULL AND ended<?", (now - 90 * 86400,))
        return {"ok": True, "token": token, "viewer": {"id": vid, "email": mail, "accounts": LEVELS[vis]}}
    finally: c.close()

def session(token, ip, agent, now=None):
    """(viewer, None) for a live session, else (None, reason) where reason is replaced, expired, password, logout or gone."""
    now = now or time.time()
    c = db()
    try:
        row = c.execute("SELECT s.viewer, s.ended, s.end_reason, s.created, s.seen, s.ip, v.email, v.visibility, v.expires "
                        "FROM sessions s LEFT JOIN viewers v ON v.id=s.viewer WHERE s.id=?", (sid(token or ""),)).fetchone()
        if not row or row[6] is None: return None, "gone"
        vid, ended, why, created, seen, last_ip, mail, vis, expires = row
        if ended is not None: return None, why or "gone"
        if expires <= now or created + SESSION_DAYS * 86400 <= now:
            with c:
                end_sessions(c, vid, "expired", now)
                log_in(c, vid, ip, agent, "session ended: access expired", now)
            return None, "expired"
        if now - seen > 30 or ip != last_ip:
            with c: c.execute("UPDATE sessions SET seen=?, ip=? WHERE id=?", (now, ip, sid(token)))
        return {"id": vid, "email": mail, "accounts": LEVELS[vis]}, None
    finally: c.close()

def logout(token, ip="", agent="", now=None):
    now = now or time.time()
    c = db()
    try:
        with c:
            row = c.execute("SELECT viewer FROM sessions WHERE id=? AND ended IS NULL", (sid(token or ""),)).fetchone()
            if not row: return False
            c.execute("UPDATE sessions SET ended=?, end_reason='logout' WHERE id=?", (now, sid(token)))
            log_in(c, row[0], ip, agent, "logged out", now)
        return True
    finally: c.close()

# ---------------------------------------------------------------- the admin panel

def overview(now=None):
    """Every viewer with email, visibility, expiry, status, the devices (the live one and the ones it replaced) and the login history."""
    from .admin import friendly
    now = now or time.time()
    c = db()
    try:
        out = []
        for vid, mail, vis, expires, created in c.execute("SELECT id, email, visibility, expires, created FROM viewers ORDER BY created DESC").fetchall():
            devices = [{"ip": ip, "name": friendly(agent), "first": first, "seen": seen, "ended": ended,
                        "state": "active" if ended is None else STATE.get(why, why or "ended"), "live": ended is None}
                       for ip, agent, first, seen, ended, why in c.execute("SELECT ip, agent, created, seen, ended, end_reason FROM sessions WHERE viewer=? ORDER BY created DESC LIMIT 4", (vid,))]
            logins = [{"t": t, "ip": ip, "name": friendly(agent), "what": what}
                      for t, ip, agent, what in c.execute("SELECT t, ip, agent, what FROM logins WHERE viewer=? ORDER BY t DESC, rowid DESC LIMIT 15", (vid,))]
            last = c.execute("SELECT MAX(t) FROM logins WHERE viewer=? AND what LIKE 'logged in%'", (vid,)).fetchone()[0]
            out.append({"id": vid, "email": mail, "visibility": vis, "accounts": list(LEVELS[vis]), "expires": expires, "expires_day": day_of(expires), "created": created,
                        "status": "active" if expires > now else "expired", "last_login": last, "devices": devices, "logins": logins,
                        "online": any(d["live"] and now - d["seen"] < 120 for d in devices)})
        return out
    finally: c.close()

# ---------------------------------------------------------------- who gets push messages (step 18)

def push_targets(now=None):
    """What the notifier needs to know about viewers: {"live": {viewer id: {"accounts", "sids"}}, "known": {every viewer id}}.
    "live" = viewers whose access has not expired and who are logged in right now; `sids` are their live session ids (a device
    turned on in an older, replaced or logged-out session gets nothing). Read only."""
    now = now or time.time()
    c = db()
    try:
        known = {vid for (vid,) in c.execute("SELECT id FROM viewers")}
        live = {}
        for vid, vis, s in c.execute("SELECT v.id, v.visibility, s.id FROM sessions s JOIN viewers v ON v.id=s.viewer "
                                     "WHERE s.ended IS NULL AND v.expires > ? AND s.created + ? > ?", (now, SESSION_DAYS * 86400, now)):
            live.setdefault(vid, {"accounts": LEVELS[vis], "sids": set()})["sids"].add(s)
        return {"live": live, "known": known}
    finally: c.close()

# ---------------------------------------------------------------- what a viewer may open (view only)

PAGES = ("/", "/upcoming", "/trades", "/history", "/reports", "/about", "/notifications")       # step 18: a viewer has its own, smaller notifications page. Step 33: no Research and no Performance page (strategy names and rules), nor Knowledge, Learning, Strategies
APIS = ("/api/coins", "/api/market", "/api/accounts", "/api/signals", "/api/upcoming", "/api/news/breaking", "/api/history", "/api/reports", "/api/report",
        "/api/notifications", "/api/notifications/poll")
POSTS = ("/logout", "/api/notifications/settings", "/api/push/subscribe", "/api/push/unsubscribe")     # the only things a viewer may send (never /api/push/test or /api/password)
API_PREFIXES = ("/api/signal/", "/api/coin/", "/api/candles/", "/api/overlays/", "/api/news/coin/")
WITH_ACCOUNT = ("/api/signals", "/api/signal/", "/api/coin/", "/api/history", "/api/reports", "/api/report")   # these answer for one account
COIN = re.compile(r"^/coin/[A-Za-z0-9]{1,20}$")
HISTORY_ONE = re.compile(r"^/api/history/\d{1,12}$")
STATIC_OK = (".js", ".css", ".txt")
STATIC_NO = ("notify.js", "chatnav.js", "ui.js")              # the owner's notification script (with the install prompt) and the owner's chat link; viewers use valerts.js instead and get no install prompt and no chat

def allowed(viewer, method, path, params):
    """True when this viewer may make this request. Everything not named here is closed (the admin panel, settings, learning,
    AI chat, CSV export and every POST except logout and the viewer's own notification switches and device)."""
    if method == "POST": return path in POSTS
    if method != "GET": return False
    if path.startswith("/static/"):
        name = path[len("/static/"):]
        return "/" not in name and name.endswith(STATIC_OK) and name not in STATIC_NO and not name.startswith("admin")
    if path in PAGES or COIN.match(path): return True
    one = bool(HISTORY_ONE.match(path))
    if not (path in APIS or path.startswith(API_PREFIXES) or one): return False
    if one or path in WITH_ACCOUNT or path.startswith(WITH_ACCOUNT):
        return params.get("account", "A") in viewer["accounts"]
    return True

# ---------------------------------------------------------------- what a viewer is shown

def only(data, accounts):
    """A dict keyed by account letters without the accounts the viewer may not see."""
    return {k: v for k, v in data.items() if k not in ("A", "B") or k in accounts} if isinstance(data, dict) else data

def trim_signal(sig, accounts):
    """A signal as the screens get it, without the other account's leverage, liquidation, trade and block notes."""
    if not isinstance(sig, dict): return sig
    out = dict(sig)
    for k in ("leverage", "liquidation", "traded", "blocked"):
        if k in out: out[k] = only(out[k], accounts)
    return out

HIDDEN_EVENT = {"A": re.compile(r"\bAccount A\b"), "B": re.compile(r"\bAccount B\b")}

def trim_events(events, accounts):
    """Research events that name an account the viewer may not see are left out."""
    hide = [HIDDEN_EVENT[a] for a in ("A", "B") if a not in accounts]
    return [x for x in events if not any(h.search(x.get("text", "")) for h in hide) and x.get("account") in (None, *accounts)]

def page_extras(accounts):
    """(script for the head, style) of a viewer page: the viewer's account is chosen before the page starts, buttons of accounts
    the viewer may not see and the CSV download are hidden. The server refuses those requests anyway."""
    pick = "" if len(accounts) == 2 else f'try{{localStorage.acc="{accounts[0]}"}}catch(e){{}}'
    names = ",".join(f'"{a}"' for a in accounts)
    hide = "".join(f"#{a}{{display:none!important}}" for a in ("A", "B") if a not in accounts) + "#csv{display:none!important}"
    return f"<script>window.VIEWER={{accounts:[{names}]}};{pick}</script>", f"<style>{hide}</style>"
