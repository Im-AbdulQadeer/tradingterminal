import asyncio, json, time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from . import auth, broker as paper
from .market import Market

market, broker, fails = None, None, {}

@asynccontextmanager
async def lifespan(app):
    global market, broker
    market = Market()
    task = asyncio.create_task(market.run())
    broker = paper.Broker()
    trader = asyncio.create_task(paper.run(broker, market))
    yield
    task.cancel()
    trader.cancel()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)

@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    local = path == "/status" and "x-forwarded-for" not in request.headers
    if path != "/login" and not local and not auth.valid(request.cookies.get("s")):
        return RedirectResponse("/login", 303) if path == "/" else JSONResponse({"error": "login"}, 401)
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

@app.get("/api/coins")
async def coins():
    return {"coins": market.status()["coins"]}

@app.get("/api/accounts")
async def accounts():
    try:
        with open("data/settings.json") as f: rate = json.load(f)["pkr_rate"]
    except FileNotFoundError:
        rate = 278  # owner's rate
    out = {"rate": rate}
    for name in ("A", "B"):
        s = broker.summary(name, int(time.time() * 1000))
        out[name] = {"balance": float(s["balance"]), "today": float(s["today_pnl"]), "open": len(s["open"])}
    return out

@app.get("/status")
async def status():
    return market.status()
