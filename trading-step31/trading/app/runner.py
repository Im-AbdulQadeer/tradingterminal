"""The signal engine (step 6): reads the market, scores every coin, makes signals with countdowns, and lets the two paper accounts
trade them. It sends nothing to Binance except public data requests, and it has no order code.

Flow, all day long:
  loader     keeps closed candles of 4h, 1h, 15m and 5m for every coin (Binance REST once, then a few candles after each close)
             and turns them into facts (analysis.py). 1m facts come from the 1m candles the market stream already stores.
  worker     every second: evaluates coins whose facts changed (and every coin at least every 10 s with the live price), creates signals,
             ends signals, follows shadow trades, opens paper trades for the accounts that take a signal, closes trades whose setup broke.
  deriv      every 5 minutes: open interest of every coin.   news   every minute: headlines, announcements, once a day Fear and Greed.
Everything a screen shows comes from the methods at the bottom (cards, detail, upcoming, research)."""
import asyncio, logging, time
from decimal import Decimal as D
from . import b13, checklist, kelly, learn, learndb, lifecycle, analysis, chart, engine as e, lengths, macro, news as newsmod, score as sc, signals as sg, strategies as strat, structure as st, timemachine, timers as tm, trail
from .market import get

log = logging.getLogger("uvicorn.error")

TFS = {"4h": 300, "1h": 720, "15m": 300, "5m": 300}     # closed candles kept per chart (1h = 30 days, for the 'wild' check of B3)
TF_MS = {tf: chart.TF[tf] * 60_000 for tf in ("1m", *TFS)}
LAG_MS = 2500            # wait this long after a candle closes before asking Binance for it
PER_ROUND = 2            # candle requests per half second (about 4 a second: well under Binance's request weight limit)
FRESH_MS = 60_000        # a signal is made only if its trigger candle closed within the last minute
EVAL_EVERY = 10          # seconds: every coin is evaluated at least this often (live price)
EVAL_MAX = 25            # coins evaluated per second
MIN_SCAN_VOLUME = 15_000_000    # step 21, stage one of the scan: the coin filter's own 24h volume floor (15M USDT)
RETRY_SIGNAL = 3         # seconds between tries to open a trade for one account when the reason can pass quickly
RETRY_SLOW = 30          # ... and when it will not change soon (balance, limits, minimum size)
QUICK = ("spread too wide", "data delayed", "no live bid / ask")
NOTICE_MS = 60_000       # "CLOSE NOW" alert length (7.3)
BOOK_AGE = 30            # seconds an order book snapshot is used for scoring
QUOTE_AGE = 2            # seconds a bid / ask is used to open a trade
DAY = 86_400_000
S10_MIN_SCORE = 65       # step 31 quality bar: Trend Momentum had no score floor; 65 is 5 over the practice floor, fewer better trades like 6T
REGIME_EXTRA = 10        # step 31: a trade against the Bitcoin 1h regime needs this much more score, it is not banned

def merge_bars(old, new, size, keep):
    """Old closed candles plus new ones. None when there is a gap between them (then the chart must be loaded again)."""
    if not new: return old
    if not old: return new[-keep:]
    if new[0][0] > old[-1][0] + size: return None
    by = {b[0]: b for b in old}
    by.update({b[0]: b for b in new})
    return [by[t] for t in sorted(by)][-keep:]

def parse_depth(d, now_s):
    """Binance order book answer -> best bid / ask and the money (USDT) resting within 0.5% of the middle on each side."""
    bids, asks = [(float(p), float(q)) for p, q in d["bids"]], [(float(p), float(q)) for p, q in d["asks"]]
    if not bids or not asks: return None
    bid, ask = bids[0][0], asks[0][0]
    mid = (bid + ask) / 2
    return {"bid_px": bid, "ask_px": ask, "bid": sum(p * q for p, q in bids if p >= mid * 0.995), "ask": sum(p * q for p, q in asks if p <= mid * 1.005),
            "spread": (ask - bid) / mid, "at": now_s}

def parse_oi(rows):
    """openInterestHist rows (oldest first) -> change over the period, or None."""
    try:
        a, b = float(rows[0]["sumOpenInterest"]), float(rows[-1]["sumOpenInterest"])
    except (IndexError, KeyError, TypeError, ValueError):
        return None
    return b / a - 1 if a > 0 else None

class Engine:
    def __init__(self, market, broker, book=None, news=None, fetch=get, clock=None, rules=None, stages=None):
        self.m, self.b, self.fetch = market, broker, fetch
        self.rules = rules or learndb.Rules(off=True)      # production passes learndb.Rules() (main.py); step 7: the groups approved by back tests (allows everything until a version is active)
        self.stages = stages or lifecycle.Stages()        # step 20: the stage of every strategy (only deployed may make live signals)
        self.clock = clock or (lambda: int(time.time() * 1000))
        self.book = book or sg.Book()
        self.news = news or newsmod.News()
        self.bars, self.facts, self.facts1, self.f1_minute = {}, {}, {}, {}
        self.retry, self.dirty, self.last_eval, self.view = {}, set(), {}, {}
        self.oi, self.depth, self.notices = {}, {}, []
        self.macro_now, self._floor, self.coins_now = None, (0, 60), {}
        self.loaded_at = {}
        self.last_scan = None      # step 20: the last two-stage scan (coins seen, stage one passes, drops by reason)
        self.on_signal = None      # step 29: called the moment a signal is made (main.py wakes the notifier with it)
        self._tm_cache = {}        # step 29 final: Time Machine light-check results, kept 15 minutes per plan shape

    def now(self): return self.clock()

    # ------------------------------------------------------------ data

    def due(self, s, tf, now):
        if self.retry.get((s, tf), 0) > now: return False
        bars = self.bars.get((s, tf))
        return not bars or now >= bars[-1][0] + 2 * TF_MS[tf] + LAG_MS

    async def refresh(self, s, tf, now):
        key, old = (s, tf), self.bars.get((s, tf))
        limit = TFS[tf] if not old else 5
        try:
            rows = await asyncio.to_thread(self.fetch, f"/fapi/v1/klines?symbol={s}&interval={tf}&limit={limit}")
        except Exception as err:
            self.retry[key] = now + 30_000
            log.warning("signal candles %s %s: %r", s, tf, err)
            return False
        new = [[r[0], *map(float, r[1:6])] for r in rows if r[6] < now]
        merged = merge_bars(old, new, TF_MS[tf], TFS[tf])
        if merged is None:                      # a gap: load the chart again from scratch
            self.bars.pop(key, None)
            self.retry[key] = now + 1000
            return False
        if not merged or (old and merged[-1][0] == old[-1][0]):    # Binance has not published the newest candle yet
            self.retry[key] = now + 4000
            return False
        self.retry.pop(key, None)
        self.bars[key] = merged
        self.facts[key] = await asyncio.to_thread(analysis.facts, merged, chart.TF[tf])
        self.loaded_at[key] = now
        self.dirty.add(s)
        return True

    async def load_round(self, now):
        coins = sorted(self.m.coins, key=lambda s: -(self.m.coins[s].get("volume") or 0))
        for key in [k for k in self.bars if k[0] not in self.m.coins]:
            self.bars.pop(key, None); self.facts.pop(key, None)
        for s in [s for s in self.facts1 if s not in self.m.coins]: self.facts1.pop(s, None)
        done = 0
        for s in coins:
            for tf in TFS:
                if done >= PER_ROUND: return
                if not self.due(s, tf, now): continue
                try: chart.check_weight()
                except chart.Busy: return
                done += 1
                await self.refresh(s, tf, now)

    def minute_facts(self, s):
        """1m facts from the 1m candles the market stream stores (light: no zones or ICT), with the daily VWAP from 00:00 UTC."""
        k = self.m.k.get(s)
        if not k or self.f1_minute.get(s) == k[0]: return
        rows = self.m.db.execute("SELECT t,o,h,l,c,v FROM candles WHERE s=? AND t<? ORDER BY t DESC LIMIT 120", (s, k[0])).fetchall()
        rows.reverse()
        self.f1_minute[s] = k[0]
        if len(rows) < analysis.MIN_BARS or rows[-1][0] != k[0] - 60_000: return
        f = analysis.facts([list(r) for r in rows], 1, light=True)
        if not f.get("ok"): return
        day = k[0] // DAY * DAY
        sv, v = self.m.db.execute("SELECT SUM((h+l+c)/3.0*v), SUM(v) FROM candles WHERE s=? AND t>=? AND t<?", (s, day, k[0])).fetchone()
        f["vwap"] = sv / v if v else None
        self.facts1[s] = f
        self.dirty.add(s)

    async def get_book(self, s, max_age=BOOK_AGE):
        """Order book snapshot (best bid / ask and money near the price), or None when Binance cannot be asked right now."""
        d = self.depth.get(s)
        if d and time.time() - d["at"] <= max_age: return d
        try:
            chart.check_weight()
            raw = await asyncio.to_thread(self.fetch, f"/fapi/v1/depth?symbol={s}&limit=20")
            d = parse_depth(raw, time.time())
        except Exception as err:
            log.warning("order book %s: %r", s, err)
            return None
        if d: self.depth[s] = d
        return d

    def price(self, s):
        c = self.m.coins.get(s)
        return c.get("price") if c else None

    # ------------------------------------------------------------ evaluation

    def context(self, s):
        f = {tf: self.facts.get((s, tf)) for tf in TFS}
        if s in self.facts1: f["1m"] = self.facts1[s]
        if not all(f.get(tf) and f[tf].get("ok") for tf in ("1h", "15m", "5m")): return None
        price = self.price(s) or f["5m"]["close"]
        btc = self.facts.get(("BTCUSDT", "1h"))
        return {"f": f, "price": price, "cond": analysis.condition(f["1h"]),
                "btc": btc["trend"] if btc and btc.get("ok") else None, "s": s}

    def btc_regime(self, now):
        """Step 31 market direction guard: Bitcoin 1h EMA20/50 regime, 'up', 'down' or None.
        None (guard off) when the Bitcoin facts are missing, incomplete or stale (the newest closed
        1h candle started more than 2 hours ago), so old data never blocks a trade."""
        f = self.facts.get(("BTCUSDT", "1h"))
        if not f or not f.get("ok") or f.get("ema20") is None or f.get("ema50") is None: return None
        if f.get("t") is not None and now - f["t"] > 2 * TF_MS["1h"]: return None
        if f["ema20"] > f["ema50"]: return "up"
        if f["ema20"] < f["ema50"]: return "down"
        return None

    def s10_bar(self, side, now):
        """Step 31: the score a Trend Momentum signal needs right now - the quality bar, plus
        REGIME_EXTRA when the trade goes against the Bitcoin regime."""
        regime = self.btc_regime(now)
        against = (side == "long" and regime == "down") or (side == "short" and regime == "up")
        return S10_MIN_SCORE + (REGIME_EXTRA if against else 0), against

    def oi_info(self, s):
        o, bars = self.oi.get(s), self.bars.get((s, "5m"))
        if not o or not bars or len(bars) < 13 or self.now() - o["at"] > 20 * 60_000: return None
        return {"oi_change": o["oi_change"], "price_change": bars[-1][4] / bars[-13][4] - 1}

    def extras(self, s, now):
        c = self.m.coins.get(s, {})
        book = self.depth.get(s)
        fresh = book if book and time.time() - book["at"] <= BOOK_AGE else None
        return {"oi": self.oi_info(s), "funding": c.get("funding"), "book": fresh, "spread": fresh["spread"] if fresh else None,
                "macro": self.macro_now,
                "news": newsmod.verdict(self.news.items, newsmod.base_of(s), "long", now) if self.news.updated else None,
                "news_short": newsmod.verdict(self.news.items, newsmod.base_of(s), "short", now) if self.news.updated else None}

    def floor(self, now):
        if now - self._floor[0] > 30_000: self._floor = (now, sg.practice_floor(now, self.b.opened_times("A")))
        return self._floor[1]

    def safety(self, s, now):
        """Reasons that block a NEW signal on this coin right now (brief 7.5). None when nothing blocks."""
        c = self.coins_now.get(s)
        if c is None or c.get("delayed", True): return "data delayed"
        if c.get("change") is None: return "24h change unavailable"
        if abs(c["change"]) > e.VOLATILE: return "24h move over 40%"
        ev = macro.blocking(now)
        if ev: return "major news soon: " + ev["name"]
        if newsmod.delisting(self.news.items, newsmod.base_of(s), now): return "delisting notice"
        return None

    async def evaluate(self, s, now):
        ctx = self.context(s)
        if ctx is None:
            self.view.pop(s, None)
            return
        floor, ex = self.floor(now), self.extras(s, now)
        side_ex = lambda d: dict(ex, news=ex["news"] if d > 0 else ex["news_short"])
        rows = []
        kelly_cache = {}
        for c in strat.run(ctx):
            stage = self.stages.stage(c["strategy"])
            if not lifecycle.can_signal(stage):            # step 20: only a deployed strategy may make a live signal
                # step 21: every shadow strategy builds paper-trade data (S1 to S9 now), one open shadow per coin,
                # strategy and side, so the small server is not flooded. Paper trade only, no signal, no notification.
                if stage == "shadow" and c["triggered"] and not self.book.seen(s, c["side"], c["strategy"], c["t"]) \
                        and not any(x["closed"] is None and x["symbol"] == s and x["strategy"] == c["strategy"] and x["side"] == c["side"]
                                    for x in self.book.shadows):
                    self.book.add_shadow(sg.shadow_from_candidate(s, c, now))
                continue
            own = c["strategy"] in strat.OWN_RULES          # step 21: Trend Momentum trades on its own conditions (see below)
            if not own and not c["practice_only"] and not self.rules.allows(c["strategy"], c["tf"], ctx["cond"], s):
                c["practice_only"], c["unproven"] = True, True       # back tests did not approve this group: it may only be a PRACTICE trade (B12.2)
            d = 1 if c["side"] == "long" else -1
            x = side_ex(d)
            res = sc.score(ctx, c, x, d)
            new = c["triggered"] and not self.book.seen(s, c["side"], c["strategy"], c["t"])
            if new and x["book"] is None and res["total"] + 2 >= sg.PRACTICE_MIN:
                bk = await self.get_book(s)
                if bk:
                    x = dict(x, book=bk, spread=bk["spread"])
                    res = sc.score(ctx, c, x, d)
            kind = sc.classify(res["total"], c, floor)
            # step 20 (parts 5, 6, 8): the Kelly fraction from the strategy's real closed trades, the 6 ticks of the
            # grand checklist and the 5 B13 rules, all shown on the signal. A signal that fails a tick is never STRONG.
            k = kelly_cache.setdefault(c["strategy"], kelly.stats([t for t in self.b.all if t.get("strategy") == c["strategy"]]))
            grand_ticks = checklist.grand(ctx, c, k["f"] if k else None)
            b13_rules = b13.rules(ctx, c, self.risk_usdt(s, c, res["total"]), self.candle_range(s, c["tf"]))
            if own:
                # step 21: Trend Momentum (6T) trades on its own conditions, like in the Six Terminals. The score,
                # Kelly, checklist and B13 rules above are still worked out and shown. Step 31 (evidence: server
                # 5W/15L on 15 Dec against 6T 11W/2L, open trades mostly Short against the market): quality over
                # quantity - the score must clear S10_MIN_SCORE, and REGIME_EXTRA more against the Bitcoin 1h
                # regime (harder, not banned; stale Bitcoin data turns the guard off). It is marked STRONG so
                # both accounts take it; the safety basics still apply. Reversible: two constants above.
                bar, _against = self.s10_bar(c["side"], now)
                kind = "STRONG" if c["triggered"] and (c["rr_net"] or 0) >= 1.5 and res["total"] >= bar else None
            else:
                if kind == "STRONG" and not all(t["ok"] for t in grand_ticks): kind = "PRACTICE"
                if ((d > 0 and ctx["btc"] != "up") or (c["rr_net"] or 0) < 1.5) and kind in ("STRONG", "PRACTICE"): kind = None     # live gate: net RRR 1.5+, and a LONG needs the BTC 1h trend
            rows.append({"c": c, "res": res, "kind": kind, "kelly": k, "grand": grand_ticks, "b13": b13_rules})
        base = {d: sc.score(ctx, None, side_ex(d), d) for d in (1, -1)}
        sides = {}
        for d, name in ((1, "long"), (-1, "short")):
            mine = [r for r in rows if r["c"]["side"] == name]
            top = max(mine, key=lambda r: r["res"]["total"], default=None)
            sides[name] = {"score": top["res"]["total"] if top else base[d]["total"], "parts": (top["res"] if top else base[d])["parts"],
                           "checklist": (top["res"] if top else base[d])["checklist"], "strategy": top["c"]["strategy"] if top else None,
                           "kind": top["kind"] if top else None}
        self.view[s] = {"t": now, "price": ctx["price"], "cond": ctx["cond"], "rows": rows, "sides": sides, "safety": self.safety(s, now)}
        self.last_eval[s] = now
        await self.maybe_signal(s, rows, ctx, now)

    def risk_usdt(self, s, cand, score):
        """The risk in USDT if Account A took this signal now: the same sizing the trade would use (10 USDT margin, 3x leverage).
        Step 21 fixed the margin: it used the score as the margin, which overstated the shown risk several times over."""
        rules = self.m.rules.get(s)
        if rules is None: return None
        try: qty, _lev = e.size(e.planned_margin("A", score), e.ACCOUNTS["A"]["leverage"], D(str(cand["entry"])), rules)   # size() works in Decimals
        except e.Skip: return None
        return abs(cand["entry"] - cand["stop"]) * float(qty)

    def candle_range(self, s, tf):
        """High minus low of the newest closed candle of this chart, or None (step 20, B13 rule 1)."""
        bars = self.bars.get((s, tf))
        if not bars: return None
        return bars[-1][2] - bars[-1][3]

    def paused(self, s, now):
        """3 losses in a row on one coin pause it for 7 days."""
        done = [t for t in getattr(self.b, "all", []) if t["symbol"] == s and t.get("closed") is not None and t.get("net") is not None]
        last = sorted(done, key=lambda t: t["closed"])[-3:]
        return len(last) == 3 and all(t["net"] < 0 for t in last) and now - last[-1]["closed"] < 7 * 86_400_000

    async def maybe_signal(self, s, rows, ctx, now):
        ready = [r for r in rows if r["kind"] in ("STRONG", "PRACTICE") and not self.book.seen(s, r["c"]["side"], r["c"]["strategy"], r["c"]["t"])]
        if not ready or self.book.active(s) or self.paused(s, now): return
        r = max(ready, key=lambda r: (r["kind"] == "STRONG", r["res"]["total"]))
        c = r["c"]
        if now - (c["t"] + TF_MS[c["tf"]]) > FRESH_MS: return           # the trigger candle closed too long ago: a stale chance is no signal
        if self.view[s]["safety"]: return
        f = ctx["f"][c["tf"]]
        legacy = sg.expected_length(self.book.shadows, c["strategy"], c["tf"])
        sig = sg.new_signal(s, c, r["res"], r["kind"], now, legacy, f.get("atr_pct"))      # the time limit (max_hold_ms) is worked out from `legacy`, as before
        sig.update(kelly=r.get("kelly"), grand=r.get("grand"), b13=r.get("b13"))           # step 20: the Kelly value, the 6 ticks and the 5 B13 rules, shown on the signal
        sig["expected"] = self.shown_expected(c["strategy"], c["tf"], legacy)              # step 19: the length that is SHOWN comes from real closed trades
        self.book.add(sig)
        quiet = sig["fast"] or sig["kind"] != "STRONG"
        if self.on_signal: self.on_signal()          # step 29: the signal notification goes out at once, not at the next poll
        self.book.event("signal", f"{sig['word']} {s.replace('USDT', '')} {sig['name']} score {sig['score']}" + (" FAST" if sig["fast"] else "") +
                        (" PRACTICE" if sig["kind"] == "PRACTICE" else ""), now, s, sid=sig["id"], quiet=quiet)

    def scan_stage_one(self, s):
        """Stage one of the two-stage scan (step 20): cheap checks only (live price, 24h volume, 1h trend data).
        A coin that fails cannot trade right now, so the full analysis (stage two) is skipped for it. The signals are
        the same as before: a coin with no live price or no trend data is one the full analysis would reject or could
        not judge anyway, and the volume floor is the coin filter's own."""
        c = self.coins_now.get(s) or {}
        if c.get("price") is None and c.get("mark") is None: return False, "no live price"
        if c.get("delayed"): return False, "data delayed"
        if c.get("volume") is not None and c["volume"] < MIN_SCAN_VOLUME: return False, "24h volume too low"
        f1 = self.facts.get((s, "1h"))
        if not f1 or not f1.get("ok"): return False, "no 1h trend yet"
        return True, ""

    async def evaluate_due(self, now):
        want = sorted((s for s in self.m.coins if s in self.dirty or now - self.last_eval.get(s, 0) >= EVAL_EVERY * 1000),
                      key=lambda s: (s not in self.dirty, self.last_eval.get(s, 0)))[:EVAL_MAX]
        passed, dropped = [], {}
        for s in want:                     # stage one: cheap and fast, only the coins that pass go on to stage two
            ok, why = self.scan_stage_one(s)
            if ok: passed.append(s)
            else: dropped[why] = dropped.get(why, 0) + 1
        self.last_scan = {"t": now, "coins": len(want), "stage1": len(passed), "dropped": dropped}
        for s in want:
            self.dirty.discard(s)
        for s in passed:                   # stage two: the full analysis, only on the coins that passed stage one
            try: await self.evaluate(s, now)
            except Exception: log.exception("evaluate %s", s)

    # ------------------------------------------------------------ signals, trades, exits (every second)

    def setup_ok(self, sig):
        f = self.facts1.get(sig["symbol"]) if sig["tf"] == "1m" else self.facts.get((sig["symbol"], sig["tf"]))
        if not f or not f.get("ok") or f["t"] <= sig["trigger_t"]: return True        # no newer candle yet: nothing has changed
        v = self.view.get(sig["symbol"])
        return bool(v) and any(r["c"]["strategy"] == sig["strategy"] and r["c"]["side"] == sig["side"] for r in v["rows"])

    def open_pnl(self, t, now):
        q = self.b.quotes.get(t["symbol"])
        if not q or now - q[2] > 3000: return None
        r = e.close_trade(t, "now", q[0], q[1], t["tick"])
        return float(r["net"]), float(r["roe"])

    def why_not(self, account, sig, floor, idle):
        if sg.takes(account, sig, floor, idle): return None
        if account == "B": return "B trades strong signals only" + ("" if not idle else ", or 70+ after 6 idle hours")
        return f"score {sig['score']} is under today's practice floor {floor}"

    def entry_gate(self, sig, now):
        """Step 29 final (the TAIKO fix): a Trend Momentum signal is made on the 1 hour close, but the
        trade only opens when the 15 minute chart agrees (trend and EMA 20/50 the same way) and price
        has not already run past the entry zone. Until then it waits inside its entry window for the
        pullback - no chasing a coin that already ran. Returns the waiting reason, or None to enter."""
        if sig["strategy"] not in strat.OWN_RULES: return None
        d = 1 if sig["side"] == "long" else -1
        price = self.price(sig["symbol"])
        if price is not None and d * (price - sig["entry"]) > 0.25 * (sig.get("atr") or 0):
            return "price already ran past the entry zone, waiting for a pullback"
        f = self.facts.get((sig["symbol"], "15m"))
        if f and f.get("ok") and f.get("ema20") is not None and f.get("ema50") is not None:
            if f["trend"] != strat.trend_word(d) or d * (f["ema20"] - f["ema50"]) <= 0:
                return "waiting for 15 minute confirmation"
        return None

    def tm_verdict(self, sig, margin, now):
        """Step 29 final: Time Machine light check before a main trade opens. Replays the plan shape
        200 times on the 5 minute bars already in memory (cached 15 minutes). Expectancy worse than
        -20% of margin: skip. Below zero: half size (never below the base margin). No bars: no block."""
        bars = self.bars.get((sig["symbol"], "5m"))
        if not bars: return "ok", margin
        key = (sig["symbol"], sig["side"], round(abs(sig["entry"] - sig["stop"]) / sig["entry"], 4),
               round(abs(sig["target"] - sig["entry"]) / sig["entry"], 4))
        hit = self._tm_cache.get(key)
        if hit and now - hit[0] < 900_000:
            exp = hit[1]
        else:
            plan = {"coin": sig["symbol"], "side": sig["side"], "entry": sig["entry"], "stop": sig["stop"],
                    "target": sig["target"], "leverage": 3, "margin": float(margin)}
            res = timemachine.light_check(bars, plan)
            exp = None if res is None else res["expectancy"] / float(margin)
            self._tm_cache[key] = (now, exp)
        if exp is None: return "ok", margin
        if exp < -0.20: return "skip", margin
        if exp < 0: return "half", margin
        return "ok", margin

    def free_b_margin(self, sig, margin, now):
        """Step 29 final (owner's Six Terminals futures-10 rule, server Account B only): when B has no
        free margin for a STRONG signal, close the smallest profit-running B trade to free margin.
        The close is a normal close (history and notification as usual). Returns True if margin freed."""
        if sig["kind"] != "STRONG": return False
        summ = self.b.summary("B", now)
        if summ["balance"] - summ["used_margin"] >= margin * D("1.01"): return False
        best = None
        for t in self.b.open_trades("B"):
            pnl = self.open_pnl(t, now)
            if pnl and pnl[0] > 0 and (best is None or pnl[0] < best[1]):
                best = (t, pnl[0])
        if best is None: return False
        t = best[0]
        q = self.b.quotes.get(t["symbol"])
        if not q or now - q[2] > 3000: return False
        self.b.close_now(t, "closed to free margin for a strong signal", q[0], q[1], now)
        self.book.event("close", f"Account B closed {t['symbol'].replace('USDT', '')} in profit to free margin "
                        f"for a strong {sig['symbol'].replace('USDT', '')} signal, result {float(t['net']):+.2f} USDT",
                        now, t["symbol"], account="B")
        return True

    async def act(self, sig, now):
        s, floor = sig["symbol"], self.floor(now)
        before = (dict(sig["trades"]), dict(sig["blocked"]))
        idle = sg.b_idle(now, max(self.b.opened_times("B"), default=0), self.book.started)
        gate = self.entry_gate(sig, now)
        if gate:
            for acct in ("A", "B"):
                if acct not in sig["trades"]: sig["blocked"][acct] = gate
            if before != (sig["trades"], sig["blocked"]): self.book.save(sig)
            return
        for acct in ("A", "B"):
            if acct in sig["trades"]: continue
            why = self.why_not(acct, sig, floor, idle)
            if why: sig["blocked"][acct] = why; continue
            if now < sig.get("try", {}).get(acct, 0): continue
            sig.setdefault("try", {})[acct] = now + RETRY_SIGNAL * 1000
            rules = self.m.rules.get(s)
            same = sum(1 for t in self.b.open_trades(acct) if t["side"] == sig["side"])
            if rules is None: sig["blocked"][acct] = "no exchange rules for this coin"
            elif same >= sg.SAME_SIDE[acct]: sig["blocked"][acct] = f"already {same} open trades the same way"
            else:
                q = await self.get_book(s, QUOTE_AGE)
                if not q: sig["blocked"][acct] = "no live bid / ask"
                else:
                    # step 21 sizing for Trend Momentum (6T), exactly as in the Six Terminals: A 10 USDT margin at 3x,
                    # B 2 USDT margin at 3x (futures-10). Other strategies keep their sizing. No partial profit on S10.
                    own = sig["strategy"] in strat.OWN_RULES
                    margin = e.big_fish_margin(acct, sig["score"]) if own else None
                    if own:
                        verdict, margin = self.tm_verdict(sig, margin, now)
                        if verdict == "skip":
                            sig["blocked"][acct] = "time machine check failed: this plan shape lost badly in replay"
                            continue
                        if verdict == "half":
                            base = D(2) if acct == "B" else D(10)
                            margin = max(base, margin / 2)
                        if acct == "B": self.free_b_margin(sig, margin, now)
                    try:
                        t = self.b.open(acct, s, sig["side"], sig["stop"], sig["target"], sig["score"], q["bid_px"], q["ask_px"], rules,
                                        self.coins_now.get(s, {}), now,
                                        extra={"signal_id": sig["id"], "strategy": sig["strategy"], "kind": sig["kind"], "score": sig["score"], "tf": sig["tf"],
                                               "max_hold_ms": sig["max_hold_ms"], "trigger_t": sig["trigger_t"],
                                               "expected_lo": sig["expected"]["lo"], "expected_hi": sig["expected"]["hi"],
                                               **({"expected_mid": sig["expected"]["mid"]} if sig["expected"].get("mid") is not None else {}),
                                               **({"no_partial": True} if own else {}),
                                               **self.keep_facts(sig)},
                                        margin=margin,
                                        leverage=3 if own else None)
                    except e.Skip as why:
                        sig["blocked"][acct] = str(why)
                    else:
                        sig["trades"][acct] = t["id"]
                        sig["blocked"].pop(acct, None)
                        self.book.event("trade", f"Account {acct} opened {'BUY' if sig['side'] == 'long' else 'SELL'} {s.replace('USDT', '')} "
                                        f"({sig['kind'].lower()}, {sig['strategy']}) at {float(t['entry']):g}", now, s, account=acct, quiet=sig["kind"] != "STRONG")
            if acct not in sig["trades"] and sig["blocked"].get(acct) not in QUICK: sig["try"][acct] = now + RETRY_SLOW * 1000
        if before != (sig["trades"], sig["blocked"]): self.book.save(sig)

    def keep_facts(self, sig):
        """What the trade must remember about why it was opened (brief 11.2 step 5: chart snapshot, score parts, reason). Saved with the trade for good,
        because signals are forgotten after a few days. Snapshot = the last 60 closed candles of the signal's chart (not available for 1 minute signals)."""
        bars = self.bars.get((sig["symbol"], sig["tf"]))
        snap = {"tf": sig["tf"], "bars": [[b[0], b[1], b[2], b[3], b[4]] for b in bars[-60:]]} if bars else None
        return {"name": sig["name"], "reason_signal": sig["reason"], "parts": sig["parts"], "checklist": sig["checklist"], "atr": sig["atr"],
                "sig_entry": sig["entry"], "rr_net": sig["rr_net"], "snap": snap}

    def exit_why(self, t, now):
        """Why an open signal trade should close now, or None (brief 7.3): time, trend break (step 21, Trend Momentum
        only), opposite strong signal, structure turned, news shock."""
        s, d = t["symbol"], 1 if t["side"] == "long" else -1
        if now - t["opened"] >= t.get("max_hold_ms", e.HOLD_MS): return "time limit"
        if t.get("strategy") in strat.OWN_RULES:
            # step 21: the Six Terminals aiExits behaviour. On each new closed 1 hour candle after the entry candle,
            # if EMA 20 has crossed back through EMA 50 against the trade, the trend has broken: exit at market
            # instead of waiting for the stop. Never on the entry candle itself, never for another strategy.
            f = self.facts.get((s, "1h"))
            entry_candle = t.get("trigger_t") or (t["opened"] - TF_MS["1h"])
            if f and f.get("ok") and f["t"] > entry_candle and f.get("ema20") is not None and f.get("ema50") is not None \
                    and d * (f["ema20"] - f["ema50"]) < 0:
                return "trend break"
        if any(g["side"] != t["side"] and g["kind"] == "STRONG" for g in self.book.active(s)): return "opposite signal"
        tf = t.get("tf")
        f = self.facts1.get(s) if tf == "1m" else self.facts.get((s, tf))
        if f and f.get("ok") and f["event"] and f["event"]["type"] == "CHoCH" and f["event"]["dir"] != strat.trend_word(d):
            if f["t"] - f["event"]["ago"] * TF_MS[tf] + TF_MS[tf] > t["opened"]: return "setup broke: structure turned against the trade"
        if self.news.updated and newsmod.shock(self.news.items, newsmod.base_of(s), t["side"], t["opened"], now): return "bad news"
        return None

    def swings_since(self, t):
        """Swings that formed after the trade opened (price, kind, time), newest last. The 1 minute chart keeps no candle
        list here, so its swings come from the facts without a time."""
        tf = t.get("tf")
        bars = self.bars.get((t["symbol"], tf)) if tf in TF_MS else None
        if bars:
            out = []
            for s in st.swings(bars):
                kt = bars[s["known"]][0] + TF_MS[tf]      # the swing was known at the close of this candle
                if kt > t["opened"]:
                    out.append({"price": s["price"], "kind": s["kind"], "t": kt})
            return out
        f = self.facts1.get(t["symbol"]) if tf == "1m" else self.facts.get((t["symbol"], tf))
        if not f: return []
        key = "swing_lows" if t["side"] == "long" else "swing_highs"
        return [{"price": p, "kind": "low" if t["side"] == "long" else "high", "t": None} for p in f.get(key, [])]

    def manage_trade(self, t, now):
        """Step 20: the trailing stop of one open trade (break-even at 1R, then behind the newest swing). Trades already
        open when this deploys are managed too. A trade whose stop never moved is left alone."""
        q = self.b.quotes.get(t["symbol"])
        if not q or now - q[2] > 3000: return
        price = q[0] if t["side"] == "long" else q[1]
        stop0 = t.get("stop0") or t["stop"]
        if trail.r_multiple(price, t["entry"], stop0, t["side"]) < 1: return    # the stop only moves once the trade is 1R in profit
        atr = t.get("atr")
        if atr is None:
            f = self.facts1.get(t["symbol"]) if t.get("tf") == "1m" else self.facts.get((t["symbol"], t.get("tf")))
            atr = (f or {}).get("atr")
        for _kind, new, reason in trail.trail_actions(t, price, self.swings_since(t), atr):
            self.b.move_stop(t, new, reason, now)

    async def exit_check(self, t, now):
        why = self.exit_why(t, now)
        if not why: return
        q = self.b.quotes.get(t["symbol"])
        if q and now - q[2] <= 3000: bid, ask = q[0], q[1]
        else:
            bk = await self.get_book(t["symbol"], QUOTE_AGE)
            if not bk: return                                              # try again next second
            bid, ask = bk["bid_px"], bk["ask_px"]
        self.b.close_now(t, why, bid, ask, now)
        price = (bid + ask) / 2
        self.notices.append({"symbol": t["symbol"], "account": t["account"], "side": t["side"], "reason": why, "price": price, "t": now,
                             "until": now + NOTICE_MS, "net": float(t["net"])})
        self.book.event("close", f"CLOSE NOW {t['symbol'].replace('USDT', '')} (Account {t['account']}): {why}. Closed at {price:g}, "
                        f"result {float(t['net']):+.2f} USDT", now, t["symbol"], account=t["account"], quiet=t.get("kind") != "STRONG")

    def entry_priority(self, sig):
        """Step 29, big fish first (the Six Terminals lesson): when signals compete for the open-trade slots
        and margin, the strongest is tried first - signal score, then the size of the 24 hour move, then
        24 hour volume. Ordering only: nothing open is force-closed for a new signal."""
        c = self.coins_now.get(sig["symbol"]) or {}
        return (-(sig.get("score") or 0), -abs(c.get("change") or 0), -(c.get("volume") or 0))

    async def tick(self, now):
        self.macro_now = macro.blocking(now)
        for sh in [x for x in self.book.shadows if x["closed"] is None]:
            if sg.shadow_step(sh, self.price(sh["symbol"]), now): self.book.save(sh)
        for sig in sorted(self.book.active(), key=self.entry_priority):   # step 29: strongest signal first
            r = sg.check(sig, self.price(sig["symbol"]), now, self.setup_ok(sig), self.macro_now)
            if r:
                sg.end(sig, *r, now)
                self.book.save(sig)
                self.book.event("signal_end", f"{sig['symbol'].replace('USDT', '')} {sig['word']} ended: {r[0]}. {r[1]}", now, sig["symbol"], quiet=True)
            else:
                try: await self.act(sig, now)
                except Exception: log.exception("trade attempt %s", sig["symbol"])
        for t in list(self.b.open_trades()):
            if t.get("signal_id") is not None:
                try:
                    self.manage_trade(t, now)          # step 20: trailing stop, before the exit check reads the stop
                    await self.exit_check(t, now)
                except Exception: log.exception("exit check %s", t["symbol"])
        self.notices = [n for n in self.notices if n["until"] > now]

    async def worker(self):
        last_prune = 0
        while True:
            now = self.now()
            try:
                for s in [s for s in self.m.coins if self.f1_minute.get(s) != (self.m.k.get(s) or (None,))[0]][:12]: self.minute_facts(s)
                self.coins_now = self.m.status()["coins"]
                await self.evaluate_due(now)
                await self.tick(now)
                if now - last_prune > 3_600_000: last_prune = now; self.book.prune(now)
            except Exception: log.exception("signal worker")
            await asyncio.sleep(1)

    async def loader(self):
        while True:
            try: await self.load_round(self.now())
            except Exception: log.exception("signal loader")
            await asyncio.sleep(0.5)

    async def deriv(self):
        while True:
            for s in list(self.m.coins):
                try:
                    chart.check_weight()
                    rows = await asyncio.to_thread(self.fetch, f"/futures/data/openInterestHist?symbol={s}&period=5m&limit=13")
                    ch = parse_oi(rows)
                    if ch is not None: self.oi[s] = {"oi_change": ch, "at": self.now()}
                except Exception as err:
                    log.warning("open interest %s: %r", s, err)
                await asyncio.sleep(0.4)
            await asyncio.sleep(30)

    async def news_loop(self):
        while True:
            try:
                bases = {newsmod.base_of(s) for s in self.m.coins}
                if bases: await asyncio.to_thread(self.news.update, bases)
            except Exception: log.exception("news")
            await asyncio.sleep(60)

    def tasks(self):
        return [asyncio.create_task(x) for x in (self.loader(), self.worker(), self.deriv(), self.news_loop())]

    # ------------------------------------------------------------ what the screens show

    def active_signal(self, s):
        return next(iter(self.book.active(s)), None)

    def last_ended(self, s, now):
        for g in reversed(self.book.signals):
            if g["created"] < now - 3_600_000: break                      # signals are in creation order; older ones cannot have ended just now
            if g["symbol"] == s and g["status"] == "ended" and g["ended"] and now - g["ended"] <= 600_000: return g
        return None

    def public(self, g, account=None):
        keys = ("id", "symbol", "side", "word", "kind", "strategy", "name", "tf", "score", "fast", "created", "expires", "window_s", "zone_lo", "zone_hi",
                "entry", "stop", "target", "rr", "rr_net", "trigger", "reason", "expected", "max_hold_ms", "parts", "checklist", "status",
                "end_reason", "end_detail", "ended", "blocked", "practice_only", "kelly", "grand", "b13")   # step 20: the last three are new, so .get (old signals have none)
        out = {k: g.get(k) for k in keys}
        out["expected_text"] = sg.human_range(g["expected"]["lo"], g["expected"]["hi"]) + " (estimate)"
        hrs = g["max_hold_ms"] / 3_600_000
        out["max_hold_text"] = f"{round(hrs * 60)} minutes" if hrs < 2 else f"{hrs:.0f} hours"
        out["traded"] = {a: True for a in g["trades"]}
        out["leverage"] = {a: e.ACCOUNTS[a]["leverage"] for a in ("A", "B")}
        out["timers"] = self.safe_timers(tm.for_signal, g)          # step 17: display only, counts from the moment the signal was made
        return out

    @staticmethod
    def safe_timers(make, arg):
        """Timer chips are decoration: whatever goes wrong here must never break a screen or reach the trading code."""
        try: return make(arg)
        except (KeyError, TypeError, ValueError, AttributeError): return None

    def shown_expected(self, strategy, tf, legacy, memo=None):
        """Step 19, display only: the predicted trade length of a strategy and chart from how long REAL closed trades lasted (app/lengths.py),
        never longer than the time limit that `legacy` (the older estimate) gives. With too few real trades, or on any error, `legacy` is
        returned unchanged. The time limit itself is never worked out from this."""
        try:
            idx = lengths.index(self.b.all) if memo is None else memo.setdefault("_real", lengths.index(self.b.all))
            real = lengths.expected(idx, strategy, tf)
            return legacy if real is None else lengths.fit(real, sg.max_hold_ms(legacy) / 1000)
        except Exception:
            log.exception("expected length from real trades")
            return legacy

    def forming_timers(self, c, memo):
        """Timers of a forming setup: only the expected length once it triggers. The length of similar past trades is worked out once per
        strategy and chart for one screen (memo), not once per row."""
        key = (c.get("strategy"), c.get("tf"))
        if key not in memo:
            try: memo[key] = self.shown_expected(*key, sg.expected_length(self.book.shadows, *key), memo)
            except (KeyError, TypeError, ValueError): memo[key] = None
        return None if memo[key] is None else self.safe_timers(tm.for_forming, memo[key])

    def no_trade_words(self, s, c, now, paused=None):
        """Step 25 (display only): the short, real reason a coin has no signal and no trade right now, from the system's own data, for the No trade
        box on Home. It reads what the scan already worked out and changes nothing. In this order: the coin is paused after 3 losses; a safety
        block (a big 24 hour move, big news soon, a delisting notice); the data is not ready; the best setup the scan found and why it did not
        become a signal (reward too small after fees, score low, Bitcoin trend not up for a buy, an old trigger, a signal already used); else no
        setup at all (trend down, or waiting for setup)."""
        if self.paused(s, now) if paused is None else s in paused: return "paused after 3 losses"
        if c is None: return "waiting for data"
        why = c.get("safety")
        if why: return "big 24h move" if "move over" in why else "major news soon" if "news" in why else "delisting notice" if "delisting" in why else "no 24h change data" if "unavailable" in why else why
        if c["rows"]:
            r = max(c["rows"], key=lambda r: r["res"]["total"])
            cand, total = r["c"], r["res"]["total"]
            if cand.get("rr_net") is None or cand["rr_net"] < sc.MIN_NET_RR: return "reward too small after fees"
            if r["kind"] in ("STRONG", "PRACTICE"): return "signal already used" if self.book.seen(s, cand["side"], cand["strategy"], cand["t"]) else "setup trigger too old"
            if cand["triggered"] and cand["rr_net"] < 1.5: return "reward too small after fees"
            if cand["triggered"] and cand["strategy"] in strat.OWN_RULES:
                bar, against = self.s10_bar(cand["side"], now)
                if total < bar:
                    return "against Bitcoin trend, score too low" if against else "score low"
            if cand["triggered"] and cand["side"] == "long":
                btc = self.facts.get(("BTCUSDT", "1h"))
                if not (btc and btc.get("ok") and btc.get("trend") == "up"): return "Bitcoin trend not up"
            return "score low"
        f = self.facts.get((s, "1h"))
        return "trend down" if f and f.get("ok") and f.get("trend") == "down" else "waiting for setup"

    def card(self, s, account, now, mine, paused=None):
        c = self.view.get(s)
        sig, t = self.active_signal(s), mine.get(s)
        note = next((n for n in self.notices if n["symbol"] == s and n["account"] == account), None)
        out = {"w": "NO TRADE", "side": None, "score": None, "kind": None, "exp": None, "fast": False, "pnl": None, "why": None, "tag": None}
        if c:
            out["score"] = max(c["sides"]["long"]["score"], c["sides"]["short"]["score"])
            forming = [r for r in c["rows"] if r["kind"] == "FORMING"]
            if forming:
                r = max(forming, key=lambda r: r["res"]["total"])
                out.update(w="WAIT", side=r["c"]["side"], score=r["res"]["total"], why=r["c"]["need"], kind="FORMING")
        if sig:
            out.update(w=sig["word"], side=sig["side"], score=sig["score"], kind=sig["kind"], exp=sig["expires"], fast=sig["fast"], why=sig["reason"],
                       tag="PRACTICE" if sig["kind"] == "PRACTICE" else "FAST" if sig["fast"] else None)
        if t:
            p = self.open_pnl(t, now)
            out.update(w="HOLD", side=t["side"], exp=None, pnl=None if p is None else p[0], why="Trade is open. Waiting for target or stop.")
            out["trade"] = {k: float(t[k]) for k in ("entry", "stop", "target") if t.get(k) is not None}
            out["trade"]["opened"] = t["opened"]                     # step 22: the trade box shows the trade's own numbers
        if note and now < note["until"]:
            out.update(w="CLOSE", why=note["reason"], exp=note["until"], pnl=note["net"])
        if out["w"] == "NO TRADE": out["no"] = self.no_trade_words(s, c, now, paused)      # step 25: the short reason shown beside "No trade" on Home
        out["timers"] = None                                          # step 17: entry and expected-close chips (display only)
        if out["w"] == "HOLD" and t: out["timers"] = self.safe_timers(tm.for_trade, t)
        elif sig and out["w"] in ("BUY", "SELL", "WAIT"): out["timers"] = self.safe_timers(tm.for_signal, sig)
        last = self.last_ended(s, now) if out["w"] in ("NO TRADE", "WAIT") else None
        if last and now - last["ended"] <= 300_000: out["ended"] = {"reason": last["end_reason"], "t": last["ended"]}     # "Time over. Do not enter."
        return out

    def cards(self, account, now):
        mine = {t["symbol"]: t for t in self.b.open_trades(account)}
        paused = self.paused_coins(now)
        return {s: self.card(s, account, now, mine, paused) for s in self.m.coins}

    def paused_coins(self, now):
        """The coins paused by 3 losses in a row, found in ONE pass over the trades (the same rule as `paused`, for the cards of every coin)."""
        last = {}
        for t in getattr(self.b, "all", []):
            if t.get("closed") is not None and t.get("net") is not None: last.setdefault(t["symbol"], []).append(t)
        out = set()
        for s, done in last.items():
            done = sorted(done, key=lambda t: t["closed"])[-3:]
            if len(done) == 3 and all(t["net"] < 0 for t in done) and now - done[-1]["closed"] < 7 * 86_400_000: out.add(s)
        return out

    def upcoming(self, now, account=None):
        """Forming setups (`items`), practice signals (`practice`) and every signal open for entry (`signals`, STRONG and practice).
        Step 23: the Trades page only showed practice signals, so a STRONG signal open for entry never appeared there. With `account` the signals
        are the ones that account can enter: Account B takes STRONG signals only (a practice signal only when it has opened a trade on it);
        Account A is offered all of them. Display only."""
        out, memo = [], {}
        for s, v in self.view.items():
            for r in v["rows"]:
                if r["kind"] == "FORMING":
                    c = r["c"]
                    out.append({"symbol": s, "side": c["side"], "score": r["res"]["total"], "strategy": c["strategy"], "name": c["name"], "tf": c["tf"],
                                "need": c["need"], "key_price": c["key_price"], "entry": c["entry"], "stop": c["stop"], "target": c["target"],
                                "reason": c["reason"], "timers": self.forming_timers(c, memo)})
        out.sort(key=lambda x: -x["score"])
        live = [self.public(g) for g in self.book.active()]
        return {"items": out[:100], "practice": [g for g in live if g["kind"] == "PRACTICE"],
                "signals": [g for g in live if account != "B" or g["kind"] == "STRONG" or g["traded"].get("B")]}

    def explain(self, s, now):
        """Short analysis in simple words."""
        ctx, lines = self.context(s), []
        if ctx is None: return ["Not enough candles are loaded for this coin yet."]
        f1, f4, f15 = ctx["f"]["1h"], ctx["f"].get("4h"), ctx["f"]["15m"]
        word = {"up": "up", "down": "down", None: "sideways or unclear"}
        lines.append(f"Big picture: the 1 hour trend is {word[f1['trend']]}" + (f" and the 4 hour trend is {word[f4['trend']]}." if f4 and f4.get("ok") else "."))
        kind = {"trend": "a trending market", "range": "a sideways range", "wild": "a wild, very volatile market", "mixed": "a market between trend and range"}
        if ctx["cond"]: lines.append("Market type: " + kind[ctx["cond"]] + ".")
        near = [z for z in f15["zones"] if z["side"] in ("support", "resistance")]
        if near:
            z = min(near, key=lambda z: abs(ctx["price"] - (z["low"] + z["high"]) / 2))
            lines.append(f"Nearest {z['side']} zone on the 15 minute chart: {z['low']:g} to {z['high']:g} ({z['touches']} touches).")
        if f15["rsi"] is not None: lines.append(f"Momentum: RSI {f15['rsi']:.0f}" + (", ADX " + format(f15['adx'], '.0f') if f15["adx"] is not None else "") + " on the 15 minute chart.")
        c = self.m.coins.get(s, {})
        if c.get("funding") is not None: lines.append(f"Funding rate {c['funding'] * 100:.4f}%" + (" (longs are crowded)" if c["funding"] > sc.FUNDING_CROWDED else " (shorts are crowded)" if c["funding"] < -sc.FUNDING_CROWDED else " (not crowded)") + ".")
        oi = self.oi_info(s)
        if oi: lines.append(f"Open interest changed {oi['oi_change'] * 100:+.1f}% and price {oi['price_change'] * 100:+.1f}% in the last hour.")
        if ctx["btc"]: lines.append(f"Bitcoin 1 hour trend is {word[ctx['btc']]}.")
        return lines

    def research_items(self, s):
        out = []
        for tf in ("1h", "15m", "5m"):
            f = self.facts.get((s, tf))
            if not f or not f.get("ok"): continue
            out += [{"tf": tf, "type": "candle", "name": p["name"], "dir": p["dir"], "ago": p["ago"]} for p in f["candles"]]
            out += [{"tf": tf, "type": "chart", "name": p["name"], "dir": p["dir"], "ago": p["ago"]} for p in f["shapes"]]
            if f["event"] and f["event"]["ago"] <= 5: out.append({"tf": tf, "type": "structure", "name": f["event"]["type"], "dir": f["event"]["dir"], "ago": f["event"]["ago"]})
        return out

    def detail(self, s, account, now):
        v = self.view.get(s)
        sig, last = self.active_signal(s), self.last_ended(s, now)
        base = newsmod.base_of(s)
        trade = next((t for t in self.b.open_trades(account) if t["symbol"] == s), None)
        extra = None
        if trade:
            el = (now - trade["opened"]) / 1000
            hi = trade.get("expected_hi")
            extra = {"seconds_in_trade": el, "expected_remaining_s": None if hi is None else max(0, hi - el), "max_hold_ms": trade.get("max_hold_ms"),
                     "strategy": trade.get("strategy"), "kind": trade.get("kind"), "timers": self.safe_timers(tm.for_trade, trade)}
        note = next((n for n in self.notices if n["symbol"] == s and n["account"] == account and now < n["until"]), None)
        memo = {}
        forming = [] if not v else sorted(({"side": r["c"]["side"], "score": r["res"]["total"], "name": r["c"]["name"], "need": r["c"]["need"],
                                           "key_price": r["c"]["key_price"], "entry": r["c"]["entry"], "stop": r["c"]["stop"], "target": r["c"]["target"],
                                           "tf": r["c"]["tf"], "timers": self.forming_timers(r["c"], memo)} for r in v["rows"] if r["kind"] == "FORMING"), key=lambda x: -x["score"])
        return {"symbol": s, "ready": v is not None, "cond": v and v["cond"], "safety": v and v["safety"], "signal": sig and self.public(sig),
                "ended": last and self.public(last), "forming": forming, "sides": v and v["sides"], "notice": note, "trade": extra,
                "analysis": self.explain(s, now), "patterns": self.research_items(s), "server_now": now,
                "news": [{k: x[k] for k in ("title", "link", "source", "t", "tone", "importance")} for x in newsmod.for_coin(self.news.items, base, now, 48)[:8]],
                "news_ok": bool(self.news.updated), "floor": self.floor(now), "win_chance": self.win_chance(s, sig, v),
                "learning": {"gate_on": self.rules.active, "version": self.rules.version}}

    def win_chance(self, s, sig, v):
        """Percent chance of reaching the target before the stop (estimate), only when the model was proven accurate on unseen trades."""
        if not sig or not self.rules.active or not self.rules.model: return None
        f = self.facts.get((s, sig["tf"])) or {}
        t = {"pf": [p["points"] / p["max"] for p in sig["parts"]], "side": sig["side"], "cond": v and v["cond"], "strategy": sig["strategy"],
             "tf": sig["tf"], "rr_net": sig["rr_net"], "atr_pct": f.get("atr_pct"), "hour": (sig["created"] // 3_600_000) % 24}
        try: return learn.win_chance(self.rules.model, t)
        except (KeyError, IndexError, TypeError): return None

    def research(self, now):
        coins = len(self.m.coins)
        ready = sum(1 for s in self.m.coins if self.view.get(s))
        return {"server_now": now, "coins": coins, "ready": ready, "events": list(reversed(self.book.events[-80:])),
                "news": [{k: x[k] for k in ("title", "link", "source", "t", "tone", "importance", "coins")} for x in self.news.items[:30]],
                "news_errors": self.news.errors, "news_updated": self.news.updated, "fng": self.news.fng,
                "macro": [{"name": x["name"], "t": x["t"], "estimate": x["estimate"], "source": x["source"]} for x in macro.upcoming(now)],
                "btc": (self.facts.get(("BTCUSDT", "1h")) or {}).get("trend"), "floor": self.floor(now),
                "shadow": {k: sg.shadow_stats(self.book.shadows, kind=k) for k in ("STRONG", "PRACTICE")},
                "active": len(self.book.active())}
