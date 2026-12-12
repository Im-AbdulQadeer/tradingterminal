"""Step 1: public Binance Futures connection test. No API key, no orders."""
import json, os, platform, shutil, sys, time, urllib.error, urllib.request

REST = os.environ.get("REST_BASE", "https://fapi.binance.com")
WS = os.environ.get("WS_BASE", "wss://fstream.binance.com")
HISTORY = ("https://data.binance.vision/data/futures/um/monthly/klines/"
           "BTCUSDT/1m/BTCUSDT-1m-2025-01.zip")

def explain(error):
    code = getattr(error, "code", None) or getattr(getattr(error, "response", None), "status_code", None)
    hint = {451: "Binance blocks this server's country. Use another region.",
            403: "Request blocked by Binance firewall or a proxy.",
            418: "IP temporarily banned for too many requests.",
            429: "Rate limit hit. Wait and retry."}.get(code)
    return f"HTTP {code}: {hint}" if hint else f"{type(error).__name__}: {error}"

def get_json(path):
    with urllib.request.urlopen(REST + path, timeout=15) as r:
        return json.load(r)

def server_time():
    start = time.time()
    server = get_json("/fapi/v1/time")["serverTime"]
    drift = abs(server - (start + time.time()) / 2 * 1000)
    if drift > 1000:
        raise ValueError(f"server clock is wrong by {drift:.0f} ms; turn on time sync")
    return f"clock difference {drift:.0f} ms"

def contracts():
    n = sum(1 for s in get_json("/fapi/v1/exchangeInfo")["symbols"]
            if s.get("contractType") == "PERPETUAL" and s.get("quoteAsset") == "USDT"
            and s.get("status") == "TRADING")
    if not n:
        raise ValueError("no trading USDT perpetuals returned")
    return f"{n} USDT perpetuals (before safety filter)"

def candles():
    rows = get_json("/fapi/v1/klines?symbol=BTCUSDT&interval=1m&limit=2")
    return f"BTCUSDT last 1m close {float(rows[-1][4])}"

def best_price():
    d = get_json("/fapi/v1/ticker/bookTicker?symbol=BTCUSDT")
    bid, ask = float(d["bidPrice"]), float(d["askPrice"])
    if not 0 < bid <= ask:
        raise ValueError(f"bad bid/ask {bid}/{ask}")
    return f"bid {bid} ask {ask}"

def stream(route, names, seconds=15):
    from websockets.sync.client import connect
    waiting, end = set(names), time.time() + seconds
    with connect(f"{WS}/{route}/stream?streams={'/'.join(names)}", open_timeout=10) as ws:
        while waiting:
            left = end - time.time()
            if left <= 0:
                raise TimeoutError("no data from " + ", ".join(sorted(waiting)))
            try:
                waiting.discard(json.loads(ws.recv(timeout=left)).get("stream"))
            except TimeoutError:
                raise TimeoutError("no data from " + ", ".join(sorted(waiting)))
    return f"{len(names)} stream(s) received"

def history():
    with urllib.request.urlopen(urllib.request.Request(HISTORY, method="HEAD"), timeout=15):
        return "history download reachable"

CHECKS = [
    ("REST time", server_time), ("REST contracts", contracts),
    ("REST candles", candles), ("REST best price", best_price),
    ("Live market stream", lambda: stream("market", ["btcusdt@aggTrade", "btcusdt@markPrice@1s", "btcusdt@kline_1m"])),
    ("Live public stream", lambda: stream("public", ["btcusdt@bookTicker"])),
    ("Historical data", history),
]

def run(checks):
    failed = 0
    for name, check in checks:
        try:
            print(f"PASS  {name}: {check()}", flush=True)
        except Exception as e:
            failed += 1
            print(f"FAIL  {name}: {explain(e)}", flush=True)
    return failed

def system_info():
    try:
        ram = f"{os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1e9:.1f} GB"
    except (ValueError, OSError, AttributeError):
        ram = "Unavailable"
    return (f"Python {platform.python_version()} | {platform.system()} {platform.machine()} | "
            f"RAM {ram} | free disk {shutil.disk_usage('.').free / 1e9:.1f} GB | "
            f"systemd {'yes' if os.path.isdir('/run/systemd/system') else 'no'}")

if __name__ == "__main__":
    print(system_info())
    failed = run(CHECKS)
    print("RESULT: Binance access CONFIRMED" if not failed else f"RESULT: {failed} check(s) FAILED")
    sys.exit(1 if failed else 0)
