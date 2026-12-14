/* Step 23: ONE account for the whole terminal. The Account A / Account B choice is kept on this device (localStorage.acc) and every page reads it.
   This file is put in the head of every page by the server, so it runs before the page's own script.
   1. A link with ?acct=A or ?acct=B (a tapped notification) switches the terminal to that account first, then the page opens in it.
   2. The same choice is applied when another tab, or a page that was left open in the background, changes it: the page reloads in the new
      account, so two accounts never sit on one screen.
   3. Pages without their own A / B buttons (Trades, Performance, Notifications) show a small label "Showing Account A only" (any element with class acct-pill). */
(function () {
  'use strict';
  var KEY = 'acc';
  function read() { try { return localStorage.getItem(KEY) === 'B' ? 'B' : 'A'; } catch (e) { return 'A'; } }
  function write(a) { try { localStorage.setItem(KEY, a === 'B' ? 'B' : 'A'); } catch (e) {} }

  try {
    var u = new URL(location.href), want = u.searchParams.get('acct');
    if (want === 'A' || want === 'B') {
      write(want);
      u.searchParams.delete('acct');
      history.replaceState(null, '', u.pathname + u.search + u.hash);
    }
  } catch (e) {}

  var loaded = read();
  window.Acct = {
    get: read,
    set: function (a) { write(a); },
    /* a link into the terminal that opens in this account */
    link: function (path, a) { return path + (path.indexOf('?') < 0 ? '?' : '&') + 'acct=' + (a === 'B' ? 'B' : 'A'); }
  };

  function changed() { if (read() !== loaded) location.reload(); }
  /* the page's own A / B buttons (Home, History, Reports, coin pages) write the choice themselves: that is not a change made elsewhere */
  document.addEventListener('click', function (e) { if (e.target && e.target.closest && e.target.closest('#A,#B')) loaded = read(); });
  window.addEventListener('storage', function (e) { if (e.key === KEY || e.key === null) changed(); });
  window.addEventListener('pageshow', function (e) { if (e.persisted) changed(); });
  document.addEventListener('visibilitychange', function () { if (!document.hidden) changed(); });

  var css = document.createElement('style');
  css.textContent = '.acct-pill{display:inline-flex;align-items:center;gap:8px;margin:4px 0;padding:3px 12px;border-radius:999px;font-size:12.5px;font-weight:800;letter-spacing:.02em;'
    + 'color:var(--accent);background:color-mix(in srgb,var(--accent) 12%,transparent);border:1px solid color-mix(in srgb,var(--accent) 32%,transparent);width:fit-content}'
    + '.acct-pill a{color:var(--dim);font-weight:600;text-decoration:underline}';
  (document.head || document.documentElement).appendChild(css);

  function pills() {
    var list = document.querySelectorAll('.acct-pill'), a = read();
    for (var i = 0; i < list.length; i++) {
      list[i].textContent = '';
      var t = document.createElement('span');
      t.textContent = 'Showing Account ' + a + ' only';
      list[i].appendChild(t);
      var l = document.createElement('a');
      l.href = '/';
      l.textContent = 'change on Home';
      list[i].appendChild(l);
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', pills); else pills();
})();
