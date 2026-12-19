import asyncio, json, logging, os, re, signal, subprocess, sys, time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from . import admin, auth, backup, broker as paper, chart, chat, coinstats, engine as e, icons, knowledge, learn, learndb, learnlog, lengths, lifecycle, livenews, news as newsmod, ops, overlays, plan, push, reports, runner, signals as sg, timemachine as tm, tradelog, viewers, vpages, vshield
from .market import Market

market, broker, signals, fails, report_store, notifier, monitor = None, None, None, {}, None, None, None
life_store, life_stages = None, None       # step 20: the strategy stages (data/lifecycle.db, not in the daily backup)
live_news = livenews.Store()                       # step 16: headlines for reading only (coin page, Research page); nothing in trading reads it
log = logging.getLogger("uvicorn.error")

@asynccontextmanager
async def lifespan(app):
    global market, broker, signals, report_store, notifier, monitor, life_store, life_stages
    monitor = ops.Monitor()
    monitor.start_logging()                        # every WARNING / ERROR of the platform is counted in data/ops.db (step 10)
    admin.cleanup()                        # drop the test rows the check scripts recorded
    boot = monitor.boot()
    if boot["clean"] == 0:
        log.warning("the service started after an unclean stop; it was down about %.1f minutes", (boot["down_ms"] or 0) / 60000)
    market = Market()
    broker = paper.Broker()
    life_store = lifecycle.Store()                 # step 20: strategy stages and their history
    seeded = life_store.seed_owner_stages()        # step 21, once: S1 to S9 shadow, S10 Trend Momentum (6T) deployed; later owner choices stand
    if seeded: log.info("step 21 strategy stages seeded: %s", seeded)
    life_stages = lifecycle.Stages(life_store)
    signals = runner.Engine(market, broker, rules=learndb.Rules(), stages=life_stages)
    report_store = reports.Store()
    try: keys = push.load_vapid()
    except Exception as err:                       # push stays off, the rest of the platform runs
        log.warning("push keys unavailable: %r", err)
        keys = None
    notifier = push.Notifier(push.Store(), vapid=keys, rate=lambda: pkr_rate(), boot_ms=ops.BOOT_MS, viewer_targets=viewers.push_targets)
    signals.on_signal = notifier.wake_up     # step 29: signal notification at once, within about a second
    sup = lambda name, factory: ops.supervise(name, factory, monitor.crash)   # a loop that dies is logged, counted and started again
    workers = [sup("market", market.run), sup("broker", lambda: paper.run(broker, market))]
    workers += [sup(name, getattr(signals, name)) for name in ("loader", "worker", "deriv", "news_loop")]
    workers += [sup("auto_learn", auto_learn), sup("auto_reports", auto_reports), sup("auto_backup", auto_backup), sup("auto_lifecycle", auto_lifecycle),
                sup("notifier", lambda: notifier.run(lambda: signals.book, lambda: broker, delayed_ratio)),
                sup("monitor", lambda: monitor.run(ops_state))]
    workers.append(sup("live_news", lambda: livenews.loop(live_news, lambda: {newsmod.base_of(s) for s in list(market.coins) + list(market.removed)})))
    yield
    for w in workers: w.cancel()
    monitor.goodbye()                              # tells the next start that this stop was clean
    monitor.stop_logging()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

class ViewerShield:
    """Step 33: every JSON answer to a viewer goes through vshield.shape() before it leaves the server, so a field that belongs to our
    techniques (strategy, score parts, entry reasons, exit rules, mistakes, learning) is not sent to a viewer at all, whatever route made the
    answer. Pure ASGI and added before GZip, so it sees the plain body. It fails closed: an answer it cannot read is not sent. The owner's
    answers are not touched (the guard below puts the viewer on the request; without one this does nothing)."""
    def __init__(self, inner): self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http": return await self.inner(scope, receive, send)
        held = {}

        async def out(message):
            if message["type"] == "http.response.start":
                json_answer = any(k.lower() == b"content-type" and v.startswith(b"application/json") for k, v in message.get("headers") or [])
                if json_answer and (scope.get("state") or {}).get("viewer"):
                    held["start"], held["body"] = message, []
                    return
            elif message["type"] == "http.response.body" and "start" in held:
                held["body"].append(message.get("body", b""))
                if message.get("more_body"): return
                try: body = json.dumps(vshield.shape(scope["path"], json.loads(b"".join(held["body"]))), separators=(",", ":")).encode()
                except Exception: body = b'{"error":"Not available."}'
                headers = [(k, v) for k, v in held["start"]["headers"] if k.lower() != b"content-length"] + [(b"content-length", str(len(body)).encode())]
                start = held.pop("start")
                await send({**start, "headers": headers})
                return await send({"type": "http.response.body", "body": body})
            await send(message)

        await self.inner(scope, receive, out)

app.add_middleware(ViewerShield)
app.add_middleware(GZipMiddleware, minimum_size=1000)

PUBLIC = ("/about", "/static/theme.css", "/login", "/manifest.webmanifest", "/sw.js", "/offline")      # needed before login (install, offline page, service worker); no private data
HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
           "Strict-Transport-Security": "max-age=31536000", "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}
PAGES = ("/", "/upcoming", "/trades", "/research", "/learning", "/history", "/reports", "/knowledge", "/notifications", "/strategies", "/performance")
CHAT_PRIVATE = ("/chat", "/api/chat")      # the owner's AI chat (step 15): page and questions need the owner's own login, the local shortcut does not apply

def client_ip(request):
    """Caddy puts the real visitor address in X-Forwarded-For (the service itself only listens on 127.0.0.1)."""
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "local")

COOKIE = dict(secure=True, httponly=True, samesite="strict")

def who(request):
    """The viewer of this request (a dict with email and accounts), or None for the owner and for visitors."""
    return getattr(request.state, "viewer", None)

def seen_accounts(request):
    v = who(request)
    return v["accounts"] if v else ("A", "B")

@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    local = request.method == "GET" and "x-forwarded-for" not in request.headers  # only this server itself (check scripts)
    token = request.cookies.get("s")
    open_path = path in PUBLIC or path.startswith("/icons/")
    ok = auth.valid(token)
    if ok and token:
        ok = admin.touch(token, client_ip(request), request.headers.get("user-agent", ""))
        if ok and (path in PAGES or path in ("/admin", "/chat") or path.startswith("/coin/")): admin.log(client_ip(request), token, "viewed " + path, request.headers.get("user-agent", ""))
    viewer, why, vtoken = None, None, request.cookies.get("v")       # a viewer session (step 14); the owner's session always comes first
    if vtoken and not ok: viewer, why = viewers.session(vtoken, client_ip(request), request.headers.get("user-agent", ""))
    request.state.viewer = viewer
    request.state.owner = bool(ok)                                   # step 33: the public About page is the owner's page only for the owner
    if path.startswith(("/admin", "/api/admin", "/static/admin")) or path in CHAT_PRIVATE: local = False      # admin and chat need a real session, always
    if viewer and not open_path:                                     # a viewer may open only what viewers.allowed names, never more
        if viewers.allowed(viewer, request.method, path, request.query_params):
            response = await call_next(request)
        elif request.method == "GET" and (path in PAGES or path == "/admin" or path.startswith("/coin/")):     # a page of the owner: back to Home
            response = RedirectResponse("/", 303)
        else:
            response = JSONResponse({"error": "This is not available for viewer accounts."}, 403)
    elif open_path or local or ok:
        response = await call_next(request)
    elif path in ("/admin", "/chat") or path in PAGES or path.startswith("/coin/"):
        response = RedirectResponse("/login", 303)
    else:
        response = JSONResponse({"error": "login"}, 401)
    if vtoken and not ok and viewer is None:                         # the viewer session is over: say why on the login page
        response.delete_cookie("v", **COOKIE)
        if why in viewers.WHY and path != "/login": response.set_cookie("vwhy", why, max_age=300, **COOKIE)
    for k, v in HEADERS.items(): response.headers.setdefault(k, v)
    if path.startswith("/static/") and "v=" in request.url.query:   # step 29: versioned style/script files never change under that name
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response

NOCOPY = "['contextmenu','copy','cut','selectstart','dragstart'].forEach(function(n){document.addEventListener(n,function(e){if(!(e.target.closest&&e.target.closest('input,textarea')))e.preventDefault()})});"
LOGIN_CSS = ("*{box-sizing:border-box}body{user-select:none;-webkit-user-select:none}input{user-select:text;-webkit-user-select:text}"
             ":root{--bg:#07080d;--card:rgba(34,36,46,.62);--edge:rgba(255,255,255,.10);--field:#1f222c;--line:#2b2e3a;--ink:#f5f5f7;--dim:#9b9ba8;--accent:#0a84ff;--bad:#ff453a;"
             "--fx:radial-gradient(70vw 55vh at 8% -8%,#0a84ff38,transparent 62%),radial-gradient(55vw 50vh at 104% 4%,#bf5af230,transparent 62%),radial-gradient(70vw 55vh at 55% 112%,#30d15822,transparent 62%)}"
             ":root[data-theme=light]{--bg:#f2f2f7;--card:rgba(255,255,255,.72);--edge:rgba(255,255,255,.95);--field:#f2f3f8;--line:#e2e4ec;--ink:#1c1c1e;--dim:#636368;--accent:#0066d6;--bad:#d1202f;"
             "--fx:radial-gradient(70vw 55vh at 8% -8%,#0a84ff2c,transparent 62%),radial-gradient(55vw 50vh at 104% 4%,#bf5af220,transparent 62%),radial-gradient(70vw 55vh at 55% 112%,#30d1581c,transparent 62%)}"
             "html{background:var(--bg)}body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;padding:24px 18px;font:16px/1.5 -apple-system,BlinkMacSystemFont,'SF Pro Text',Manrope,system-ui,'Segoe UI',Roboto,sans-serif;"
             "letter-spacing:-.011em;-webkit-font-smoothing:antialiased;color:var(--ink);background:var(--fx),var(--bg);background-attachment:fixed}"
             ".wrap{width:100%;max-width:380px;display:grid;gap:22px;justify-items:center}"
             ".logo{display:block;width:140px;height:28px}.logo.lt,:root[data-theme=light] .logo.dk{display:none}:root[data-theme=light] .logo.lt{display:block}"
             ".box{width:100%;padding:28px 24px 22px;display:grid;gap:14px;background:var(--card);border:1px solid var(--edge);border-radius:30px;"
             "-webkit-backdrop-filter:blur(26px) saturate(1.6);backdrop-filter:blur(26px) saturate(1.6);box-shadow:inset 0 1px 0 rgba(255,255,255,.08),0 24px 60px -28px #000}"
             "h1{font-size:26px;line-height:1.15;letter-spacing:-.03em;margin:0;text-align:center}.sub{margin:-6px 0 4px;text-align:center;color:var(--dim);font-size:15px}"
             "form{display:grid;gap:12px;margin:0}"
             "input,button{font:inherit;width:100%;min-height:50px;padding:12px 18px;border-radius:999px;border:1px solid var(--line);background:var(--field);color:inherit}"
             "input:focus{outline:0;border-color:var(--accent);box-shadow:0 0 0 3px #0a84ff33}input::placeholder{color:var(--dim)}"
             "button{border:0;background:linear-gradient(135deg,#1a7cff,#0a5fd8);color:#fff;font-weight:700;cursor:pointer;box-shadow:0 10px 22px -12px #0a84ff}button:active{transform:scale(.98)}"
             ".err{margin:0;min-height:0;text-align:center;font-size:14px;color:var(--bad)}.err:empty{display:none}"
             ".owner{width:100%;margin-top:2px;padding-top:14px;border-top:1px solid var(--line);font-size:14px}"
             ".owner summary{cursor:pointer;list-style:none;text-align:center;color:var(--dim);font-weight:600;padding:6px}.owner summary::-webkit-details-marker{display:none}"
             ".owner summary:hover,.owner[open] summary{color:var(--ink)}.owner form{margin-top:10px}.owner p.hint{margin:6px 0 0;text-align:center;color:var(--dim)}"
             ".owner input,.owner button{min-height:42px;padding:8px 16px;font-size:15px}.owner button{background:var(--field);color:var(--ink);border:1px solid var(--line);box-shadow:none}"
             ".more{display:flex;gap:18px;justify-content:center;font-size:13.5px}.more a{color:var(--dim);text-decoration:none}.more a:hover{color:var(--ink)}")

def form(error="", code=200, viewer=True, owner=False):
    """The login page (step 24). It always starts with the viewer login (email and password); the owner's password login is the smaller
    option below it. `viewer` / `owner` say where an error message belongs; `owner` also opens the owner part (and gives the page its install files:
    viewers cannot install the app, so the viewer-first page has none). With no owner password yet, the owner part is open and asks to create one."""
    setup = not auth.load()
    opened = owner or setup
    msg = lambda text, mine: f'<p class=err role=alert>{text if mine else ""}</p>'
    head = '<meta name=theme-color content="#07080d">' + ('<link rel=manifest href=/manifest.webmanifest>' if opened else "")
    title = "Enter password" if not setup else "Create your password (8+ characters)"
    logo = '<img class="logo dk" src="/icons/logo.png?v=2" alt="Zero Money Trading Terminal"><img class="logo lt" src="/icons/logo-light.png?v=2" alt="Zero Money Trading Terminal">'
    viewer_form = ('<h1>Welcome back</h1><p class=sub>Sign in to watch the terminal</p>'
                   '<form method=post><input name=e type=email required ' + ('' if opened else 'autofocus ') + 'autocomplete=username placeholder=Email aria-label=Email>'
                   '<input name=p type=password required autocomplete=current-password placeholder=Password aria-label=Password><input name=v type=hidden value=1>'
                   f'<button>Sign in</button></form>{msg(error, not owner)}')
    owner_form = (f'<details class=owner{" open" if opened else ""}><summary>Owner login</summary>'
                  f'<form method=post><p class=hint>{title}</p><input name=p type=password required {"autofocus " if opened else ""}autocomplete=current-password placeholder=Password aria-label="Owner password">'
                  f'<button>Open</button></form>{msg(error, owner)}</details>')
    return HTMLResponse(f'<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">'
        f'<meta name=color-scheme content="light dark"><link rel=icon href=/icons/192.png?v=2>{head}<title>Login</title>'
        f'{THEME_BOOT}<style>{LOGIN_CSS}</style><body><div class=wrap>{logo}<div class=box>{viewer_form}{owner_form}</div>'
        f'<div class=more><a href=/about>About</a></div></div><script>{NOCOPY}</script>', code)

@app.get("/login")
async def login_page(request: Request):
    why = request.cookies.get("vwhy")
    response = form(viewers.WHY.get(why, ""), owner=request.query_params.get("as") == "owner" and why not in viewers.WHY)
    if why: response.delete_cookie("vwhy", **COOKIE)
    return response

def viewer_login(request, ip, body):
    """Email and password of a viewer. The wrong-tries lock works like the owner's, counted per visitor address on its own counter
    (so a viewer who logs in correctly cannot wash away tries made against the owner's password)."""
    agent, key = request.headers.get("user-agent", ""), "v-" + ip
    count, since = fails.get(key, (0, 0))
    if time.time() - since >= 300: count = 0
    if count >= 5: return form("Too many tries. Wait 5 minutes.", 429)
    result = viewers.login(body.get("e", [""])[0], body.get("p", [""])[0], ip, agent)
    if not result["ok"]:
        if result["error"] == "expired": return form(viewers.WHY["expired"], 403)
        fails[key] = (count + 1, time.time())
        admin.log(ip, None, "viewer login: wrong email or password", agent)
        return form("Wrong email or password.", 401)
    fails.pop(key, None)
    admin.log(ip, None, "viewer logged in: " + body.get("e", [""])[0].strip().lower(), agent)      # step 24: every login is in the audit log
    response = RedirectResponse("/", 303)
    response.set_cookie("v", result["token"], max_age=viewers.SESSION_DAYS * 86400, **COOKIE)
    return response

@app.post("/login")
async def login(request: Request):
    ip = client_ip(request)
    body = parse_qs((await request.body()).decode())
    if "v" in body or body.get("e", [""])[0]: return viewer_login(request, ip, body)
    count, since = fails.get(ip, (0, 0))
    if count >= 5 and time.time() - since < 300:
        return form("Too many tries. Wait 5 minutes.", 429, owner=True)
    password = body.get("p", [""])[0]
    if not auth.load():
        if len(password) < 8: return form("Use at least 8 characters.", 400, owner=True)
        auth.create(password)
    elif not auth.check(password):
        fails[ip] = (count + 1, time.time())
        admin.log(ip, None, "wrong password", request.headers.get("user-agent", ""))
        return form("Wrong password.", 401, owner=True)
    fails.pop(ip, None)
    response = RedirectResponse("/", 303)
    token = auth.token()
    admin.log(ip, token, "logged in", request.headers.get("user-agent", ""))
    response.set_cookie("s", token, max_age=30 * 86400, httponly=True, secure=True, samesite="strict")
    return response

@app.post("/logout")
async def logout(request: Request):
    vtoken = request.cookies.get("v")
    if vtoken: viewers.logout(vtoken, client_ip(request), request.headers.get("user-agent", ""))     # this viewer device is out for good
    response = RedirectResponse("/login?as=viewer" if vtoken and not request.cookies.get("s") else "/login", 303)
    response.delete_cookie("s", secure=True, httponly=True, samesite="strict")
    response.delete_cookie("v", **COOKIE)
    return response

@app.post("/api/password")
async def api_password(request: Request):
    """Change the password (needs the current one). All other devices are logged out; this one gets a new session."""
    ip = "pw-" + client_ip(request)
    count, since = fails.get(ip, (0, 0))
    if count >= 5 and time.time() - since < 300: return bad(429, "Too many tries. Wait 5 minutes.")
    try: body = await request.json()
    except ValueError: body = {}
    current, new = str(body.get("current", "")), str(body.get("new", ""))
    if len(new) < 8: return bad(400, "Use at least 8 characters for the new password.")
    if not auth.change(current, new):
        fails[ip] = (count + 1, time.time())
        return bad(401, "The current password is wrong.")
    fails.pop(ip, None)
    response = JSONResponse({"ok": True})
    response.set_cookie("s", auth.token(), max_age=30 * 86400, httponly=True, secure=True, samesite="strict")
    return response

# ---------------------------------------------------------------- web app and notifications (step 9)

THEME_BOOT = ('<script>try{document.documentElement.dataset.theme=localStorage.getItem("theme")==="light"?"light":"dark"}catch(e){document.documentElement.dataset.theme="dark"}'
              'try{if(localStorage.getItem("side")==="min")document.documentElement.dataset.side="min"}catch(e){}</script>')      # step 24: the side menu is folded from the first paint, no jump
INJECT_HEAD = (THEME_BOOT + '<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#f2f2f7" media="(prefers-color-scheme: light)">'
               '<meta name="theme-color" content="#07080d" media="(prefers-color-scheme: dark)"><meta name="mobile-web-app-capable" content="yes">'
               '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Zero Money Trading Terminal">'
               '<meta name="apple-mobile-web-app-status-bar-style" content="black"><link rel="apple-touch-icon" href="/icons/apple-180.png?v=2">'
               '<link rel="icon" type="image/png" href="/icons/192.png?v=2">')
INJECT_STYLE = '<link rel="stylesheet" href="/static/theme.css?v=31">'
ACCOUNT_JS = '<script src="/static/account.js?v=1"></script>'      # step 23: the one account of the terminal; runs before the page's own script
INJECT_END = '<script src="/static/ui.js?v=24" defer></script><script src="/static/notify.js?v=9" defer></script><script src="/static/chatnav.js?v=2" defer></script>'
pages, viewer_pages, public_pages = {}, {}, {}
VIEWER_HEAD = (THEME_BOOT + '<meta name="theme-color" content="#f2f2f7" media="(prefers-color-scheme: light)">'
               '<meta name="theme-color" content="#07080d" media="(prefers-color-scheme: dark)"><link rel="icon" type="image/png" href="/icons/192.png?v=2">')
VIEWER_END = '<script src="/static/viewer.js?v=6" defer></script><script src="/static/valerts.js?v=1" defer></script>'
OWNER_LINKS = re.compile(r'<a href="/(?:learning|knowledge|notifications|chat|research|strategies|performance)"[^>]*>[^<]*</a>')

def page(name, viewer=None, public=False):
    """A page from app/static with the web app tags in its head and the notification script at its end (so every page has them, and
    the pages themselves stay as they were). For a viewer (step 14) the page gets no web app tags, no notification script and no links
    to pages a viewer cannot open; it gets the viewer menu and the viewer's account choice instead."""
    path = f"app/static/{name}.html"
    stamp = os.path.getmtime(path)
    if viewer:
        accounts = tuple(viewer["accounts"])
        if viewer_pages.get((name, accounts), (0,))[0] != stamp:
            with open(path, encoding="utf-8") as f: text = vpages.viewer(name, f.read())      # step 33: without our techniques
            script, style = viewers.page_extras(accounts)
            if "</title>" in text: text = text.replace("</title>", "</title>" + VIEWER_HEAD + script + ACCOUNT_JS, 1)
            text = OWNER_LINKS.sub("", text.replace("</style>", "</style>" + INJECT_STYLE + style, 1))
            viewer_pages[(name, accounts)] = (stamp, text + VIEWER_END)
        return HTMLResponse(viewer_pages[(name, accounts)][1], headers={"Cache-Control": "no-cache"})
    if public:      # step 33: a visitor who is not logged in: the trimmed page, no menu, no install files, no owner scripts, a way to log in
        if public_pages.get(name, (0,))[0] != stamp:
            with open(path, encoding="utf-8") as f: text = vpages.viewer(name, f.read())
            if "</title>" in text: text = text.replace("</title>", "</title>" + VIEWER_HEAD, 1)
            text = text.replace("</style>", "</style>" + INJECT_STYLE, 1).replace("</main>", '<p style="text-align:center"><a href="/login">Log in</a></p></main>', 1)
            public_pages[name] = (stamp, text)
        return HTMLResponse(public_pages[name][1], headers={"Cache-Control": "no-cache"})
    if pages.get(name, (0,))[0] != stamp:
        with open(path, encoding="utf-8") as f: text = f.read()
        if "</title>" in text: text = text.replace("</title>", "</title>" + INJECT_HEAD + ACCOUNT_JS, 1)
        text = text.replace("</style>", "</style>" + INJECT_STYLE, 1)     # after the page's own style, so it wins
        pages[name] = (stamp, text + INJECT_END)
    return HTMLResponse(pages[name][1], headers={"Cache-Control": "no-cache"})

@app.get("/")
async def home(request: Request):
    return page("home", who(request))

@app.get("/about")
def about(request: Request):
    v = who(request)
    if v or request.state.owner: return page("about", v)
    return page("about", public=True)       # step 33: the public About page tells what the terminal is, not how it decides

@app.get("/manifest.webmanifest")
async def manifest(request: Request):
    if who(request): return bad(404, "Not available")          # viewers cannot install the web app
    icon = lambda src, size, purpose: {"src": src, "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
    return JSONResponse({"id": "/", "name": "Zero Money Trading Terminal", "short_name": "Zero Money", "start_url": "/", "scope": "/", "display": "standalone",
                         "background_color": "#07080d", "theme_color": "#07080d", "description": "Binance Futures paper trading and learning (virtual money only)",
                         "icons": [icon("/icons/192.png?v=2", 192, "any"), icon("/icons/512.png", 512, "any"), icon("/icons/maskable-192.png", 192, "maskable"),
                                   icon("/icons/maskable-512.png", 512, "maskable")],
                         "shortcuts": [{"name": "Trades", "url": "/trades"}, {"name": "Notifications", "url": "/notifications"}]},
                        media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})

@app.get("/sw.js")
async def service_worker():
    return FileResponse("app/static/sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

@app.get("/offline")
async def offline_page():
    return FileResponse("app/static/offline.html", headers={"Cache-Control": "no-cache"})

@app.get("/icons/{name}.png")
async def icon(name: str):
    path = f"app/brand/{name}.png"
    if re.fullmatch(r"[a-z0-9-]+", name) and os.path.isfile(path):
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})
    data = icons.by_name(name)
    if data is None: return bad(404, "Unknown icon")
    return Response(data, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})

def delayed_ratio():
    """Share of the coins whose live price is older than 3 seconds (None when no coin is loaded yet)."""
    now = time.time()
    coins = market.coins if market else {}
    if not coins: return None
    return sum(1 for s, c in coins.items() if now - c.get("mark_ts", 0) > 3 or now - market.alive.get(market.group.get(s), 0) > 3) / len(coins)

def note_view(n):
    return {**n, "label": push.TYPES[n["type"]][0] if n["type"] in push.TYPES else "Test"}

@app.get("/notifications")
async def notifications_page(request: Request):
    return page("vnotifications" if who(request) else "notifications", who(request))      # a viewer has its own smaller page (step 18)

def viewer_feed(viewer, since=None, limit=40, seen=None, account=None):
    """(last id, items oldest first, unread) of the notifications this viewer may see: its accounts, its own switches. `last_id` and the
    unread number count only those, so the menu never counts notes the viewer cannot see."""
    mine = notifier.viewer_list(viewer["id"], viewer["accounts"])
    items = [n for n in mine if since is None or n["id"] > since]
    if account in ("A", "B"): items = push.only_account(items, account)       # step 23: the list of ONE account (the unread number still counts all)
    items = items[:limit]
    return (mine[0]["id"] if mine else 0), [note_view(n) for n in reversed(items)], (None if seen is None else sum(1 for n in mine if n["id"] > seen))

@app.get("/api/notifications/poll")
async def api_notifications_poll(request: Request, since: int = 0, seen: int | None = None):
    """Small and cheap: the popup and sound of every open page ask this every 2 seconds."""
    v = who(request)
    if v:
        last, items, unread = viewer_feed(v, max(since, 0), 20, seen)
        return {"now": int(time.time() * 1000), "last_id": last, "items": items[-20:], "viewer": v["id"], "unread": unread}
    return {"now": int(time.time() * 1000), "last_id": notifier.store.last_id(), "items": [note_view(n) for n in push.listed(notifier.store.since(max(since, 0), 20))]}

@app.get("/api/notifications")
async def api_notifications(request: Request, limit: int = 40, account: str = ""):
    """Step 23: with `account` (A or B) the list holds that account's notifications only; without it, as before (the popup and the push
    setup ask without it)."""
    now = int(time.time() * 1000)
    v = who(request)
    limit = min(max(limit, 1), 200)
    if v:                      # a viewer: its own switches and its own list; never the owner's devices, switches or notes
        last, items, _ = viewer_feed(v, None, limit, None, account)
        return {"now": now, "last_id": last, "items": list(reversed(items)), "settings": notifier.store.viewer_settings(v["id"]), "types": push.type_list(),
                "key": notifier.key, "push_ready": notifier.ready(), "viewer": v["id"], "accounts": list(v["accounts"])}
    mine = push.listed(notifier.store.latest(push.KEEP_NOTES))          # step 25: only the three kinds that are sent now (older kinds are kept in the file, not listed)
    found = (push.only_account(mine, account) if account in ("A", "B") else mine)[:limit]
    return {"now": now, "last_id": notifier.store.last_id(), "account": account or None, "items": [note_view(n) for n in found],
            "settings": notifier.settings(), "types": push.type_list(), "key": notifier.key, "push_ready": notifier.ready(),
            "devices": [{"agent": r["agent"], "created": r["created"], "ok": r["ok"], "error": r["error"], "last": r["last"], "endpoint": r["sub"]["endpoint"][-24:]}
                        for r in notifier.store.subs()]}

@app.post("/api/notifications/settings")
async def api_notifications_settings(request: Request):
    try: body = await request.json()
    except ValueError: return bad(400, "Bad request")
    if not isinstance(body, dict): return bad(400, "Bad request")
    v = who(request)
    if v: return {"settings": notifier.store.save_viewer_settings(v["id"], body)}
    return {"settings": push.save_settings(body, notifier.settings_path)}

@app.post("/api/push/subscribe")
async def api_push_subscribe(request: Request):
    try: sub = (await request.json()).get("subscription")
    except (ValueError, AttributeError): return bad(400, "Bad request")
    if not push.valid_subscription(sub): return bad(400, "This device sent an invalid push address.")
    if not notifier.ready(): return bad(503, "Push keys are not available on the server.")
    now, agent = int(time.time() * 1000), request.headers.get("user-agent")
    notifier.remember_host(request.headers.get("host", "").split(":")[0])
    v = who(request)
    if v:                      # a viewer's device: tied to this login, one device only (like the viewer login itself)
        clean = push.clean_subscription(sub)
        old = notifier.store.get_sub(clean["endpoint"])
        if old and old.get("viewer") != v["id"] and old.get("viewer") is None: return bad(409, "This browser already receives the owner's notifications. Use another browser for the viewer account.")
        for r in notifier.store.subs(v["id"]): notifier.store.remove_sub(r["sub"]["endpoint"])
        notifier.store.add_sub(clean, agent, now, viewer=v["id"], sid=viewers.sid(request.cookies.get("v", "")))
        return {"ok": True, "devices": len(notifier.store.subs(v["id"]))}
    if len(notifier.store.subs()) >= push.MAX_DEVICES: return bad(409, f"At most {push.MAX_DEVICES} devices. Turn one off first.")
    notifier.store.add_sub(push.clean_subscription(sub), agent, now)
    return {"ok": True, "devices": len(notifier.store.subs())}

@app.post("/api/push/unsubscribe")
async def api_push_unsubscribe(request: Request):
    try: endpoint = (await request.json()).get("endpoint")
    except (ValueError, AttributeError): return bad(400, "Bad request")
    v = who(request)
    if v:                      # a viewer can only switch off its own device
        return {"ok": True, "removed": isinstance(endpoint, str) and notifier.store.remove_sub(endpoint, viewer=v["id"]), "devices": len(notifier.store.subs(v["id"]))}
    return {"ok": True, "removed": isinstance(endpoint, str) and notifier.store.remove_sub(endpoint), "devices": len(notifier.store.subs())}

@app.post("/api/push/test")
async def api_push_test(request: Request):
    if who(request): return bad(403, "This is not available for viewer accounts.")      # the guard already stops viewers; this is the second lock
    notifier.remember_host(request.headers.get("host", "").split(":")[0])
    try: body = await request.json()
    except ValueError: body = {}
    account = body.get("account") if isinstance(body, dict) else None
    note, result = await notifier.test(int(time.time() * 1000), account if account in ("A", "B") else None)
    return {"ok": True, "note": note_view(note), **result}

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

def start_lifecycle_validation(strategy, days=30, coins=20):
    """Start the out-of-sample validation of one strategy in its own low-priority process (step 20). The result is written
    back into data/lifecycle.db by the process itself; the service never waits for it."""
    def limits(): os.nice(15)
    log_file = open("data/lifecycle.log", "ab")
    p = subprocess.Popen([sys.executable, "-m", "app.lifecycle", "--validate", strategy, "--days", str(days), "--coins", str(coins)],
                         stdout=log_file, stderr=subprocess.STDOUT, preexec_fn=limits, start_new_session=True)
    return p.pid

async def auto_lifecycle():
    """Step 20: every 10 minutes, look at the finished paper trades of strategies in shadow. A strategy with enough of them
    goes to evaluation and its validation starts (its own low-priority process)."""
    await asyncio.sleep(600)
    while True:
        try:
            shadows = [s for s in signals.book.shadows if s.get("closed") is not None]
            now = int(time.time() * 1000)
            running = {v["strategy"] for v in life_store.validations(limit=50) if v["state"] == "running"}
            for item in lifecycle.review(life_store, shadows, now):
                sid = item["strategy"]
                if running: break        # step 21: one validation at a time on this small server (S1 to S9 are all in shadow now)
                if sid in running: continue
                life_store.set_stage(sid, "evaluation", item["reason"], now)
                life_stages.checked = 0.0
                start_lifecycle_validation(sid)
                running.add(sid)
        except Exception as err:
            log.warning("auto lifecycle check: %r", err)
        await asyncio.sleep(600)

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
    return page("learning")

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

# ---------------------------------------------------------------- strategies (step 20)

@app.get("/strategies")
async def strategies_page():
    return page("strategies")

def strategy_rows():
    """One row per strategy: stage, reason, paper-trade stats and the latest validation. The page and the API use the same rows."""
    now = int(time.time() * 1000)
    all_stages = {r["strategy"]: r for r in life_store.all()}
    vals = life_store.validations(limit=len(lifecycle.NAMES))
    latest = {}
    for v in vals: latest.setdefault(v["strategy"], v)
    rows = []
    for sid in lifecycle.NAMES:
        r = all_stages[sid]
        stats = sg.shadow_stats(signals.book.shadows, strategy=sid)
        rows.append({"id": sid, "name": lifecycle.NAMES[sid], "tf": lifecycle.TFS[sid], "stage": r["stage"],
                     "reason": r["reason"], "updated": r["updated"],
                     "shadow_trades": stats["n"], "shadow_won": stats["wins"], "shadow_win_rate": stats["win_rate"], "shadow_avg_r": stats["avg_r"],
                     "history": r["history"], "validation": latest.get(sid)})
    return {"now": now, "strategies": rows, "running": [v["strategy"] for v in life_store.validations(limit=50) if v["state"] == "running"]}

@app.get("/api/strategies")
async def api_strategies():
    return strategy_rows()

@app.post("/api/strategies/retire")
async def api_strategies_retire(request: Request):
    body = await request.json()
    sid = (body or {}).get("strategy")
    if sid not in lifecycle.NAMES: return bad(400, "Unknown strategy.")
    reason = (body or {}).get("reason") or "retired by the owner"
    try: life_store.set_stage(sid, "retired", reason, int(time.time() * 1000))
    except ValueError as err: return bad(409, str(err))
    life_stages.checked = 0.0
    return {"ok": True}

@app.post("/api/strategies/validate")
async def api_strategies_validate(request: Request):
    body = await request.json()
    sid = (body or {}).get("strategy")
    if sid not in lifecycle.NAMES: return bad(400, "Unknown strategy.")
    if any(v["state"] == "running" for v in life_store.validations(limit=50)): return bad(409, "A validation is already running.")
    stage = life_store.stage(sid)
    if stage not in ("shadow", "evaluation"): return bad(409, f"A {stage} strategy cannot be validated.")
    life_store.set_stage(sid, "evaluation", "validation started by the owner", int(time.time() * 1000))
    life_stages.checked = 0.0
    start_lifecycle_validation(sid)
    return {"ok": True}

# ---------------------------------------------------------------- time machine (step 20, part 9)

def start_tm_job(rid, plan):
    """Start one Time Machine run in its own low-priority process (step 20). The result is written back into
    data/timemachine.db by the process itself; the service never waits for it."""
    def limits(): os.nice(15)
    log_file = open("data/timemachine.log", "ab")
    p = subprocess.Popen([sys.executable, "-m", "app.tmjob", "--run", str(rid), "--coin", plan["coin"], "--side", plan["side"],
                          "--entry", str(plan["entry"]), "--target", str(plan["target"]), "--stop", str(plan["stop"]),
                          "--leverage", str(plan["leverage"]), "--margin", str(plan["margin"])],
                         stdout=log_file, stderr=subprocess.STDOUT, preexec_fn=limits, start_new_session=True)
    return p.pid

@app.get("/api/timemachine")
async def api_timemachine():
    return {"runs": tm.Store().runs()}

@app.get("/api/timemachine/{rid}")
async def api_timemachine_one(rid: int):
    run = tm.Store().run(rid)
    if run is None: return bad(404, "No such run")
    return run

@app.post("/api/timemachine/run")
async def api_timemachine_run(request: Request):
    body = await request.json() or {}
    store = tm.Store()
    if any(r["state"] == "running" for r in store.runs(limit=50)): return bad(409, "A Time Machine run is already running.")
    try:
        plan = {"coin": str(body["coin"]).upper(), "side": body["side"], "entry": float(body["entry"]), "target": float(body["target"]),
                "stop": float(body["stop"]), "leverage": float(body.get("leverage") or 3), "margin": float(body.get("margin") or 10)}
    except (KeyError, TypeError, ValueError):
        return bad(400, "The plan needs a coin, side, entry, target and stop.")
    if plan["side"] not in ("long", "short") or not known(plan["coin"]): return bad(400, "Unknown coin or side.")
    d = 1 if plan["side"] == "long" else -1
    if d * (plan["entry"] - plan["stop"]) <= 0 or d * (plan["target"] - plan["entry"]) <= 0:
        return bad(400, "The stop and the target are on the wrong side of the entry.")
    rid = store.new_run(plan)
    start_tm_job(rid, plan)
    return {"ok": True, "id": rid}

# ---------------------------------------------------------------- per-strategy performance (step 20, part 10)

@app.get("/performance")
async def performance_page():
    return page("performance")

@app.get("/api/performance")
async def api_performance(request: Request, account: str = ""):
    """Real performance per strategy, from closed trades (both accounts together, with each account's net beside it),
    plus the strategy's current lifecycle stage. The owner and the viewer both see it."""
    if account and account not in ("A", "B"): return bad(404, "Unknown account")
    mine = seen_accounts(request)
    if account and account not in mine: return bad(403, "This is not available for viewer accounts.")
    if not account and len(mine) == 1: account = mine[0]            # a viewer of one account never gets the other account's numbers
    rows = tradelog.closed_rows([t for t in broker.all if not t.get("reset")], account or None)       # step 23: with `account`, that account's trades only
    out = []
    for sid in lifecycle.NAMES:
        done = [r for r in rows if r.get("strategy") == sid]
        wins = [r for r in done if r["net"] > 0]
        losses = [r for r in done if r["net"] < 0]
        gp, gl = sum(r["net"] for r in wins), -sum(r["net"] for r in losses)
        out.append({"id": sid, "name": lifecycle.NAMES[sid], "tf": lifecycle.TFS[sid], "stage": life_store.stage(sid),
                    "trades": len(done), "wins": len(wins), "win_rate": len(wins) / len(done) if done else None,
                    "net": round(sum(r["net"] for r in done), 4), "pf": gp / gl if gl > 0 else None,
                    "best": max((r["net"] for r in done), default=None), "worst": min((r["net"] for r in done), default=None),
                    "by_account": {a: {"trades": len([r for r in done if r["account"] == a]),
                                        "net": round(sum(r["net"] for r in done if r["account"] == a), 4)} for a in ((account,) if account else ("A", "B"))}})
    return {"now": int(time.time() * 1000), "account": account or None, "strategies": out}

# ---------------------------------------------------------------- history, reports, knowledge, backup (step 8)

_rows_cache = {}
def rows_of(account):
    # step 29: History/Reports asked for every finished trade row again on each request (and each account
    # switch). The rows are kept for 2 seconds; a trade opening or closing changes the fingerprint at once.
    finger = (len(broker.all), len(broker.live), sum(1 for t in broker.all if t.get("closed") is not None))
    hit = _rows_cache.get(account)
    if hit and hit[0] == finger and time.time() - hit[1] < 2: return hit[2]
    rows = tradelog.closed_rows(broker.all, account)
    _rows_cache[account] = (finger, time.time(), rows)
    return rows

def check_account(account):
    return account in ("A", "B")

def filters(coin, side, result, kind, reason, strategy, days):
    return dict(coin=coin[:20], side=side if side in ("long", "short") else "", result=result if result in ("win", "loss", "flat") else "",
                kind=kind if kind in ("STRONG", "PRACTICE") else "", reason=reason[:30], strategy=strategy[:4], days=min(max(days, 0), 3650))

@app.get("/history")
async def history_page(request: Request):
    return page("history", who(request))

@app.get("/api/history")
async def api_history(request: Request, account: str = "A", coin: str = "", side: str = "", result: str = "", kind: str = "", reason: str = "", strategy: str = "",
                      days: int = 0, limit: int = 100, offset: int = 0):
    if not check_account(account): return bad(404, "Unknown account")
    now = int(time.time() * 1000)
    if who(request):      # step 33: a viewer cannot filter by strategy or kind (that would give them away), and "Closed by" is the viewer's four words
        rows = vshield.pick_reason(tradelog.pick(rows_of(account), now, **filters(coin, side, result, "", "", "", days)), reason)
    else:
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
async def reports_page(request: Request):
    return page("reports", who(request))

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
    return page("knowledge")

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

@app.get("/trades")
@app.get("/upcoming")
async def upcoming_page(request: Request):
    return page("upcoming", who(request))

@app.get("/research")
async def research_page(request: Request):
    return page("research", who(request))

@app.get("/api/signals")
async def api_signals(account: str = "A"):
    """One small card per coin: signal word, score, countdown end (server clock), open P/L. Countdowns use `now` from here."""
    if account not in ("A", "B"): return bad(404, "Unknown account")
    now = int(time.time() * 1000)
    return {"now": now, "cards": signals.cards(account, now), "ready": sum(1 for s in market.coins if signals.view.get(s)), "total": len(market.coins),
            "scan": signals.last_scan}

@app.get("/api/signal/{symbol}")
async def api_signal(symbol: str, request: Request, account: str = "A"):
    if not known(symbol) or account not in ("A", "B"): return bad(404, "Unknown coin or account")
    out = signals.detail(symbol, account, int(time.time() * 1000))
    out["signal"], out["ended"] = shaped(out["signal"], request), shaped(out["ended"], request)
    out["forming"] = [shaped(f, request) for f in out["forming"]]
    return out

@app.get("/api/upcoming")
async def api_upcoming(request: Request, account: str = ""):
    """Forming setups (`items`), the practice signals (`practice`, as before) and ALL signals open for entry, STRONG and practice (`signals`).
    Step 23: with `account` the answer is for that account only (its leverage and liquidation, no note about the other account)."""
    if account and account not in ("A", "B"): return bad(404, "Unknown account")
    now = int(time.time() * 1000)
    out = signals.upcoming(now, account or None)
    mine = lambda x: shaped(x, request, account or None)
    return {"now": now, "account": account or None, "items": [mine(x) for x in out["items"]], "practice": [mine(x) for x in out["practice"]],
            "signals": [mine(x) for x in out["signals"]]}

@app.get("/api/research")
async def api_research(request: Request):
    out = signals.research(int(time.time() * 1000))
    if who(request): out["events"] = viewers.trim_events(out["events"], seen_accounts(request))     # no note about an account the viewer cannot see
    return out

@app.get("/api/news/breaking")
async def api_news_breaking(limit: int = 40):
    """Step 16: the newest market news of all free RSS feeds, newest first, times in Pakistan time. For reading only."""
    now = int(time.time() * 1000)
    ok = [s for s in live_news.sources() if s["ok"]]
    return {"now": now, "pkt_now": livenews.pkt(now), "updated": live_news.updated, "updated_pkt": live_news.updated and livenews.pkt(live_news.updated),
            "sources": live_news.sources(), "sources_ok": len(ok), "items": live_news.breaking(now, max(1, min(limit, 100)))}

@app.get("/api/news/coin/{symbol}")
async def api_news_coin(symbol: str, limit: int = 12):
    """Step 16: only the headlines whose title is about this coin, newest first, times in Pakistan time. For reading only."""
    if not known(symbol): return bad(404, "Unknown coin")
    now, base = int(time.time() * 1000), newsmod.base_of(symbol)
    return {"now": now, "symbol": symbol, "base": base, "hours": livenews.COIN_HOURS, "updated": live_news.updated,
            "updated_pkt": live_news.updated and livenews.pkt(live_news.updated), "sources_ok": sum(1 for s in live_news.sources() if s["ok"]),
            "sources_total": len(live_news.feeds), "items": live_news.coin(base, now, limit=max(1, min(limit, 30)))}

# step 25: the coin filter's own reasons (app/filter.py) in short plain words, for the "Not eligible" box on Home. Display only.
NOT_ELIGIBLE_WORDS = (("slow non-crypto", "gold / stablecoin, too slow"), ("manual block list", "blocked by the owner"), ("not trading", "not trading"), ("stock, ETF", "stock contract"), ("pre-market", "pre-market"),
                      ("meme", "meme coin"), ("delisting", "delisting"), ("listed under", "new coin, under 180 days"), ("volume", "low volume"), ("spread", "wide spread"))

def not_eligible_words(reason):
    """The coin filter's reason for removing a coin, in short words. A coin the filter has no reason for (the list is being refreshed) says so."""
    for key, words in NOT_ELIGIBLE_WORDS:
        if reason and key in reason: return words
    return "reason not available yet"

@app.get("/api/market")
async def api_market():
    """Step 22: the whole market list for Home. Display only; analysis stays on the eligible coins."""
    hit = getattr(api_market, "_cache", None)   # step 29: the 774-coin list is built once a second, not per request
    if hit and time.time() - hit[0] < 1: return hit[1]
    out, facts = {}, getattr(signals, "facts", {})
    for s, row in list(market.all.items()):
        ok = s in market.coins
        f = facts.get((s, "1h")) if ok else None
        out[s] = {**row, "eligible": ok, "trend": f.get("trend") if f else None}
        if not ok: out[s]["why"] = not_eligible_words(market.removed.get(s))      # step 25: the short reason for the "Not eligible" box
    api_market._cache = (time.time(), {"coins": out})
    return api_market._cache[1]

@app.get("/api/coins")
async def coins():
    return {"coins": market.status()["coins"]}

def pkr_rate():
    try:
        with open("data/settings.json") as f: return json.load(f)["pkr_rate"]
    except FileNotFoundError:
        return 278  # owner's rate

@app.get("/coin/{symbol}")
async def coin_page(symbol: str, request: Request):
    return page("coin", who(request))

def shaped(item, request, account=None):
    """A signal or forming setup with its leverage, liquidation price and net reward / risk; a viewer gets only the accounts it may see.
    Step 23: with `account` only that account (if the viewer may see it) is in the answer."""
    if not item: return item
    accounts = seen_accounts(request)
    if account: accounts = tuple(a for a in accounts if a == account)
    plan.decorate(item, accounts)
    return viewers.trim_signal(item, accounts) if who(request) or account else item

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

@app.get("/api/coin/{symbol}/history")
async def coin_history(symbol: str, account: str = "A"):
    """Step 19: the finished trades of this coin in one account, grouped by strategy (trades, won, profit, loss, best, worst). Read only.
    A viewer may ask for the accounts it may see (the guard checks `account` like it does for /api/coin/{symbol})."""
    if account not in ("A", "B"): return bad(404, "Unknown account")
    mine = [t for t in broker.all if t["symbol"] == symbol]
    if not mine and not known(symbol): return bad(404, "Unknown coin")
    return {"now": int(time.time() * 1000), "rate": pkr_rate(), **coinstats.by_strategy(symbol, account, tradelog.closed_rows(mine, account))}

@app.get("/api/lengths")
async def api_lengths():
    """Step 19: the predicted trade length per strategy and chart, and how well it fits the real closed trades (owner only: not on the viewer list)."""
    return lengths.report(broker.all)

@app.get("/api/accounts")
async def accounts(request: Request):
    rate = pkr_rate()
    out = {"rate": rate}
    for name in seen_accounts(request):
        s = broker.summary(name, int(time.time() * 1000))
        limit = e.daily_loss_limit(name, s["balance"])     # step 21/32+: A 3% of balance, B flat 0.5 USDT, per Pakistan day
        start = float(s["starting"])
        equity = None if s["equity"] is None else float(s["equity"])
        ret_pct = None if equity is None or not start else (equity - start) / start * 100
        out[name] = {
            "balance": float(s["balance"]), "today": float(s["today_pnl"]), "open": len(s["open"]),
            "closed": s["closed"], "starting": start, "available": float(s["available"]),
            "invested": float(s["invested"]), "realised": float(s["realised"]),
            "unrealised": None if s["unrealised"] is None else float(s["unrealised"]),
            "equity": equity, "return_pct": ret_pct,
            "daily_loss_limit": float(limit), "daily_loss_stopped": bool(s["today_pnl"] <= -limit),
        }
    return out

# ---------------------------------------------------------------- AI chat (step 15, owner only)

def chat_terminal():
    """What the chat may read: the live objects of the platform, nothing else. The chat never writes."""
    return chat.Terminal(market, broker, signals, report_store, pkr_rate(), int(time.time() * 1000), learning=chat.read_learning,
                         health=lambda: monitor.ping(ops_state()) if monitor else {})

@app.get("/chat")
async def chat_page(request: Request):
    if who(request): return bad(403, "This is not available for viewer accounts.")       # the guard already stops viewers; this is the second lock
    return page("chat")

@app.post("/api/chat")
async def api_chat(request: Request):
    if who(request): return bad(403, "This is not available for viewer accounts.")
    try: body = await request.json()
    except ValueError: return bad(400, "Bad request")
    if not isinstance(body, dict) or not isinstance(body.get("question"), str): return bad(400, "Ask a question in words.")
    try: answer = chat.ask(body["question"], chat_terminal(), body.get("state"))
    except Exception as err:                       # one question that cannot be answered must never hurt the platform
        log.warning("chat: %r", err)
        return bad(500, "The chat could not read that part of the terminal. Please try another question.")
    if answer is None: return bad(400, "Ask a question in words.")
    return answer

@app.get("/api/chat/selftest")
async def api_chat_selftest():
    """Fixed questions answered from the live data, for chatcheck.py on the server (same rules as the other check data: the server itself only)."""
    term = chat_terminal()
    return {"now": term.now, "answers": [chat.ask(q, term) for q in chat.SELFTEST]}

@app.get("/admin")
def admin_page(): return page("admin")

@app.get("/api/admin")
def admin_data(request: Request): return {**admin.overview(request.cookies.get("s")), "viewers": viewers.overview()}

VIEWER_ACTIONS = ("viewer-add", "viewer-update", "viewer-expire", "viewer-remove")

def viewer_action(action, body):
    """Add, change, expire or remove a viewer. Returns the line for the audit log (never a password), None for an unknown viewer,
    ValueError (a sentence for the owner) for wrong input."""
    if action == "viewer-add":
        vid = viewers.create(body.get("email"), body.get("password"), body.get("visibility"), body.get("expires"))
        return "viewer added: " + viewers.email_of(vid)
    vid = body.get("id")
    mail = viewers.email_of(vid) if isinstance(vid, int) and not isinstance(vid, bool) else None
    if mail is None: return None
    if action == "viewer-expire": viewers.expire(vid); return "viewer expired: " + mail
    if action == "viewer-remove":
        viewers.remove(vid)
        if notifier: notifier.store.drop_viewer(vid)       # its notification device and switches go with it
        return "viewer removed: " + mail
    password = body.get("password") or None
    viewers.update(vid, body.get("visibility") or None, body.get("expires") or None, password)
    return "viewer changed: " + mail + (" (new password)" if password else "")

@app.post("/api/admin/{action}")
async def admin_action(action: str, request: Request):
    try: body = await request.json()
    except ValueError: body = {}
    ip, token = client_ip(request), request.cookies.get("s")
    note = action + " " + str(body.get("id", ""))
    if action in VIEWER_ACTIONS:                           # viewer accounts (step 14)
        try: note = viewer_action(action, body)
        except ValueError as err: return bad(400, str(err))
        if note is None: return bad(404, "Unknown viewer")
    elif action == "revoke":
        if not admin.revoke(str(body.get("id", ""))): return bad(404, "Unknown device")
    elif action == "reset":
        count, since = fails.get("reset-" + ip, (0, 0))
        if count >= 5 and time.time() - since < 300: return bad(429, "Too many tries. Wait 5 minutes.")
        if not auth.check(str(body.get("password", ""))):
            fails["reset-" + ip] = (count + 1, time.time())
            return bad(401, "The password is wrong.")
        which = str(body.get("account", "both"))
        if which not in ("A", "B", "both"): return bad(400, "Choose account A, B, or both.")
        why = broker.reset_balances(int(time.time() * 1000), None if which == "both" else {which})
        if why: return bad(409, why)
        note = "reset " + which
    else: return bad(404, "Unknown action")
    admin.log(ip, token, note, request.headers.get("user-agent", ""))
    return {"ok": True}

app.mount("/static", StaticFiles(directory="app/static"), name="static")

@app.get("/status")
async def status():
    return market.status()

def ops_state():
    """The numbers only the application knows, for the minute samples and /api/ping (step 10)."""
    out = {"coins": len(market.coins) if market else 0, "delayed": None if market is None else delayed_ratio()}
    try:
        if broker is not None:
            out.update(open_a=len(broker.open_trades("A")), open_b=len(broker.open_trades("B")), trades_mem=len(broker.all),
                       opened_a=sum(1 for t in broker.all if t["account"] == "A"), opened_b=sum(1 for t in broker.all if t["account"] == "B"))
        if signals is not None:
            out.update(book_signals=len(signals.book.signals), shadows=len(signals.book.shadows), events=len(signals.book.events))
    except Exception as err:
        log.warning("ops state: %r", err)
    return out

@app.get("/api/ping")
async def api_ping():
    """Light health answer for watch.py (the systemd timer). From outside the password is needed like everywhere else."""
    if monitor is None: return JSONResponse({"ok": False, "state": "starting"})
    return monitor.ping(ops_state())

@app.get("/api/ops")
async def api_ops():
    """What the service knows about its own health: boot, last sample, crashes, most frequent warnings and errors of the last 24 hours."""
    if monitor is None: return JSONResponse({"ok": False, "state": "starting"})
    return monitor.summary(ops_state())
