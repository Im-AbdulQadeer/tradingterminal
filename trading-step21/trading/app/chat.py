"""AI chat for the owner (step 15). Rule based: no outside service, no key, no network call.

The question is matched against fixed word rules (topic, account, coin, period). The answer is then built from the live objects of
the running platform (broker, market, signal engine, report store, learning store), so every number in an answer comes from the
server at the moment of the question. Nothing here writes anything, opens a trade, changes a rule or touches a file: it only reads.
When the data for a question does not exist yet, the answer says so in words instead of showing a number.

ask(question, terminal, state) -> one answer dict:
  topic, title, blocks (p / kv / ul / table), text (the same answer as plain text), follow (next questions to offer), state, now, stamp."""
import re
from . import engine as e, learn, reports as rp, tradelog as tl

MAX_QUESTION = 400
SELFTEST = ("What is my balance?", "What are my open trades?", "Show my last 5 trades", "How is it doing all time?", "Which signals are active now?",
            "Is everything running well?", "Show the daily report", "Is the learning ready?")        # asked by chatcheck.py on the server
ACCOUNTS = ("A", "B")
TOPICS = ("overview", "open", "balance", "performance", "history", "trade", "coin", "signals", "upcoming", "learning", "reports", "limits",
          "mistakes", "strategies", "market", "movers", "health", "help", "hello", "unknown")
EXAMPLES = ("What are my open trades?", "How is account A doing today?", "What is my balance?", "Show my last 5 trades", "Tell me about BTC",
            "Which signals are active now?", "Show the daily report", "Is the learning ready?", "Which mistakes cost me the most?", "Is everything running well?")

# ---------------------------------------------------------------- the platform as the chat sees it (read only)

class Terminal:
    """What the chat reads. Built fresh for every question; the rows of finished trades are worked out once per question."""
    def __init__(self, market, broker, signals, report_store, rate, now, learning=None, health=None):
        self.market, self.broker, self.signals, self.reports, self.rate, self.now = market, broker, signals, report_store, rate, now
        self.learning, self.health = learning or (lambda: {"versions": [], "active": None, "job": None}), health or (lambda: {})
        self._rows, self._coins = {}, None

    @property
    def coins(self):
        if self._coins is None: self._coins = self.market.status()["coins"]
        return self._coins

    def removed(self): return getattr(self.market, "removed", None) or {}

    def rows(self, account):
        if account not in self._rows: self._rows[account] = tl.closed_rows(self.broker.all, account)
        return self._rows[account]

def read_learning():
    """The learning store, read only (no job is touched): the versions, the active one and the last job."""
    from . import learndb
    store = learndb.Store()
    try: return {"versions": store.versions(), "active": store.active(), "job": store.job()}
    finally: store.db.close()

# ---------------------------------------------------------------- words in, plain facts out

COMMON = frozenset("""act ark bat cat cow fun gas hot one not pen red sun win ray all new sky big now low high buy sell top day run use can the and for are you how why what who
    has had was did get got see say way due let its any pnl fee key net max min tag bot ago sec yes off out own per set try two far few bad ask add end fit lot map mix odd pay pop
    raw row saw she him her his may nor our yet long short stop open hold last best worst loss profit time near people rare token super usual zen move magic band beat sand fast
    safe trade trades coin coins mine show tell give list help hello hey today week month account both with from this that have been will your about when where which does
    daily weekly report reports home ever wait back side data live real next soon price still again more most less much many some only just here they them then than were very
    like also into over under after before risk test rule rules mind game play make made win wins lose lost""".split())
NAMES = {"bitcoin": "BTC", "ethereum": "ETH", "ether": "ETH", "solana": "SOL", "ripple": "XRP", "dogecoin": "DOGE", "cardano": "ADA", "litecoin": "LTC",
         "chainlink": "LINK", "avalanche": "AVAX", "polkadot": "DOT", "tron": "TRX", "toncoin": "TON", "binance": "BNB", "shiba": "SHIB", "gold": "PAXG"}

def clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:MAX_QUESTION]

def find_coin(question, term):
    """The coin (symbol like BTCUSDT) the question is about, or None. A short lower case word that is also a normal word is not a coin."""
    known = set(term.coins) | set(term.removed())
    bases = {s[:-4]: s for s in known if s.endswith("USDT")}
    mixed = question != question.upper()                      # a question written all in capitals is not shouting tickers
    for word in re.findall(r"[A-Za-z0-9]+", question):
        low, up = word.lower(), word.upper()
        typed = mixed and word == up                          # the owner wrote it as a ticker (BTC)
        if up.endswith("USDT") and up in known: return up
        if low in NAMES: up = NAMES[low]
        elif len(word) < 2 or (low in COMMON and not typed) or (len(word) == 2 and not typed): continue
        for key in (up, "1000" + up, "1000000" + up):
            if key in bases: return bases[key]
    return None

def find_accounts(q):
    if re.search(r"\bboth\b|all accounts|\ba and b\b|\ba & b\b|\ba/b\b", q): return ACCOUNTS
    found = re.findall(r"\baccount\s*([ab])\b|\b([ab])\s*account\b|\bterminal\s*([ab])\b|\b(?:for|of|in|on|from)\s+([ab])\s*(?:\?|\.|!|,|$|\band\b|\baccount\b)", q)
    return tuple(sorted({x.upper() for tup in found for x in tup if x}))

def find_period(q):
    """(days, n): days is 1 for today, 7, 30, 0 for all time, 'yesterday' or None; n is a number of trades (last 10 trades)."""
    days, n = None, None
    if "yesterday" in q: days = "yesterday"
    elif re.search(r"\btoday\b|today's|todays", q): days = 1
    elif re.search(r"this week|past week|last week|\bweek(ly)?\b|7 days", q): days = 7
    elif re.search(r"this month|past month|last month|\bmonth(ly)?\b|30 days", q): days = 30
    elif re.search(r"all[- ]time|overall|since the start|since start|\bever\b|in total|\btotal\b|so far", q): days = 0
    m = re.search(r"\b(?:last|latest|recent|past|previous|first|top)\s+(\d{1,4})\s*(trades?|days?|positions?)?", q)
    if m:
        if (m.group(2) or "").startswith("day"): days = min(max(int(m.group(1)), 1), 3650)
        else: n = min(max(int(m.group(1)), 1), 20)
    return days, n

RULES = (                                    # (topic, regex) in this order; the first one that fits wins
    ("help", r"\bhelp\b|what can (you|i)|what do you (know|do)|how (do|can) i (use|ask)|\bexamples?\b|\bcommands?\b|what (should|can) i ask"),
    ("hello", r"^(hi|hello|hey|salam|salaam|assalam\S*|good (morning|evening|afternoon)|thanks|thank you|thx|ok|okay|cool|great)\b[^a-z]*(there|bot|buddy)?[^a-z]*$"),
    ("health", r"\b(health|healthy|uptime|latency|lag|delayed|stale|connected|connection|server|system|alive|online|offline|crash\w*|errors?)\b|"
               r"is (it|everything|the (bot|terminal|platform|app)) (running|working|ok|okay|fine|up)|running (well|ok|fine)"),
    ("overview", r"overview|everything|whole terminal|brief me|catch me up|what'?s (going on|happening|new|up)\b|how (am i|are we|is it|is the terminal) (doing|going)|how are things|"
                 r"(?<!account )\bstatus\b|\bsummary\b|dashboard|state of"),
    ("reports", r"\breports?\b"),
    ("learning", r"\blearn\w*|\btrain\w*|back ?test\w*|\brules?\b|\bmodel\b|readiness|\bversions?\b|approved|rollback"),
    ("mistakes", r"mistakes?|lessons?|why (do|did|am|are|was) .*(los[et]|losing|loss|stopped)|what (went|goes) wrong|bad trades?"),
    ("strategies", r"strateg|\bs[1-9]\b"),
    ("limits", r"limit|\brisk\b|max(imum)? open|\bfloor\b|paus(e|ed)|blocked|why (is|are|was|did)n'?t|why no (trade|signal)|not trading|"
              r"can (it|you|the bot) (still )?trade|allowed|safety|cooldown|why .*(not|n'?t|no) .*(trad|signal|enter|buy|sell|tak)"),
    ("signals", r"signals?|\bbuy\b|\bsell\b|should i (buy|sell|trade|enter)|what (to|should i) (trade|buy|sell)|trade ideas?"),
    ("upcoming", r"upcoming|forming|setups?|about to|close to|watch ?list|next (trade|signal)|almost"),
    ("movers", r"gainers?|top losers|biggest losers|movers?|top coins?|biggest (move|gain|drop)|pumping|dumping|most volatile|highest volume|funding"),
    ("market", r"\bnews\b|headlines?|\bfear\b|greed|macro|\bcpi\b|\bfomc\b|market (mood|trend|sentiment|today|condition)|sentiment|\bevents?\b|economic|calendar|trend"),
    ("open", r"\bopen\b|positions?|holding|\bhold(s|ing)?\b|live trades?|running trades?|current(ly)?|trades? (now|right now)|floating|unrealis|in (a )?trade|active trades?"),
    ("balance", r"balance|equity|how much (money|do i have|cash)|funds?\b|capital|wallet|margin used|used margin|account (status|summary|info|size)|worth"),
    ("history", r"history|latest|recent|previous trades?|last (\d+ |few |ten |five )?(closed |finished )?trades?|closed trades?|finished trades?|past trades?|best trade|worst trade|"
                r"biggest (win|loss)|top (win|trade)|list( of)? trades|all trades|winning trades?|losing trades?|\bwinners?\b|\blosers?\b|\blosses\b"),
    ("performance", r"profit|pnl|p/l|p&l|win ?rate|\bwon\b|\bmak(e|ing)\b|\bmade\b|earn|performance|results?|\bnet\b|drawdown|stats|statistics|how much .*(lost|lose|loss)|\bfees?\b"),
    ("performance", r"^(?!.*\btrades?\b).*(\btoday\b|today's|yesterday|this (week|month)|all[- ]time|overall)"),
    ("history", r"\btrades?\b"),
)
WITH_COIN = {"open", "history", "performance", "trade"}        # these use the coin as a filter; every other topic with a coin is the coin report
ASK_COIN = {None, "signals", "upcoming", "market", "overview", "movers", "limits", "health"}
PRONOUN = re.compile(r"\b(it|its|this coin|that coin|there|same coin)\b")

def understand(text, term, state):
    """The intent behind a question: topic, accounts, coin, period, order, result, kind, number of trades."""
    q = clean(text)
    low = q.lower()
    state = state or {}
    days, n = find_period(low)
    I = {"topic": None, "accounts": find_accounts(low), "coin": find_coin(q, term), "days": days, "n": n, "order": "recent", "result": "", "kind": "daily",
         "trade_id": None, "pkr": bool(re.search(r"\bpkr\b|rupees?|\brs\b|pakistan", low))}
    m = re.search(r"(?:\btrade\s*(?:no\.?|number|id)?\s*#?\s*|#)(\d{1,9})\b", low)
    if m: I["trade_id"], I["topic"] = int(m.group(1)), "trade"
    else:
        for topic, rx in RULES:
            if re.search(rx, low): I["topic"] = topic; break
    if re.search(r"\bweekly\b|week'?s? report|week report", low): I["kind"] = "weekly"
    if re.search(r"best|biggest win|top (win|trade)|most profit", low): I["order"] = "best"
    elif re.search(r"worst|biggest loss|most loss", low): I["order"] = "worst"
    if re.search(r"\bwin(s|ning|ners?)?\b", low) and not re.search(r"win ?rate", low): I["result"] = "win"
    elif re.search(r"\blos(s|ses|ing|ers?)\b", low) and I["topic"] == "history": I["result"] = "loss"
    if I["topic"] == "overview" and (I["days"] is not None or I["accounts"]): I["topic"] = "performance"      # "how is account A doing today"
    if I["coin"] and I["topic"] in ASK_COIN: I["topic"] = "coin"
    if I["topic"] is None and I["coin"]: I["topic"] = "coin"
    if I["topic"] is None and state.get("topic") in TOPICS and (I["accounts"] or I["coin"] or I["days"] is not None or I["n"] or I["result"]):
        I["topic"] = state["topic"]                                        # a follow up like "and for B?" or "what about ETH?"
        for k in ("order", "result", "kind"):
            if state.get(k) and I[k] in ("recent", "", "daily"): I[k] = state[k]
        if I["coin"] and I["topic"] in ("overview", "help", "hello", "unknown"): I["topic"] = "coin"
    if not I["coin"] and state.get("coin") and PRONOUN.search(low) and I["topic"] in (None, *WITH_COIN, "coin", "signals", "upcoming"):
        I["coin"] = state["coin"]                                          # "and its history?"
        if I["topic"] in (None, "signals", "upcoming"): I["topic"] = "coin"
    if not I["accounts"] and state.get("accounts") and re.search(r"\b(it|them|that|those|same)\b", low) and I["topic"] == state.get("topic"):
        I["accounts"] = tuple(state["accounts"])
    I["topic"] = I["topic"] or "unknown"
    return I

def clean_state(state, term):
    """The browser sends back the state of the last answer; only known words are accepted."""
    if not isinstance(state, dict): return {}
    out = {}
    if state.get("topic") in TOPICS: out["topic"] = state["topic"]
    accounts = state.get("accounts")
    if isinstance(accounts, list) and all(a in ACCOUNTS for a in accounts): out["accounts"] = tuple(accounts)
    coin = state.get("coin")
    if isinstance(coin, str) and re.fullmatch(r"[A-Z0-9]{2,24}", coin) and (coin in term.coins or coin in term.removed()): out["coin"] = coin
    if state.get("order") in ("recent", "best", "worst"): out["order"] = state["order"]
    if state.get("result") in ("win", "loss"): out["result"] = state["result"]
    if state.get("kind") in ("daily", "weekly"): out["kind"] = state["kind"]
    return out

# ---------------------------------------------------------------- writing numbers

class Fmt:
    def __init__(self, rate, pkr): self.rate, self.pkr = rate, pkr

    @staticmethod
    def px(x):
        if x is None: return "n/a"
        x = float(x); a = abs(x)
        s = f"{x:,.2f}" if a >= 1000 else f"{x:.4f}" if a >= 1 else f"{x:.6f}" if a >= 0.01 else f"{x:.8f}"
        whole, _, frac = s.partition(".")
        return whole + "." + frac.rstrip("0").ljust(2, "0")

    def usd(self, x, sign=True):
        if x is None: return "n/a"
        x = float(x)
        s = (f"{x:+,.4f}" if sign else f"{x:,.4f}") if 0 < abs(x) < 0.1 else (f"{x:+,.2f}" if sign else f"{x:,.2f}")
        s += " USDT"
        if self.pkr: s += f" (about PKR {x * float(self.rate):+,.0f})" if sign else f" (about PKR {x * float(self.rate):,.0f})"
        return s

    @staticmethod
    def pct(x, digits=1, sign=False): return "n/a" if x is None else (f"{float(x):+.{digits}f}%" if sign else f"{float(x):.{digits}f}%")
    @staticmethod
    def share(x): return "n/a" if x is None else f"{float(x) * 100:.0f}%"
    @staticmethod
    def big(x):
        if x is None: return "n/a"
        x = float(x)
        for div, tag in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if abs(x) >= div: return f"{x / div:.2f}{tag}"
        return f"{x:.0f}"
    @staticmethod
    def factor(x): return "no losing trade" if x is None else f"{x:.2f}"

def tone(x): return "up" if x is not None and x > 0 else "down" if x is not None and x < 0 else ""
def dur(s):
    if s is None: return "n/a"
    s = max(0, float(s))
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min" if s < 5400 else f"{s / 3600:.1f} h" if s < 172800 else f"{s / 86400:.1f} days"
def clock(ms): return (tl.pkt_text(ms) + " PKT") if ms else "n/a"
def short_clock(ms): return tl.pkt_text(ms)[5:16] if ms else "n/a"
def plural(n, word, many=None): return f"{n} {word if n == 1 else many or word + 's'}"
def scope(accts): return "both accounts" if len(accts) == 2 else f"Account {accts[0]}"
def P(x): return {"t": "p", "x": x}
def KV(rows): return {"t": "kv", "rows": [list(r) + [""] * (3 - len(r)) for r in rows]}
def UL(items): return {"t": "ul", "items": list(items)}
def TBL(head, rows): return {"t": "table", "head": list(head), "rows": rows}
def cell(x, t=""): return {"x": x, "tone": t} if t else x

def plain(title, blocks):
    out = [title]
    for b in blocks:
        if b["t"] == "p": out.append(b["x"])
        elif b["t"] == "kv": out += [f"{k}: {v}" for k, v, _ in b["rows"]]
        elif b["t"] == "ul": out += ["- " + x for x in b["items"]]
        else:
            out.append(" | ".join(b["head"]))
            out += [" | ".join(str(c["x"]) if isinstance(c, dict) else str(c) for c in r) for r in b["rows"]]
    return "\n".join(out)

# ---------------------------------------------------------------- the answers (each returns title, blocks, next questions)

def accts(I): return I["accounts"] or ACCOUNTS
def short(symbol): return symbol.replace("USDT", "")

def open_line(T, F, t):
    p = T.signals.open_pnl(t, T.now)
    return p, [t["account"], short(t["symbol"]), t["side"].upper(), F.px(t["entry"]), F.px(T.coins.get(t["symbol"], {}).get("price")),
               "n/a (no live price)" if p is None else cell(F.usd(p[0]), tone(p[0])), "n/a" if p is None else cell(F.pct(p[1], 1, True), tone(p[1])),
               F.px(t["stop"]), F.px(t["target"]), dur((T.now - t["opened"]) / 1000), f"{t.get('kind') or 'n/a'} {t.get('strategy') or ''}".strip()]

def a_open(T, I, F):
    mine = []
    for a in accts(I): mine += [t for t in T.broker.open_trades(a) if not I["coin"] or t["symbol"] == I["coin"]]
    what = f" on {short(I['coin'])}" if I["coin"] else ""
    if not mine:
        active = T.signals.book.active()
        return f"Open trades{what}", [P(f"There is no open trade{what} in {scope(accts(I))} right now."),
                                      P(f"{plural(len(active), 'signal is', 'signals are')} active at the moment." if active else "No signal is active at the moment.")], \
            ["Which signals are active now?", "Show my last 5 trades"]
    rows, kv = [], []
    for a in accts(I):
        own = [t for t in mine if t["account"] == a]
        if not own: continue
        lines = [open_line(T, F, t) for t in sorted(own, key=lambda t: t["opened"])]
        known = [p[0] for p, _ in lines if p is not None]
        rows += [r for _, r in lines]
        text = f"{len(own)} open (limit {e.ACCOUNTS[a]['max_open']}), margin in use {F.usd(sum(float(t['margin']) for t in own), False)}"
        text += (", floating P/L " + F.usd(sum(known))) if known else ", no live price yet"
        if known and len(known) < len(own): text += f" (not counting {len(own) - len(known)} trade(s) without a live price)"
        kv.append((f"Account {a}", text, tone(sum(known)) if known else ""))
    return f"Open trades{what}", [P(f"{plural(len(mine), 'open trade')}{what}, from the live quotes of the server:"), KV(kv),
                                  TBL(["Acct", "Coin", "Side", "Entry", "Price now", "P/L now", "ROE", "Stop", "Target", "Open for", "Type"], rows),
                                  P("P/L now is what the trade would give if it closed at the live bid/ask this second, after fees and funding so far.")], \
        ["What is my balance?", "Show my last 5 trades", "Which signals are active now?"]

def a_balance(T, I, F):
    blocks = []
    for a in accts(I):
        s, cfg = T.broker.summary(a, T.now), e.ACCOUNTS[a]
        mine = T.broker.open_trades(a)
        live = [T.signals.open_pnl(t, T.now) for t in mine]
        floating = sum(p[0] for p in live if p) if mine and all(live) else None
        change = float(s["balance"] - cfg["start"])
        limit = e.daily_loss_limit(a, s["balance"])          # step 21: 3% of the balance, per account, per Pakistan day
        hit = s["today_pnl"] <= -limit
        kv = [("Balance", F.usd(s["balance"], False), ""), ("Started with", F.usd(cfg["start"], False), ""),
              ("Change since the start", F.usd(change) + f" ({F.pct(change / float(cfg['start']) * 100, 1, True)})", tone(change)),
              ("Today's result (closed trades)", F.usd(s["today_pnl"]), tone(float(s["today_pnl"]))),
              ("Today's loss limit (3% of the balance)", F.usd(limit, False) + (" (reached: no new trades today)" if hit else ""), "down" if hit else ""),
              ("Open trades", f"{len(mine)} of {cfg['max_open']}", ""), ("Margin in use", F.usd(s["used_margin"], False), "")]
        if mine: kv.append(("Floating P/L of the open trades", F.usd(floating) if floating is not None else "n/a (a live price is missing)", tone(floating)))
        if floating is not None: kv.append(("Balance with floating P/L", F.usd(float(s["balance"]) + floating, False), ""))
        blocks += [P(f"Account {a}"), KV(kv)]
    blocks.append(P("These are paper accounts with virtual money."))
    return "Balance", blocks, ["What are my open trades?", "How is it doing today?", "What is the daily loss limit?"]

PERIODS = (("Today", 1), ("Last 7 days", 7), ("Last 30 days", 30), ("All time", 0))

def pick(T, a, days, coin="", result=""):
    rows = T.rows(a)
    if days == "yesterday":
        d = tl.pkt_day(T.now) - 1
        return tl.pick([r for r in rows if tl.pkt_day(r["closed"]) == d], T.now, coin=coin, result=result)
    return tl.pick(rows, T.now, coin=coin, result=result, days=days or 0)

def stat_rows(F, s):
    return [("Trades", f"{s['n']} ({s['wins']} won, {s['losses']} lost)", ""), ("Win rate", F.share(s["win_rate"]), ""), ("Net result", F.usd(s["net"]), tone(s["net"])),
            ("Profit factor", F.factor(s["pf"]), ""), ("Average R", "n/a" if s["avg_r"] is None else f"{s['avg_r']:+.2f}", ""),
            ("Fees paid", F.usd(s["fees"], False), ""), ("Funding", F.usd(s["funding"]), ""),
            ("Best trade", F.usd(s["best"]), "up" if s["best"] and s["best"] > 0 else ""), ("Worst trade", F.usd(s["worst"]), "down" if s["worst"] and s["worst"] < 0 else ""),
            ("Longest drop (max drawdown)", F.usd(s["max_dd"], False) + f" ({F.pct(s['max_dd_pct'])})", "")]

def a_performance(T, I, F):
    blocks, coin = [], I["coin"] or ""
    what = f" on {short(coin)}" if coin else ""
    for a in accts(I):
        base = float(e.ACCOUNTS[a]["start"])
        if I["days"] is None:
            body = []
            for label, d in PERIODS:
                s = tl.stats(pick(T, a, d, coin), base)
                body.append([label, s["n"], s["wins"], F.share(s["win_rate"]), cell(F.usd(s["net"]), tone(s["net"])), F.factor(s["pf"])])
            blocks += [P(f"Account {a}{what}"), TBL(["Period", "Trades", "Won", "Win rate", "Net result", "Profit factor"], body)]
        else:
            label = "yesterday" if I["days"] == "yesterday" else "today" if I["days"] == 1 else "all time" if I["days"] == 0 else f"the last {I['days']} days"
            s = tl.stats(pick(T, a, I["days"], coin), base)
            blocks.append(P(f"Account {a}{what}, {label}" + ("" if s["n"] else ": no finished trade in this period.")))
            if s["n"]: blocks.append(KV(stat_rows(F, s)))
    if not any(T.rows(a) for a in accts(I)): blocks.append(P("There is no finished trade yet, so there is nothing to total."))
    blocks.append(P("Only finished trades are counted; open trades are not in these numbers. Net = after fees, funding and slippage."))
    return f"Results{what}", blocks, ["Show my last 5 trades", "Which mistakes cost me the most?", "Show the weekly report"]

def a_history(T, I, F):
    found = []
    for a in accts(I): found += pick(T, a, I["days"], I["coin"] or "", I["result"])
    key = {"recent": lambda r: (-r["closed"], -r["id"]), "best": lambda r: (-r["net"], -r["closed"]), "worst": lambda r: (r["net"], -r["closed"])}[I["order"]]
    found.sort(key=key)
    n = I["n"] or 5
    what = {"": "finished trades", "win": "winning trades", "loss": "losing trades"}[I["result"]] + (f" on {short(I['coin'])}" if I["coin"] else "")
    order = {"recent": "newest first", "best": "best result first", "worst": "worst result first"}[I["order"]]
    if not found: return "Trades", [P(f"No {what} found for {scope(accts(I))}" + (" in this period." if I["days"] is not None else "."))], ["How is it doing today?"]
    shown = found[:n]
    body = [[f"#{r['id']}", short_clock(r["closed"]), r["account"], r["coin"], r["side"].upper(), cell(F.usd(r["net"]), tone(r["net"])),
             "n/a" if r["r"] is None else f"{r['r']:+.2f}R", r["reason_text"]] for r in shown]
    return "Trades", [P(f"{plural(len(found), 'matching trade')} ({what}) in {scope(accts(I))}, net {F.usd(sum(r['net'] for r in found))}. Showing {len(shown)}, {order}:"),
                      TBL(["No.", "Closed (PKT)", "Acct", "Coin", "Side", "Net", "R", "Exit"], body),
                      P(f"Ask for a trade by its number (for example: trade #{shown[0]['id']}) to see all of its details.")], \
        [f"Trade #{shown[0]['id']}", "Show my worst trades", "How is it doing today?"]

def a_trade(T, I, F):
    tid = I["trade_id"]
    t = next((x for x in T.broker.all if x["id"] == tid), None)
    if t is None: return f"Trade #{tid}", [P(f"There is no trade with the number {tid} on this server.")], ["Show my last 5 trades"]
    coin = short(t["symbol"])
    if t.get("closed") is None or t.get("net") is None:
        is_open = t.get("closed") is None
        p = T.signals.open_pnl(t, T.now) if is_open else None
        kv = [("Account", t["account"], ""), ("Coin and side", f"{coin} {t['side'].upper()}", ""), ("Status", "open" if is_open else "closing, the result is not final yet", ""),
              ("Entry", F.px(t["entry"]), ""), ("Stop", F.px(t["stop"]), ""), ("Target", F.px(t["target"]), ""), ("Margin", F.usd(t["margin"], False), ""),
              ("Leverage", f"{t['leverage']}x", ""), ("Opened", clock(t["opened"]), ""), ("Open for", dur((T.now - t["opened"]) / 1000), ""),
              ("Strategy", f"{t.get('strategy') or 'n/a'} ({t.get('kind') or 'n/a'}), score {t.get('score') if t.get('score') is not None else 'n/a'}", ""),
              ("P/L if closed now", "n/a (no live price)" if p is None else F.usd(p[0]), "" if p is None else tone(p[0]))]
        return f"Trade #{tid}", [KV(kv)], ["What are my open trades?"]
    d = tl.detail(t)
    kv = [("Account", d["account"], ""), ("Coin and side", f"{coin} {d['side'].upper()}", ""), ("Opened", clock(d["opened"]), ""), ("Closed", clock(d["closed"]), ""),
          ("Time in trade", dur(d["duration_s"]), ""), ("Entry", F.px(d["entry"]), ""), ("Exit", F.px(d["exit"]), ""), ("Stop", F.px(d["stop"]), ""),
          ("Target", F.px(d["target"]), ""), ("Margin and leverage", f"{F.usd(d['margin'], False)} at {d['leverage']}x", ""),
          ("Gross result", F.usd(d["gross"]), tone(d["gross"])), ("Fees", F.usd(d["fees"], False), ""), ("Funding", F.usd(d["funding"]), ""),
          ("Net result", F.usd(d["net"]) + f" ({F.pct(d['roe'], 1, True)} of the margin)", tone(d["net"])),
          ("Result in R", "n/a" if d["r"] is None else f"{d['r']:+.2f}R (1R = what the stop would have cost)", ""), ("Exit reason", d["reason_text"], ""),
          ("Strategy", f"{d.get('strategy') or 'n/a'} ({d.get('kind') or 'n/a'}), score {d.get('score') if d.get('score') is not None else 'n/a'}", "")]
    if d.get("why"): kv.append(("Why it was taken", str(d["why"]), ""))
    blocks = [KV(kv)]
    if d["net"] < 0: blocks.append(P("Mistake tags: " + (d["mistake"] or "none of the checks found a mistake in this setup.")))
    return f"Trade #{tid}", blocks, ["Show my last 5 trades", f"Tell me about {coin}"]

def a_coin(T, I, F):
    s = I["coin"]
    coin = short(s)
    c = T.coins.get(s)
    if c is None:
        why = T.removed().get(s)
        return coin, [P(f"{coin} is not in the live list" + (f": it was removed ({why})." if why else "."))], ["Which signals are active now?"]
    blocks = [P(f"{coin} on Binance Futures"),
              KV([("Price", F.px(c.get("price")) + (" (delayed, older than 3 s)" if c.get("delayed") else " (live)"), ""), ("24 hour change", F.pct(c.get("change"), 2, True), tone(c.get("change"))),
                  ("Funding rate", "n/a" if c.get("funding") is None else f"{c['funding'] * 100:.4f}%", ""), ("24 hour volume", F.big(c.get("volume")) + " USDT", "")])]
    det = T.signals.detail(s, "A", T.now)
    if not det["ready"]: blocks.append(P("The signal engine has not analysed this coin yet (candles are still loading)."))
    else:
        sig, sides = det["signal"], det["sides"] or {}
        if sig:
            blocks.append(KV([("Signal", f"{sig['word']} {sig['side'].upper()}, score {sig['score']}, {sig['kind']}, ends in {dur(max(0, (sig['expires'] - T.now) / 1000))}", ""),
                              ("Setup", f"{sig['name']} ({sig['strategy']}) on {sig['tf']}", ""), ("Entry zone", f"{F.px(sig['zone_lo'])} to {F.px(sig['zone_hi'])}", ""),
                              ("Entry / stop / target", f"{F.px(sig['entry'])} / {F.px(sig['stop'])} / {F.px(sig['target'])}", ""), ("Reward to risk after costs", f"{sig['rr_net']}", ""),
                              ("Taken by", ", ".join("Account " + a for a in sorted(sig["traded"])) or "nobody yet", "")]))
            if sig.get("reason"): blocks.append(P(f"Why: {sig['reason']}"))
            for a, why in sorted((sig.get("blocked") or {}).items()): blocks.append(P(f"Account {a} did not take it: {why}"))
        else:
            card = T.signals.card(s, "A", T.now, {t["symbol"]: t for t in T.broker.open_trades("A")})
            blocks.append(P(f"No active signal. Card word: {card['w']}" + (f", best score {card['score']}" if card["score"] is not None else "") + (f". {card['why']}" if card.get("why") else ".")))
        if "long" in sides: blocks.append(P(f"Score now: long {sides['long']['score']}, short {sides['short']['score']}."))
        for f in det["forming"][:2]:
            blocks.append(P(f"Forming: {f['name']} on {f['tf']}, {f['side'].upper()}, score {f['score']}. Needs: {f['need']}. Key price {F.px(f['key_price'])}."))
        if det["cond"]: blocks.append(P(f"Market type: {det['cond']}."))
        if det["safety"]: blocks.append(P(f"New signals on this coin are blocked now: {det['safety']}."))
        if det["win_chance"] is not None: blocks.append(P(f"Estimated chance to reach the target before the stop: {det['win_chance']}% (from the learning model)."))
        if det["analysis"]: blocks.append(UL(det["analysis"]))
        if det["news"]: blocks += [P("Latest news about it:"), UL([f"{n['title']} ({n['source']})" for n in det["news"][:3]])]
    if T.signals.paused(s, T.now): blocks.append(P("This coin is paused: its last 3 trades all lost (the pause lasts 7 days)."))
    rows = []
    for a in ACCOUNTS:
        for t in (t for t in T.broker.open_trades(a) if t["symbol"] == s):
            p = T.signals.open_pnl(t, T.now)
            blocks.append(P(f"Account {a} has an open {t['side'].upper()} here: entry {F.px(t['entry'])}, stop {F.px(t['stop'])}, target {F.px(t['target'])}, " +
                            (("P/L now " + F.usd(p[0])) if p else "no live price for the P/L") + "."))
        st = tl.stats(pick(T, a, 0, s), float(e.ACCOUNTS[a]["start"]))
        rows.append([a, st["n"], st["wins"], F.share(st["win_rate"]), cell(F.usd(st["net"]), tone(st["net"]))])
    blocks += [P("Your finished trades on this coin:"), TBL(["Acct", "Trades", "Won", "Win rate", "Net result"], rows)]
    return coin, blocks, [f"Open trades on {coin}", f"Show my last 5 {coin} trades", "Which signals are active now?"]

def a_signals(T, I, F):
    active = T.signals.book.active()
    blocks = [P(f"{sum(1 for s in T.coins if T.signals.view.get(s))} of {len(T.coins)} coins are analysed right now.")]
    if not active:
        blocks.append(P("No signal is active at the moment."))
        up = T.signals.upcoming(T.now)["items"][:5]
        if up: blocks += [P("The closest setups that are still forming:"), TBL(["Coin", "Side", "Score", "Setup", "Needs"], [[short(x["symbol"]), x["side"].upper(), x["score"], f"{x['name']} {x['tf']}", x["need"]] for x in up])]
        return "Signals", blocks, ["What is forming?", "What are my open trades?"]
    rows = []
    for g in sorted(active, key=lambda g: -g["score"]):
        p = T.signals.public(g)
        rows.append([short(p["symbol"]), p["word"], p["side"].upper(), p["kind"], f"{p['strategy']} {p['tf']}", p["score"], F.px(p["entry"]), F.px(p["stop"]), F.px(p["target"]),
                     dur(max(0, (p["expires"] - T.now) / 1000)), ", ".join(sorted(p["traded"])) or "none"])
    blocks += [P(f"{plural(len(active), 'active signal')}:"), TBL(["Coin", "Word", "Side", "Kind", "Setup", "Score", "Entry", "Stop", "Target", "Ends in", "Taken by"], rows)]
    for g in active:
        for a, why in sorted((g.get("blocked") or {}).items()): blocks.append(P(f"{short(g['symbol'])}: Account {a} did not take it, {why}."))
    blocks.append(P(f"Practice floor today: score {T.signals.floor(T.now)} (Account A takes practice signals at or above it; Account B takes strong signals only)."))
    return "Active signals", blocks, ["What is forming?", "What are my open trades?"]

def a_upcoming(T, I, F):
    items = T.signals.upcoming(T.now)["items"]
    if not items: return "Forming setups", [P("No setup is forming at the moment.")], ["Which signals are active now?"]
    rows = [[short(x["symbol"]), x["side"].upper(), x["score"], f"{x['name']} {x['tf']}", x["need"], F.px(x["key_price"]), F.px(x["entry"]), F.px(x["stop"]), F.px(x["target"])] for x in items[:10]]
    return "Forming setups", [P(f"{plural(len(items), 'setup is', 'setups are')} forming (the best 10 are shown). A setup becomes a signal only when its trigger happens."),
                              TBL(["Coin", "Side", "Score", "Setup", "Needs", "Key price", "Entry", "Stop", "Target"], rows)], ["Which signals are active now?", "Tell me about BTC"]

def a_learning(T, I, F):
    L, blocks = T.learning(), []
    for a in accts(I):
        done = [{"net": float(t["net"]), "opened": t["opened"], "closed": t["closed"], "kind": t.get("kind")} for t in T.broker.all if t["account"] == a and t["closed"] is not None]
        r = learn.readiness(done, T.now, float(e.ACCOUNTS[a]["start"]))
        blocks += [P(f"Account {a}: {r['status']}"), UL([f"{'Yes' if c['ok'] else 'Not yet'}: {c['name']} ({c['value']})" for c in r["checks"]])]
    act, job = L.get("active"), L.get("job")
    kv = [("Rule versions saved", str(len(L.get("versions") or [])), "")]
    kv.append(("Active rule version", f"#{act['id']}, saved {clock(act['created'])}, {len(act['rules']['approved'])} rule(s) approved" if act else "none: the starter rules of step 6 are in use", ""))
    kv.append(("Learning rules gate", "on" if T.signals.rules.active else "off", ""))
    if job:
        left = f", {job['done']} of {job['total']} done" if job["state"] == "running" else ""
        kv.append(("Last back test", f"{job['state']}{left}" + (f", finished {clock(job['finished'])}" if job.get("finished") else "") + (f": {job['message']}" if job.get("message") else ""), ""))
    else: kv.append(("Last back test", "none has been run yet", ""))
    blocks += [KV(kv), P("TRAINED needs all five checks: 30 days of paper trading, 300 closed STRONG trades, profit after costs, profit factor of 1.3 or more and a drawdown of 15% or less.")]
    return "Learning", blocks, ["Which mistakes cost me the most?", "How is it doing today?"]

def report_block(F, rep, title):
    s = rep["all"]
    kv = [("Period", rep["label"] + ("" if rep.get("final") else " (still running)"), ""), ("Trades", f"{s['n']} ({s['wins']} won, {s['losses']} lost)", ""), ("Win rate", F.share(s["win_rate"]), ""),
          ("Net result", F.usd(s["net"]), tone(s["net"])), ("Balance", f"{F.usd(rep['balance_start'], False)} to {F.usd(rep['balance_end'], False)}", "")]
    if rep.get("best_coin"): kv.append(("Best coin", f"{short(rep['best_coin']['key'])} {F.usd(rep['best_coin']['net'])}", "up"))
    if rep.get("worst_coin"): kv.append(("Worst coin", f"{short(rep['worst_coin']['key'])} {F.usd(rep['worst_coin']['net'])}", "down"))
    if rep.get("limit_hit"): kv.append(("Daily loss limit", "reached", "down"))
    return [P(title), KV(kv)] + ([UL(rep["lessons"])] if rep.get("lessons") else [])

def a_reports(T, I, F):
    kind, blocks = I["kind"], []
    for a in accts(I):
        if I["days"] == "yesterday" and kind == "daily":
            key = tl.day_text(tl.pkt_day(T.now) - 1)
            rep = T.reports.get(kind, a, key)
            blocks += report_block(F, rep, f"Account {a}, yesterday's daily report") if rep else [P(f"Account {a}: no stored daily report for yesterday ({key}) yet.")]
            continue
        blocks += report_block(F, rp.live(T.rows(a), T.signals.book.shadows, a, kind, T.now), f"Account {a}, {kind} report of the running period")
        last = T.reports.listing(kind, a, 1)
        rep = T.reports.get(kind, a, last[0]["period"]) if last else None
        blocks += report_block(F, rep, f"Account {a}, last finished {kind} report") if rep else [P(f"Account {a}: no finished {kind} report has been written yet.")]
    blocks.append(P("Finished reports are written at 00:05 Pakistan time and are never changed afterwards."))
    return f"{kind.capitalize()} report", blocks, ["Show the weekly report" if kind == "daily" else "Show the daily report", "Which mistakes cost me the most?"]

def a_limits(T, I, F):
    blocks = []
    for a in accts(I):
        s, cfg = T.broker.summary(a, T.now), e.ACCOUNTS[a]
        loss = max(0.0, -float(s["today_pnl"]))
        limit = float(e.daily_loss_limit(a, s["balance"]))   # step 21: 3% of the balance
        blocks += [P(f"Account {a}"), KV([("Loss today / daily limit", f"{F.usd(loss, False)} of {F.usd(limit, False)} ({loss / limit * 100 if limit else 0:.0f}% used)", "down" if loss else ""),
                                          ("Open trades / maximum", f"{len(s['open'])} of {cfg['max_open']}", ""),
                                          ("Margin per trade", F.usd(cfg["margin"], False) + (" (2 USDT for scores of 85 or more; Trend Momentum always 2 USDT at 3x)" if a == "B" else " (Trend Momentum the same, at 3x)"), ""),
                                          ("Leverage", f"{cfg['leverage']}x", ""), ("Margin in use", F.usd(s["used_margin"], False), "")])]
    blocks.append(P(f"Practice floor today: score {T.signals.floor(T.now)} (Account A takes practice signals from this score up)."))
    reasons = {}
    for v in T.signals.view.values():
        if v and v.get("safety"): reasons[v["safety"]] = reasons.get(v["safety"], 0) + 1
    if reasons: blocks += [P("Coins that cannot get a new signal right now:"), UL([f"{n} coin(s): {why}" for why, n in sorted(reasons.items(), key=lambda x: -x[1])])]
    paused = sorted(short(s) for s in {t["symbol"] for t in T.broker.all if t.get("closed") is not None} if T.signals.paused(s, T.now))
    blocks.append(P("Paused after 3 losses in a row: " + (", ".join(paused) + "." if paused else "no coin.")))
    return "Limits and risk", blocks, ["What is my balance?", "What are my open trades?"]

def a_mistakes(T, I, F):
    blocks = []
    for a in accts(I):
        rows = T.rows(a)
        if not rows: blocks.append(P(f"Account {a}: no finished trade yet.")); continue
        table = tl.tag_table(rows)[:5]
        blocks.append(P(f"Account {a} ({plural(len(rows), 'finished trade')})"))
        blocks.append(TBL(["Mistake", "In losing trades", "In winning trades"], [[x["text"], x["n_loss"], x["n_win"]] for x in table]) if table else P("No mistake tag was found in any trade."))
        blocks += [P("How the trades ended:"), TBL(["Exit", "Trades", "Won", "Net result"], [[x["key"], x["n"], x["wins"], cell(F.usd(x["net"]), tone(x["net"]))] for x in rp.by_key(rows, "reason_text")[:6]]),
                   UL([x.replace("in this period", "so far") for x in rp.lessons(rows)])]
    return "Mistakes", blocks, ["Which strategy works best?", "Show my worst trades"]

def a_strategies(T, I, F):
    blocks = []
    table = lambda rows, key: TBL([key.capitalize(), "Trades", "Won", "Win rate", "Net result"],
                                  [[x["key"], x["n"], x["wins"], F.share(x["wins"] / x["n"]), cell(F.usd(x["net"]), tone(x["net"]))] for x in rp.by_key(rows, key)])
    for a in accts(I):
        rows = T.rows(a)
        if not rows: blocks.append(P(f"Account {a}: no finished trade yet.")); continue
        blocks += [P(f"Account {a}"), table(rows, "strategy"), table(rows, "kind")]
    return "Strategies", blocks, ["Which mistakes cost me the most?", "Show my last 5 trades"]

def a_market(T, I, F):
    r = T.signals.research(T.now)
    seen = ("BTCUSDT", "1h") in T.signals.facts
    trend = "not analysed yet" if not seen else {"up": "up", "down": "down"}.get(r["btc"], "sideways or unclear")
    blocks = [KV([("Bitcoin 1 hour trend", trend, ""), ("Fear and greed index", f"{r['fng']['value']} ({r['fng']['label']})" if r.get("fng") else "not loaded yet", ""),
                  ("Coins analysed", f"{r['ready']} of {r['coins']}", "")])]
    if r["macro"]: blocks += [P("Next big economic releases:"), UL([f"{m['name']}: {clock(m['t'])}" + (" (date is an estimate)" if m.get("estimate") else "") for m in r["macro"][:4]])]
    blocks += [P("Newest headlines:"), UL([f"{n['title']} ({n['source']}, {n['tone']})" for n in r["news"][:5]])] if r["news"] else [P("No news is loaded yet.")]
    return "Market and news", blocks, ["Who are the biggest movers?", "Which signals are active now?"]

def a_movers(T, I, F):
    have = sorted(((s, c) for s, c in T.coins.items() if c.get("change") is not None), key=lambda x: x[1]["change"])
    if not have: return "Movers", [P("No 24 hour changes are loaded yet.")], ["Is everything running well?"]
    row = lambda s, c: [short(s), F.px(c.get("price")), cell(F.pct(c["change"], 2, True), tone(c["change"])), "n/a" if c.get("funding") is None else f"{c['funding'] * 100:.4f}%", F.big(c.get("volume"))]
    head = ["Coin", "Price", "24h change", "Funding", "Volume (USDT)"]
    return "Biggest movers", [P(f"{len(have)} coins, 24 hour change."), P("Top gainers"), TBL(head, [row(s, c) for s, c in reversed(have[-5:])]),
                              P("Top losers"), TBL(head, [row(s, c) for s, c in have[:5]])], ["Which signals are active now?", "Tell me about BTC"]

def a_health(T, I, F):
    h = T.health() or {}
    coins, delayed = len(T.coins), None
    delayed = h.get("delayed")
    news = bool(T.signals.news.updated)
    kv = [("Coins loaded", str(coins), ""), ("Coins with a delayed price", "n/a" if delayed is None else f"{delayed * 100:.0f}%", "down" if delayed else ""),
          ("Coins analysed by the signal engine", f"{sum(1 for s in T.coins if T.signals.view.get(s))} of {coins}", ""), ("News", "loaded" if news else "not loaded yet", "" if news else "down")]
    if "uptime" in h: kv.append(("Service running for", dur(h["uptime"]), ""))
    if "lag_ms" in h: kv.append(("Event loop delay", f"{h['lag_ms']} ms", ""))
    for k, label in (("open_a", "Open trades Account A"), ("open_b", "Open trades Account B"), ("book_signals", "Signals kept in memory")):
        if k in h: kv.append((label, str(h[k]), ""))
    ok = coins > 0 and not delayed
    return "System health", [KV(kv), P("Prices are current for every coin the chat can see." if ok else "Prices are delayed or no coin is loaded: check the connection to Binance.")], \
        ["Give me an overview", "Which signals are active now?"]

def a_overview(T, I, F):
    rows = []
    for a in ACCOUNTS:
        s, cfg = T.broker.summary(a, T.now), e.ACCOUNTS[a]
        rows.append([a, F.usd(s["balance"], False), cell(F.usd(s["today_pnl"]), tone(float(s["today_pnl"]))), f"{len(s['open'])} of {cfg['max_open']}", plural(len(T.rows(a)), "trade")])
    active = T.signals.book.active()
    return "Overview", [TBL(["Acct", "Balance", "Today", "Open", "Finished"], rows),
                        P(f"{plural(len(active), 'signal is', 'signals are') if active else 'No signal is'} active. {sum(1 for s in T.coins if T.signals.view.get(s))} of {len(T.coins)} coins are analysed.")], \
        ["What are my open trades?", "Show the daily report", "Is everything running well?"]

def a_help(T, I, F):
    return "What you can ask", [P("I answer from the live data of this terminal only (no outside service, no invented numbers). Examples:"), UL(EXAMPLES),
                               P("You can add Account A or B, a coin (BTC, ETH, ...), a period (today, yesterday, this week, this month, all time) or PKR to a question.")], list(EXAMPLES[:3])

def a_hello(T, I, F):
    return "Hello", [P("Hello. Ask me about open trades, balances, results, signals, a coin, reports, learning or the health of the system.")], list(EXAMPLES[:4])

def a_unknown(T, I, F):
    return "I could not match that", [P("I did not find anything in the terminal data that matches this question, so I will not guess. Try one of these:"), UL(EXAMPLES)], list(EXAMPLES[:4])

HANDLERS = {"overview": a_overview, "open": a_open, "balance": a_balance, "performance": a_performance, "history": a_history, "trade": a_trade, "coin": a_coin,
            "signals": a_signals, "upcoming": a_upcoming, "learning": a_learning, "reports": a_reports, "limits": a_limits, "mistakes": a_mistakes, "strategies": a_strategies,
            "market": a_market, "movers": a_movers, "health": a_health, "help": a_help, "hello": a_hello, "unknown": a_unknown}

def ask(question, term, state=None):
    """One answer (a dict), or None for an empty question. The numbers come from `term` only."""
    q = clean(question)
    if not q: return None
    state = clean_state(state, term)
    I = understand(q, term, state)
    F = Fmt(term.rate, I["pkr"])
    title, blocks, follow = HANDLERS[I["topic"]](term, I, F)
    new = {"topic": I["topic"], "accounts": list(I["accounts"]), "coin": I["coin"] or (state.get("coin") if I["topic"] in ("help", "hello") else None),
           "order": I["order"], "result": I["result"], "kind": I["kind"]}
    return {"ok": True, "topic": I["topic"], "title": title, "blocks": blocks, "text": plain(title, blocks), "follow": follow[:4], "state": new, "now": term.now,
            "stamp": "Live data from the server, " + clock(term.now)}
