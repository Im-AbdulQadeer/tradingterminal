"""Step 33: the page side of "our techniques stay ours". The pages in app/static are the owner's pages and stay exactly as they were. A viewer
(and the public About page) gets the same page with the parts that explain our techniques cut out here, before the page leaves the server:
strategy names and filters, the score breakdown, the entry reasons, the checklists, the mistake tags, the lessons, the profit-lock and
trailing-stop story, the Research, Knowledge and Learning links. The data behind them is not sent to a viewer either (see vshield.py).

Every change is a literal cut or replacement that must match exactly once. When an owner page is edited later and a change here no
longer matches, the viewer page raises an error instead of quietly showing something it should not; tests/test_step33.py applies every
change to every page, so such a mistake is found before the deploy. Pure Python: no network, no files except the page text it is given."""

class Stale(AssertionError):
    """A change no longer matches its page: the owner page was edited and this file was not."""

def sub(text, old, new, name=""):
    if text.count(old) != 1: raise Stale(f"{name}: expected one match of {old[:70]!r}, found {text.count(old)}")
    return text.replace(old, new, 1)

def cut(text, start, end, new="", name=""):
    """Replace everything from `start` to the end of `end` (both included) by `new`."""
    if text.count(start) != 1: raise Stale(f"{name}: expected one start {start[:70]!r}, found {text.count(start)}")
    i = text.index(start)
    j = text.find(end, i + len(start))
    if j < 0: raise Stale(f"{name}: end {end[:70]!r} not found after {start[:40]!r}")
    return text[:i] + new + text[j + len(end):]

def line(text, prefix, new="", name=""):
    """Remove (or replace) the one whole line that begins with `prefix`."""
    return cut(text, prefix, "\n", new, name)

# ---------------------------------------------------------------- the pages

def history(t):
    n = "history"
    t = cut(t, '<select id="kind"', "</select>", "", n)
    t = sub(t, 'const FIELDS=["coin","days","result","side","kind","reason","strategy"];', 'const FIELDS=["coin","days","result","side","reason"];', n)
    t = cut(t, '<select id="reason"', "</select>", '<select id="reason" aria-label="Closed by"><option value="">Any ending</option><option value="target">Take profit</option>'
                                                    '<option value="stop">Stop loss</option><option value="liquidation">Liquidated</option></select>', n)
    t = cut(t, '<select id="strategy"', "</select>", "", n)
    t = cut(t, '<div id="dwhy"></div>', '<div id="dmist"></div>', "", n)
    t = sub(t, ',["Average R",s.avg_r==null?"n/a":s.avg_r.toFixed(2),"",""]', "", n)
    t = sub(t, '"Risk","Fees","Profit lock","Net USDT","Net PKR","Result","Closed by","Mistake"];', '"Risk","Fees","Net USDT","Net PKR","Result","Closed by"];', n)
    t = sub(t, 'if(pro)head.push("Kind","Strategy","Score","ROE","R");', 'if(pro)head.push("Score","ROE");', n)
    t = sub(t, "i>=head.length-(pro?5:0)", "i>=head.length-(pro?2:0)", n)
    t = sub(t, 'if(h==="Closed by"||h==="Mistake")', 'if(h==="Closed by")', n)
    t = line(t, '      [r.partial?"Half sold "', "", n)
    t = sub(t, '[r.reason_text,"l"],[r.mistake||"-","l wrap dim"]];', '[r.reason_text,"l"]];', n)
    t = sub(t, 'if(pro)cells.push([r.kind||"n/a"],[r.strategy||"n/a"],[r.score==null?"n/a":r.score],[usd(r.roe,1)+"%",cls(r.roe)],[r.r==null?"n/a":r.r.toFixed(2),cls(r.r)]);',
            'if(pro)cells.push([r.score==null?"n/a":r.score],[usd(r.roe,1)+"%",cls(r.roe)]);', n)
    t = sub(t, "i>=cells.length-5", "i>=cells.length-2", n)
    t = sub(t, '["Result in risk units (R)",d.r==null?"n/a":d.r.toFixed(2)+" R",cls(d.r)],', "", n)
    t = cut(t, '  if(d.partial)rows.push(["Profit lock: half sold"', 'rows.push(["ATR then",num(d.atr)])}\n',
            '  if(pro&&d.score!=null)rows.push(["Score",d.score+" / 100"]);\n', n)
    t = cut(t, '  $("dwhy").replaceChildren(', 'tags.join(" "),"dim")]:[]));\n', "", n)
    t = sub(t, "closed ${snap.tf} candles", "closed candles", n)
    return t

def reports(t):
    n = "reports"
    t = cut(t, '  if(r.kind==="daily"&&(r.worst||[]).length)', 'where one applies.")));\n', "", n)
    t = cut(t, '  const ul=E("ul");', 'ul));\n', "", n)
    t = cut(t, '  o.push(sec("Strong and practice trades"', '  o.push(pr);\n', "", n)
    t = line(t, '    const s2=sec("Results by strategy"', "", n)
    t = line(t, '    const s4=sec("Mistake tags"', "", n)
    t = sub(t, "o.push(s2,s3,s4);", "o.push(s3);", n)
    return t

def coin(t):
    n = "coin"
    t = sub(t, '<script src="/static/overlays.js"></script>', '<script src="/static/overlays.js"></script>'
            "<script>(function(){var ok={trend:1,atr:1,hull:1,krsi:1,zones:1};for(var i=Overlays.KEYS.length-1;i>=0;i--)if(!ok[Overlays.KEYS[i].id])Overlays.KEYS.splice(i,1)})()</script>", n)
    t = cut(t, '  <section class="pro" id="breakdown">', '<div id="analysis"></div></section>\n', "", n)
    t = line(t, '  <section class="pat">', "", n)
    t = sub(t, "signal, countdown, plan, score, checklists, analysis, news.", "signal, countdown, plan, news.", n)
    t = sub(t, "the history of this coin by strategy (own classes", "the history of this coin (own classes", n)
    t = sub(t, '<h2 id="byStratTitle">History by strategy</h2>', '<h2 id="byStratTitle">Closed trades on this coin</h2>', n)
    t = line(t, "const WHY={", 'const WHY={stop:"Stop loss hit",target:"Take profit hit",liquidation:"Liquidated",closed:"Closed"};', n)
    t = line(t, '  fine.textContent="Everything is drawn', '  fine.textContent="Everything is drawn from closed candles only, so it does not move after it appears. Entry, stop and target are estimates, not advice and not a promise of profit.";', n)
    # the open trade and the past trades: no profit-lock story, no stop moves
    t = cut(t, '      ...(o.partial?[line("Profit lock"', "(${m.reason})`))));", "      );", n)
    t = cut(t, '      ...(t.partial?[line("Profit lock"', ']:[]));return div;', "      );return div;", n)
    # the trade plan: no expected length, no time limit, no Kelly / checklists, no strategy line, no reasons
    t = sub(t, 'line("Expected trade length",x.expected_text),line("Longest time in trade",x.max_hold_text),', "", n)
    t = cut(t, "    if(g){\n      const kf=g.kelly&&g.kelly.f;", "\n    }\n", "\n", n)
    t = line(t, '    if(pro)list.push(line("Strategy"', "", n)
    t = line(t, '    list.push(E("small",x.reason));', "", n)
    t = sub(t, "`Time over. Do not enter. (${x.end_reason}: ${x.end_detail})`", '"Time over. Do not enter."', n)
    t = sub(t, 'line("Setup forming",f.name),line("Still needed",f.need),', 'line("Setup forming","Not confirmed yet"),', n)
    t = sub(t, "`${f.name} is forming${pro?` (score ${f.score})`:\"\"}. Still needed: ${f.need}.`", "`A setup is forming (score ${f.score}). Not confirmed yet.`", n)
    t = line(t, '  if(d.safety){add("NO TRADE"', "", n)
    t = sub(t, 'const strong=g.kind==="STRONG";', 'const strong=g.word==="BUY"||g.word==="SELL";', n)
    t = sub(t, 'add(strong?wordOf(g):"WAIT"+(g.kind==="PRACTICE"?" (practice trade)":""),', 'add(strong?wordOf(g):"WAIT",', n)
    t = sub(t, '(g.fast?"FAST signal: paper traded and logged only. ":"")+(pro?`Score ${g.score} of 100. `:"")+(d.win_chance!=null?`Win chance (estimate): ${d.win_chance}%. `:"")+g.reason,',
            '(g.score!=null?`Score ${g.score} of 100. `:""),', n)
    t = sub(t, "`Reason: ${e.end_reason}. ${e.end_detail}`", '""', n)
    # the research and score boxes are gone, so their drawing code is too
    t = cut(t, "function renderBreakdown(d){", "\nfunction renderResearch(d){", "function renderTradeExtra(d){", n)
    t = sub(t, "renderBreakdown(sd);renderResearch(sd);", "renderTradeExtra(sd);", n)
    t = sub(t, "the closed trades of this coin grouped by strategy (trades", "the closed trades of this coin (trades", n)
    t = line(t, '  rows($("analysis")', "", n)
    t = line(t, "  const pats=d.patterns.length", "", n)
    t = line(t, '  rows($("patterns"),pats);', "", n)
    t = sub(t, '+(t.max_hold_ms?`, longest ${dur(t.max_hold_ms/1000)}`:"")+(t.kind?` · ${t.kind.toLowerCase()} trade ${t.strategy||""}`:"")', "", n)
    # the box of the closed trades of this coin: one total, no split by strategy
    t = cut(t, "  const rows=j.strategies.map(", '"All strategies together",j.total.trades+" trades"));\n',
            '  const rows=[histBlock(j.total,"All closed trades",j.total.trades+(j.total.trades===1?" trade":" trades"))];\n', n)
    t = sub(t, "`History by strategy on ${NAME} (Account ${j.account})`", "`Closed trades on ${NAME} (Account ${j.account})`", n)
    t = sub(t, "History by strategy is not available right now.", "Closed trades are not available right now.", n)
    return t

def upcoming(t):
    n = "upcoming"
    t = sub(t, "and practice trades that are open for entry.", "and signals that are open for entry.", n)
    t = line(t, '  if(!live&&x.need){', "", n)
    t = sub(t, "last.signals||last.practice||[]", "last.signals||[]", n)
    t = sub(t, 'acc==="B"?(x.strategy==="S10"||x.score>=85?2:1):10', 'x.margin&&x.margin[acc]!=null?x.margin[acc]:(acc==="B"?1:10)', n)
    return t

def about(t):
    """The About page for viewers and for visitors who are not logged in: what the terminal is, never how it decides."""
    n = "about"
    t = sub(t, "tested strategies and honest numbers", "tested trade plans and honest numbers", n)
    t = sub(t, "<li>Practice trades with wins and losses both kept, plus history and reports.</li>", "<li>Paper trades with wins and losses both kept, plus history and reports.</li>", n)
    t = cut(t, "<section><h3>How it works</h3>", "</section>",
            "<section><h3>How it works</h3><ul><li>The terminal reads live market data, shows clear trade plans, then follows each trade with virtual money and records the result.</li></ul></section>", n)
    t = cut(t, "<section><h3>Which coins are included</h3>", "</section>",
            "<section><h3>Which coins are included</h3><ul><li>Liquid USDT perpetuals with enough volume and price history.</li>"
            "<li>Home marks the other coins Not eligible. They never get a signal or a trade.</li></ul></section>", n)
    t = cut(t, "<section><h3>How We Test Strategies</h3>", "</section>", "<section><h3>Honest numbers</h3><ul><li>Every result is a real paper trade with fees. No fake results.</li></ul></section>", n)
    return t

PAGES = {"history": history, "reports": reports, "coin": coin, "upcoming": upcoming, "about": about}

def viewer(name, text):
    """The page `name` as a viewer or a visitor gets it."""
    fn = PAGES.get(name)
    return fn(text) if fn else text
