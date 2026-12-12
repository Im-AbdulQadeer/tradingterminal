"""Check the running service and compare its prices with Binance."""
import json, sys, time, urllib.request
from collections import Counter
from app.market import get

data = {}
for _ in range(45):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/status", timeout=5) as r: data = json.load(r)
        coins = data["coins"]
        if coins and sum(not c["delayed"] for c in coins.values()) >= 0.9 * len(coins): break
    except Exception:
        pass
    time.sleep(2)
if data.get("app") != "paper-trading" or not data["coins"]:
    sys.exit("RESULT: FAIL - service not ready. Run: journalctl -u trading -n 30")
coins = data["coins"]
fresh = sum(not c["delayed"] for c in coins.values())
print(f"coins kept {len(coins)}, fresh {fresh}, delayed {len(coins) - fresh}, removed {len(data['removed'])}")
for why, n in Counter(data["removed"].values()).most_common(): print(f"  removed {n}: {why}")
good = 0
names = [s for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XAUUSDT") if s in coins]
for s in names:
    ok = False
    for _ in range(8):                          # a coin that has just reconnected may show no price for a few seconds: ask again
        real = float(get(f"/fapi/v1/ticker/price?symbol={s}")["price"])
        with urllib.request.urlopen("http://127.0.0.1:8000/status", timeout=5) as r: c = json.load(r)["coins"][s]
        ok = c["price"] is not None and not c["delayed"] and abs(c["price"] - real) / real < 0.003
        if ok: break
        time.sleep(2)
    good += ok
    print(f"{'PASS' if ok else 'FAIL'} {s}: ours {c['price']} Binance {real}")
passed = names and good == len(names) and fresh >= 0.9 * len(coins)
print("RESULT: Live data OK" if passed else "RESULT: FAIL")
sys.exit(0 if passed else 1)
