"""Step 10: the service watches itself during the 7 day run (brief 16: restart after a crash, health checks, error logs, no memory leak).

What it keeps in data/ops.db (nothing here touches trades, prices or signals):
  samples  one row a minute: memory, open files, threads, tasks, how long the event loop was stuck, price delay, data size, free disk, trade counts.
  errors   every WARNING / ERROR the service logged, grouped by a normalised signature (numbers and coin names removed), with first / last time, count and one example.
  crashes  every time a background loop died and was started again by the supervisor.
  boots    every start of the service, and whether the stop before it was clean.
soakcheck.py reads this file and turns it into OK / WARN / FAIL. watch.py (systemd timer) uses /api/ping to restart a frozen service.
"""
import asyncio, json, logging, os, re, shutil, sqlite3, threading, time, traceback

PATH = "data/ops.db"
BOOT_MS = int(time.time() * 1000)             # when this process started (the notifier uses it, so nothing that happened after a restart is called "old news")
SAMPLE_EVERY = 60                             # seconds between samples
KEEP_SAMPLES_MS = 14 * 86_400_000
KEEP_ERRORS_MS = 30 * 86_400_000
MAX_SIGNATURES = 500
SAMPLE_TEXT = 1500
LOGGERS = ("uvicorn.error", "asyncio")        # every module of the platform logs to uvicorn.error

log = logging.getLogger("uvicorn.error")

# ---------------------------------------------------------------- error signatures

_COIN = re.compile(r"\b[A-Z0-9]{2,15}USDT\b")
_HEX = re.compile(r"0x[0-9a-fA-F]+")
_NUM = re.compile(r"\d+(?:\.\d+)?")
_SPACE = re.compile(r"\s+")

def signature(level, text, exc_name=None):
    """Same problem, same signature: coin names, numbers and addresses are replaced, so 'funding BTCUSDT: timeout 10 s' and
    'funding ETHUSDT: timeout 12 s' count as one line with a count of 2."""
    t = _COIN.sub("COIN", str(text))
    t = _HEX.sub("ADDR", t)
    t = _NUM.sub("N", t)
    t = _SPACE.sub(" ", t).strip()[:160]
    return f"{level} {t}" + (f" [{exc_name}]" if exc_name else "")

class ErrorHandler(logging.Handler):
    """Collects WARNING and ERROR records in memory (cheap, thread safe) and the monitor writes them to the database about once a minute.
    A burst of 1000 equal warnings is one signature with n=1000, not 1000 database writes."""
    def __init__(self, level=logging.WARNING):
        super().__init__(level)
        self.pending, self.guard = {}, threading.Lock()

    def emit(self, record):
        try:
            exc = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else None
            message = record.getMessage()
            sig = signature(record.levelname, message, exc)
            now = int(record.created * 1000)
            example = f"{record.name}: {message}"
            if record.exc_info:
                example += "\n" + "".join(traceback.format_exception(*record.exc_info))[-900:]
            with self.guard:
                row = self.pending.get(sig)
                if row:
                    row[3] += 1; row[2] = now
                elif len(self.pending) < MAX_SIGNATURES:
                    self.pending[sig] = [record.levelname, now, now, 1, example[:SAMPLE_TEXT]]
        except Exception:
            pass                                  # the error recorder must never be the cause of an error

    def take(self):
        with self.guard:
            rows, self.pending = self.pending, {}
        return rows

# ---------------------------------------------------------------- storage

class Store:
    def __init__(self, path=PATH):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.lock = threading.Lock()
        with self.lock:
            for sql in ("CREATE TABLE IF NOT EXISTS samples(t INTEGER PRIMARY KEY, data TEXT)",
                        "CREATE TABLE IF NOT EXISTS errors(sig TEXT PRIMARY KEY, level TEXT, first INTEGER, last INTEGER, n INTEGER, sample TEXT)",
                        "CREATE TABLE IF NOT EXISTS crashes(id INTEGER PRIMARY KEY, t INTEGER, task TEXT, error TEXT)",
                        "CREATE TABLE IF NOT EXISTS boots(id INTEGER PRIMARY KEY, t INTEGER, pid INTEGER, clean INTEGER, prev_t INTEGER, down_ms INTEGER)",
                        "CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)"):
                self.db.execute(sql)
            self.db.commit()

    def put_errors(self, rows):
        with self.lock:
            for sig, (level, first, last, n, sample) in rows.items():
                if self.db.execute("SELECT 1 FROM errors WHERE sig=?", (sig,)).fetchone():
                    self.db.execute("UPDATE errors SET last=MAX(last, ?), n=n+?, level=? WHERE sig=?", (last, n, level, sig))
                elif self.db.execute("SELECT COUNT(*) FROM errors").fetchone()[0] < MAX_SIGNATURES:
                    self.db.execute("INSERT INTO errors VALUES(?,?,?,?,?,?)", (sig, level, first, last, n, sample))
            self.db.commit()

    def add_sample(self, t, data):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO samples VALUES(?,?)", (t, json.dumps(data)))
            self.db.commit()

    def add_crash(self, t, task, error):
        with self.lock:
            self.db.execute("INSERT INTO crashes(t, task, error) VALUES(?,?,?)", (t, task, str(error)[:500]))
            self.db.commit()

    def boot(self, now, pid):
        """Writes the start of this process. clean = the stop before it wrote its goodbye (a crash, a kill, a power cut or a memory kill has none).
        clean is None on the very first start (nothing before it)."""
        with self.lock:
            last_sample = self.db.execute("SELECT MAX(t) FROM samples").fetchone()[0]
            stopped = self.db.execute("SELECT v FROM meta WHERE k='stopped_at'").fetchone()
            stopped = int(stopped[0]) if stopped else None
            seen = [x for x in (last_sample, stopped) if x is not None]
            prev = max(seen) if seen else None
            clean = None if prev is None else int(stopped is not None and stopped >= (last_sample or 0))
            down = None if prev is None else max(0, now - prev)
            self.db.execute("INSERT INTO boots(t, pid, clean, prev_t, down_ms) VALUES(?,?,?,?,?)", (now, pid, clean, prev, down))
            self.db.execute("DELETE FROM meta WHERE k='stopped_at'")
            self.db.commit()
        return {"t": now, "clean": clean, "prev_t": prev, "down_ms": down}

    def stop(self, now):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES('stopped_at', ?)", (str(now),))
            self.db.commit()

    def prune(self, now):
        with self.lock:
            self.db.execute("DELETE FROM samples WHERE t < ?", (now - KEEP_SAMPLES_MS,))
            self.db.execute("DELETE FROM errors WHERE last < ?", (now - KEEP_ERRORS_MS,))
            self.db.execute("DELETE FROM crashes WHERE id NOT IN (SELECT id FROM crashes ORDER BY id DESC LIMIT 500)")
            self.db.execute("DELETE FROM boots WHERE id NOT IN (SELECT id FROM boots ORDER BY id DESC LIMIT 500)")
            self.db.commit()

    def read(self, since=0):
        with self.lock:
            return read_db(self.db, since)

def read_db(db, since=0):
    """Everything since `since` (ms) as plain lists. Used by the service (/api/ops) and by soakcheck.py."""
    samples = [{**json.loads(d), "t": t} for t, d in db.execute("SELECT t, data FROM samples WHERE t >= ? ORDER BY t", (since,))]
    errors = [dict(zip(("sig", "level", "first", "last", "n", "sample"), r))
              for r in db.execute("SELECT sig, level, first, last, n, sample FROM errors WHERE last >= ? ORDER BY n DESC", (since,))]
    crashes = [dict(zip(("t", "task", "error"), r)) for r in db.execute("SELECT t, task, error FROM crashes WHERE t >= ? ORDER BY id", (since,))]
    boots = [dict(zip(("t", "pid", "clean", "prev_t", "down_ms"), r))
             for r in db.execute("SELECT t, pid, clean, prev_t, down_ms FROM boots WHERE t >= ? ORDER BY id", (since,))]
    return {"samples": samples, "errors": errors, "crashes": crashes, "boots": boots}

# ---------------------------------------------------------------- process facts (Linux /proc, with a plain fallback)

def rss_mb():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"): return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        pass
    try:
        import resource, sys
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss      # peak, not current: only a fallback
        return round(peak / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)
    except Exception:
        return None

def open_files():
    try: return len(os.listdir("/proc/self/fd"))
    except OSError: return None

def folder_mb(path="data"):
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try: total += os.path.getsize(os.path.join(root, name))
            except OSError: pass
    return round(total / 1048576, 1)

def free_mb(path="."):
    try: return round(shutil.disk_usage(path).free / 1048576)
    except OSError: return None

def _loop_running():
    try: asyncio.get_running_loop(); return True
    except RuntimeError: return False

# ---------------------------------------------------------------- the monitor

class Monitor:
    """Started once by main.py. run() is one background loop: it measures how late the event loop wakes up (a stuck loop shows as lag),
    writes a sample every minute and moves the collected errors into the database."""
    def __init__(self, path=PATH, clock=time.time):
        self.store, self.clock = Store(path), clock
        self.handler = ErrorHandler()
        self.started = clock()
        self.max_lag = 0.0                        # worst lag (seconds) since the last sample
        self.last_lag = 0.0
        self.last_probe = clock()                 # the last time the loop got to run the probe: a frozen loop stops it
        self.attached = []
        self.boot_info = None

    def start_logging(self):
        for name in LOGGERS:
            lg = logging.getLogger(name)
            if self.handler not in lg.handlers:
                lg.addHandler(self.handler); self.attached.append(lg)

    def stop_logging(self):
        for lg in self.attached: lg.removeHandler(self.handler)
        self.attached = []

    def boot(self):
        self.boot_info = self.store.boot(int(self.clock() * 1000), os.getpid())
        return self.boot_info

    def goodbye(self):
        self.flush()
        self.store.stop(int(self.clock() * 1000))

    def flush(self):
        rows = self.handler.take()
        if rows: self.store.put_errors(rows)

    def crash(self, task, error):
        self.store.add_crash(int(self.clock() * 1000), task, error)

    def sample(self, state=None):
        """One row of facts. state = numbers only the application knows (coins, price delay, trade counts), from main.py."""
        row = {"pid": os.getpid(), "up": round(self.clock() - self.started), "rss": rss_mb(), "fds": open_files(), "threads": threading.active_count(),
               "tasks": len(asyncio.all_tasks()) if _loop_running() else None, "lag_ms": round(self.max_lag * 1000),
               "data_mb": folder_mb(), "free_mb": free_mb()}
        row.update(state or {})
        self.max_lag = 0.0
        return row

    def ping(self, state=None):
        """The answer of /api/ping for watch.py. If the loop is stuck this cannot be answered at all, which is what the watchdog looks for."""
        now = self.clock()
        return {"ok": True, "uptime": round(now - self.started), "loop_age_s": round(now - self.last_probe, 1), "lag_ms": round(self.last_lag * 1000),
                "pid": os.getpid(), **(state or {})}

    def summary(self, state=None):
        data = self.store.read(int((self.clock() - 86400) * 1000))
        return {"now": self.ping(state), "boot": self.boot_info, "last_sample": data["samples"][-1] if data["samples"] else None,
                "samples_24h": len(data["samples"]), "crashes": data["crashes"][-10:], "errors": data["errors"][:20]}

    async def run(self, get_state=lambda: {}, interval=SAMPLE_EVERY):
        loop = asyncio.get_running_loop()
        next_sample, next_prune = loop.time() + interval, loop.time() + 3600
        while True:
            t0 = loop.time()
            await asyncio.sleep(1)
            lag = max(0.0, loop.time() - t0 - 1)
            self.last_lag, self.max_lag, self.last_probe = lag, max(self.max_lag, lag), self.clock()
            if loop.time() >= next_sample:
                next_sample = loop.time() + interval
                try:
                    self.flush()
                    self.store.add_sample(int(self.clock() * 1000), self.sample(get_state()))
                    if loop.time() >= next_prune:
                        next_prune = loop.time() + 3600
                        self.store.prune(int(self.clock() * 1000))
                except Exception as err:
                    log.warning("ops sample failed: %r", err)

# ---------------------------------------------------------------- supervisor

def supervise(name, factory, on_crash=None, first_delay=5, max_delay=120, sleep=asyncio.sleep, clock=time.time):
    """Runs factory() for ever. These loops (prices, trades, signals, notifications, reports) are meant never to end; if one dies by an
    exception or just returns, it is logged, counted (crashes table) and started again after a pause that grows from 5 to 120 seconds.
    A loop that ran for 5 minutes or more before dying starts again after 5 seconds. Cancelling the returned task stops it for good."""
    async def loop():
        delay = first_delay
        while True:
            began = clock()
            try:
                await factory()
                why = "it ended by itself"
                log.error("background task %s ended by itself; starting it again", name)
            except asyncio.CancelledError:
                raise
            except Exception as err:
                why = repr(err)
                log.error("background task %s crashed: %r", name, err, exc_info=True)
            if on_crash:
                try: on_crash(name, why)
                except Exception: pass
            if clock() - began >= 300: delay = first_delay
            await sleep(delay)
            delay = min(max_delay, delay * 2)
    return asyncio.create_task(loop(), name=name)
