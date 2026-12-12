"""Memory of the learning system (brief 11.2 step 8: "store all lessons permanently"). One SQLite file, data/learning.db.

  jobs      one row per back test run: state, progress, parameters, counts, errors
  trades    every simulated trade of a run (kept for the last KEEP_RUNS runs, so reports can be rebuilt and versions compared)
  versions  one row per learned rule set: report, approved groups, win chance model, status (candidate / active / retired / rejected)

`Rules(off=True)` never gates anything (tests, and the engine when nothing else is given). `Rules` is what the live engine reads: the approved groups of the ACTIVE version. With no active version it allows everything
(the starting state: the starter strategies S1 to S7 may make STRONG signals, as in step 6)."""
import json, sqlite3, time

KEEP_RUNS = 3
PATH = "data/learning.db"

def now_ms(): return int(time.time() * 1000)

class Store:
    def __init__(self, path=None, timeout=30):
        path = path or PATH
        self.path = path
        self.db = sqlite3.connect(path, timeout=timeout)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, state TEXT, params TEXT, started INT, updated INT, finished INT,
                done INT DEFAULT 0, total INT DEFAULT 0, current TEXT, message TEXT, counts TEXT, pid INT, errors TEXT);
            CREATE TABLE IF NOT EXISTS trades(job INT, symbol TEXT, signal_t INT, data TEXT);
            CREATE INDEX IF NOT EXISTS trades_job ON trades(job);
            CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY, job INT, created INT, status TEXT, note TEXT, report TEXT, rules TEXT, model TEXT, activated INT);
        """)
        self.db.commit()

    # ------------------------------------------------------------ jobs
    def new_job(self, params, total):
        t = now_ms()
        cur = self.db.execute("INSERT INTO jobs(state, params, started, updated, total, counts, errors) VALUES('running',?,?,?,?,?,?)",
                              (json.dumps(params), t, t, total, "{}", "[]"))
        self.db.commit()
        return cur.lastrowid

    def update_job(self, job, **k):
        cols = {"state", "done", "total", "current", "message", "counts", "pid", "errors", "finished"}
        sets, vals = ["updated=?"], [now_ms()]
        for name, v in k.items():
            if name not in cols: raise KeyError(name)
            sets.append(f"{name}=?")
            vals.append(json.dumps(v) if name in ("counts", "errors") else v)
        self.db.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", (*vals, job))
        self.db.commit()

    def job(self, job=None):
        row = self.db.execute("SELECT id, state, params, started, updated, finished, done, total, current, message, counts, pid, errors FROM jobs " +
                              ("WHERE id=?" if job else "ORDER BY id DESC LIMIT 1"), (job,) if job else ()).fetchone()
        if not row: return None
        keys = ("id", "state", "params", "started", "updated", "finished", "done", "total", "current", "message", "counts", "pid", "errors")
        j = dict(zip(keys, row))
        for k in ("params", "counts", "errors"): j[k] = json.loads(j[k] or "null")
        return j

    def running(self, stale_s=900):
        """The running job, if its heartbeat is recent. An older 'running' row (crash, reboot) is closed as failed."""
        j = self.job()
        if j and j["state"] == "running":
            if now_ms() - j["updated"] > stale_s * 1000:
                self.update_job(j["id"], state="failed", message="stopped without finishing (server restart or crash)", finished=now_ms())
                return None
            return j
        return None

    def last_finished(self):
        row = self.db.execute("SELECT MAX(finished) FROM jobs WHERE state='done'").fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------ trades
    def add_trades(self, job, rows):
        self.db.executemany("INSERT INTO trades VALUES(?,?,?,?)", [(job, r["symbol"], r["signal_t"], json.dumps(r, separators=(",", ":"))) for r in rows])
        self.db.commit()

    def trades(self, job):
        return [json.loads(d) for (d,) in self.db.execute("SELECT data FROM trades WHERE job=? ORDER BY signal_t", (job,))]

    def prune(self):
        ids = [i for (i,) in self.db.execute("SELECT id FROM jobs ORDER BY id DESC")][KEEP_RUNS:]
        for i in ids: self.db.execute("DELETE FROM trades WHERE job=?", (i,))
        self.db.commit()

    # ------------------------------------------------------------ versions
    def add_version(self, job, status, note, report, rules, model):
        cur = self.db.execute("INSERT INTO versions(job, created, status, note, report, rules, model) VALUES(?,?,?,?,?,?,?)",
                              (job, now_ms(), status, note, json.dumps(report), json.dumps(rules), json.dumps(model)))
        self.db.commit()
        vid = cur.lastrowid
        if status == "active": self.activate(vid)
        return vid

    def versions(self, with_report=False):
        out = []
        for i, job, created, status, note, report, rules, model, act in self.db.execute(
                "SELECT id, job, created, status, note, report, rules, model, activated FROM versions ORDER BY id DESC"):
            r = json.loads(rules)
            v = {"id": i, "job": job, "created": created, "status": status, "note": note, "activated": act, "n_approved": len(r["approved"]),
                 "has_model": bool(json.loads(model))}
            if with_report: v.update(report=json.loads(report), rules=r, model=json.loads(model))
            out.append(v)
        return out

    def version(self, vid):
        return next((v for v in self.versions(True) if v["id"] == vid), None)

    def active(self):
        row = self.db.execute("SELECT id FROM versions WHERE status='active' ORDER BY id DESC LIMIT 1").fetchone()
        return self.version(row[0]) if row else None

    def activate(self, vid):
        """Make one version the active one; the old active version is kept (status 'retired') so it can be restored."""
        self.db.execute("UPDATE versions SET status='retired' WHERE status='active' AND id<>?", (vid,))
        self.db.execute("UPDATE versions SET status='active', activated=? WHERE id=?", (now_ms(), vid))
        self.db.commit()

    def rollback(self):
        """Go back to the version that was active before the current one. Returns its id, or None when there is nothing to go back to."""
        cur = self.active()
        rows = self.db.execute("SELECT id FROM versions WHERE activated IS NOT NULL AND status='retired' ORDER BY activated DESC").fetchall()
        if not rows: return None
        self.activate(rows[0][0])
        if cur: self.db.execute("UPDATE versions SET note=note || ' (rolled back by the owner)' WHERE id=?", (cur["id"],)); self.db.commit()
        return rows[0][0]

    def deactivate(self):
        self.db.execute("UPDATE versions SET status='retired' WHERE status='active'")
        self.db.commit()

class Rules:
    """The live gate. Reads the active version at most every `every` seconds. allows() is True for everything when no version is active."""
    def __init__(self, path=None, every=60, clock=time.time, off=False):
        self.path, self.every, self.clock, self.off = path or PATH, every, clock, off
        self.checked, self.active, self.keys, self.groups, self.model, self.version = 0.0, False, set(), {}, None, None

    def refresh(self):
        if self.off or self.clock() - self.checked < self.every: return
        self.checked = self.clock()
        try:
            import os
            if not os.path.exists(self.path): self.active = False; return
            st = Store(self.path, timeout=2)           # never make the live engine wait long for the back test process
            try: v = st.active()
            finally: st.db.close()
        except Exception:
            return                                   # keep the last known rules when the file is busy
        if v is None: self.active, self.keys, self.groups, self.model, self.version = False, set(), {}, None, None; return
        self.active, self.version = True, v["id"]
        self.keys, self.groups = set(v["rules"]["approved"]), v["rules"].get("groups", {})
        self.model = v["model"]

    def group_of(self, symbol): return self.groups.get(symbol, "other")

    def allows(self, strategy, tf, cond, symbol):
        self.refresh()
        return (not self.active) or f"{strategy}|{tf}|{cond}|{self.group_of(symbol)}" in self.keys
