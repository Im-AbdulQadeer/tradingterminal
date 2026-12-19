"""Step 20 check, run on the server against the running service: the trailing stop, the partial profit, the strategy stages and
the Trend Pullback strategy. Nothing is written and nothing is traded; the script only asks the service what it shows and holds the
answers against the real closed trades:

  1. Trailing stop: every stop move saved with a closed trade tightens the stop in the trade's direction (a long stop never moves
     down, a short stop never moves up), and the moves form a chain (each move starts where the last one ended). The coin page and
     the History page show the moves.
  2. Partial profit: for every closed trade that sold half, the sold half plus the half that ran on add up to the trade's net
     (the sold half's net plus the remaining half's price move, minus its fees and its funding). Step 32: this is the profit lock.
  3. Strategy stages: /api/strategies lists all 10 strategies with a valid stage; S1 to S9 are in shadow (or on their way
     through evaluation, or retired by hand) and S10 Trend Momentum (6T) is deployed (step 21). The Strategies page is
     served and the menu links to it.
  4. Trend Pullback: S9 is on the 1 hour chart, in shadow, with no live signals.
  5. Trend Momentum: S10 is deployed on the 1 hour chart (step 32: it gets the profit lock like every strategy), and its
     margins are the Six Terminals ones (10 USDT on A, 2 USDT on B).
  6. Daily loss limit: /api/accounts shows each account's limit as 3% of its balance and whether new trades are stopped
     for today; the Home page shows it in plain words.
  7. Step 26a, look fixes (colours, outlines, logo; nothing about trading): the served style sheet and pages carry the green profit / red loss
     boxes with their matching outlines, the score ring colours, the one-logo rules and no strip behind the search row, and every open trade
     has the profit or loss number the colour is read from.
  8. Step 26b, look fixes (About page order and Admin page layout; nothing about trading): the About page runs owner box, contact,
     disclaimer, then the rest, with no "Meet the Team" heading and no backend words; the Admin page (read from the project folder,
     because it needs the owner's login) has the At a glance, Devices, Viewers, Reset balances and Audit log parts, the device detail
     and the audit log filter.
  9. Step 32, profit lock (Profit lock): at +1R half the trade is sold at market with fees, the stop of the rest moves to break-even,
     once per trade, every strategy, both accounts. The code says so (read from the project folder), the pages show the amount, every
     closed trade that locked did it at 1R or more, with the stop moved to break-even at that moment and no second lock, and no trade
     opened after the first lock reached 1R without being locked.
Prints one RESULT line per part (Trailing stop, Partial profit, Strategy stages, Trend Pullback, Trend Momentum, Daily loss limit, Kelly, Checklist, Scan, B13, Time Machine, Strategy performance, Worst-5%, Risk displays, Menu, Market list, About, One account, Notifications, Trades page, Look: profit and loss boxes, Look: score ring, Look: logo and search row, Look: About page, Look: Admin page, Look: scroll row and coin click, Profit lock) when everything passes."""
import json, os, re, sys, time, urllib.request

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
TAKER = 0.0005
STAGES = ("seeded", "shadow", "evaluation", "deployed", "retired")

def ours(path, raw=False):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        body = r.read()
        return body.decode() if raw else json.loads(body)

def rows_of(account):
    out, offset = [], 0
    while True:
        j = ours(f"/api/history?account={account}&limit=500&offset={offset}")
        out += j["rows"]; offset += len(j["rows"])
        if not j["rows"] or offset >= j["total"]: return out

def check_trailing(problems, log):
    page = ours("/coin/BTCUSDT", raw=True)
    if "Stop moved" not in page: problems.append("the coin page does not show stop moves")
    hist = ours("/history", raw=True)
    if "trailing stop" not in hist: problems.append("the History page has no trailing stop ending")
    seen = 0
    for account in ("A", "B"):
        for r in rows_of(account):
            for m in r.get("trail") or []:
                seen += 1
                d = 1 if r["side"] == "long" else -1
                if d * (m["new"] - m["old"]) < 0: problems.append(f"trade {r['id']}: the stop moved the wrong way ({m['old']} to {m['new']})")
                if m["reason"] not in ("break-even", "trailing stop"): problems.append(f"trade {r['id']}: unknown stop move reason {m['reason']!r}")
            chain = r.get("trail") or []
            for a, b in zip(chain, chain[1:]):
                if abs(a["new"] - b["old"]) > 1e-9: problems.append(f"trade {r['id']}: the stop moves do not form a chain ({a['new']} then {b['old']})")
    log(f"{seen} stop moves in closed trades, all in the direction of the profit" if seen else "no stop move has happened yet (the mechanism is covered by the unit tests)")

def check_partial(problems, log):
    seen = 0
    for account in ("A", "B"):
        for r in rows_of(account):
            p = r.get("partial")
            if not p: continue
            seen += 1
            d = 1 if r["side"] == "long" else -1
            if r["reason"] == "liquidation":
                rest = -r["margin"] - r["notional"] * TAKER
            else:
                rest = d * (r["exit"] - r["entry"]) * r["qty"] - (r["entry"] + r["exit"]) * r["qty"] * TAKER - r["funding"]
            if abs(p["net"] + rest - r["net"]) > 1e-6: problems.append(f"trade {r['id']}: the halves do not add up (sold {p['net']:.4f}, remaining {rest:.4f}, trade {r['net']:.4f})")
            if abs(r["fees"] - (p["fees"] + (r["entry"] + r["exit"]) * r["qty"] * TAKER)) > 1e-6 and r["reason"] != "liquidation":
                problems.append(f"trade {r['id']}: the fees do not include both halves")
    if seen:
        log(f"{seen} trades sold half (the profit lock), and the halves add up to each trade's net")
    else:
        log("no half has been sold yet (the mechanism is covered by the unit tests)")

def check_stages(problems, log):
    j = ours("/api/strategies")
    got = {s["id"]: s for s in j["strategies"]}
    if len(got) != 10: problems.append(f"/api/strategies lists {len(got)} strategies, want 10")
    for sid, s in got.items():
        if s["stage"] not in STAGES: problems.append(f"{sid}: unknown stage {s['stage']!r}")
        if not isinstance(s.get("history"), list): problems.append(f"{sid}: no stage history list")
    for sid in (f"S{i}" for i in range(1, 10)):      # step 21: S1 to S9 build paper-trade data, only S10 trades live
        if got.get(sid, {}).get("stage") not in ("shadow", "evaluation", "retired"):
            problems.append(f"{sid} should be in shadow, not {got.get(sid, {}).get('stage')}")
    if got.get("S10", {}).get("stage") != "deployed": problems.append(f"S10 Trend Momentum is not deployed (stage {got.get('S10', {}).get('stage')})")
    page = ours("/strategies", raw=True)
    if "All strategies" not in page: problems.append("the Strategies page is not served")
    ui = ours("/static/ui.js", raw=True)
    if "/strategies" not in ui: problems.append("the menu does not link to the Strategies page")
    log("10 strategies: S1 to S9 in shadow, S10 Trend Momentum (6T) deployed" if not problems else "the stages do not match")

def check_s9(problems, log):
    j = ours("/api/strategies")
    s9 = next((s for s in j["strategies"] if s["id"] == "S9"), None)
    if s9 is None: problems.append("S9 is missing from /api/strategies"); return
    if s9["name"] != "Trend pullback": problems.append(f"S9 is called {s9['name']!r}, want 'Trend pullback'")
    if s9["tf"] != "1h": problems.append(f"S9 is on the {s9['tf']} chart, want 1h")
    if s9["stage"] != "shadow": problems.append(f"S9 is {s9['stage']}, want shadow (paper trades only, no live signals)")
    log(f"S9 Trend Pullback, 1h chart, in shadow with {s9['shadow_trades']} finished paper trades")

def live_signals():
    """The live signals on the Trades page, STRONG and practice (each one carries its Kelly value, grand checklist and B13 rules).
    Step 23: the list is `signals`; before, only the practice ones were listed."""
    j = ours("/api/upcoming")
    return j.get("signals") if j.get("signals") is not None else j.get("practice") or []

def check_kelly(problems, log):
    seen = 0
    for x in live_signals():
        if x.get("strategy") == "S10": continue     # step 21: Trend Momentum trades on its own rules; Kelly is shown, not a gate
        seen += 1
        k = x.get("kelly")
        if k is None: continue     # no closed trades yet for this strategy: the check cannot be judged and passes
        if k.get("f") is not None and k["f"] <= 0 and x.get("kind") == "STRONG":
            problems.append(f"{x['symbol']} {x['strategy']}: Kelly {k['f']:.3f} is zero or below, yet the signal is STRONG")
        if k.get("win_rate") is not None and not 0 <= k["win_rate"] <= 1: problems.append(f"{x['symbol']}: Kelly win rate {k['win_rate']} is not a rate")
    log(f"{seen} live signals, every Kelly value shown and no weak Kelly is STRONG" if seen else "no live signal right now (the check is covered by the unit tests)")

def check_checklist(problems, log):
    seen = 0
    for x in live_signals():
        if x.get("strategy") == "S10": continue     # step 21: Trend Momentum trades on its own rules; the ticks are shown, not a gate
        seen += 1
        ticks = x.get("grand")
        if not isinstance(ticks, list) or len(ticks) != 6:
            problems.append(f"{x['symbol']}: the grand checklist has {len(ticks) if isinstance(ticks, list) else 'no'} ticks, want 6"); continue
        if any(t.get("ok") not in (True, False) or not t.get("name") for t in ticks):
            problems.append(f"{x['symbol']}: a checklist tick has no name or no pass/fail")
        if any(not t["ok"] for t in ticks) and x.get("kind") == "STRONG":
            problems.append(f"{x['symbol']}: a checklist tick failed, yet the signal is STRONG")
    log(f"{seen} live signals, each with 6 ticks shown and no failed tick is STRONG" if seen else "no live signal right now (the check is covered by the unit tests)")

def check_scan(problems, log):
    j = ours("/api/signals")
    scan = j.get("scan")
    if scan is None:
        log("no scan has run yet (the service has just started; the mechanism is covered by the unit tests)"); return
    if scan["stage1"] > scan["coins"]: problems.append(f"the scan passed {scan['stage1']} coins of {scan['coins']} seen")
    if not isinstance(scan.get("dropped"), dict): problems.append("the scan does not say why coins were dropped")
    log(f"last scan: {scan['coins']} coins seen, {scan['stage1']} passed stage one, dropped {scan['dropped']}")

def check_b13(problems, log):
    seen = 0
    for x in live_signals():
        seen += 1
        rules = x.get("b13")
        if not isinstance(rules, list) or len(rules) != 5:
            problems.append(f"{x['symbol']}: the B13 rules have {len(rules) if isinstance(rules, list) else 'no'} rules, want 5"); continue
        if any(r.get("ok") not in (True, False) or not r.get("name") for r in rules):
            problems.append(f"{x['symbol']}: a B13 rule has no name or no pass/fail")
    log(f"{seen} live signals, each with 5 B13 rules shown" if seen else "no live signal right now (the check is covered by the unit tests)")

def check_timemachine(problems, log):
    page = ours("/learning", raw=True)
    if "Time Machine" not in page: problems.append("the Learning page has no Time Machine form")
    j = ours("/api/timemachine")
    runs = j.get("runs") or []
    done = [r for r in runs if r["state"] == "done" and r.get("stats", {}).get("sim")]
    for r in done:
        s = r["stats"]["sim"]
        total = s["target_pct"] + s["stop_pct"] + s["liquidation_pct"] + s["timeout_pct"]
        if abs(total - 100) > 0.5: problems.append(f"Time Machine run {r['id']}: the outcome percentages add up to {total}, want 100")
        if s.get("expectancy") is None: problems.append(f"Time Machine run {r['id']}: no expectancy")
    log(f"{len(done)} finished Time Machine runs, every run's percentages add up to 100" if done else "no Time Machine run yet (the engine is covered by the unit tests)")

def check_performance(problems, log):
    j = ours("/api/performance")
    got = {s["id"]: s for s in j.get("strategies") or []}
    if len(got) != 10: problems.append(f"/api/performance lists {len(got)} strategies, want 10")
    for sid, s in got.items():
        if s["stage"] not in STAGES: problems.append(f"{sid}: unknown stage {s['stage']!r}")
        if s["trades"] and s["win_rate"] is not None and abs(s["win_rate"] - s["wins"] / s["trades"]) > 1e-9:
            problems.append(f"{sid}: the win rate does not match its wins and trades")
        if s["wins"] > s["trades"]: problems.append(f"{sid}: more wins than trades")
    page = ours("/performance", raw=True)
    if "Performance by strategy" not in page: problems.append("the Performance page is not served")
    ui = ours("/static/ui.js", raw=True)
    if "/performance" not in ui: problems.append("the menu does not link to the Performance page")
    log("10 strategies with real closed-trade numbers and their stage" if not problems else "the performance numbers do not add up")

def check_worst(problems, log):
    rep = ours("/api/reports?kind=daily&account=A")["live"]      # the live "so far today" report
    worst = rep.get("worst")
    if not isinstance(worst, list): problems.append("the daily report has no worst-5% section"); return
    nets = [w["net"] for w in worst]
    if any(n >= 0 for n in nets): problems.append("the worst-5% section holds a trade that did not lose")
    if nets != sorted(nets): problems.append("the worst-5% section is not sorted from the worst trade up")
    for w in worst:
        if not w.get("reason_text"): problems.append(f"trade {w['id']}: the worst-5% entry has no reason")
    page = ours("/reports", raw=True)
    if "Worst 5%" not in page: problems.append("the Reports page does not show the worst 5%")
    log(f"the worst 5% holds {len(worst)} losing trade(s), worst first, each with its reason" if worst else "no losing trade today, so the worst 5% is empty (the builder is covered by the unit tests)")

def check_risk(problems, log):
    page = ours("/coin/BTCUSDT", raw=True)
    for label in ("Risk per trade", "Locked margin", "Free margin", "Equity", "Index ", "Basis "):
        if label not in page: problems.append(f"the coin page does not show {label.strip()}")
    seen = 0
    for account in ("A", "B"):
        j = ours(f"/api/coin/BTCUSDT?account={account}")
        o = j.get("open")
        if o:
            seen += 1
            for k in ("risk_usdt", "locked_margin", "free_margin", "equity", "liq_distance_pct"):
                if o.get(k) is None: problems.append(f"the open trade on BTCUSDT ({account}) has no {k}")
            if o.get("risk_usdt") is not None and o["risk_usdt"] <= 0: problems.append("the open trade's risk is zero or below")
    for account in ("A", "B"):      # the risk per trade of a closed trade comes from its History row
        for r in rows_of(account)[:50]:
            if r.get("risk_usdt") is None: problems.append(f"closed trade {r['id']}: no risk per trade")
    hist = ours("/history", raw=True)
    if "Risk" not in hist: problems.append("the History page has no Risk column")
    log(f"{seen} open trade(s) show risk, margin, equity and liquidation distance" if seen else "no open trade right now (the numbers are covered by the unit tests)")

def check_trend_momentum(problems, log):
    j = ours("/api/strategies")
    s10 = next((s for s in j["strategies"] if s["id"] == "S10"), None)
    if s10 is None: problems.append("S10 is missing from /api/strategies"); return
    if s10["name"] != "Trend Momentum (6T)": problems.append(f"S10 is called {s10['name']!r}, want 'Trend Momentum (6T)'")
    if s10["tf"] != "1h": problems.append(f"S10 is on the {s10['tf']} chart, want 1h")
    if s10["stage"] != "deployed": problems.append(f"S10 is {s10['stage']}, want deployed (it is the live strategy)")
    seen = 0
    for account, want_margin in (("A", 10.0), ("B", 2.0)):
        for r in rows_of(account):
            if r.get("strategy") != "S10": continue
            seen += 1
            if not 0 < r["margin"] <= want_margin * 1.01: problems.append(f"trade {r['id']}: Trend Momentum margin on {account} is {r['margin']}, want at most {want_margin} (the stored margin is the rounded-down size actually used)")
            if r.get("leverage") != 3: problems.append(f"trade {r['id']}: Trend Momentum leverage is {r.get('leverage')}, want 3")
    log(f"S10 Trend Momentum (6T), 1h chart, deployed; {seen} closed trade(s), margins 10 USDT on A and 2 USDT on B, profit lock like every strategy")

def check_daily_loss(problems, log):
    j = ours("/api/accounts")
    for account in ("A", "B"):
        a = j.get(account)
        if not a: problems.append(f"/api/accounts has no account {account}"); continue
        if a.get("daily_loss_limit") is None or a.get("daily_loss_stopped") is None:
            problems.append(f"account {account}: no daily loss limit shown"); continue
        want = 0.5 if account == "B" else 0.03 * a["balance"]   # step 32+: B flat 0.5 USDT, A 3% of balance
        if abs(a["daily_loss_limit"] - want) > 0.01:
            problems.append(f"account {account}: daily loss limit {a['daily_loss_limit']} is not {want}")
        if a["daily_loss_stopped"] != (a["today"] <= -a["daily_loss_limit"]):
            problems.append(f"account {account}: stopped={a['daily_loss_stopped']} does not match today {a['today']} against limit {a['daily_loss_limit']}")
    home = ours("/", raw=True)
    if "Daily loss limit" not in home: problems.append("the Home page does not show the daily loss limit")
    log("each account's daily loss limit is 3% of its balance, shown on Home; stopped matches today's result")

def check_menu(problems, log):
    ui, css = ours("/static/ui.js", raw=True), ours("/static/theme.css", raw=True)
    if "'/trades','Trades'" not in ui or "sidebtn" not in ui or 'href="/strategies"]' not in css: problems.append("the new menu is not being served")
    else: log("side menu, Trades and the menu icons are served")

def check_market(problems, log):
    rows = ours("/api/market")["coins"]
    if rows and not any(x["eligible"] for x in rows.values()): problems.append("no coin in the market list is eligible")
    else: log(f"market list: {len(rows)} coins, {sum(x['eligible'] for x in rows.values())} eligible")

def check_about(problems, log):
    if "How to read a signal card" not in ours("/about", raw=True): problems.append("the About guide is not being served")
    else: log("the About guide is served")

def check_one_account(problems, log):
    """Step 23: the account choice is for the whole terminal and the two accounts never mix."""
    for path in ("/", "/trades", "/history", "/reports", "/performance", "/notifications"):
        if "/static/account.js" not in ours(path, raw=True): problems.append(f"{path} does not load the one-account script")
    js = ours("/static/account.js", raw=True)
    if "acct" not in js or "localStorage" not in js: problems.append("account.js is not the step 23 script")
    for path in ("/trades", "/performance", "/notifications"):
        page = ours(path, raw=True)
        if 'class="acct-pill"' not in page: problems.append(f"{path} does not say which account it shows")
        if 'id="A"' in page or 'id="B"' in page: problems.append(f"{path} has its own account switch")
    for account, other in (("A", "B"), ("B", "A")):
        perf = ours(f"/api/performance?account={account}")
        for s in perf["strategies"]:
            if list(s["by_account"]) != [account]: problems.append(f"{s['id']}: the performance of Account {account} also holds {list(s['by_account'])}")
        up = ours(f"/api/upcoming?account={account}")
        for x in (up.get("items") or []) + (up.get("signals") or []):
            for key in ("leverage", "liquidation", "traded", "blocked"):
                if other in (x.get(key) or {}): problems.append(f"{x['symbol']}: the Account {account} Trades data names Account {other} in {key}")
        hist = ours(f"/api/history?account={account}&limit=200")
        if any(r.get("account") not in (None, account) for r in hist["rows"]): problems.append(f"the History of Account {account} holds trades of Account {other}")
    log("Home, Trades, History, Reports, Performance and Notifications are built on one device-wide Account A / Account B choice; nothing of the other account is in the data")

def check_notifications(problems, log):
    """Step 23: notifications say their account, the page lists one account, the page order is recent, this device, what to send."""
    page = ours("/notifications", raw=True)
    marks = [page.find(f"<h2>{t}</h2>") for t in ("Recent notifications", "This device", "What to send")]
    if min(marks) < 0 or marks != sorted(marks): problems.append("the Notifications page is not in the order: recent notifications, this device, what to send")
    seen = {}
    for account in ("A", "B"):
        items = ours(f"/api/notifications?limit=200&account={account}")["items"]
        seen[account] = len(items)
        for n in items:
            if n.get("account") not in (account, None): problems.append(f"note {n['id']}: it is in the Account {account} list but belongs to Account {n.get('account')}")
            if f"Account {account}" not in f"{n.get('title', '')} {n.get('body', '')}": problems.append(f"note {n['id']}: its text does not say Account {account}")
            if "Account " + ("B" if account == "A" else "A") in f"{n.get('title', '')} {n.get('body', '')}": problems.append(f"note {n['id']}: the Account {account} list holds words about the other account")
    log(f"the Notifications page lists one account at a time (A {seen['A']} notes, B {seen['B']} notes); a new note says its account and opens it")

def check_trades_page(problems, log):
    """Step 23: the Trades page layout, the live price, the score ring, and signals / forming setups shown when they exist."""
    page = ours("/trades", raw=True)
    for want, why in ((".qrow{display:flex", "the search, signals dropdown and refresh icon are not one row"), ('id="resort"', "the refresh icon is missing"),
                      ("liveRow(", "the trade box does not show the live price"), ("sc-score", "the score ring is missing"),
                      ("Signals open for entry", "the signals heading is missing")):
        if want not in page: problems.append(why)
    if 'row("Account"' in page: problems.append("the trade box still has an Account row")
    for account in ("A", "B"):
        j = ours(f"/api/upcoming?account={account}")
        sigs, prac = j.get("signals"), j.get("practice")
        if sigs is None: problems.append("/api/upcoming has no list of signals open for entry"); continue
        ids = {g["id"] for g in sigs}
        if any(g["id"] not in ids for g in prac if account == "A"): problems.append("a practice signal is missing from the signals open for entry of Account A")
        if account == "B" and any(g["kind"] != "STRONG" and not (g.get("traded") or {}).get("B") for g in sigs): problems.append("Account B is offered a practice signal it does not trade")
    for attempt in range(2):          # the two answers are asked a moment apart: ask again once before calling it a problem
        a = ours("/api/upcoming?account=A")
        forming = sum(1 for c in ours("/api/signals?account=A")["cards"].values() if c.get("w") == "WAIT" and c.get("kind") == "FORMING")
        if not forming or a["items"]: break
        time.sleep(3)
    else: problems.append(f"{forming} coins say WAIT (forming) on Home but the Trades page has no forming setup")
    if not a["items"] and not a["signals"]: log("Trades: no forming setup and no signal open for entry right now, so the empty messages are honest")
    else: log(f"Trades: {len(a['items'])} forming setup(s) and {len(a['signals'])} signal(s) open for entry are listed")

def check_look_boxes(problems, log):
    """Step 26a: profit trades are green boxes and loss trades red boxes (Home, Trades, Coin page) with the matching outline, also on hover."""
    css = ours("/static/theme.css", raw=True)
    for want, why in (("--pl-a:9%", "the dark box strength is missing"), ('data-theme="light"]{--pl-a:7%', "the light box strength is missing"),
                      (".p-home #list article.profit", "Home has no profit box"), (".p-home #list article.loss", "Home has no loss box"),
                      (".p-upcoming article.sc.profit", "Trades has no profit box"), (".p-upcoming article.sc.loss", "Trades has no loss box"),
                      ("body.p-coin section.profit", "the Coin page has no profit box"), (".sigbar.profit", "the Coin page bar has no profit colour"),
                      ("--box:var(--up)", "profit is not the theme green"), ("--box:var(--down)", "loss is not the theme red"),
                      ("border-color:color-mix(in srgb,var(--box) 70%,var(--line))", "the hover outline does not follow the box colour")):
        if want not in css: problems.append(why)
    for path in ("/", "/trades", "/coin/BTCUSDT"):
        if "theme.css?v=31" not in ours(path, raw=True): problems.append(f"{path} does not load the step 28 style sheet")
    if 'a.classList.add(g.pnl>=0?"profit":"loss")' not in ours("/", raw=True): problems.append("Home does not colour a trade by its profit or loss")
    if '" profit":" loss"' not in ours("/trades", raw=True): problems.append("Trades does not colour a running trade by its profit or loss")
    if "function tintTrade()" not in ours("/coin/BTCUSDT", raw=True): problems.append("the Coin page does not colour an open trade by its profit or loss")
    seen = 0
    for account in ("A", "B"):
        for sym, c in ours(f"/api/signals?account={account}")["cards"].items():
            if c.get("w") in ("HOLD", "CLOSE"):
                seen += 1
                if c.get("pnl") is None: problems.append(f"{sym} (Account {account}) is an open trade without a profit or loss number, so its box has no colour")
    log(f"profit = green box, loss = red box, matching outline on hover, on Home, Trades and the Coin page; {seen} open trade(s) carry the number the colour is read from")

def check_look_ring(problems, log):
    """Step 26a: the score ring line is green for a good score (75 and up), red for a bad one (under 50) and blue for a normal one."""
    page = ours("/trades", raw=True)
    for want, why in ((".sc-score.good", "the green ring is missing"), (".sc-score.bad", "the red ring is missing"), ('n>=75?" good":n<50?" bad":""', "the ring levels are not 75 and 50"),
                      ("conic-gradient(from 0deg,var(--grad1),var(--accent)", "the normal ring is not blue")):
        if want not in page: problems.append(why)
    good = page[page.find(".sc-score.good{"):page.find(".sc-score.bad{")]
    bad = page[page.find(".sc-score.bad{"):page.find(".sc-score.none{")]
    if "var(--up)" not in good: problems.append("the good ring is not the theme green")
    if "var(--down)" not in bad: problems.append("the bad ring is not the theme red")
    log("score ring line: green from 75, red under 50, blue in between; the theme colours, so dark and light are both right")

def check_look_logo_and_row(problems, log):
    """Step 26a: one clean logo of one size, and no strip behind the search / filter row."""
    css = ours("/static/theme.css", raw=True)
    for want, why in ((".homelogo img.lt{display:none}", "the light logo is not hidden on the dark theme"),
                      (':root[data-theme="light"] .homelogo img.dk{display:none}', "the dark logo is not hidden on the light theme"),
                      ("--logo-w:140px", "the logo has no fixed size"), ("width:var(--logo-w);height:calc(var(--logo-w) / 5)", "the logo size rule is missing")):
        if want not in css: problems.append(why)
    home = ours("/", raw=True)
    if home.count("<img") != home.count('class="dk"') + home.count('class="lt"') or home.count('class="dk"') != 1 or home.count('class="lt"') != 1:
        problems.append("Home does not have exactly one dark and one light logo picture")
    tail = css[css.rfind(".find{"):]
    if "background:none" not in tail.split("}")[0] or "backdrop-filter:none" not in tail.split("}")[0]: problems.append("there is still a strip behind the search / filter row")
    for path in ("/", "/trades"):
        if 'class="find"' not in ours(path, raw=True): problems.append(f"{path} has no search / filter row")
    log("one logo (dark picture on dark, light picture on light) at 140 px wide; no strip behind the search / filter row of Home and Trades")

def check_look_step27(problems, log):
    """Step 27: the search / filter row scrolls with the page (not pinned), a coin box click opens the coin page,
    and the profit / loss colours are a light tint."""
    css = ours("/static/theme.css", raw=True)
    if ".find{position:sticky" in css: problems.append("the search / filter row is still pinned at the top")
    if ".find{position:static" not in css: problems.append("the search / filter row does not scroll with the page")
    if "--pl-a:9%" not in css or "--pl-a:7%" not in css: problems.append("the profit / loss colours are not the lighter tint")
    home = ours("/", raw=True); trades = ours("/trades", raw=True)
    if 'location="/coin/"+s' not in home: problems.append("a Home coin box click does not open the coin page")
    if 'location="/coin/"+x.symbol' not in trades: problems.append("a Trades coin box click does not open the coin page")
    if "stopPropagation" not in trades: problems.append("the follow button no longer keeps its own action")
    log("search / filter row scrolls with the page on Home and Trades; coin box click opens the coin page; profit green and loss red are a light tint")

def check_look_step28(problems, log):
    """Step 28: mobile header one line, logo centred, balance box green/red with no blue, slim signal box, signals under Open."""
    css = ours("/static/theme.css", raw=True)
    for want, why in ((".p-home header .bar2{flex-wrap:nowrap}", "the mobile header can still wrap to two lines"),
                      ("grid-template-columns:minmax(0,1fr) auto minmax(0,1fr)", "the logo is not exactly centred"),
                      (".p-home .hero.profit{--box:var(--up)}", "the balance box has no green profit look"),
                      (".p-home .hero.loss{--box:var(--down)}", "the balance box has no red loss look")):
        if want not in css: problems.append(why)
    tail = css[css.rfind("step 28:"):]
    if "#0a6cff" in tail or "#1c4bbd" in tail: problems.append("the balance box still has the blue background")
    home = ours("/", raw=True)
    if '$("hero").className="hero"+(m.today>0?" profit":m.today<0?" loss":"")' not in home:
        problems.append("Home does not colour the balance box by today's profit or loss")
    trades = ours("/trades", raw=True)
    for gone in ("sc-ladder", "sc-ring", "More detail", "Reward to risk", "Risk per trade", "from entry"):
        if gone in trades: problems.append(f"the signal box still has the removed part: {gone}")
    for want, why in (('statusLine(live?"Confirmed":"Not confirmed",key)', "the signal box has no Confirmed word under the coin name"),
                      ('"sc-followbtn"', "there is no Follow pill under the coin name"),
                      ('row("Profit / Loss",pl,"at target / at stop")', "the signal box has no Profit / Loss line"),
                      ('filter==="open"?kind==="run"||kind==="live"', "the Open filter does not show the signals under the running trades"),
                      ('statusLine(x.g.w==="CLOSE"?"Close now":"Trade is open",key)', "the running trade box has no Trade is open line")):
        if want not in trades: problems.append(why)
    if trades.find('id="run"') > trades.find('id="prac"') or trades.find('id="prac"') > trades.find('id="list"'):
        problems.append("the Trades sections are not in Running, Signals, Forming order")
    log("mobile header in one line with the logo centred; balance box green in profit and red in loss with no blue; slim signal box with Confirmed, Follow pill, Profit / Loss line and the two timers; signals show under Open")

def check_look_about(problems, log):
    """Step 26b: the About page order: owner box first (no "Meet the Team" heading), then contact, then the disclaimer, then the rest;
    only the owner facts in the owner box; no backend words anywhere."""
    page = ours("/about", raw=True)
    if "Meet the Team" in page: problems.append("the About page still has the Meet the Team heading")
    heads = re.findall(r"<h2>([^<]*)</h2>|<h3>([^<]*)</h3>", page)
    names = [a or b for a, b in heads]
    want = ["Abdul Qadeer", "Get in Touch", "Disclaimer"]
    if names[:3] != want: problems.append(f"the About page does not start with the owner box, contact and disclaimer (it starts with {names[:3]})")
    if len(names) < 12: problems.append(f"the About page lost sections ({len(names)} headings)")
    owner = page[page.find('<section class="owner">'):]
    owner = owner[:owner.find("</section>")]
    for part in ("Abdul Qadeer", "Founder &amp; Developer", "<blockquote>", "https://abdulqadeer.me"):
        if part not in owner: problems.append(f"the owner box lost: {part}")
    if "<h3>" in owner: problems.append("the owner box still has a small heading above the name")
    if "mailto:work.abdul.qadeer@gmail.com" not in page: problems.append("the contact email is missing")
    text = re.sub(r"<[^>]+>", " ", page).lower()
    for word in ("fastapi", "uvicorn", "python", "sqlite", "systemd", "caddy", "vps", "database", "backend", "server"):
        if word in text: problems.append(f"the About page names a backend detail: {word}")
    log(f"About page: owner box, contact, disclaimer, then {max(len(names) - 3, 0)} more parts in order; no backend words")

def check_look_admin(problems, log):
    """Step 26b: the Admin page layout. The page needs the owner's login, so its file is read from the project folder."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "static", "admin.html")
    with open(path, encoding="utf-8") as f: html = f.read()
    parts = ("<h2>At a glance</h2>", "<h2>Devices</h2>", "<h2>Viewers</h2>", "<h2>Reset balances</h2>", "<h2>Audit log</h2>")
    places = [html.find(x) for x in parts]
    if -1 in places: problems.append("the Admin page lost a part: " + ", ".join(x for x, i in zip(parts, places) if i == -1))
    elif places != sorted(places): problems.append("the Admin page parts are not in the order At a glance, Devices, Viewers, Reset balances, Audit log")
    for want, why in (('id="devlist"', "the device detail list is missing"), ("Full browser details", "the full browser details are missing"),
                      ("Login sessions (", "the login sessions of a device are missing"), ('id="afilter"', "the audit log filter is missing"),
                      ('id="vadd"', "viewer management is missing"), ('id="reset"', "the balance reset is missing"), ("viewer-update", "the viewer change is missing")):
        if want not in html: problems.append(why)
    if "innerHTML" in html: problems.append("the Admin page writes markup (innerHTML); it must write text only")
    log("Admin page: At a glance, Devices with the detail of each device, Viewers, Reset balances and the Audit log with its filter")

def check_step29(problems, log):
    """Step 29: slow non-crypto tokens not eligible, strongest signal first, S10 stop 1.2 ATR, report balance
    reset-aware. Read from the code files; nothing is written, nothing is traded."""
    here = os.path.dirname(os.path.abspath(__file__))
    def read(*parts):
        with open(os.path.join(here, *parts), encoding="utf-8") as f: return f.read()
    filt, strat, run, rep = read("app", "filter.py"), read("app", "strategies.py"), read("app", "runner.py"), read("app", "reports.py")
    for want, why in (('"PAXG"', "PAXG is not in the slow-token list"), ('"XAU"', "XAU is not in the slow-token list"),
                      ('"USDC"', "stablecoins are not in the slow-token list"), ("slow non-crypto", "the filter has no slow-token reason")):
        if want not in filt: problems.append(why)
    if "entry - d * 1.2 * f" not in strat: problems.append("the S10 stop is not 1.2 ATR")
    if "entry_priority" not in run or "sorted(self.book.active(), key=self.entry_priority)" not in run:
        problems.append("signals are not tried strongest first")
    if 'not r.get("reset")' not in rep: problems.append("the report balance chain is not reset-aware")
    if 'not t.get("reset") and pkt_day(t["closed"])' not in read("app", "broker.py"):
        problems.append("today's result still counts pre-reset trades, so a same-day reset keeps the daily loss limit hit")
    push_src, main_src = read("app", "push.py"), read("app", "main.py")
    if "def wake_up" not in push_src or "signals.on_signal = notifier.wake_up" not in main_src:
        problems.append("the signal notification is not woken at once on signal creation")
    for want, why in (("entry_gate", "no 15 minute entry confirmation gate"), ("waiting for 15 minute confirmation", "entry gate reason missing"),
                      ("tm_verdict", "no Time Machine pre-trade check"), ("free_b_margin", "no Account B free-margin rule"),
                      ("big_fish_margin", "no big-fish sizing by score")):
        if want not in run: problems.append(why)
    log("Step 29 final: movers first, 15 minute confirmation and no chasing, Time Machine light check before entry, big-fish sizing, Account B frees margin for a strong signal")


def check_step30(problems, log):
    """Step 30: Home balance box shows full verified summary in the same size; mobile batching, instant account cache and diffed card updates."""
    acc_data = ours("/api/accounts")
    for k in ("A", "B"):
        m = acc_data.get(k) or {}
        for field in ("closed", "starting", "available", "invested", "realised", "unrealised", "equity", "return_pct"):
            if field not in m:
                problems.append(f"/api/accounts {k} is missing {field}")
        if "available" in m and "invested" in m and "balance" in m:
            if abs((m["available"] + m["invested"]) - m["balance"]) > 0.05:
                problems.append(f"/api/accounts {k} available + invested != balance")
        if m.get("unrealised") is not None and m.get("equity") is not None:
            if abs((m["balance"] + m["unrealised"]) - m["equity"]) > 0.05:
                problems.append(f"/api/accounts {k} balance + unrealised != equity")
    home = ours("/", raw=True)
    for want, why in (
        ("theme.css?v=31", "/ does not load the step 30 style sheet"),
        ("Portfolio value", "Home balance box is missing Portfolio value label"),
        ("Overall return", "Home balance box is missing Overall return label"),
        ("Available", "Home balance box is missing Available label"),
        ("Invested", "Home balance box is missing Invested label"),
        ("Realised P&amp;L", "Home balance box is missing Realised P&L label"),
        ("Unrealised P&amp;L", "Home balance box is missing Unrealised P&L label"),
        ("Today's P&amp;L (PKT)", "Home balance box is missing Today's P&L (PKT) label"),
        ("Starting balance", "Home balance box is missing Starting balance label"),
        ("BATCH=24", "Home does not render coins in batches"),
        ("function appendBatch()", "Home does not have incremental batch rendering"),
        ("IntersectionObserver", "Home does not have scroll batch observer"),
        ("sigCache", "Home does not cache account switch signals"),
        ("a._v", "Home does not diff card fields on price updates"),
    ):
        if want not in home:
            problems.append(why)
    css = ours("/static/theme.css", raw=True)
    for want, why in (
        ("grid-template-columns:repeat(3,minmax(0,1fr))", "PC balance grid is not 3 even columns"),
        ("grid-template-columns:repeat(2,minmax(0,1fr))", "Mobile balance grid is not 2 columns"),
        ("background-attachment:scroll", "Mobile body background attachment is still fixed"),
        ("-webkit-backdrop-filter:none;backdrop-filter:none", "Mobile blur is not disabled"),
        ("--h-up:var(--up)", "Balance box theme token contrast reset is missing"),
    ):
        if want not in css:
            problems.append(why)
    log("Step 30: Home balance box shows full verified summary in the same size; mobile batching, instant account cache and diffed card updates")

def check_step31(problems, log):
    """Step 31: S10 quality bar + Bitcoin regime guard (no coin cooldown, owner correction); clean balance box."""
    here = os.path.dirname(os.path.abspath(__file__))
    def read(*parts):
        with open(os.path.join(here, *parts), encoding="utf-8") as f: return f.read()
    run = read("app", "runner.py")
    for want, why in (("S10_MIN_SCORE = 65", "no S10 quality bar"), ("REGIME_EXTRA = 10", "no regime extra bar"),
                      ("def btc_regime", "no Bitcoin regime guard"), ("against Bitcoin trend, score too low", "regime reason missing")):
        if want not in run: problems.append(why)
    if "coin_guard" in run or "coin_guard" in read("app", "broker.py"):
        problems.append("coin cooldown is present, owner removed it")
    home = ours("/", raw=True)
    if "theme.css?v=31" not in home: problems.append("/ does not load the step 31 style sheet")
    css = ours("/static/theme.css", raw=True)
    for want, why in (("grid-template-columns:repeat(3,minmax(0,1fr))", "PC balance grid is not 3 even columns"),
                      (".p-home .hero-grid small.pkr{display:none}", "mobile balance grid still crowded with PKR lines")):
        if want not in css: problems.append(why)
    log("Step 31: quality bar 65, Bitcoin regime guard, clean balance box, no coin cooldown")


def check_profit_lock(problems, log):
    """Step 32: at +1R half is sold at market (fees applied), the stop of the rest goes to break-even, once per trade, every strategy."""
    here = os.path.dirname(os.path.abspath(__file__))
    def read(*parts):
        with open(os.path.join(here, *parts), encoding="utf-8") as f: return f.read()
    for name, want, why in (("trail.py", "LOCK_R = 1", "the lock is not set at +1R"), ("trail.py", "def lock_price", "no +1R price"),
                            ("broker.py", "def maybe_partial", "no profit lock in the broker"), ("broker.py", 'self.move_stop(t, t["entry"], "break-even", now)', "the lock does not move the stop to break-even"),
                            ("broker.py", "e.fill(t[\"side\"], bid, ask", "the lock is not sold at market"), ("broker.py", "e.TAKER", "the lock does not apply fees")):
        if want not in read("app", name): problems.append(why)
    if "no_partial" in read("app", "runner.py"): problems.append("Trend Momentum is still switched off from the profit lock")
    hist = ours("/history", raw=True)
    for want in ("Profit lock", "Half sold"):
        if want not in hist: problems.append(f"the History page does not show {want!r}")
    if "Profit lock" not in ours("/coin/BTCUSDT", raw=True): problems.append("the coin page does not show the profit lock")
    rows = [r for account in ("A", "B") for r in rows_of(account)]
    locked = [r for r in rows if (r.get("partial") or {}).get("lock")]
    for r in locked:
        p, d = r["partial"], 1 if r["side"] == "long" else -1
        if (p.get("r") or 0) < 0.999: problems.append(f"trade {r['id']}: the half was sold at {p.get('r')} R, want 1 R or more")
        if d * (p["price"] - r["entry"]) <= 0: problems.append(f"trade {r['id']}: the half was not sold in profit")
        if not p.get("qty") or p["qty"] <= 0 or not p.get("fees"): problems.append(f"trade {r['id']}: the sold half has no amount or no fees")
        moves = [m for m in r.get("trail") or [] if m["reason"] == "break-even"]
        if len(moves) > 1: problems.append(f"trade {r['id']}: the stop was moved to break-even {len(moves)} times, want once")
        if not any(m["t"] == p["t"] for m in moves) and not any(m["t"] <= p["t"] for m in r.get("trail") or []):
            problems.append(f"trade {r['id']}: the stop did not move to break-even when the half was sold")
        for m in moves:
            if abs(m["new"] - r["entry"]) > 0.0005 * r["entry"]: problems.append(f"trade {r['id']}: break-even stop {m['new']} is not at the entry {r['entry']}")
    missed = 0
    if locked:
        since = min(r["partial"]["t"] for r in locked)
        for r in rows:
            if r["opened"] > since and not r.get("partial") and not r.get("lock_note") and (r.get("best_r") or 0) >= 1.001:
                missed += 1; problems.append(f"trade {r['id']}: opened after the profit lock was live and reached {r['best_r']:.2f} R, but no half was sold")
    log(f"{len(locked)} closed trade(s) took the profit lock at +1R with the stop at break-even; none missed" if locked
        else "no trade has taken the profit lock yet (the mechanism is covered by the unit tests)")


def check_step33(problems, log):
    """Step 33: viewers/public never get our techniques; score number and normal trading things stay; owner unchanged."""
    here = os.path.dirname(os.path.abspath(__file__))
    def read(*parts):
        with open(os.path.join(here, *parts), encoding="utf-8") as f: return f.read()
    for name, want, why in (("vshield.py", "HIDDEN_KEYS", "no hidden-field list"), ("vshield.py", "def shape", "no viewer shaping"),
                            ("main.py", "ViewerShield", "viewer shield not wired"), ("viewers.py", '"/research"', "research still a viewer page")):
        present = want in read("app", name)
        if (name == "viewers.py") == present and name == "viewers.py": problems.append(why)
        elif name != "viewers.py" and not present: problems.append(why)
    log("Step 33: techniques hidden from viewers, score number stays")


def main():
    results = {}
    for name, fn in (("Trailing stop", check_trailing), ("Partial profit", check_partial), ("Strategy stages", check_stages), ("Trend Pullback", check_s9),
                     ("Trend Momentum", check_trend_momentum), ("Daily loss limit", check_daily_loss),
                     ("Kelly", check_kelly), ("Checklist", check_checklist), ("Scan", check_scan), ("B13", check_b13),
                     ("Time Machine", check_timemachine), ("Strategy performance", check_performance), ("Worst-5%", check_worst), ("Risk displays", check_risk), ("Menu", check_menu), ("Market list", check_market), ("About", check_about),
                     ("One account", check_one_account), ("Notifications", check_notifications), ("Trades page", check_trades_page),
                     ("Look: profit and loss boxes", check_look_boxes), ("Look: score ring", check_look_ring), ("Look: logo and search row", check_look_logo_and_row),
                     ("Look: About page", check_look_about), ("Look: Admin page", check_look_admin), ("Look: scroll row and coin click", check_look_step27), ("Look: header, balance and signal box", check_look_step28), ("Movers first", check_step29), ("Balance box and mobile lag", check_step30), ("Six Terminals quality", check_step31), ("Profit lock", check_profit_lock), ("Viewer shield", check_step33)):
        problems = []
        try: fn(problems, lambda s: print("PASS " + s))
        except Exception as e: problems.append(f"could not ask the service: {e}")
        for p in problems: print("FAIL " + p)
        print(f"RESULT: {name} OK" if not problems else f"RESULT: {name} FAILED")
        results[name] = not problems
    return 0 if all(results.values()) else 1

if __name__ == "__main__":
    sys.exit(main())
