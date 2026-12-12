import asyncio, json, logging, os, signal, subprocess, sys, time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from . import auth, backup, broker as paper, chart, engine as e, knowledge, learn, learndb, learnlog, overlays, reports, runner, tradelog
from .market import Market

market, broker, signals, fails, report_store = None, None, None, {}, None
log = logging.getLogger("uvicorn.error")

@asynccontextmanager
async def lifespan(app):
    global market, broker, signals, report_store
    market = Market()
    task = asyncio.create_task(market.run())
    broker = paper.Broker()
    trader = asyncio.create_task(paper.run(broker, market))
    signals = runner.Engine(market, broker, rules=learndb.Rules())
    report_store = reports.Store()
    workers = signals.tasks() + [asyncio.create_task(auto_learn()), asyncio.create_task(auto_reports()), asyncio.create_task(auto_backup())]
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
        page = path in ("/", "/upcoming", "/research", "/learning", "/history", "/reports", "/knowledge") or path.startswith("/coin/")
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

# ---------------------------------------------------------------- history, reports, knowledge, backup (step 8)

def rows_of(account):
    return tradelog.closed_rows(broker.all, account)

def check_account(account):
    return account in ("A", "B")

def filters(coin, side, result, kind, reason, strategy, days):
    return dict(coin=coin[:20], side=side if side in ("long", "short") else "", result=result if result in ("win", "loss", "flat") else "",
                kind=kind if kind in ("STRONG", "PRACTICE") else "", reason=reason[:30], strategy=strategy[:4], days=min(max(days, 0), 3650))

@app.get("/history")
async def history_page():
    return FileResponse("app/static/history.html")

@app.get("/api/history")
async def api_history(account: str = "A", coin: str = "", side: str = "", result: str = "", kind: str = "", reason: str = "", strategy: str = "",
                      days: int = 0, limit: int = 100, offset: int = 0):
    if not check_account(account): return bad(404, "Unknown account")
    now = int(time.time() * 1000)
    rows = tradelog.pick(rows_of(account), now, **filters(coin, side, result, kind, reason, strategy, days))
    limit, offset = min(max(limit, 1), 500), max(offset, 0)
    return {"now": now, "rate": pkr_rate(), "account": account, "total": len(rows), "offset": offset, "rows": rows[offset:offset + limit],
            "summary": tradelog.stats(rows, float(e.ACCOUNTS[account]["start"])), "mistakes": tradelog.tag_table(rows),
            "open": sum(1 for t in broker.live if t["account"] == account)}

@app.get("/api/history.csv")
async def api_history_csv(account: str = "A", coin: str = "", side: str = "", result: str = "", kind: str = "", reason: str = "", strategy: str = "", days: int = 0):
    if not check_account(account): return bad(404, "Unknown account")
    now = int(time.time() * 1000)
    rows = tradelog.pick(rows_of(account), now, **filters(coin, side, result, kind, reason, strategy, days))
    name = f"trades_account_{account}_{tradelog.day_text(tradelog.pkt_day(now))}.csv"
    return Response(tradelog.csv_text(rows, float(pkr_rate())), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})

@app.get("/api/history/{trade_id}")
async def api_history_trade(trade_id: int, account: str = "A"):
    if not check_account(account): return bad(404, "Unknown account")
    t = next((t for t in broker.all if t["id"] == trade_id and t["account"] == account and t["closed"] is not None and t["net"] is not None), None)
    if t is None: return bad(404, "No finished trade with this number")
    return {"rate": pkr_rate(), "trade": tradelog.detail(t)}

@app.get("/reports")
async def reports_page():
    return FileResponse("app/static/reports.html")

@app.get("/api/reports")
async def api_reports(account: str = "A", kind: str = "daily"):
    if not check_account(account) or kind not in ("daily", "weekly"): return bad(404, "Unknown account or kind")
    now = int(time.time() * 1000)
    return {"now": now, "rate": pkr_rate(), "account": account, "kind": kind, "live": reports.live(rows_of(account), signals.book.shadows, account, kind, now),
            "list": report_store.listing(kind, account)}

@app.get("/api/report")
async def api_report(account: str = "A", kind: str = "daily", period: str = ""):
    if not check_account(account) or kind not in ("daily", "weekly"): return bad(404, "Unknown account or kind")
    rep = report_store.get(kind, account, period[:10])
    if rep is None: return bad(404, "No such report")
    return {"rate": pkr_rate(), "report": rep}

@app.get("/knowledge")
async def knowledge_page():
    return FileResponse("app/static/knowledge.html")

@app.get("/api/knowledge")
async def api_knowledge():
    store = learndb.Store()
    try:
        v = store.active()
        if v is None:
            versions = store.versions()
            v = store.version(versions[0]["id"]) if versions else None
    finally: store.db.close()
    live = {a: rows_of(a) for a in ("A", "B")}
    out = knowledge.build(v["report"] if v else None, None if not v else {"id": v["id"], "status": v["status"], "created": v["created"]}, live, signals.book.shadows)
    return {"now": int(time.time() * 1000), **out}

@app.get("/api/learning/changes")
async def api_learning_changes():
    store = learndb.Store()
    try: versions = store.versions(True)
    finally: store.db.close()
    return {"changes": learnlog.changes(versions)}

@app.get("/api/learning/export.csv")
async def api_learning_export(version: int | None = None):
    store = learndb.Store()
    try:
        v = store.version(version) if version else (store.active() or (store.version(store.versions()[0]["id"]) if store.versions() else None))
    finally: store.db.close()
    if v is None: return bad(404, "No rule version yet")
    return Response(learnlog.rules_csv(v), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="rules_version_{v["id"]}.csv"'})

async def auto_reports():
    """Writes the daily and weekly reports at 00:05 Pakistan time, and any that were missed while the service was down."""
    await asyncio.sleep(20)
    while True:
        try:
            now = int(time.time() * 1000)
            made = reports.generate(report_store, broker.all, signals.book.shadows, now)
            if len(made) > 4:                              # first start after an update: one line, not a flood
                signals.book.event("report", f"{len(made)} daily and weekly reports were written (days that had no report yet)", now, None, quiet=False)
            else:
                for kind, account, label in made:
                    signals.book.event("report", f"{kind.capitalize()} report is ready: {label} (Account {account})", now, None, account=account, quiet=False)
        except Exception as err:
            log.warning("reports: %r", err)
        await asyncio.sleep(60)

async def auto_backup():
    """One backup of the databases per Pakistan day, after 00:10 (the first check after that), keeping 7 days."""
    await asyncio.sleep(120)
    while True:
        try:
            now = int(time.time() * 1000)
            if (now + tradelog.PKT_MS) % tradelog.DAY >= 10 * 60_000 and not backup.done_today(now_ms=now):
                folder, copied = await asyncio.to_thread(backup.run, "data", now)
                log.info("backup %s: %s", folder, ", ".join(copied))
        except Exception as err:
            log.warning("backup: %r", err)
        await asyncio.sleep(600)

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
