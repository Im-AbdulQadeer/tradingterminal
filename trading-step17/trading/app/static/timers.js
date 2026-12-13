/* Step 17: timer chips. Used by Home, Upcoming trades and the coin page, in the owner's terminal and in the public viewer view (same pages).
   Two small chips per trade row:
     Entry   counts down the entry window of a signal (the last moment to enter), or says how long a trade has been open.
     Close   counts down to the EXPECTED close: the middle of the predicted trade length, counted from the open.
   Everything is a prediction from the predicted trade length (an estimate from similar past trades), not a promise. This file only DRAWS what
   the server sends in the `timers` field (see app/timers.py): it never sends anything back and never touches a trade.
   The pages set Timers.off to (server time - local time) so the countdown follows the server clock like every other countdown here. */
(function () {
  'use strict';
  var CSS = '.tchips{display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-width:0}' +
    '.tchip{display:inline-flex;align-items:baseline;gap:5px;max-width:100%;padding:3px 10px;border-radius:999px;font-size:12px;line-height:1.5;font-weight:700;' +
    'white-space:nowrap;font-variant-numeric:tabular-nums;color:var(--accent);background:color-mix(in srgb,currentColor 12%,transparent);' +
    'border:1px solid color-mix(in srgb,currentColor 26%,transparent)}' +
    '.tchip b{font-size:10.5px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;opacity:.75}' +
    '.tchip i{font-style:normal}' +
    '.tchip.t-since,.tchip.t-static,.tchip.t-off{color:var(--dim)}' +
    '.tchip.t-close{color:var(--ink)}' +
    '.tchip.t-late{color:var(--warn)}' +
    '.p-home .tchips{grid-column:1/-1;margin-top:8px}' +
    '.sigbar .tchips{margin-top:6px}.p-upcoming article .tchips{margin:2px 0}';
  var style = document.createElement('style');
  style.textContent = CSS;
  document.head.appendChild(style);

  var T = { off: 0 };

  function pad(n) { return (n < 10 ? '0' : '') + n; }
  /* 04:09, 1:02:09, 2d 03h (counting down rounds up, counting up rounds down) */
  function clock(ms, up) {
    var s = Math.max(0, up ? Math.floor(ms / 1000) : Math.ceil(ms / 1000)), d = Math.floor(s / 86400);
    if (d > 0) return d + 'd ' + pad(Math.floor((s % 86400) / 3600)) + 'h';
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return (h > 0 ? h + ':' + pad(m) : pad(m)) + ':' + pad(s % 60);
  }
  T.clock = clock;
  var NOTE = ' This is a prediction from the predicted trade length, not a promise.';

  function mk(cls, kind, at, lim, title) {
    var c = document.createElement('span');
    c.className = 'tchip ' + cls;
    c.dataset.k = kind;
    if (at != null) c.dataset.at = at;
    if (lim != null) c.dataset.lim = lim;
    c.title = title;
    var b = document.createElement('b'), i = document.createElement('i');
    c.append(b, i);
    return c;
  }

  /* put the right words in one chip for the current time */
  function paintChip(c, now) {
    var k = c.dataset.k, at = c.dataset.at === undefined ? null : +c.dataset.at, lim = c.dataset.lim === undefined ? null : +c.dataset.lim;
    var b = c.firstChild, i = c.lastChild, cls = c.className.replace(/ ?t-(late|off)\b/g, ''), label = '', val = '';
    if (k === 'entry') {
      var left = at - now;
      if (left > 0) { label = 'Entry'; val = clock(left) + ' left'; } else { label = 'Entry'; val = 'window over'; cls += ' t-off'; }
    } else if (k === 'since') {
      label = 'Opened'; val = clock(now - at, true) + ' ago';
    } else if (k === 'close') {
      var rest = at - now;
      if (rest > 0) { label = 'Close in'; val = '~' + clock(rest); }
      else if (lim != null && lim > now) { label = 'Close due'; val = 'limit ' + clock(lim - now); cls += ' t-late'; }
      else if (lim != null) { label = 'Time limit'; val = 'reached'; cls += ' t-late'; }
      else { label = 'Close due'; val = 'any moment'; cls += ' t-late'; }
    } else return;
    if (b.textContent !== label) b.textContent = label;
    if (i.textContent !== val) i.textContent = val;
    if (c.className !== cls) c.className = cls;
  }

  /* the chips of one `timers` object (from the server), or null when there is nothing to show */
  T.chips = function (t) {
    if (!t || typeof t !== 'object') return null;
    var box = document.createElement('div'), now = Date.now() + T.off, close;
    box.className = 'tchips';
    if (t.state === 'forming') {
      box.append(staticChip('Entry', 'when it triggers', 'A forming setup has not triggered yet, so there is no entry time yet.'));
      box.append(t.len_text ? staticChip('Length', t.len_text, 'Expected trade length once it triggers (estimate from similar past trades).' + NOTE)
                            : staticChip('Close', 'no estimate yet', 'There is no estimate of the trade length yet.'));
      return box;
    }
    if (t.state === 'entry' && t.entry_at != null) {
      box.append(mk('t-entry', 'entry', t.entry_at, null, 'Time left to enter this trade. When it reaches zero the signal is over and you should not enter.'));
    } else if (t.state === 'open' && t.opened != null) {
      box.append(mk('t-since', 'since', t.opened, null, 'How long this trade has been open.'));
    }
    if (t.close_at != null) {
      close = mk('t-close', 'close', t.close_at, t.limit_at, 'Expected close: the middle of the predicted trade length' + (t.len_text ? ' (similar trades last ' + t.len_text + ')' : '') + '.' + NOTE +
        (t.limit_at ? ' The trade is closed at the latest when its time limit is reached.' : ''));
      box.append(close);
    } else {
      box.append(staticChip('Close', 'no estimate', 'There is no estimate of the trade length for this trade.'));
    }
    for (var n = 0; n < box.children.length; n++) if (box.children[n].dataset.k) paintChip(box.children[n], now);
    return box;
  };

  function staticChip(label, val, title) {
    var c = mk('t-static', 'static', null, null, title);
    c.firstChild.textContent = label;
    c.lastChild.textContent = val;
    return c;
  }

  /* keep the chips of one place (a card, a row) up to date; rebuilt only when the numbers from the server change */
  T.fill = function (holder, t) {
    var key = t ? [t.state, t.entry_at, t.opened, t.close_at, t.limit_at, t.len_text].join('|') : '';
    if (holder._tk === key) return;
    holder._tk = key;
    var box = T.chips(t);
    if (!box) { holder.replaceChildren(); holder.hidden = true; return; }
    holder.replaceChildren.apply(holder, Array.prototype.slice.call(box.childNodes));
    holder.hidden = false;
  };

  T.tick = function () {
    if (document.hidden) return;
    var now = Date.now() + T.off, all = document.querySelectorAll('.tchip[data-k]');
    for (var n = 0; n < all.length; n++) paintChip(all[n], now);
  };
  setInterval(T.tick, 500);

  window.Timers = T;
})();
