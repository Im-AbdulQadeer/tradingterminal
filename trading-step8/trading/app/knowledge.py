"""The Knowledge page (brief 11.1: "Store every rule with its source and test result. A Knowledge page shows them").

Two lists, written by hand and honest about where things come from:
  SOURCES  every study source of the brief (section 18) and what was really taken from it. A source nobody has given to the
           build chat yet says so: no rule is credited to a page, video or book that was not read.
  RULES    every rule the platform uses (strategies, detectors, score, risk, learning): its plain description, where it is defined in
           the brief, the code file, and the automated tests that cover it.
build() adds the measured results next to each rule:
  - unit tests     counted in the test files (update.sh only starts the service when every test passes)
  - back test      the numbers of the shown rule version (strategies S1 to S7, score parts); "not measured" where step 7 does not measure it
  - live paper     closed paper trades by strategy, for A and B separately
  - shadow         every setup of that strategy, traded or not
When sources disagree, results on real data decide (11.1); this page is where that evidence is read."""
import os, re
from . import signals as sg

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

SOURCES = [
    {"id": "brief", "kind": "brief", "state": "used", "title": "Master build file (the owner's brief): sections 7 to 12 and Part B",
     "url": None, "text": "Every rule below comes from this file: the definitions (B4, B5), chart patterns (B6), indicators (B7), futures data (B8), the eight starter "
     "strategies (B9), the 100 point score (B10), the mistake list (B11), the risk rules (12) and the learning rules (B12). Its numbers are starting values, not proven winners."},
    {"id": "vision", "kind": "data", "state": "used", "title": "Binance public data (data.binance.vision)", "url": "https://data.binance.vision",
     "text": "Real Binance Futures history used by the back tests (5 minute candles and funding rates). It is data, not a source of rules."},
    {"id": "academy", "kind": "study", "state": "waiting", "title": "Binance Academy", "url": "https://academy.binance.com",
     "text": "Listed in the brief. No lesson text has been given to the build chat yet, so no rule is credited to it."},
    {"id": "babypips", "kind": "study", "state": "waiting", "title": "BabyPips School of Pipsology (forex) and BabyPips crypto lessons",
     "url": "https://www.babypips.com/learn/forex", "text": "Listed in the brief. Not studied yet. Forex ideas must pass crypto back tests before use."},
    {"id": "zerodha", "kind": "study", "state": "waiting", "title": "Zerodha Varsity, technical analysis", "url": "https://zerodha.com/varsity/module/technical-analysis/",
     "text": "Listed in the brief. Not studied yet. Written for stocks, so every idea must be retested on crypto."},
    {"id": "docs", "kind": "study", "state": "waiting", "title": "Binance derivatives documentation", "url": "https://developers.binance.com/docs/derivatives",
     "text": "Exchange facts (order size limits, tick size, funding times) are read from the exchange itself while the platform runs. No trading rule is taken from the documentation."},
    {"id": "ict", "kind": "study", "state": "waiting", "title": "The Inner Circle Trader (ICT) free YouTube lessons", "url": None,
     "text": "The ICT words in the brief (Fair Value Gap, breaker block, Unicorn, golden zone) are programmed as the brief defines them in B4. No video transcript was studied."},
    {"id": "book1", "kind": "book", "state": "missing", "title": "How to Trade Forex Market, beginner guide", "url": None, "text": "No legal copy has been provided. Nothing was taken from it."},
    {"id": "book2", "kind": "book", "state": "missing", "title": "One Simple Strategy, Technical Analysis Simplified", "url": None, "text": "No legal copy has been provided. Nothing was taken from it."},
    {"id": "book3", "kind": "book", "state": "missing", "title": "Simple Trading Book, Technical Analysis Simplified", "url": None, "text": "No legal copy has been provided. Nothing was taken from it. (It is sold online; use a legal copy only.)"},
    {"id": "book4", "kind": "book", "state": "missing", "title": "Guide to My Simple Strategy, Forex Trading", "url": None, "text": "No legal copy has been provided. Nothing was taken from it."},
    {"id": "book5", "kind": "book", "state": "missing", "title": "Price Action Setups: Stock, Crypto, Forex", "url": None, "text": "No legal copy has been provided. Nothing was taken from it."},
]

def R(id, group, name, ref, text, module, tests, strategy=None, part=None):
    return {"id": id, "group": group, "name": name, "ref": ref, "text": text, "module": module, "tests": tests, "strategy": strategy, "part": part, "sources": ["brief"]}

G_STRAT, G_CANDLE, G_CHART, G_PA, G_ICT, G_IND, G_SCORE, G_RISK, G_SIG, G_LEARN = (
    "Strategies", "Candlestick patterns", "Chart patterns", "Price action", "ICT concepts", "Indicators", "Score", "Money and risk", "Signals and timer", "Learning")
ST = ["test_strategies.py"]

RULES = [
    R("S1", G_STRAT, "S1 Trend pullback", "B9", "1 hour uptrend above the EMA 200; the 15 minute chart pulls back to EMA 20 to 50 or the golden zone; a 5 minute bullish engulfing or pin bar. "
      "Stop below the swing low minus 0.25 ATR; target 2R or the previous high. Short is the mirror.", "strategies.py", ST, "S1"),
    R("S2", G_STRAT, "S2 Breakout retest", "B9", "Close above a key level with volume, the retest holds, then a rejection candle. Stop below the retest low; target the next level, at least 1.5R.", "strategies.py", ST, "S2"),
    R("S3", G_STRAT, "S3 Range bounce", "B9", "Range market (ADX below 20); price at the lower zone with a hammer or engulfing. Stop below the zone; target the middle, then the top.", "strategies.py", ST, "S3"),
    R("S4", G_STRAT, "S4 Sweep and shift", "B9", "A low is swept, then a change of character; entry in the new Fair Value Gap. Stop below the sweep wick; target the opposite liquidity.", "strategies.py", ST, "S4"),
    R("S5", G_STRAT, "S5 Unicorn", "B9, B4", "Sweep, structure shift, then a retest where the breaker block and a Fair Value Gap overlap. Stop below the breaker; target 2R or liquidity.", "strategies.py", ST, "S5"),
    R("S6", G_STRAT, "S6 Flag continuation", "B9, B6", "A strong pole (3 ATR or more), a small flag that gives back less than half, a break with volume. Stop below the flag; target the pole length.", "strategies.py", ST, "S6"),
    R("S7", G_STRAT, "S7 Reversal at a big level", "B9", "1 hour or 4 hour support with a double bottom or inverse head and shoulders on the 15 minute chart. Stop below the pattern low; target the pattern height.", "strategies.py", ST, "S7"),
    R("S8", G_STRAT, "S8 VWAP momentum scalp", "B9", "The 1 minute and 5 minute charts reclaim the daily VWAP with volume. Stop below the last 1 minute swing; target 1.5R. Practice only until proven.", "strategies.py", ST, "S8"),

    R("C1", G_CANDLE, "Single candles (13)", "B5, 9.1", "Doji (4 kinds), Marubozu (2), Hammer, Hanging Man, Inverted Hammer, Shooting Star, Pin Bar (2), Spinning Top.", "candles.py", ["test_candles.py"]),
    R("C2", G_CANDLE, "Two candles (14)", "B5, 9.1", "Engulfing (2), Harami (2), Harami Cross (2), Piercing Line, Dark Cloud, Tweezer Top and Bottom, Inside Bar, Outside Bar, Kicking (2).", "candles.py", ["test_candles.py"]),
    R("C3", G_CANDLE, "Three or more candles (12)", "B5, 9.1", "Morning and Evening Star, Three White Soldiers, Three Black Crows, Three Inside Up and Down, Three Outside Up and Down, Abandoned Baby (2), Rising and Falling Three Methods.", "candles.py", ["test_candles.py"]),

    R("P1", G_CHART, "Double and triple tops and bottoms", "B6, 9.2", "Confirmed by a close beyond the neckline. Target: the pattern height from the neckline.", "chartpatterns.py", ["test_chartpatterns.py"]),
    R("P2", G_CHART, "Head and shoulders (and inverse)", "B6, 9.2", "Reversal confirmed by a neckline break. Target: head to neckline height.", "chartpatterns.py", ["test_chartpatterns.py"]),
    R("P3", G_CHART, "Rising and falling wedges", "B6, 9.2", "Rising wedge leans bearish, falling wedge bullish; confirmed by a close beyond the lower or upper line.", "chartpatterns.py", ["test_chartpatterns.py"]),
    R("P4", G_CHART, "Flags and pennants", "B6, 9.2", "Continuation after a flagpole of at least 3 ATR; confirmed by a break of the flag. Target: the pole length.", "chartpatterns.py", ["test_chartpatterns.py"]),
    R("P5", G_CHART, "Triangles and rectangles", "B6, 9.2", "Ascending, descending and symmetrical triangles and the range rectangle; confirmed by a close outside with volume.", "chartpatterns.py", ["test_chartpatterns.py"]),
    R("P6", G_CHART, "Cup and handle (and inverse)", "B6, 9.2", "Confirmed by a break of the handle level. Target: the cup depth.", "chartpatterns.py", ["test_chartpatterns.py"]),

    R("A1", G_PA, "Support and resistance zones", "B4, 9.3", "Two or more swing points within 0.5 ATR make a zone, ranked by touches and chart size.", "priceaction.py", ["test_priceaction.py"]),
    R("A2", G_PA, "Key levels", "9.3", "Previous day and week high and low, major swings and round numbers.", "priceaction.py", ["test_priceaction.py"]),
    R("A3", G_PA, "Breakout and retest", "9.3", "A close beyond a zone with higher volume, a return to it, then a rejection candle.", "priceaction.py", ["test_priceaction.py"]),
    R("A4", G_PA, "Flagpole and neckline", "9.3, B6", "A fast move of at least 3 ATR; the neckline joins the reaction points of a reversal pattern.", "priceaction.py", ["test_priceaction.py"]),
    R("A5", G_PA, "Market structure", "B4, 9.4", "Swing points (3 candles each side), higher highs and lows, break of structure and change of character.", "structure.py", ["test_structure.py"]),

    R("I1", G_ICT, "Liquidity sweep", "B4", "A wick beyond a swing level, then a close back inside.", "ict.py", ["test_ict.py"]),
    R("I2", G_ICT, "Fair Value Gap", "B4, 9.4", "Three candle gap: candle 1 high below candle 3 low (bullish), mirrored for bearish. Tracked as fresh, touched or filled.", "ict.py", ["test_ict.py"]),
    R("I3", G_ICT, "Order block and breaker block", "B4, 9.4", "The last opposite candle before a strong move that breaks structure; a failed one that is respected from the other side is a breaker.", "ict.py", ["test_ict.py"]),
    R("I4", G_ICT, "Unicorn", "B4, 9.4", "Sweep, structure shift, then a retest where the breaker and a Fair Value Gap overlap. Found candle by candle, never with later candles.", "ict.py", ["test_ict.py"]),
    R("I5", G_ICT, "Golden zone", "B4, 9.4", "The 0.5 to 0.618 retracement of the latest strong move.", "ict.py", ["test_ict.py"]),

    R("N1", G_IND, "Trend and momentum indicators", "B7", "EMA 20, 50, 200, RSI 14, MACD 12, 26, 9, ADX 14, Bollinger 20 and 2, daily VWAP from 00:00 UTC, volume average 20. They support price action and never decide alone.",
      "indicators.py", ["test_indicators.py", "test_talib_match.py"]),
    R("N2", G_IND, "ATR bands, Trend Levels, Hull, Kernel RSI", "9.5", "ATR 14 bands, an ATR trend band (10, 3), a Hull average 21 and an RSI smoothed with a kernel over past candles only.", "indicators.py", ["test_indicators.py"]),
    R("N3", G_IND, "Market condition", "B3", "Trend (ADX above 25), range (ADX below 20) or wild (ATR in its top 20% of 30 days).", "analysis.py", ["test_analysis_api.py"]),

    R("Q1", G_SCORE, "Trend and structure (20 points)", "B10", "1 hour aligned 10, 4 hour aligned 6, correct side of the 1 hour EMA 200 4.", "score.py", ["test_score.py"], part="Trend and structure"),
    R("Q2", G_SCORE, "Key levels (20 points)", "B10", "At a 15 minute or 1 hour zone 10, retest or rejection 6, previous day or week level 4.", "score.py", ["test_score.py"], part="Key levels"),
    R("Q3", G_SCORE, "ICT (15 points)", "B10", "Sweep 5, Fair Value Gap or breaker 5, golden zone 3, structure break or shift 2.", "score.py", ["test_score.py"], part="ICT concepts"),
    R("Q4", G_SCORE, "Volume and derivatives (15 points)", "B10, B8", "Trigger volume 1.5 times the average 7, open interest supports 4, funding not crowded 2, order book not against 2.", "score.py", ["test_score.py"], part="__unavailable__"),
    R("Q5", G_SCORE, "Patterns (10 points)", "B10", "Candle trigger 6, chart pattern 4.", "score.py", ["test_score.py"], part="Patterns"),
    R("Q6", G_SCORE, "Momentum (10 points)", "B10", "MACD or Hull slope 4, RSI not stretched 3, ADX above 20 3.", "score.py", ["test_score.py"], part="Momentum"),
    R("Q7", G_SCORE, "News and market mood (10 points)", "B10, 10", "No negative news 5, supportive news 3, Bitcoin aligned 2.", "score.py", ["test_score.py", "test_macro_news.py"], part="__unavailable__"),

    R("M1", G_RISK, "Order size, leverage and margin", "4, B1", "Default leverage, raised only as far as needed to pass the exchange minimum with a 10% buffer, never above 10x. Isolated margin.", "engine.py", ["test_engine.py", "test_broker.py"]),
    R("M2", G_RISK, "Fees, slippage, funding and liquidation", "6", "Taker fee both ways, a slippage estimate, the contract's real funding times, liquidation from a cautious maintenance rate (2%).", "engine.py", ["test_engine.py", "test_broker.py"]),
    R("M3", G_RISK, "Stop, loss limits and cooldown", "12", "Every trade has a stop and target; loss at the stop is at most 30% of the margin; daily loss limit; cooldown after 3 losses on a coin; limits on same-direction trades.", "engine.py", ["test_engine.py", "test_broker.py", "test_runner.py"]),

    R("T1", G_SIG, "Entry window and countdown", "7.1, 7.2", "A server side countdown from the chart size and volatility; it ends early if price leaves the zone, the stop is touched or the setup breaks, and is never restarted.", "signals.py", ["test_signals.py"]),
    R("T2", G_SIG, "Expected trade length", "7.2", "The middle half of how long similar past shadow trades lasted; a starting table until there are enough.", "signals.py", ["test_signals.py"]),
    R("T3", G_SIG, "Practice trades and shadow tracking", "7.5", "A also trades scores 60 to 74 as PRACTICE (floor falls to 55 when behind); B may take 70+ after 6 idle hours; every setup is followed as a shadow trade.", "signals.py", ["test_signals.py", "test_runner.py"]),

    R("L1", G_LEARN, "Back test and approval", "11.2, B12", "Replay real history through the live rules with fees, slippage and funding; split by time 60 / 20 / 20; a group is approved only if it earns after costs on training and again on newer data.", "learn.py", ["test_learn.py", "test_backtest.py", "test_history.py"]),
    R("L2", G_LEARN, "Versions and rollback", "11.2", "A new rule version replaces the active one only if it is positive on the untouched final test and better on the same trades; old versions are kept.", "learndb.py", ["test_learndb.py", "test_btjob.py"]),
    R("L3", G_LEARN, "Mistake tags and lessons", "B11, 11.2", "Late entry, chasing, against trend, stop in noise, weak volume, false breakout, target blocked, fees too large, news shock: counted among losers and winners.", "mistakes.py", ["test_learn.py", "test_backtest.py", "test_tradelog.py"]),
    R("L4", G_LEARN, "Win chance (estimate)", "B12.6", "A small model, shown only after 500 unseen trades prove it is accurate.", "learn.py", ["test_learn.py"]),
    R("L5", G_LEARN, "TRAINED status", "11.3", "30 days, 300 STRONG trades, profit after costs, profit factor 1.3 or more, drawdown 15% or less, for A and B separately.", "learn.py", ["test_learn.py"]),
]

def test_count(files, base=None):
    """Number of test methods in the named test files (counted in the files, so it cannot go out of date)."""
    n, folder = 0, os.path.join(base or BASE, "tests")
    for f in files:
        try:
            with open(os.path.join(folder, f), encoding="utf-8") as fh: n += len(re.findall(r"^\s+(?:async\s+)?def test_", fh.read(), re.M))
        except OSError: pass
    return n

def _strat_live(rows, key):
    mine = [r for r in rows if r["strategy"] == key]
    return {"n": len(mine), "wins": sum(1 for r in mine if r["net"] > 0), "net": round(sum(r["net"] for r in mine), 8)}

def build(report, version, live, shadows, base=None):
    """report: the report of the shown rule version (or None). live: {"A": rows, "B": rows} (tradelog rows). shadows: signals.Book.shadows."""
    strat = {x["strategy"]: x for x in (report or {}).get("by_strategy", [])}
    parts = {x["part"]: x for x in (report or {}).get("parts", [])}
    rules = []
    for r in RULES:
        x = dict(r, tests={"files": r["tests"], "n": test_count(r["tests"], base)})
        x["back"], x["live"], x["shadow"], x["note"] = None, None, None, None
        if r["strategy"]:
            k = r["strategy"]
            x["live"] = {a: _strat_live(live.get(a, []), k) for a in ("A", "B")}
            x["shadow"] = sg.shadow_stats(shadows, strategy=k)
            if k == "S8": x["state"], x["note"] = "dim", "Not back tested: it needs 1 minute history. It stays a practice strategy."
            elif report is None: x["state"], x["note"] = "dim", "No back test has finished yet."
            else:
                b = strat.get(k)
                x["back"] = b and {**b["all"], "groups": b["groups"], "approved": b["approved"]}
                x["state"] = "ok" if b and b["approved"] else "warn"
                x["note"] = (f"{b['approved']} of {b['groups']} rule groups approved." if b and b["approved"] else
                             "Tested, but no rule group passed the approval tests yet." if b and b["all"]["n"] else "Tested, but the test made no trades for it.")
        elif r["part"] == "__unavailable__":
            x["state"], x["note"] = "dim", "Not measurable in a back test: history has no order book, open interest or news. It is checked on live and shadow trades only."
        elif r["part"]:
            p = parts.get(r["part"])
            x["back"] = p
            x["state"] = "dim" if p is None else "ok" if p["lift_r"] is not None and p["lift_r"] > 0 else "warn"
            x["note"] = "No back test has finished yet." if p is None else ("Trades where this part scored high did better than the others (evidence only; the weights are not changed by it)."
                        if x["state"] == "ok" else "Trades where this part scored high did not do better. Evidence only; the weights are not changed by it.")
        else:
            x["state"], x["note"] = "dim", "Detector is unit tested. Its real success rate per coin and chart size is not measured yet."
        rules.append(x)
    groups = []
    for r in rules:
        if not groups or groups[-1]["name"] != r["group"]: groups.append({"name": r["group"], "rules": []})
        groups[-1]["rules"].append(r)
    total = test_count(sorted({f for r in rules for f in r["tests"]["files"]}), base)       # each test file once, even when several rules share it
    return {"sources": SOURCES, "groups": groups, "version": version, "tests_total": total, "n_rules": len(rules),
            "n_back": sum(1 for r in rules if r["back"] is not None)}
