"""Engine test on real Binance data, in a memory-only database: nothing is added to your accounts."""
import sys, time
from app import engine as e
from app.broker import Broker
from app.market import get

info = {s["symbol"]: s for s in get("/fapi/v1/exchangeInfo")["symbols"]}
ok = True
for symbol in ("BTCUSDT", "SOLUSDT"):
    r = e.rules(info[symbol])
    b = get(f"/fapi/v1/ticker/bookTicker?symbol={symbol}")
    bid, ask = float(b["bidPrice"]), float(b["askPrice"])
    change = float(get(f"/fapi/v1/ticker/24hr?symbol={symbol}")["priceChangePercent"])
    last = get(f"/fapi/v1/fundingRate?symbol={symbol}&limit=1")[-1]
    for account in ("A", "B"):
        try:
            t = Broker(":memory:").open(account, symbol, "long", ask * 0.98, ask * 1.04, 70, bid, ask, r,
                                        {"change": change, "delayed": False}, int(time.time() * 1000))
        except e.Skip as why:
            print(f"SKIP {account} {symbol}: {why}")
            ok = ok and not (account == "A" and symbol == "SOLUSDT")
            continue
        now = e.close_trade(t, "test", bid, ask, r["tick"])
        funding = e.funding_paid({**t, "opened": last["fundingTime"] - 1}, [last], last["fundingTime"])
        print(f"TEST {account} {symbol}: entry {t['entry']}, {t['leverage']}x, margin {t['margin']:.3f}, "
              f"size {t['notional']:.2f}, close now {now['net']:.4f}, last funding {funding:.5f} USDT")
print("RESULT: Engine OK" if ok else "RESULT: Engine FAIL")
sys.exit(0 if ok else 1)
