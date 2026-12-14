"""Step 20: the lifecycle of a strategy. Pure rules plus a small SQLite store (data/lifecycle.db, NOT in the daily backup:
backup behaviour must not change).

A strategy has one stage, and the stage decides what it may do:
  seeded      a new idea, not trading yet
  shadow      paper trades only (shadow trades, no live signals)
  evaluation  checked against out-of-sample back test data
  deployed    live signals
  retired     stopped, kept in the history, never deleted (retired is final)

The only way to deployed is from evaluation, after the out-of-sample validation passes. The owner may also move a
deployed strategy back to shadow by hand (step 21: S1 to S8 went to shadow so the Six Terminals futures logic, S10,
trades live instead). The system never auto-retires a starter during the run (AUTO_RETIRE_STARTERS = False).

Step 21 starting stages (the owner's choice, seeded into the store once by seed_owner_stages and kept as the defaults,
so a restart or a deploy never reverts them): S1 to S9 in shadow, S10 Trend Momentum (6T) deployed.

Validation uses the same standards as the learning system (learn.decide: train at least 30 trades with profit factor 1.2
or more, then validate on newer data with profit factor 1.0 or more). It runs as its own low priority process:

    python -m app.lifecycle --validate S9 --days 30 --coins 20 --symbols BTCUSDT,ETHUSDT,...
"""
import argparse, json, os, sqlite3, sys, time

PATH = "data/lifecycle.db"
STAGES = ("seeded", "shadow", "evaluation", "deployed", "retired")
NAMES = {"S1": "Trend pullback", "S2": "Breakout retest", "S3": "Range bounce", "S4": "Sweep and shift", "S5": "Unicorn",
         "S6": "Flag continuation", "S7": "Reversal at a big level", "S8": "VWAP momentum scalp", "S9": "Trend pullback",
         "S10": "Trend Momentum (6T)"}
TFS = {"S1": "5m", "S2": "15m", "S3": "5m", "S4": "5m", "S5": "15m / 5m", "S6": "15m / 5m", "S7": "15m", "S8": "1m", "S9": "1h", "S10": "1h"}
STARTERS = ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8")
AUTO_RETIRE_STARTERS = False
SHADOW_TO_EVAL = 30          # finished paper trades in shadow before a strategy goes to evaluation
DAY = 86_400_000
# Step 21: the owner's starting stages. S1 to S9 build paper-trade data in shadow; S10 (the Six Terminals futures
# Trend Momentum) trades live. These are both the defaults and the one-time seed, so the choice survives restarts,
# deploys and even a lost lifecycle.db.
OWNER_STAGES = {**{s: "shadow" for s in STARTERS}, "S9": "shadow", "S10": "deployed"}
OWNER_REASON = "step 21: owner's choice (Six Terminals futures logic live, S1 to S9 in shadow)"

ALLOWED = {("seeded", "shadow"), ("seeded", "retired"), ("shadow", "evaluation"), ("shadow", "retired"),
           ("evaluation", "deployed"), ("evaluation", "shadow"), ("evaluation", "retired"), ("deployed", "retired"),
           ("deployed", "shadow")}   # step 21: the owner may move a live strategy back to shadow by hand


def default_stage(strategy):
    """Where a strategy starts when nothing has been recorded: the owner's step 21 stages, anything new is seeded."""
    return OWNER_STAGES.get(strategy, "seeded")


def can_signal(stage):
    """Only a deployed strategy may make live signals."""
    return stage == "deployed"


def now_ms(): return int(time.time() * 1000)


class Store:
    def __init__(self, path=None, timeout=30):
        path = path or PATH
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=timeout)   # the service's event loop reads it, the validation process writes it
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS stages(strategy TEXT PRIMARY KEY, stage TEXT, reason TEXT, updated INT, history TEXT);
            CREATE TABLE IF NOT EXISTS validations(id INTEGER PRIMARY KEY, strategy TEXT, started INT, finished INT, state TEXT, note TEXT, stats TEXT);
        """)
        self.db.commit()

    def stage(self, strategy):
        row = self.db.execute("SELECT stage FROM stages WHERE strategy=?", (strategy,)).fetchone()
        return row[0] if row else default_stage(strategy)

    def set_stage(self, strategy, stage, reason, now=None):
        """Move a strategy to a new stage. Raises ValueError for a move the lifecycle does not allow (retired is final,
        and nothing reaches deployed except from evaluation). The old stage stays in the history."""
        if strategy not in NAMES: raise ValueError(f"unknown strategy {strategy!r}")
        if stage not in STAGES: raise ValueError(f"unknown stage {stage!r}")
        now = now or now_ms()
        cur = self.stage(strategy)
        if stage != cur and (cur, stage) not in ALLOWED: raise ValueError(f"a strategy cannot go from {cur} to {stage}")
        row = self.db.execute("SELECT history FROM stages WHERE strategy=?", (strategy,)).fetchone()
        hist = json.loads(row[0]) if row and row[0] else []
        hist.append({"stage": stage, "reason": reason, "t": now})
        self.db.execute("INSERT OR REPLACE INTO stages VALUES(?,?,?,?,?)", (strategy, stage, reason, now, json.dumps(hist)))
        self.db.commit()
        return stage

    def seed_owner_stages(self, now=None):
        """Step 21, once: record the owner's starting stages (S1 to S9 shadow, S10 deployed) in the store, so the choice
        is in the history and persists across restarts and deploys. Runs at every boot but changes nothing after the
        first time: a strategy whose history already holds the step 21 entry is left exactly as the owner left it, and
        a retired strategy stays retired. Open live trades are not touched; only future signals follow the new stages.
        Returns the list of (strategy, stage) it set."""
        now = now or now_ms()
        changed = []
        for sid, stage in OWNER_STAGES.items():
            row = self.db.execute("SELECT stage, history FROM stages WHERE strategy=?", (sid,)).fetchone()
            hist = json.loads(row[1]) if row and row[1] else []
            if any(h.get("reason") == OWNER_REASON for h in hist): continue     # already seeded: the owner's later choices stand
            if row and row[0] == "retired": continue                            # retired is final, never brought back
            hist.append({"stage": stage, "reason": OWNER_REASON, "t": now})
            self.db.execute("INSERT OR REPLACE INTO stages VALUES(?,?,?,?,?)", (sid, stage, OWNER_REASON, now, json.dumps(hist)))
            changed.append((sid, stage))
        if changed: self.db.commit()
        return changed

    def all(self):
        """Every strategy with its stage, reason, last change and full history (newest first by id)."""
        out = []
        for s in sorted(NAMES):
            row = self.db.execute("SELECT stage, reason, updated, history FROM stages WHERE strategy=?", (s,)).fetchone()
            stage, reason, updated, hist = row if row else (default_stage(s), "starting stage", None, "[]")
            out.append({"strategy": s, "name": NAMES[s], "tf": TFS[s], "stage": stage, "reason": reason, "updated": updated,
                        "history": json.loads(hist)})
        return out

    def new_validation(self, strategy, now=None):
        cur = self.db.execute("INSERT INTO validations(strategy, started, finished, state, note, stats) VALUES(?,?,NULL,'running','',?)",
                              (strategy, now or now_ms(), "{}"))
        self.db.commit()
        return cur.lastrowid

    def running_validation(self, strategy):
        row = self.db.execute("SELECT id, started FROM validations WHERE strategy=? AND state='running' ORDER BY id DESC LIMIT 1", (strategy,)).fetchone()
        return {"id": row[0], "started": row[1]} if row else None

    def finish_validation(self, vid, state, note, stats, now=None):
        self.db.execute("UPDATE validations SET finished=?, state=?, note=?, stats=? WHERE id=?", (now or now_ms(), state, note, json.dumps(stats), vid))
        self.db.commit()

    def validations(self, strategy=None, limit=10):
        sql = "SELECT id, strategy, started, finished, state, note, stats FROM validations "
        args = (strategy, limit) if strategy else (limit,)
        if strategy: sql += "WHERE strategy=? "
        rows = self.db.execute(sql + "ORDER BY id DESC LIMIT ?", args)
        out = []
        for i, s, started, finished, state, note, stats in rows:
            out.append({"id": i, "strategy": s, "started": started, "finished": finished, "state": state, "note": note, "stats": json.loads(stats or "{}")})
        return out


class Stages:
    """The stage of every strategy, read from the store at most every `every` seconds (the runner asks once per candidate
    per second). With no store it only knows the starting stages, which is what the tests use."""

    def __init__(self, store=None, every=60, clock=time.time):
        self.store, self.every, self.clock = store, every, clock
        self.checked, self.cache = 0.0, {}

    def refresh(self):
        if self.clock() - self.checked < self.every: return
        self.checked = self.clock()
        if self.store is None: return
        try: self.cache = {r["strategy"]: r["stage"] for r in self.store.all()}
        except Exception: pass

    def stage(self, strategy):
        self.refresh()
        return self.cache.get(strategy) or default_stage(strategy)


def review(store, shadows, now=None):
    """What the lifecycle wants now: a strategy in shadow with enough finished paper trades goes to evaluation.
    The starters are never auto-retired (AUTO_RETIRE_STARTERS is False). Returns a list of actions."""
    now = now or now_ms()
    out = []
    for s in sorted(NAMES):
        if store.stage(s) != "shadow": continue
        done = [x for x in shadows if x.get("strategy") == s and x.get("closed") is not None]
        if len(done) >= SHADOW_TO_EVAL:
            out.append({"strategy": s, "action": "validate",
                        "reason": f"{len(done)} finished paper trades in shadow, {SHADOW_TO_EVAL} needed for evaluation"})
    return out


def validate(strategy, days=30, coins=20, symbols=None, store=None, fetch=None, now=None, log=print):
    """Out-of-sample validation of one strategy, on real history. Replays the strategy only (backtest.replay with a
    strategy filter) and judges it with the learning system's own standards (learn.decide). Passed -> deployed,
    failed -> back to shadow with the reason recorded. Returns True when the strategy goes live."""
    from . import backtest as bt, history as hx, learn
    now = now or now_ms()
    store = store or Store()
    if symbols is None:
        try:
            from . import btjob
            volumes = btjob.local_coins()
            symbols = btjob.pick(volumes, coins)
        except Exception:
            symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT", "AVAXUSDT", "DOTUSDT"][:coins]
    vid = store.new_validation(strategy, now)
    log(f"validation {vid}: {strategy}, {days} days, {len(symbols)} coins")
    try:
        store.set_stage(strategy, "evaluation", "validation started", now)      # from shadow; already in evaluation stays put
    except ValueError:
        pass
    try:
        start_eval = now - days * DAY
        fetch = fetch or hx.download
        btc = None
        try:
            b5 = hx.load_klines("BTCUSDT", "5m", start_eval - bt.WARMUP_DAYS * DAY, now, fetch)
            btc = bt.Trend(b5)
        except Exception as err:
            log(f"BTCUSDT market direction unavailable: {err!r}")
        trades, errors = [], []
        for sym in symbols:
            try:
                bars = hx.load_klines(sym, "5m", start_eval - bt.WARMUP_DAYS * DAY, now, fetch)
                fund = hx.load_funding(sym, start_eval - bt.WARMUP_DAYS * DAY, now, fetch)
                got, _ = bt.replay(sym, bars, fund, "other", btc, max(start_eval, bars[0][0] + bt.WARMUP_DAYS * DAY), strategies={strategy})
                trades += got
                log(f"{sym}: {len(got)} {strategy} trades")
            except Exception as err:
                errors.append(f"{sym}: {err!r}")
                log(f"{sym}: failed {err!r}")
        c1, c2 = learn.cuts(start_eval, now)
        verdict = learn.decide(trades, c1, c2)
        mine = [g for g in verdict["groups"] if g["strategy"] == strategy and g["status"] == "approved"]
        stats = {"trades": len(trades), "train": verdict["periods"]["train"], "valid": verdict["periods"]["valid"],
                 "test": verdict["periods"]["test"], "approved_groups": [g["key"] for g in mine], "errors": errors}
        if mine:
            note = f"passed validation: {len(mine)} group(s) approved after costs on training and validation data"
            store.finish_validation(vid, "passed", note, stats)
            try: store.set_stage(strategy, "deployed", note, now)
            except ValueError: pass      # the stage moved under the validation (step 21 seeding): the result is still recorded
            log(note)
            return True
        why = next((g["why"] for g in verdict["groups"] if g["strategy"] == strategy), "no trades to judge")
        note = f"did not pass validation: {why}"
        store.finish_validation(vid, "failed", note, stats)
        try: store.set_stage(strategy, "shadow", note, now)      # back to shadow to gather more paper trades; a deployed strategy stays deployed
        except ValueError: pass
        log(note)
        return False
    except Exception as err:
        note = f"validation failed: {err!r}"
        store.finish_validation(vid, "failed", note, {})
        try: store.set_stage(strategy, "shadow", note, now)
        except ValueError: pass
        log(note)
        return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", required=True)
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--coins", type=int, default=20)
    ap.add_argument("--symbols", default="")
    ap.add_argument("--db", default=PATH)
    a = ap.parse_args(argv)
    store = Store(a.db)
    if store.running_validation(a.validate):
        print(f"a validation of {a.validate} is already running")
        return 1
    ok = validate(a.validate, a.days, a.coins, [s for s in a.symbols.split(",") if s] or None, store)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
