import asyncio, json, logging, time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from . import auth, broker as paper, chart, overlays, runner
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
    signals = runner.Engine(market, broker)
    workers = signals.tasks()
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
        page = path in ("/", "/upcoming", "/research") or path.startswith("/coin/")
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
