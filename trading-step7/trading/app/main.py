import asyncio, json, logging, os, signal, subprocess, sys, time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from . import auth, broker as paper, chart, engine as e, learn, learndb, overlays, runner
from .market import Market

market, broker, signals, fails = None, None, None, {}
log = logging.getLogger("uvicorn.error")

@asynccontextmanager
async def lifespan(app):
    global market, broker, signals
    market = Market()
    task = asyncio.create_task(market.run())
    broker = paper.Broker()
    trader = asyncio.create_task(paper.run(broker, market))
    signals = runner.Engine(market, broker, rules=learndb.Rules())
    workers = signals.tasks() + [asyncio.create_task(auto_learn())]
    yield
    task.cancel()
    trader.cancel()
    for w in workers: w.cancel()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)

@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    local = request.method == "GET" and "x-forwarded-for" not in request.headers  # only this server itself (check scripts)
    if path != "/login" and not local and not auth.valid(request.cookies.get("s")):
        page = path in ("/", "/upcoming", "/research", "/learning") or path.startswith("/coin/")
        return RedirectResponse("/login", 303) if page else JSONResponse({"error": "login"}, 401)
    return await call_next(request)

def form(error="", code=200):
    title = "Enter password" if auth.load() else "Create your password (8+ characters)"
    return HTMLResponse(f'<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">'
        '<meta name=color-scheme content="light dark"><title>Login</title>'
        f'<body style="font:18px system-ui;max-width:320px;margin:20vh auto;padding:16px"><form method=post><p>{title}</p>'
        '<input name=p type=password required style="width:100%;font:inherit;padding:10px;box-sizing:border-box">'
        f'<button style="width:100%;font:inherit;padding:10px;margin-top:10px">Open</button><p>{error}</p></form>', code)

@app.get("/login")
async def login_page():
    return form()

@app.post("/login")
async def login(request: Request):
    ip = request.client.host
    count, since = fails.get(ip, (0, 0))
    if count >= 5 and time.time() - since < 300:
        return form("Too many tries. Wait 5 minutes.", 429)
    password = parse_qs((await request.body()).decode()).get("p", [""])[0]
    if not auth.load():
        if len(password) < 8: return form("Use at least 8 characters.", 400)
        auth.create(password)
    elif not auth.check(password):
        fails[ip] = (count + 1, time.time())
        return form("Wrong password.", 401)
    fails.pop(ip, None)
    response = RedirectResponse("/", 303)
    response.set_cookie("s", auth.token(), max_age=30 * 86400, httponly=True, secure=True, samesite="strict")
    return response

@app.get("/")
async def home():
    return FileResponse("app/static/home.html")

# ---------------------------------------------------------------- learning (step 7)

LEARN_LIMIT = 700 * 1024 * 1024      # the back test process may use at most this much address space
WEEK_MS = 7 * 86_400_000

def settings():
    try:
        with open("data/settings.json") as f: return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}

def start_job(days, coins):
    """Start the back test as its own low priority process. Returns None when one is already running."""
    store = learndb.Store()
    try:
        if store.running(): return None
    finally: store.db.close()
    def limits():
        os.nice(15)
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (LEARN_LIMIT, LEARN_LIMIT))
        except Exception: pass
    log_file = open("data/backtest.log", "ab")
    p = subprocess.Popen([sys.executable, "-m", "app.btjob", "--days", str(days), "--coins", str(coins)], stdout=log_file, stderr=subprocess.STDOUT,
                         preexec_fn=limits, start_new_session=True)
    return p.pid

async def auto_learn():
    """Weekly retraining (brief B12.5). Only after the owner has run a back test once, so a fresh install never starts a heavy job by itself."""
    await asyncio.sleep(600)
    while True:
        try:
            store = learndb.Store()
            try: last, busy, job = store.last_finished(), store.running(), store.job()
            finally: store.db.close()
            if settings().get("learning_auto", True) and last and not busy and time.time() * 1000 - last > WEEK_MS:
                params = (job or {}).get("params") or {}
                start_job(params.get("days", 30), params.get("coins", 20))
        except Exception as err:
            log.warning("auto learning check: %r", err)
        await asyncio.sleep(3600)

def closed_trades(account):
    return [{"net": float(t["net"]), "opened": t["opened"], "closed": t["closed"], "kind": t.get("kind")} for t in broker.all if t["account"] == account and t["closed"] is not None]

@app.get("/learning")
async def learning_page():
    return FileResponse("app/static/learning.html")

@app.get("/api/learning")
async def api_learning(version: int | None = None):
    now = int(time.time() * 1000)
    store = learndb.Store()
    try:
        store.running()
        versions, active, job = store.versions(), store.active(), store.job()
        shown = store.version(version) if version else (active or (store.version(versions[0]["id"]) if versions else None))
    finally: store.db.close()
    ready = {a: learn.readiness(closed_trades(a), now, float(e.ACCOUNTS[a]["start"])) for a in ("A", "B")}
    for a in ready: ready[a]["opened"] = sum(1 for t in broker.all if t["account"] == a)
    return {"now": now, "job": job, "versions": versions, "active": active["id"] if active else None, "shown": shown["id"] if shown else None,
            "report": shown["report"] if shown else None, "readiness": ready, "auto": settings().get("learning_auto", True),
            "rules": {"gate_on": bool(active), "approved": len(active["rules"]["approved"]) if active else None},
            "model": None if not shown or not shown.get("model") else {"eval": shown["model"]["eval"]}}

@app.post("/api/learning/run")
async def api_learning_run(request: Request):
    try: body = await request.json()
    except ValueError: body = {}
    days = min(max(int(body.get("days", 30)), 10), 120)
    coins = min(max(int(body.get("coins", 20)), 1), 60)
    pid = await asyncio.to_thread(start_job, days, coins)
    if pid is None: return bad(409, "A back test is already running.")
    return {"ok": True, "pid": pid, "days": days, "coins": coins}

@app.post("/api/learning/cancel")
async def api_learning_cancel():
    store = learndb.Store()
    try:
        j = store.running()
        if not j: return bad(409, "No back test is running.")
        try:
            if j.get("pid"): os.kill(j["pid"], signal.SIGTERM)
        except ProcessLookupError: pass
        store.update_job(j["id"], state="cancelled", message="stopped by the owner", finished=learndb.now_ms())
    finally: store.db.close()
    return {"ok": True}

@app.post("/api/learning/rollback")
async def api_learning_rollback():
    store = learndb.Store()
    try: vid = store.rollback()
    finally: store.db.close()
    if vid is None: return bad(409, "There is no earlier version to go back to.")
    return {"ok": True, "active": vid}

@app.get("/upcoming")
async def upcoming_page():
    return FileResponse("app/static/upcoming.html")

@app.get("/research")
async def research_page():
    return FileResponse("app/static/research.html")

@app.get("/api/signals")
async def api_signals(account: str = "A"):
    """One small card per coin: signal word, score, countdown end (server clock), open P/L. Countdowns use `now` from here."""
    if account not in ("A", "B"): return bad(404, "Unknown account")
    now = int(time.time() * 1000)
    return {"now": now, "cards": signals.cards(account, now), "ready": sum(1 for s in market.coins if signals.view.get(s)), "total": len(market.coins)}

@app.get("/api/signal/{symbol}")
async def api_signal(symbol: str, account: str = "A"):
    if not known(symbol) or account not in ("A", "B"): return bad(404, "Unknown coin or account")
    return signals.detail(symbol, account, int(time.time() * 1000))

@app.get("/api/upcoming")
async def api_upcoming():
    now = int(time.time() * 1000)
    return {"now": now, **signals.upcoming(now)}

@app.get("/api/research")
async def api_research():
    return signals.research(int(time.time() * 1000))

@app.get("/api/coins")
async def coins():
    return {"coins": market.status()["coins"]}

def pkr_rate():
    try:
        with open("data/settings.json") as f: return json.load(f)["pkr_rate"]
    except FileNotFoundError:
        return 278  # owner's rate

@app.get("/coin/{symbol}")
async def coin_page(symbol: str):
    return FileResponse("app/static/coin.html")

def known(symbol): return symbol in market.coins or symbol in market.removed

def bad(code, text): return JSONResponse({"error": text}, code)

@app.get("/api/candles/{symbol}")
async def candles(symbol: str, tf: str = "15m", end: int | None = None):
    if not known(symbol) or tf not in chart.TF: return bad(404, "Unknown coin or timeframe")
    try:
        return {"bars": await chart.history(market, symbol, tf, end)}
    except chart.Busy:
        return bad(429, "Binance request limit is nearly used. Try again in a minute.")
    except Exception as err:
        log.warning("candles %s %s: %r", symbol, tf, err)
        return bad(502, "Candles unavailable from Binance")

@app.get("/api/overlays/{symbol}")
async def chart_overlays(symbol: str, tf: str = "15m", bars: int = 499):
    """Everything the chart can draw for the closed candles (step 5E): indicator lines, zones, gaps, patterns, arrows."""
    if not known(symbol) or tf not in chart.TF: return bad(404, "Unknown coin or timeframe")
    try:
        return await overlays.get(market, symbol, tf, max(1, min(bars, overlays.PAGE * overlays.MAX_PAGES)))
    except chart.Busy:
        return bad(429, "Binance request limit is nearly used. Try again in a minute.")
    except Exception as err:
        log.warning("overlays %s %s: %r", symbol, tf, err)
        return bad(502, "Indicators unavailable (candles could not be loaded from Binance)")

@app.get("/api/coin/{symbol}")
async def coin(symbol: str, tf: str = "15m", account: str = "A"):
    if not known(symbol) or tf not in chart.TF or account not in ("A", "B"): return bad(404, "Unknown coin, timeframe or account")
    now = int(time.time() * 1000)
    bars, source = None, None
    try:
        bars, source = await chart.live(market, symbol, tf)
    except Exception as err:  # chart keeps its last bars; prices below stay live
        log.warning("live bars %s %s: %r", symbol, tf, err)
    r = market.rules.get(symbol)
    return {"coin": market.status()["coins"].get(symbol), "removed": market.removed.get(symbol), "bars": bars, "source": source,
            "tick": format(r["tick"].normalize(), "f") if r else None, "rate": pkr_rate(), **broker.coin_view(account, symbol, now)}

@app.get("/api/accounts")
async def accounts():
    rate = pkr_rate()
    out = {"rate": rate}
    for name in ("A", "B"):
        s = broker.summary(name, int(time.time() * 1000))
        out[name] = {"balance": float(s["balance"]), "today": float(s["today_pnl"]), "open": len(s["open"])}
    return out

app.mount("/static", StaticFiles(directory="app/static"), name="static")

@app.get("/status")
async def status():
    return market.status()
