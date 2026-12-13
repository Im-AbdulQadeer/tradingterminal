"""Run one Time Machine job (step 20, part 9): download the last 60 days of 5 minute Binance Futures candles for one
coin, replay the plan, save the run. Runs as its own low-priority process (started from the Learning page), so a long
replay never slows the trading loop.

    python -m app.tmjob --run 3 --coin BTCUSDT --side long --entry 100 --target 106 --stop 98 --leverage 3 --margin 10
"""
import argparse, sys, time
from . import history as hx, timemachine as tm

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=int, required=True)
    ap.add_argument("--coin", required=True)
    ap.add_argument("--side", required=True, choices=("long", "short"))
    ap.add_argument("--entry", type=float, required=True)
    ap.add_argument("--target", type=float, required=True)
    ap.add_argument("--stop", type=float, required=True)
    ap.add_argument("--leverage", type=float, default=3)
    ap.add_argument("--margin", type=float, default=10)
    ap.add_argument("--n", type=int, default=tm.MAX_REPLAYS)
    ap.add_argument("--seed", type=int, default=12345)
    ap.add_argument("--db", default=tm.PATH)
    a = ap.parse_args(argv)
    store = tm.Store(a.db)
    plan = {"coin": a.coin, "side": a.side, "entry": a.entry, "target": a.target, "stop": a.stop,
            "leverage": a.leverage, "margin": a.margin}
    try:
        now = int(time.time() * 1000)
        bars = hx.load_klines(a.coin, "5m", now - tm.DAYS * 86_400_000, now)
        stats = tm.run(bars, plan, n=a.n, seed=a.seed)
        store.finish_run(a.run, stats, "done")
        s = stats["sim"]
        print(f"run {a.run}: {s['n']} replays over {stats['bars']} candles, target {s['target_pct']}%, stop {s['stop_pct']}%, "
              f"liquidation {s['liquidation_pct']}%, expectancy {s['expectancy']} USDT")
        return 0
    except Exception as err:
        store.finish_run(a.run, {"error": repr(err)}, "failed")
        print(f"run {a.run} failed: {err!r}")
        return 1

if __name__ == "__main__":
    sys.exit(main())
