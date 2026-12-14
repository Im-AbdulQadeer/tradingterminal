"""Step 9: notifications (brief 13.4) and Web Push.

What happens here, all on the server (nothing depends on the browser being open):
  * `Notifier.scan` looks at what the engine did in the last second (new events, active signals, finished trades, data delay) and turns it
    into short notifications of 8 kinds (TYPES). Kinds the owner switched off are never made.
  * `Notifier.emit` saves each notification in data/push.db (the in-app list, popup and sound read it from there) and sends it as a Web Push
    message to every device the owner turned notifications on for, so it arrives even when the app is closed.
  * Web Push uses VAPID keys made once on this server (data/vapid.pem). Only a push service (Google, Apple, Mozilla) ever sees the message,
    and it is encrypted. A device that the push service reports as gone (404 / 410) is forgotten.
Nothing here can place an order: the message text is made from the platform's own paper trades.
Rules from the brief that this file keeps: practice and FAST signals send no alerts by default (7.4, 7.5), a signal's entry window is never
extended (the 'time ending' message is sent once), and every kind can be switched off (13.4)."""
import asyncio, base64, collections, json, logging, os, re, sqlite3, time
from urllib.parse import urlparse

log = logging.getLogger("uvicorn.error")

# key: (label, one plain sentence, seconds the push service may keep the message while the phone is off)
TYPES = {
    "signal": ("New signal", "A new BUY or SELL signal, with entry zone, target, stop and the time left to enter.", 120),
    "entry_ending": ("Entry time ending", "A signal has about 30 seconds of entry time left.", 25),
    "trade_opened": ("Trade opened", "The system opened a paper trade.", 300),
    "close_alert": ("Close alert", "The system says CLOSE NOW for an open paper trade.", 120),
    "take_profit": ("Take profit", "A paper trade reached its take profit.", 600),
    "stop_loss": ("Stop loss", "A paper trade hit its stop loss (or was liquidated).", 600),
    "report": ("Report ready", "The daily or weekly report was written.", 3600),
    "connection": ("Connection problem", "Live prices are delayed or came back.", 300),
}
ENDING_MS = 30_000          # 'entry time ending' is sent when this much entry time is left
GRACE_MS = 120_000          # after a start the live feed is still filling: no connection alerts yet
BAD_RATIO, GOOD_RATIO = 0.5, 0.1
BAD_AFTER_MS, GOOD_AFTER_MS, BAD_COOLDOWN_MS = 20_000, 10_000, 300_000
MAX_PUSH_PER_MIN = 12       # more than this goes to the in-app list only (a flood helps nobody)
KEEP_NOTES = 300
MAX_DEVICES = 20
ACCOUNT_WORD = re.compile(r"\bAccount ([AB])\b")
RECENT_CLOSE_MS = 10 * 60_000   # a trade that closed longer ago than this is never announced (it is old news)

# ---------------------------------------------------------------- settings (which kinds are on)

def default_settings():
    return {"types": {k: True for k in TYPES}, "practice": False}

def merge_settings(s, body):
    """Put the valid switches of `body` into the settings dict `s` (unknown keys and values that are not true / false are ignored)."""
    if isinstance(body, dict):
        if isinstance(body.get("types"), dict):
            for k in TYPES:
                if isinstance(body["types"].get(k), bool): s["types"][k] = body["types"][k]
        if isinstance(body.get("practice"), bool): s["practice"] = body["practice"]
    return s

def load_settings(path="data/notify.json"):
    s = default_settings()
    try:
        with open(path) as f: saved = json.load(f)
    except (FileNotFoundError, ValueError):
        return s
    return merge_settings(s, saved)

def save_settings(body, path="data/notify.json"):
    """Merge what the owner sent into the saved settings. Unknown keys are ignored. Returns the new settings."""
    s = merge_settings(load_settings(path), body)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(s, f)
    os.replace(tmp, path)
    return s

def account_of(n):
    """The one account a notification belongs to: its own `account`, else the one account its words name (notes saved before step 23), else None."""
    if n.get("account") in ("A", "B"): return n["account"]
    named = set(ACCOUNT_WORD.findall(f"{n.get('title', '')} {n.get('body', '')}"))
    return named.pop() if len(named) == 1 else None

def only_account(items, account):
    """Step 23: the notifications of ONE account (the other account's, and old notes that name no account, are left out)."""
    return [n for n in items if account_of(n) == account]

def type_list():
    return [{"key": k, "label": v[0], "text": v[1]} for k, v in TYPES.items()]

# ---------------------------------------------------------------- VAPID keys

def b64url(raw): return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

def load_vapid(path="data/vapid.pem"):
    """(Vapid key, public key text for the browser). Made once, then reused for ever: a new key would make every device subscribe again."""
    from py_vapid import Vapid
    from cryptography.hazmat.primitives import serialization
    if os.path.exists(path):
        v = Vapid.from_file(path)
    else:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        v = Vapid()
        v.generate_keys()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(v.private_pem())
    pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return v, b64url(pub)

# ---------------------------------------------------------------- storage

ANY = object()          # "whoever owns the device" for Store.remove_sub

class Store:
    """Devices and notifications. One small SQLite file; the service uses it from one thread only.
    Step 18: a device row says whose it is: `viewer` is None for the owner's devices (the only kind before step 18) or the id of a viewer account,
    and a viewer's device also names the login session (`sid`) it was turned on in, so a logged out or expired viewer's phone is never messaged.
    Viewers have their own switches (state `vset:<id>`) and their own list of notifications (table vnotes; the owner's list is untouched)."""
    def __init__(self, path="data/push.db"):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)    # only the service's event loop uses it
        for t in ("subs(endpoint TEXT PRIMARY KEY, data TEXT)", "notes(id INTEGER PRIMARY KEY, data TEXT)", "state(k TEXT PRIMARY KEY, v TEXT)",
                  "vnotes(id INTEGER PRIMARY KEY, data TEXT)"):
            self.db.execute(f"CREATE TABLE IF NOT EXISTS {t}")
        self.db.commit()

    def add_sub(self, sub, agent, now_ms, viewer=None, sid=None):
        row = {"sub": sub, "agent": (agent or "")[:120], "created": now_ms, "ok": None, "error": None, "last": None, "viewer": viewer, "sid": sid}
        old = self.db.execute("SELECT data FROM subs WHERE endpoint=?", (sub["endpoint"],)).fetchone()
        if old: row["created"] = json.loads(old[0]).get("created", now_ms)
        self.db.execute("INSERT OR REPLACE INTO subs VALUES(?,?)", (sub["endpoint"], json.dumps(row)))
        self.db.commit()

    def get_sub(self, endpoint):
        r = self.db.execute("SELECT data FROM subs WHERE endpoint=?", (endpoint,)).fetchone()
        return json.loads(r[0]) if r else None

    def remove_sub(self, endpoint, viewer=ANY):
        """Forget a device. With `viewer` given (None = the owner) only a device of that owner is removed."""
        if viewer is not ANY:
            row = self.get_sub(endpoint)
            if row is None or row.get("viewer") != viewer: return False
        n = self.db.execute("DELETE FROM subs WHERE endpoint=?", (endpoint,)).rowcount
        self.db.commit()
        return n > 0

    def all_subs(self):
        return [json.loads(d) for (d,) in self.db.execute("SELECT data FROM subs ORDER BY rowid")]

    def subs(self, viewer=None):
        """The devices of the owner (default) or of one viewer. The owner never sees a viewer's device and the other way round."""
        return [r for r in self.all_subs() if r.get("viewer") == viewer]

    def viewer_subs(self):
        """{viewer id: [device rows]} for every viewer who has a device."""
        out = {}
        for r in self.all_subs():
            if r.get("viewer") is not None: out.setdefault(r["viewer"], []).append(r)
        return out

    def drop_viewer(self, vid):
        """A viewer was removed (or its id is unknown now): forget the devices, the switches and nothing else. The id may be used again by SQLite."""
        n = 0
        for r in self.subs(vid): n += self.remove_sub(r["sub"]["endpoint"])
        self.db.execute("DELETE FROM state WHERE k=?", (f"vset:{vid}",))
        self.db.commit()
        return n

    def prune_viewers(self, known):
        """Forget the devices and switches of viewers that do not exist any more (`known` = the ids that do)."""
        gone = {r["viewer"] for r in self.all_subs() if r.get("viewer") is not None and r["viewer"] not in known}
        gone |= {int(k[5:]) for (k,) in self.db.execute("SELECT k FROM state WHERE k LIKE 'vset:%'") if k[5:].isdigit() and int(k[5:]) not in known}
        for vid in gone: self.drop_viewer(vid)
        return len(gone)

    def viewer_settings(self, vid):
        s = default_settings()
        try: return merge_settings(s, json.loads(self.get(f"vset:{vid}", "{}")))
        except ValueError: return s

    def save_viewer_settings(self, vid, body):
        s = merge_settings(self.viewer_settings(vid), body)
        self.put(f"vset:{vid}", json.dumps(s))
        return s

    def mark_sub(self, endpoint, ok, error, now_ms):
        r = self.db.execute("SELECT data FROM subs WHERE endpoint=?", (endpoint,)).fetchone()
        if not r: return
        row = json.loads(r[0])
        row.update(ok=ok, error=error, last=now_ms)
        self.db.execute("UPDATE subs SET data=? WHERE endpoint=?", (json.dumps(row), endpoint))
        self.db.commit()

    def add_note(self, note, table="notes"):
        n = {k: v for k, v in note.items() if k != "id"}
        note["id"] = self.db.execute(f"INSERT INTO {table}(data) VALUES(?)", (json.dumps(n),)).lastrowid
        self.db.execute(f"DELETE FROM {table} WHERE id <= ?", (note["id"] - KEEP_NOTES,))
        self.db.commit()
        return note["id"]

    def add_vnote(self, note):
        """A notification for the viewers' lists (every kind that exists; what a viewer sees is decided when the list is read)."""
        return self.add_note(note, "vnotes")

    def vnotes(self, limit=KEEP_NOTES):
        """The newest viewer notifications, newest first."""
        return self._rows("SELECT id, data FROM vnotes ORDER BY id DESC LIMIT ?", (limit,))

    def _rows(self, sql, args):
        out = []
        for i, d in self.db.execute(sql, args):
            n = json.loads(d); n["id"] = i; out.append(n)
        return out

    def latest(self, limit=40):
        return self._rows("SELECT id, data FROM notes ORDER BY id DESC LIMIT ?", (limit,))

    def since(self, last_id, limit=50):
        return self._rows("SELECT id, data FROM notes WHERE id > ? ORDER BY id LIMIT ?", (last_id, limit))

    def last_id(self):
        return self.db.execute("SELECT COALESCE(MAX(id), 0) FROM notes").fetchone()[0]

    def get(self, key, default=None):
        r = self.db.execute("SELECT v FROM state WHERE k=?", (key,)).fetchone()
        return r[0] if r else default

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, value))
        self.db.commit()

# ---------------------------------------------------------------- checking a device the browser sent

def valid_subscription(sub):
    """A Web Push subscription has an https address of a push service and two keys. Anything else is refused."""
    try:
        ep, keys = sub["endpoint"], sub["keys"]
        if not isinstance(ep, str) or not isinstance(keys, dict) or len(ep) > 600: return False
        u = urlparse(ep)
        host = u.hostname or ""
        if u.scheme != "https" or "." not in host or host.replace(".", "").isdigit() or host == "localhost": return False
        return all(isinstance(keys.get(k), str) and 8 <= len(keys[k]) <= 200 for k in ("p256dh", "auth"))
    except (KeyError, TypeError):
        return False

def clean_subscription(sub):
    return {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]}}

# ---------------------------------------------------------------- sending

def send_webpush(sub, payload, vapid, subject, ttl, urgency="high"):
    """Send one encrypted push message. Returns (http status or None, error text or None). Never raises."""
    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        return None, "the pywebpush package is not installed (run: bash update.sh)"
    try:
        webpush(subscription_info=sub, data=json.dumps(payload), vapid_private_key=vapid, vapid_claims={"sub": subject},
                ttl=ttl, timeout=10, headers={"Urgency": urgency})
        return 201, None
    except WebPushException as err:
        code = getattr(getattr(err, "response", None), "status_code", None)
        body = ""
        try: body = err.response.text[:120]
        except Exception: pass
        return code, f"{code or 'error'} {body}".strip()
    except Exception as err:
        return None, repr(err)[:200]

# ---------------------------------------------------------------- the notifier

def fmt(x):
    return "n/a" if x is None else f"{float(x):.8g}"

def coin_of(symbol): return symbol.replace("USDT", "")

def side_word(side): return "BUY" if side == "long" else "SELL"

class Notifier:
    def __init__(self, store, settings_path="data/notify.json", vapid=None, send=send_webpush, rate=lambda: 278, subject=None, boot_ms=None, viewer_targets=None):
        self.store, self.settings_path, self.send, self.rate = store, settings_path, send, rate
        self.viewer_targets = viewer_targets    # step 18: a function giving {"live": {viewer id: {"accounts", "sids"}}, "known": {ids}} (see viewers.push_targets)
        self.vpushed = collections.deque()
        self.boot_ms = boot_ms          # when this service process started; trades that closed after it are news, even if they closed before the first scan
        self.vapid, self.key = vapid if vapid else (None, None)
        self.subject = subject or os.environ.get("PUSH_SUBJECT")
        self.primed, self.seen_event, self.seen_trades, self.warned = False, 0, set(), set()
        self.started = None
        self.bad_since = self.good_since = None
        self.alerted, self.last_bad = False, 0
        self.pushed = collections.deque()

    def settings(self): return load_settings(self.settings_path)

    def ready(self): return self.vapid is not None

    def sub_subject(self): return self.subject or self.store.get("subject") or "mailto:admin@localhost.invalid"

    def remember_host(self, host):
        """Push services want a contact address in every message; the site's own address is used."""
        if host and not os.environ.get("PUSH_SUBJECT") and "." in host: self.store.put("subject", "https://" + host)

    # ------------------------------------------------------------ what happened -> notifications

    def note(self, kind, title, body, url, now, symbol=None, account=None, tag=None, practice=False, accounts=None):
        """`practice` = only for people who switched "Also practice trades" on (practice trade results and practice entry-time warnings).
        `accounts` (step 23) = for a note that belongs to no single account (a signal, a connection problem): the accounts it is announced to."""
        n = {"id": None, "t": now, "type": kind, "title": title, "body": body, "url": url, "symbol": symbol, "account": account,
             "tag": tag or f"{kind}-{symbol or ''}-{now}", "push": False, "practice": practice}
        if accounts: n["accounts"] = tuple(accounts)
        return n

    @staticmethod
    def per_account(n):
        """Step 23: every notification belongs to exactly ONE account and says so in its words. A note of one account stays as it is (its title
        already says "Account A" for trades; a report gets the words added). A note of no account (a signal, an entry-time warning, a connection
        problem) becomes one note per account it is for: a STRONG signal for A and B, a practice signal for A (B only trades a practice signal
        when it has been idle, which the Trades page shows). The link of each note carries ?acct= so tapping it opens the right account, whatever
        account the terminal was showing. Display and delivery only: nothing here opens or closes a trade."""
        out = []
        for a in ((n["account"],) if n.get("account") in ("A", "B") else n.get("accounts") or ("A", "B")):
            m = {k: v for k, v in n.items() if k != "accounts"}
            m["account"] = a
            if f"Account {a}" not in m["title"]: m["title"] = f"Account {a}: {m['title']}"
            if n.get("account") not in ("A", "B"): m["tag"] = f"{n['tag']}-{a}"
            if m.get("url"): m["url"] += ("&" if "?" in m["url"] else "?") + f"acct={a}"
            out.append(m)
        return out

    def prime(self, now, book, broker):
        """First look after a start: everything that already happened is old news and is not announced."""
        self.started = now
        self.seen_event = max((x["id"] for x in book.events if x.get("id") is not None), default=0)
        self.seen_trades = {t["id"] for t in broker.all if t["closed"] is not None and (self.boot_ms is None or t["closed"] < self.boot_ms)}   # a stop or target hit on the first quote after a restart is announced
        self.warned = {g["id"] for g in book.active()}
        self.primed = True

    @staticmethod
    def wants(n, s):
        """Does somebody with these switches `s` (owner or viewer) want this notification? Kind switched on, and for practice things the practice switch."""
        return bool(s["types"].get(n["type"], False)) and (not n.get("practice") or s["practice"])

    def scan(self, now, book, broker, delayed=None):
        """What the OWNER gets: everything new since the last call, filtered by the owner's switches (not yet saved). Call about once a second."""
        s = self.settings()
        return [n for n in self.candidates(now, book, broker, delayed) if self.wants(n, s)]

    def candidates(self, now, book, broker, delayed=None):
        """Everything new since the last call, whoever wants it: no switch is looked at here (owner and every viewer have their own).
        Practice things carry `practice: True`. A FAST signal is never announced. Step 18: a new practice signal in Upcoming is announced
        like any other new signal (the "New signal" switch), practice trade results and practice entry-time warnings still need the practice switch."""
        if not self.primed: self.prime(now, book, broker); return []
        out = []
        sigs = {g["id"]: g for g in book.signals}
        for x in [x for x in book.events if x.get("id") is not None and x["id"] > self.seen_event]:
            self.seen_event = max(self.seen_event, x["id"])
            n = self.from_event(x, sigs.get(x.get("sid")), now)
            if n: out.append(n)
        for g in book.active():
            left = g["expires"] - now
            if g["id"] in self.warned or g["fast"] or not 0 < left <= ENDING_MS: continue
            self.warned.add(g["id"])
            out.append(self.note("entry_ending", f"{side_word(g['side'])} {coin_of(g['symbol'])}: entry time ending",
                                 f"About {max(1, round(left / 1000))} seconds left to enter. Entry zone {fmt(g['zone_lo'])} to {fmt(g['zone_hi'])}.",
                                 f"/coin/{g['symbol']}", now, g["symbol"], tag=f"ending-{g['id']}", practice=g["kind"] != "STRONG",
                                 accounts=("A", "B") if g["kind"] == "STRONG" else ("A",)))
        for t in broker.all:
            if t["closed"] is None or t["id"] in self.seen_trades: continue
            self.seen_trades.add(t["id"])
            if now - t["closed"] > RECENT_CLOSE_MS: continue
            n = self.from_trade(t, now)
            if n: out.append(n)
        n = self.link(now, delayed)
        if n: out.append(n)
        return out

    def from_event(self, x, sig, now):
        kind = x.get("kind")
        if kind == "signal":
            if sig is None or sig["fast"]: return None
            window = sig["window_s"]
            word = side_word(sig["side"]) + (" (practice)" if sig["kind"] != "STRONG" else "")
            body = (f"Entry {fmt(sig['zone_lo'])} to {fmt(sig['zone_hi'])}, target {fmt(sig['target'])}, stop {fmt(sig['stop'])}. "
                    f"Enter within {window // 60}:{window % 60:02d}. {sig['reason']}")
            return self.note("signal", f"{word} {coin_of(sig['symbol'])}, score {sig['score']}", body[:240], f"/coin/{sig['symbol']}", x["t"],
                             sig["symbol"], tag=f"signal-{sig['id']}", accounts=("A", "B") if sig["kind"] == "STRONG" else ("A",))
        if kind in ("trade", "close"):
            acct, practice = x.get("account"), bool(x.get("quiet", False))
            if kind == "trade":
                return self.note("trade_opened", f"Trade opened: {coin_of(x['symbol'])} (Account {acct})", x["text"], f"/coin/{x['symbol']}", x["t"], x["symbol"], acct,
                                 tag=f"trade-{x['id']}", practice=practice)
            return self.note("close_alert", f"CLOSE NOW: {coin_of(x['symbol'])} (Account {acct})", x["text"], f"/coin/{x['symbol']}", x["t"], x["symbol"], acct,
                             tag=f"close-{x['id']}", practice=practice)
        if kind == "report":
            return self.note("report", "Report ready", x["text"], "/reports", x["t"], None, x.get("account"), tag=f"report-{x['id']}")
        return None

    def from_trade(self, t, now):
        why = t.get("reason")
        if why not in ("target", "stop", "liquidation", "break-even", "trailing stop"): return None      # signal exits already have a CLOSE NOW message
        practice = t.get("kind", "STRONG") != "STRONG"
        net = float(t["net"]) if t.get("net") is not None else 0.0
        pkr = net * float(self.rate())
        coin, acct = coin_of(t["symbol"]), t["account"]
        exit_text = "at the liquidation price" if why == "liquidation" or t.get("exit") is None else f"at {fmt(t['exit'])}"
        body = f"{side_word(t['side'])} closed {exit_text}. Result {net:+.2f} USDT (about {pkr:+,.0f} PKR)."
        if why == "target":
            return self.note("take_profit", f"Take profit: {coin} (Account {acct})", body, f"/coin/{t['symbol']}", now, t["symbol"], acct, tag=f"tp-{t['id']}", practice=practice)
        title = f"Liquidated: {coin} (Account {acct})" if why == "liquidation" else \
            f"{'Break-even' if why == 'break-even' else 'Trailing stop' if why == 'trailing stop' else 'Stop loss'}: {coin} (Account {acct})"
        return self.note("stop_loss", title, body, f"/coin/{t['symbol']}", now, t["symbol"], acct, tag=f"sl-{t['id']}", practice=practice)

    def link(self, now, ratio):
        """Connection problem: half of the coins or more have delayed prices for 20 seconds. One alert per problem, one when it is over."""
        if ratio is None or self.started is None or now - self.started < GRACE_MS: return None
        if ratio >= BAD_RATIO:
            self.good_since = None
            if self.bad_since is None: self.bad_since = now
            if not self.alerted and now - self.bad_since >= BAD_AFTER_MS and now - self.last_bad >= BAD_COOLDOWN_MS:
                self.alerted, self.last_bad = True, now
                return self.note("connection", "Connection problem", f"Live prices are delayed for {round(ratio * 100)}% of the coins. New trades are paused until the data is fresh.",
                                 "/", now, tag="conn-bad")
        elif ratio <= GOOD_RATIO:
            self.bad_since = None
            if self.alerted:
                if self.good_since is None: self.good_since = now
                if now - self.good_since >= GOOD_AFTER_MS:
                    self.alerted, self.good_since = False, None
                    return self.note("connection", "Connection restored", "Live prices are fresh again.", "/", now, tag="conn-ok")
        return None

    # ------------------------------------------------------------ saving and sending

    async def deliver(self, rows, payload, ttl, now):
        """Send one message to these device rows and keep the books: a good send is marked, a device the push service says is gone is forgotten."""
        subject = self.sub_subject()
        results = await asyncio.gather(*(asyncio.to_thread(self.send, r["sub"], payload, self.vapid, subject, ttl) for r in rows))
        out = {"devices": len(rows), "sent": 0, "failed": 0, "removed": 0, "errors": [], "flood": False}
        for r, (code, err) in zip(rows, results):
            ep = r["sub"]["endpoint"]
            if code is not None and 200 <= code < 300:
                out["sent"] += 1
                self.store.mark_sub(ep, True, None, now)
            elif code in (404, 410):
                out["removed"] += 1
                self.store.remove_sub(ep)
            else:
                out["failed"] += 1
                out["errors"].append(err or f"status {code}")
                self.store.mark_sub(ep, False, err, now)
        return out

    @staticmethod
    def payload_of(note):
        return {"title": note["title"], "body": note["body"], "url": note["url"], "tag": note["tag"], "type": note["type"], "id": note["id"], "t": note["t"]}

    async def emit(self, note, force=False):
        """Save one notification for the in-app list and push it to every device of the owner. Returns what happened per device."""
        now = note["t"]
        while self.pushed and now - self.pushed[0] > 60_000: self.pushed.popleft()
        flood = len(self.pushed) >= MAX_PUSH_PER_MIN and not force
        subs = [] if flood else self.store.subs()
        note["push"] = bool(subs)
        self.store.add_note(note)
        if not subs: return {"devices": 0, "sent": 0, "failed": 0, "removed": 0, "errors": [], "flood": flood}
        self.pushed.append(now)
        return await self.deliver(subs, self.payload_of(note), TYPES.get(note["type"], (0, 0, 300))[2], now)

    # ------------------------------------------------------------ viewers (step 18)

    @staticmethod
    def visible(note, accounts):
        """A viewer only gets notes about the accounts it may see: the note's own account and any "Account A / B" named in its words."""
        if note.get("account") not in (None, *accounts): return False
        return all(a in accounts for a in ACCOUNT_WORD.findall(f"{note.get('title', '')} {note.get('body', '')}"))

    def viewer_list(self, vid, accounts):
        """The in-app notifications of one viewer, newest first: only what its accounts allow and what its own switches want."""
        s = self.store.viewer_settings(vid)
        return [n for n in self.store.vnotes() if self.visible(n, accounts) and self.wants(n, s)]

    async def emit_viewers(self, note):
        """Save the notification for the viewers' lists and push it to the device of every viewer who is logged in, may see it and wants it.
        Same push service and same key as the owner's. Never raises into the owner's alerts (the caller guards it too)."""
        if self.viewer_targets is None: return None
        info = self.viewer_targets()
        self.store.prune_viewers(info["known"])
        if not info["known"]: return None
        n = {**note, "id": None, "push": False}
        now = n["t"]
        self.store.add_vnote(n)
        devices = self.store.viewer_subs()
        rows = []
        for vid, who in info["live"].items():
            if not self.visible(n, who["accounts"]) or not self.wants(n, self.store.viewer_settings(vid)): continue
            rows += [r for r in devices.get(vid, []) if r.get("sid") in who["sids"]]       # only the device of the session that is logged in now
        while self.vpushed and now - self.vpushed[0] > 60_000: self.vpushed.popleft()
        if not rows or len(self.vpushed) >= MAX_PUSH_PER_MIN: return {"devices": 0, "sent": 0, "failed": 0, "removed": 0, "errors": [], "flood": bool(rows)}
        self.vpushed.append(now)
        return await self.deliver(rows, self.payload_of(n), TYPES.get(n["type"], (0, 0, 300))[2], now)

    async def test(self, now, account=None):
        """The Test Notification button: always sent, whatever is switched off. Step 23: it says which account the terminal is showing."""
        n = self.note("test", "Test notification" + (f" (Account {account})" if account in ("A", "B") else ""),
                      "If you can read this, notifications work on this device.", "/notifications" + (f"?acct={account}" if account in ("A", "B") else ""), now,
                      account=account if account in ("A", "B") else None, tag=f"test-{now}")
        return n, await self.emit(n, force=True)

    async def tick(self, now, book, broker, delayed=None):
        """One look (about once a second): the owner gets what the owner's switches want, every viewer what its own switches and accounts allow.
        Returns how many notifications were found."""
        owner, found = self.settings(), 0
        for n in self.candidates(now, book, broker, delayed):
            found += 1
            for m in self.per_account(n):          # step 23: one note per account, each says which account it is for
                if self.wants(m, owner): await self.emit(dict(m))
                try: await self.emit_viewers(m)
                except Exception as err: log.warning("viewer notifications: %r", err)
        return found

    async def run(self, get_book, get_broker, get_delayed, interval=1.0):
        """The 24/7 loop (started by main.py). Errors are logged and the loop goes on."""
        await asyncio.sleep(5)
        tick = 0
        delayed = None
        while True:
            try:
                now = int(time.time() * 1000)
                if tick % 5 == 0: delayed = get_delayed()
                tick += 1
                await self.tick(now, get_book(), get_broker(), delayed)
            except Exception as err:
                log.warning("notifications: %r", err)
            await asyncio.sleep(interval)
