/* Paper Terminal: notifications in the open page and web app helpers (step 9). The server adds this script to every page.
   - registers the service worker (this is what makes the app installable and lets push messages arrive when the app is closed)
   - adds a "Notifications" link with an unread count to the menu
   - while a page is open: asks the server every 2 seconds for new notifications, shows a popup and plays a short sound
   - exposes window.PTN for the Notifications page (turn push on / off for this device, install the app)
   Nothing here trades or changes any setting by itself. */
(function () {
  'use strict';
  var LS = window.localStorage;
  function get(k, d) { try { var v = LS.getItem(k); return v === null ? d : v; } catch (e) { return d; } }
  function put(k, v) { try { LS.setItem(k, v); } catch (e) { /* private mode: fine */ } }

  /* ---------- service worker and install ---------- */
  var PTN = window.PTN = { installEvent: null };
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () { /* HTTP or blocked: the pages still work */ });
  }
  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    PTN.installEvent = e;
    window.dispatchEvent(new Event('ptn:install'));
  });
  window.addEventListener('appinstalled', function () { PTN.installEvent = null; window.dispatchEvent(new Event('ptn:install')); });

  PTN.isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  PTN.standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone === true;
  PTN.pushSupported = function () { return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window; };

  function keyBytes(text) {
    var pad = '='.repeat((4 - (text.length % 4)) % 4);
    var raw = atob((text + pad).replace(/-/g, '+').replace(/_/g, '/'));
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }
  function sameBytes(a, b) {
    if (!a || a.byteLength !== b.length) return false;
    var x = new Uint8Array(a);
    for (var i = 0; i < b.length; i++) if (x[i] !== b[i]) return false;
    return true;
  }
  function post(url, body) {
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('Error ' + r.status)); return j; }); });
  }
  PTN.post = post;

  PTN.currentSubscription = function () {
    if (!PTN.pushSupported()) return Promise.resolve(null);
    return navigator.serviceWorker.ready.then(function (reg) { return reg.pushManager.getSubscription(); });
  };

  PTN.enablePush = function () {
    if (!PTN.pushSupported()) {
      return Promise.reject(new Error(PTN.isIOS && !PTN.standalone
        ? 'On iPhone, first tap Share, then "Add to Home Screen", then open the app from the home screen and try again.'
        : 'This browser cannot receive push messages.'));
    }
    return Notification.requestPermission().then(function (perm) {
      if (perm !== 'granted') throw new Error('Permission was not given. Allow notifications for this site in the browser settings, then try again.');
      return Promise.all([navigator.serviceWorker.ready, fetch('/api/notifications?limit=1').then(function (r) { return r.json(); })]);
    }).then(function (both) {
      var reg = both[0], info = both[1];
      if (!info.key) throw new Error('The server has no push key. Run: bash update.sh');
      var want = keyBytes(info.key);
      return reg.pushManager.getSubscription().then(function (old) {
        if (old && !sameBytes(old.options && old.options.applicationServerKey, want)) return old.unsubscribe().then(function () { return null; });
        return old;
      }).then(function (sub) {
        return sub || reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: want });
      });
    }).then(function (sub) { return post('/api/push/subscribe', { subscription: sub.toJSON() }); });
  };

  PTN.disablePush = function () {
    return PTN.currentSubscription().then(function (sub) {
      if (!sub) return { ok: true };
      var endpoint = sub.endpoint;
      return sub.unsubscribe().then(function () { return post('/api/push/unsubscribe', { endpoint: endpoint }); });
    });
  };

  /* ---------- menu link and unread count ---------- */
  var badge = null;
  function addLink() {
    var nav = document.querySelector('nav');
    if (!nav || document.getElementById('ptn-link')) return;
    var a = document.createElement('a');
    a.id = 'ptn-link';
    a.href = '/notifications';
    a.textContent = 'Notifications';
    badge = document.createElement('span');
    badge.style.cssText = 'display:none;margin-left:5px;background:#bd2f26;color:#fff;border-radius:9px;padding:0 6px;font-size:12px;font-weight:600';
    a.appendChild(badge);
    nav.appendChild(a);
  }
  function showUnread(last) {
    var n = Math.max(0, last - parseInt(get('nt_seen', '0'), 10));
    if (!badge) return;
    badge.textContent = n > 99 ? '99+' : String(n);
    badge.style.display = n ? 'inline' : 'none';
  }
  PTN.markSeen = function (last) { put('nt_seen', String(last)); showUnread(last); };

  /* ---------- popup and sound ---------- */
  var box = null, ctx = null;
  PTN.soundOn = function () { return get('nt_sound', '1') !== '0'; };
  PTN.setSound = function (on) { put('nt_sound', on ? '1' : '0'); };
  function unlock() {
    try {
      if (!ctx) { var AC = window.AudioContext || window.webkitAudioContext; if (AC) ctx = new AC(); }
      if (ctx && ctx.state === 'suspended') ctx.resume();
    } catch (e) { /* no sound on this device */ }
  }
  ['pointerdown', 'keydown', 'touchstart'].forEach(function (ev) { window.addEventListener(ev, unlock, { passive: true }); });

  var TUNES = {
    signal: [[660, 0.12], [880, 0.18]], entry_ending: [[880, 0.08], [880, 0.08], [880, 0.08]], trade_opened: [[587, 0.12], [740, 0.12]],
    close_alert: [[880, 0.15], [660, 0.15], [880, 0.15]], take_profit: [[523, 0.1], [659, 0.1], [784, 0.2]], stop_loss: [[330, 0.2], [247, 0.3]],
    report: [[600, 0.15]], connection: [[300, 0.25], [300, 0.25]], test: [[660, 0.1], [880, 0.1], [1100, 0.2]]
  };
  PTN.beep = function (type) {
    if (!ctx || ctx.state !== 'running') return;
    var t = ctx.currentTime;
    (TUNES[type] || TUNES.report).forEach(function (n) {
      var o = ctx.createOscillator(), g = ctx.createGain();
      o.type = 'sine'; o.frequency.value = n[0];
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.25, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + n[1]);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + n[1] + 0.02);
      t += n[1] + 0.05;
    });
  };

  var COLOR = { signal: 'var(--accent,#84a9ff)', entry_ending: 'var(--warn,#f0c060)', close_alert: 'var(--warn,#f0c060)', take_profit: 'var(--up,#50c990)',
                stop_loss: 'var(--down,#ff8077)', connection: 'var(--down,#ff8077)' };
  function clock(ms) {
    return new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Karachi', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(ms));
  }
  PTN.clock = clock;
  function toast(n) {
    if (!box) {
      box = document.createElement('div');
      box.setAttribute('aria-live', 'polite');
      box.style.cssText = 'position:fixed;z-index:99999;top:10px;right:10px;width:min(360px,calc(100vw - 20px));display:grid;gap:8px;pointer-events:none';
      document.body.appendChild(box);
    }
    while (box.children.length >= 3) box.removeChild(box.firstChild);
    var d = document.createElement('div');
    d.style.cssText = 'pointer-events:auto;cursor:pointer;background:var(--card,#1a2534);color:var(--ink,#e8eef6);border-radius:10px;padding:10px 12px;'
      + 'box-shadow:0 4px 18px rgba(0,0,0,.35);border-left:5px solid ' + (COLOR[n.type] || 'var(--accent,#84a9ff)') + ';font:15px system-ui,sans-serif;display:grid;gap:3px';
    var h = document.createElement('b'); h.textContent = n.title;
    var p = document.createElement('span'); p.textContent = n.body; p.style.cssText = 'font-size:14px;color:var(--dim,#9aa8ba)';
    var s = document.createElement('small'); s.textContent = clock(n.t) + ' Pakistan time'; s.style.color = 'var(--dim,#9aa8ba)';
    var x = document.createElement('button');
    x.textContent = '\u00d7'; x.setAttribute('aria-label', 'Close');
    x.style.cssText = 'position:absolute;top:2px;right:6px;background:none;border:0;color:inherit;font-size:22px;cursor:pointer;padding:2px 6px';
    d.style.position = 'relative';
    d.appendChild(h); d.appendChild(p); d.appendChild(s); d.appendChild(x);
    x.onclick = function (e) { e.stopPropagation(); if (d.parentNode) d.parentNode.removeChild(d); };
    d.onclick = function () { if (n.url && n.url !== location.pathname) location.href = n.url; else if (d.parentNode) d.parentNode.removeChild(d); };
    box.appendChild(d);
    setTimeout(function () { if (d.parentNode) d.parentNode.removeChild(d); }, n.type === 'signal' || n.type === 'close_alert' ? 15000 : 8000);
  }

  /* ---------- polling ---------- */
  var busy = false;
  function poll() {
    if (busy || document.visibilityState !== 'visible') return;
    busy = true;
    var cursor = get('nt_last', null);
    fetch('/api/notifications/poll?since=' + (cursor === null ? 0 : cursor), { cache: 'no-store' })
      .then(function (r) { if (r.status === 401) { location.href = '/login'; throw new Error('login'); } return r.json(); })
      .then(function (j) {
        showUnread(j.last_id);
        if (cursor === null) { put('nt_last', String(j.last_id)); return; }        // first visit: older ones are not announced
        if (!j.items.length) return;
        put('nt_last', String(j.items[j.items.length - 1].id));
        var fresh = j.items.filter(function (n) { return j.now - n.t < 120000; });    // an old message is in the list, not a popup
        fresh.forEach(toast);
        if (fresh.length && PTN.soundOn()) PTN.beep(fresh[fresh.length - 1].type);
        window.dispatchEvent(new CustomEvent('ptn:items', { detail: j }));
      })
      .catch(function () { /* offline or restarting: try again in 2 seconds */ })
      .then(function () { busy = false; });
  }

  function start() {
    addLink();
    poll();
    setInterval(poll, 2000);
    document.addEventListener('visibilitychange', poll);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
