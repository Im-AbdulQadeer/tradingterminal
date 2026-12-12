"""The back test job (brief 11.2, B12). Runs as its OWN process so the live engine is never slowed or blocked:

    python -m app.btjob --days 30 --coins 20            (the Learning page starts exactly this, at low priority)

For each coin: download its real 5m candles and funding history, replay them through the live rules (backtest.replay), save the trades.
At the end: judge every rule on time-split data (learn.report), build the win chance model, and decide whether the new rule set
replaces the active one (learn.consider). Progress is written to data/learning.db, so the page shows it live, and every finished
coin is kept even if the job is stopped. Nothing here can place an order: it only reads public history."""
import argparse, json, os, sys, time, urllib.request
from . import backtest as bt, history as hx, learn, learndb

DAY = 86_400_000
DEFAULTS = {"days": 30, "coins": 20}
MIN_DAYS, MAX_DAYS, MAX_COINS = 10, 120, 60

def local_coins(base="http://127.0.0.1:8000"):
    """{symbol: 24h volume} of the coins the platform trades now (the safety filter already applied). A request from this server needs no password."""
    with urllib.request.urlopen(base + "/api/coins", timeout=20) as r:
        coins = json.loads(r.read())["coins"]
    return {s: c.get("volume") or 0 for s, c in coins.items()}

def pick(volumes, n, symbols=None):
    """The n most traded coins (or the given list). Bitcoin is always loaded for the market direction but only traded when it is in the list."""
    if symbols: return list(symbols)
    return [s for s, _ in sorted(volumes.items(), key=lambda kv: -(kv[1] or 0))[:n]]

def run(params, store, fetch=hx.download, volumes=None, now=None, log=print):
    """Run one job to the end. Returns the job id. params: days, coins, symbols (optional)."""
    now = now or int(time.time() * 1000)
    days = min(max(int(params.get("days", DEFAULTS["days"])), MIN_DAYS), MAX_DAYS)
    if volumes is None:
        try: volumes = local_coins()
        except Exception: volumes = {}
    names = pick(volumes, min(int(params.get("coins", DEFAULTS["coins"])), MAX_COINS), params.get("symbols"))
    if not names: raise ValueError("no coins to test (the platform is not answering and no symbols were given)")
    groups = learn.coin_groups(volumes) if volumes else {}
    start_eval = now - days * DAY
    job = store.new_job({"days": days, "coins": len(names), "symbols": names, "stride": 1}, len(names))
    errors, counts, all_end = [], {"signals": 0, "entered": 0, "expired": 0, "cancelled": 0, "skipped": 0, "open": 0}, start_eval
    n_trades, bars = 0, None
    store.update_job(job, pid=os.getpid())
    log(f"job {job}: {len(names)} coins, {days} days")
    try:
        btc = None
        try:
            b5 = hx.load_klines("BTCUSDT", "5m", start_eval - bt.WARMUP_DAYS * DAY, now, fetch)
            btc = bt.Trend(b5)
        except Exception as err:
            errors.append(f"BTCUSDT market direction unavailable: {err!r}")
        for k, sym in enumerate(names):
            store.update_job(job, done=k, current=sym, message=f"{sym}: downloading history", counts=counts, errors=errors)
            try:
                bars = hx.load_klines(sym, "5m", start_eval - bt.WARMUP_DAYS * DAY, now, fetch)
                fund = hx.load_funding(sym, start_eval - bt.WARMUP_DAYS * DAY, now, fetch)
                holes = hx.gaps(bars, bt.BASE_MS)
                if holes: errors.append(f"{sym}: {sum(n for _, n in holes)} missing 5m candles in {len(holes)} gaps (not filled with made up data)")
                all_end = max(all_end, bars[-1][0] + bt.BASE_MS)
                started = time.time()
                def progress(x, sym=sym, k=k):
                    store.update_job(job, current=sym, message=f"{sym}: replaying {x * 100:.0f}% ({k + 1} of {len(names)})")
                trades, c = bt.replay(sym, bars, fund, groups.get(sym, "other"), btc, max(start_eval, bars[0][0] + bt.WARMUP_DAYS * DAY), progress)
                store.add_trades(job, trades)
                n_trades += len(trades)
                for key in counts: counts[key] += c[key]
                log(f"{sym}: {len(bars)} candles, {c['signals']} signals, {len(trades)} trades, {time.time() - started:.0f} s")
            except Exception as err:
                errors.append(f"{sym}: {err!r}")
                log(f"{sym}: failed {err!r}")
            bars = None
        store.update_job(job, done=len(names), message="judging the rules", counts=counts, errors=errors)
        return finish(store, job, counts, start_eval, all_end, groups, errors, log)
    except BaseException as err:
        store.update_job(job, state="failed", message=f"stopped: {err!r}", finished=learndb.now_ms(), errors=errors)
        raise

def finish(store, job, counts, start_ms, end_ms, groups, errors, log=print):
    """Judge, build the version, decide about replacing the active one."""
    trades = store.trades(job)
    if not trades:
        store.update_job(job, state="failed", message="no trades were produced (no data could be loaded)", finished=learndb.now_ms(), errors=errors)
        return job
    rep, model = learn.report(trades, counts, start_ms, end_ms, len({t["symbol"] for t in trades}))
    cand = {"approved": rep["approved"], "groups": groups}
    active = store.active()
    promote, note, cs, as_ = learn.consider(cand, active["rules"] if active else None, trades, rep["c1"], rep["c2"])
    rep["decision"] = {"promoted": promote, "note": note, "candidate_test": cs, "active_test": as_, "replaced": active["id"] if active and promote else None}
    status = "active" if promote else "rejected"
    vid = store.add_version(job, status, note, rep, cand, None if model is None else {"model": model["model"], "eval": model["eval"]})
    store.prune()
    store.update_job(job, state="done", message=f"version {vid}: {note}", finished=learndb.now_ms(), counts=counts, errors=errors)
    log(f"version {vid} ({status}): {note}")
    return job

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=DEFAULTS["days"])
    ap.add_argument("--coins", type=int, default=DEFAULTS["coins"])
    ap.add_argument("--symbols", default="")
    ap.add_argument("--db", default=learndb.PATH)
    a = ap.parse_args(argv)
    store = learndb.Store(a.db)
    if store.running():
        print("another back test is already running"); return 1
    run({"days": a.days, "coins": a.coins, "symbols": [s for s in a.symbols.split(",") if s]}, store)
    return 0

if __name__ == "__main__":
    sys.exit(main())
