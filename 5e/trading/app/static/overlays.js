/* Chart overlays (brief 13.3, step 5E). Draws what /api/overlays sends: lines, boxes and arrows on the Lightweight Chart.
   Nothing is calculated or made up here: every price and time comes from the server, which got them from the detectors of
   steps 5A to 5D, on closed candles only. This file only decides how it looks. */
(function (root) {
"use strict";

/* The filters of the "Indicators" menu: id, name, and one plain sentence for a beginner. */
const KEYS = [
  {id: "trend", name: "Trend Levels", on: true, info: "A line under the price in an uptrend (green) and over it in a downtrend (red). When price closes through it, the trend may be turning."},
  {id: "atr", name: "ATR Bands", on: false, info: "A channel around the price that shows how much it normally moves. Price outside the channel is stretched."},
  {id: "hull", name: "Hull line", on: false, info: "A fast, smooth average. Green while it rises, red while it falls."},
  {id: "krsi", name: "Kernel RSI", on: false, info: "A strength meter in its own strip below the chart. Above 70 the rise is stretched, below 30 the fall is stretched."},
  {id: "zones", name: "Zones and key levels", on: true, info: "Price areas where the price turned before: support below the price, resistance above. Dotted lines are yesterday and last week highs and lows, big swings and round numbers."},
  {id: "fvg", name: "Fair Value Gaps (FVG)", on: true, info: "Gaps left by a very fast move that price often comes back to fill. Only gaps that are still open are drawn."},
  {id: "ob", name: "Order blocks and breakers", on: false, info: "The last opposite candle before a strong move. A failed one that price then respects from the other side is a breaker."},
  {id: "sweep", name: "Liquidity sweeps", on: false, info: "Price pokes past an old high or low and closes back inside. Often a trap before a move the other way."},
  {id: "uni", name: "Unicorn and golden zone", on: false, info: "The rare Unicorn setup (breaker and gap overlap) with its entry, stop and target, and the 0.5 to 0.618 pullback area of the latest strong move."},
  {id: "struct", name: "Market structure", on: false, info: "HH, HL, LH, LL are higher or lower highs and lows. BOS means the trend goes on, CHoCH is the first sign it may turn."},
  {id: "candle", name: "Candle patterns on a zone", on: true, info: "Arrows on candles whose shape (hammer, engulfing and so on) appears right at a zone and fits the direction. Point at a candle to see its name."},
  {id: "candle2", name: "More candle patterns", on: false, info: "Other direction-giving candle shapes that fit the trend before them but are not on a zone. Many more arrows."},
  {id: "shape", name: "Chart patterns", on: true, info: "Double bottom, head and shoulders, flags, triangles and more. The newest five are drawn with their lines, the newest three also with the planned entry, stop and target (estimate). Older ones are small squares: point at one to read its name."},
  {id: "break", name: "Breakouts and retests", on: false, info: "A strong close beyond a zone, and the later return to test it. Only breakouts with strong volume are marked."},
];

const LEVELS = {prev_day_high: "Yesterday high", prev_day_low: "Yesterday low", prev_week_high: "Last week high", prev_week_low: "Last week low",
                major_high: "Major swing high", major_low: "Major swing low", round_below: "Round number", round_above: "Round number"};
const BLUE = "#2e86de", ORANGE = "#e08a1e", PURPLE = "#8e54e9", PINK = "#d63384", GOLD = "#e0a800";

/* Position of time t on the chart as a (fractional) candle number. Times between candles are placed between them; times
   before the first or after the last candle continue at the normal candle width. */
function find(bars, size, t) {
  const last = bars.length - 1;
  if (last < 0) return null;
  if (t <= bars[0][0]) return (t - bars[0][0]) / size;
  if (t >= bars[last][0]) return last + (t - bars[last][0]) / size;
  let lo = 0, hi = last;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (bars[m][0] <= t) lo = m; else hi = m; }
  if (bars[lo][0] === t) return lo;
  return lo + (t - bars[lo][0]) / (bars[hi][0] - bars[lo][0]);
}

function has(bars, t) {              // is there a candle that opens exactly at t?
  let lo = 0, hi = bars.length - 1;
  while (lo <= hi) { const m = (lo + hi) >> 1, v = bars[m][0]; if (v === t) return true; if (v < t) lo = m + 1; else hi = m - 1; }
  return false;
}

/* CSS colour as #rrggbb, so an alpha pair can be added ("#fff" + "dd" would be invalid). */
function hex6(c) {
  c = String(c || "").trim();
  const m = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/i.exec(c);
  return m ? "#" + m[1] + m[1] + m[2] + m[2] + m[3] + m[3] : c;
}

const arrow = d => d === "bull" || d === "up" ? "▲" : "▼";

/* Everything to draw for the chosen filters: {items (boxes, lines, dots, texts), marks (arrows on candles), notes (text per candle time)}.
   Pure function (no chart needed), so it can be tested on its own. c = colours, size = candle length in ms. */
function layout(data, sel, c, size) {
  const items = [], marks = [], notes = new Map();
  if (!data || !data.ok) return {items, marks, notes};
  const on = id => sel.has(id), side = d => d === "bull" || d === "up" ? c.up : c.down;
  const note = (t, s) => { if (!notes.has(t)) notes.set(t, []); notes.get(t).push(s); };
  const box = o => items.push(Object.assign({k: "box"}, o));
  const seg = o => items.push(Object.assign({k: "seg", w: 1, dash: []}, o));
  const dot = o => items.push(Object.assign({k: "dot"}, o));
  const txt = o => items.push(Object.assign({k: "txt", dy: 0}, o));
  const mark = (t, d, shape, color, text) => marks.push({t, position: d === "bull" ? "belowBar" : "aboveBar", shape, color, text: text || ""});
  const plan = (t, entry, stop, target, label, color) => {          // entry, stop and target as short lines to the right of the signal
    const t1 = t + 12 * size;
    if (entry != null) seg({t0: t, p0: entry, t1, p1: entry, color: c.accent, w: 1.5, label: "Entry", lc: color});
    if (stop != null) seg({t0: t, p0: stop, t1, p1: stop, color: c.down, w: 1.5, dash: [5, 3], label: "Stop", lc: c.down});
    if (target != null) seg({t0: t, p0: target, t1, p1: target, color: c.up, w: 1.5, dash: [5, 3], label: label || "Target", lc: c.up});
  };

  if (on("zones")) {
    for (const z of data.zones) {
      const s = z.side === "support", r = z.side === "resistance", col = s ? c.up : r ? c.down : c.dim;
      box({t0: z.t0, t1: null, lo: z.low, hi: z.high, fill: col + "26", line: col + "99", label: `${s ? "Support" : r ? "Resistance" : "Zone"} ×${z.touches}`, lc: col});
    }
    for (const q of data.levels) seg({t0: q.t, p0: q.price, t1: null, color: c.dim, dash: [2, 4], label: LEVELS[q.kind] || q.kind.replace(/_/g, " "), lc: c.dim});
  }
  if (on("fvg")) for (const g of data.gaps) {
    const col = g.dir === "bull" ? BLUE : ORANGE;
    box({t0: g.t0, t1: null, lo: g.low, hi: g.high, fill: col + "30", line: col + "aa", label: `FVG ${arrow(g.dir)}${g.state === "touched" ? " tested" : ""}`, lc: col});
    note(g.t, `Fair Value Gap ${arrow(g.dir)} formed here`);
  }
  if (on("ob")) {
    for (const b of data.blocks) {
      box({t0: b.t0, t1: null, lo: b.low, hi: b.high, fill: PURPLE + "30", line: PURPLE + "aa", label: `Order block ${arrow(b.dir)}`, lc: PURPLE});
      note(b.t0, `Order block ${arrow(b.dir)}`);
    }
    for (const b of data.breakers) {
      box({t0: b.t0, t1: null, lo: b.low, hi: b.high, fill: PINK + "30", line: PINK + "aa", label: `Breaker ${arrow(b.dir)}`, lc: PINK});
      note(b.t, `Breaker ${arrow(b.dir)} confirmed`);
    }
  }
  if (on("sweep")) for (const s of data.sweeps) {
    const col = side(s.dir);
    seg({t0: s.t0, p0: s.level, t1: s.t, p1: s.level, color: col, dash: [4, 3]});
    txt({t: s.t, p: s.wick, text: `Sweep ${arrow(s.dir)}`, color: col, dy: s.dir === "bull" ? 13 : -5});
    note(s.t, `Liquidity sweep ${arrow(s.dir)}`);
  }
  if (on("uni")) {
    for (const u of data.unicorns) {
      const col = side(u.dir);
      box({t0: u.t0, t1: u.t, lo: u.low, hi: u.high, fill: GOLD + "22", line: GOLD + "88", label: "", lc: GOLD});
      box({t0: u.t0, t1: u.t, lo: u.zone_low, hi: u.zone_high, fill: GOLD + "55", line: GOLD, label: `Unicorn ${arrow(u.dir)}`, lc: GOLD});
      plan(u.t, u.entry, u.stop, u.target, `Target ${u.rr}R`, col);
      mark(u.t, u.dir, "square", GOLD, "Unicorn");
      note(u.t, `Unicorn ${arrow(u.dir)}: entry ${u.entry}, stop ${u.stop}, target ${u.target} (estimate)`);
    }
    const g = data.golden;
    if (g) {
      box({t0: g.t1, t1: null, lo: g.low, hi: g.high, fill: GOLD + "2a", line: GOLD + "bb", label: `Golden zone ${arrow(g.dir)}${g.in_zone ? " (price inside)" : ""}`, lc: GOLD});
      seg({t0: g.t0, p0: g.start, t1: g.t1, p1: g.end, color: GOLD, dash: [2, 3]});
    }
  }
  if (on("struct")) {
    for (const e of data.structure.events) {
      const col = side(e.dir);
      seg({t0: e.t0, p0: e.level, t1: e.t, p1: e.level, color: col, w: 1, label: `${e.type} ${arrow(e.dir)}`, lc: col, lpos: "mid"});
      note(e.t, `${e.type} ${arrow(e.dir)}: ${e.type === "BOS" ? "structure break, trend goes on" : "change of character, first sign of a turn"}`);
    }
    for (const s of data.structure.swings) if (s.label) txt({t: s.t, p: s.price, text: s.label, color: c.dim, dy: s.kind === "high" ? -5 : 13});
  }
  if (on("candle") || on("candle2")) {
    const key = data.candles.filter(p => p.loc === true), more = data.candles.filter(p => p.loc !== true && p.fits === true);
    for (const [flag, list, alpha] of [["candle", key, ""], ["candle2", more, "aa"]]) {
      if (!on(flag)) continue;
      list.forEach((p, i) => {
        const shown = i >= list.length - 3;                       // names only on the newest three, the rest on hover
        mark(p.t, p.dir, p.dir === "bull" ? "arrowUp" : "arrowDown", side(p.dir) + alpha, shown ? p.name.replace(/^(Bullish|Bearish) /, "").slice(0, 16) : "");
        note(p.t, `${p.name}${p.loc ? " on a zone" : ""}${p.vol ? ", volume " + p.vol.toFixed(1) + "x" : ""}`);
      });
    }
  }
  if (on("shape")) {
    data.shapes.forEach((s, i) => {
      const col = side(s.dir), fresh = i >= data.shapes.length - 5;          // lines and names for the newest five, the others are small squares (name on hover)
      if (fresh) for (const q of s.lines) seg({t0: q.a[0], p0: q.a[1], t1: q.b[0], p1: q.b[1], color: col, w: 1.5, dash: q.name === "neckline" ? [6, 3] : []});
      if (fresh) for (const q of s.points) dot({t: q.t, p: q.price, color: col});
      mark(s.t, s.dir, "square", col, fresh ? s.name : "");
      note(s.t, `Chart pattern: ${s.name} ${arrow(s.dir)}${s.rr != null ? ", reward/risk " + s.rr.toFixed(1) : ""}${s.vol_ok ? ", strong volume" : ""}`);
      if (i >= data.shapes.length - 3) plan(s.t, s.entry, s.stop, s.target, `Target ${s.rr == null ? "" : s.rr.toFixed(1) + "R"}`, col);
    });
    for (const p of data.poles) {                                  // a flagpole is drawn only when a flag or pennant follows it
      const owner = data.shapes.slice(-5).find(s => /flag|pennant/.test(s.key) && s.dir === p.dir && Math.abs(s.t0 - p.t1) <= 4 * size);
      if (owner) seg({t0: p.t0, p0: p.p0, t1: p.t1, p1: p.p1, color: side(p.dir) + "99", w: 4, label: "Pole", lc: side(p.dir), lpos: "start"});
    }
  }
  if (on("break")) {
    const strong = data.breakouts.filter(b => b.vol_ok);
    strong.forEach((b, i) => {
      mark(b.t, b.dir, "circle", side(b.dir), i >= strong.length - 6 ? `Break ${arrow(b.dir)}` : "");
      note(b.t, `Breakout ${arrow(b.dir)} with ${b.vol.toFixed(1)}x volume`);
    });
    data.retests.forEach((r, i) => {
      mark(r.t, r.dir, r.dir === "bull" ? "arrowUp" : "arrowDown", side(r.dir), i >= data.retests.length - 6 ? `Retest ${arrow(r.dir)}` : "");
      note(r.t, `Retest ${arrow(r.dir)} of a broken zone, rejection candle`);
      if (i >= data.retests.length - 2) plan(r.t, r.entry, r.stop, r.target, `Target ${r.rr == null ? "" : r.rr.toFixed(1) + "R"}`, side(r.dir));
    });
  }
  marks.sort((a, b) => a.t - b.t);
  return {items, marks, notes};
}

/* The drawing layer: one primitive on the candle series. Boxes are filled under the candles, lines and labels over them. */
class Layer {
  constructor(o) { this.o = o; this.items = []; this.chart = null; this.series = null; this.req = null;
    this.views = [{zOrder: () => "bottom", renderer: () => this.renderer(false)}, {zOrder: () => "top", renderer: () => this.renderer(true)}]; }
  attached(p) { this.chart = p.chart; this.series = p.series; this.req = p.requestUpdate; }
  detached() { this.chart = this.series = this.req = null; }
  paneViews() { return this.views; }
  updateAllViews() {}
  set(items) { this.items = items; if (this.req) this.req(); }
  renderer(top) { return {draw: target => target.useMediaCoordinateSpace(s => this.paint(s.context, s.mediaSize, top))}; }
  paint(ctx, size, top) {
    if (!this.chart || !this.items.length) return;
    const bars = this.o.getBars(), ms = this.o.size();
    if (!bars.length) return;
    const ts = this.chart.timeScale(), W = size.width, H = size.height, s = this.series;
    const x0 = ts.logicalToCoordinate(0), x1 = ts.logicalToCoordinate(1);
    if (x0 == null || x1 == null) return;
    const half = Math.abs(x1 - x0) / 2;
    const X = t => { const i = find(bars, ms, t); return i == null ? null : ts.logicalToCoordinate(i); };
    const Y = p => s.priceToCoordinate(p);
    const col = this.o.colors();
    ctx.save();
    ctx.beginPath(); ctx.rect(0, 0, W, H); ctx.clip();
    ctx.font = "11px 'IBM Plex Sans',system-ui,sans-serif";
    const placed = [];                                                // a label that would cover an earlier one is skipped (earlier = more important)
    const label = (text, x, y, color, align) => {
      const w = ctx.measureText(text).width, l = align === "right" ? x - w : align === "center" ? x - w / 2 : x, r = [l - 2, y - 11, l + w + 2, y + 3];
      for (const q of placed) if (r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1]) return;
      placed.push(r);
      ctx.textAlign = align; ctx.lineWidth = 3; ctx.strokeStyle = col.card + "dd"; ctx.strokeText(text, x, y);
      ctx.fillStyle = color; ctx.fillText(text, x, y);
    };
    for (const it of this.items) {
      if (it.k === "box") {
        let a = it.t0 == null ? 0 : X(it.t0), b = it.t1 == null ? W : X(it.t1);
        const ya = Y(it.hi), yb = Y(it.lo);
        if (a == null || b == null || ya == null || yb == null) continue;
        a = Math.max(a - half, 0); b = it.t1 == null ? W : b + half;
        if (b < 0 || a > W || b <= a) continue;
        const top_ = Math.min(ya, yb), h = Math.max(Math.abs(yb - ya), 1);
        if (!top) { ctx.fillStyle = it.fill; ctx.fillRect(a, top_, b - a, h); continue; }
        ctx.strokeStyle = it.line; ctx.lineWidth = 1; ctx.strokeRect(a + .5, top_ + .5, b - a - 1, h - 1);
        if (it.label) {
          const right = it.t1 == null;
          label(it.label, right ? W - 4 : a + 3, h >= 15 ? top_ + 12 : top_ - 3, it.lc, right ? "right" : "left");
        }
      } else if (!top) continue;
      else if (it.k === "seg") {
        const a = it.t0 == null ? 0 : X(it.t0), b = it.t1 == null ? W : X(it.t1), ya = Y(it.p0), yb = it.p1 == null ? ya : Y(it.p1);
        if (a == null || b == null || ya == null || yb == null || (a < 0 && b < 0) || (a > W && b > W)) continue;
        ctx.strokeStyle = it.color; ctx.lineWidth = it.w; ctx.setLineDash(it.dash); ctx.beginPath(); ctx.moveTo(a, ya); ctx.lineTo(b, yb); ctx.stroke(); ctx.setLineDash([]);
        if (it.label) {
          const at = it.lpos || "end", ly = (at === "mid" ? (ya + yb) / 2 : at === "start" ? ya : yb) - 4;
          const lx = at === "mid" ? (a + b) / 2 : at === "start" ? Math.max(a, 4) : it.t1 == null ? W - 4 : b;
          label(it.label, Math.min(Math.max(lx, 4), W - 4), ly, it.lc, at === "mid" ? "center" : at === "start" ? "left" : "right");
        }
      } else if (it.k === "dot") {
        const a = X(it.t), y = Y(it.p);
        if (a == null || y == null) continue;
        ctx.fillStyle = it.color; ctx.beginPath(); ctx.arc(a, y, 3, 0, 6.2832); ctx.fill();
      } else if (it.k === "txt") {
        const a = X(it.t), y = Y(it.p);
        if (a == null || y == null) continue;
        label(it.text, a, y + it.dy, it.color, "center");
      }
    }
    ctx.restore();
  }
}

/* Connects it all to the page's chart.
   o: {L (the library), chart, candles (the candle series), getBars (bars of the page), size (ms of one candle), ts (ms -> chart time),
       css (read a CSS colour), onMarks (receives the arrows as chart markers)} */
function create(o) {
  const layer = new Layer({getBars: o.getBars, size: o.size, colors: () => colors()});
  o.candles.attachPrimitive(layer);
  let data = null, on = false, sel = new Set(KEYS.filter(k => k.on).map(k => k.id)), notes = new Map(), counts = {items: 0, marks: 0};
  const S = {};                                                          // line series that exist now
  const colors = () => { const r = {}; for (const [k, v] of [["up", "--up"], ["down", "--down"], ["accent", "--accent"], ["dim", "--dim"], ["ink", "--ink"], ["card", "--card"]]) r[k] = hex6(o.css(v)); return r; };

  function drop(name) { if (S[name]) { for (const s of S[name]) o.chart.removeSeries(s); delete S[name]; } }
  function lines(name, wanted, make, fill) {                              // keep a group of line series in step with the choice
    if (!wanted) { drop(name); return; }
    if (!S[name]) S[name] = make();
    fill(S[name]);
  }
  function series() {
    const D = data && data.ok ? data.series : null, L = o.L, c = colors(), T = D ? D.t : [], t = i => o.ts(T[i]);
    const plain = (vals, keep) => { const r = []; for (let i = 0; i < T.length; i++) if (vals[i] != null) r.push(keep ? keep(i) : {time: t(i), value: vals[i]}); return r; };
    const add = (opts, pane) => o.chart.addSeries(L.LineSeries, Object.assign({priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, lineWidth: 1}, opts), pane);
    lines("atr", on && D && sel.has("atr"), () => [add({color: c.dim, lineStyle: 2}), add({color: c.dim}), add({color: c.dim, lineStyle: 2})], s => {
      s[0].setData(plain(D.atr_upper)); s[1].setData(plain(D.atr_mid)); s[2].setData(plain(D.atr_lower)); });
    lines("trend", on && D && sel.has("trend"), () => [add({color: c.up, lineWidth: 2}), add({color: c.down, lineWidth: 2})], s => {
      for (const [k, dir] of [[0, 1], [1, -1]]) s[k].setData(D.trend.map((v, i) => v != null && D.trend_dir[i] === dir ? {time: t(i), value: v} : {time: t(i)}));
      s[0].applyOptions({color: c.up}); s[1].applyOptions({color: c.down}); });
    lines("hull", on && D && sel.has("hull"), () => [add({color: c.accent, lineWidth: 2})], s => {
      s[0].setData(plain(D.hull, i => ({time: t(i), value: D.hull[i], color: D.hull_slope[i] != null && D.hull_slope[i] < 0 ? c.down : c.up}))); });
    lines("krsi", on && D && sel.has("krsi"), () => {
      const k = add({color: c.accent, lineWidth: 2, lastValueVisible: true, title: "Kernel RSI", priceFormat: {type: "price", precision: 1, minMove: 0.1},
                     autoscaleInfoProvider: () => ({priceRange: {minValue: 0, maxValue: 100}})}, 1);
      for (const [p, dash] of [[70, 2], [50, 3], [30, 2]]) k.createPriceLine({price: p, color: c.dim, lineWidth: 1, lineStyle: dash, axisLabelVisible: p !== 50, title: ""});
      try { o.chart.panes()[1].setStretchFactor(0.35); } catch (e) {}
      return [k];
    }, s => { s[0].setData(plain(D.kernel_rsi)); s[0].applyOptions({color: c.accent}); });
  }
  function render() {
    series();
    if (!on || !data || !data.ok) { layer.set([]); counts = {items: 0, marks: 0}; notes = new Map(); o.onMarks([]); return; }
    const r = layout(data, sel, colors(), o.size()), bars = o.getBars();
    layer.set(r.items); notes = r.notes; counts = {items: r.items.length, marks: r.marks.length};
    o.onMarks(r.marks.filter(m => has(bars, m.t)).map(m => ({time: o.ts(m.t), position: m.position, shape: m.shape, color: m.color, text: m.text})));
  }
  return {
    setOn(v) { on = !!v; render(); },
    setSelection(ids) { sel = new Set(ids); render(); },
    selection() { return [...sel]; },
    setData(d) { data = d; render(); },
    clear() { data = null; render(); },
    restyle() { render(); },
    note(t) { const n = notes.get(t); return n ? n.join(" · ") : ""; },
    counts() { return counts; },
    isOn() { return on; },
  };
}

const api = {KEYS, create, layout, find, has};
if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Overlays = api;
})(typeof window !== "undefined" ? window : globalThis);
