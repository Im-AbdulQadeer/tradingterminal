/* Step 18: notifications for viewer accounts. Loaded on every page a viewer opens (after viewer.js), instead of the owner's notify.js.
   What it does:
     * registers the service worker, so a push message can reach this phone in the background (Android: browser on in the background, internet on);
     * turns push on / off for this device (used by the viewer's Notifications page);
     * shows the pop-up (and the sound, if switched on) for a new notification while a page is open, and an unread number on the menu link;
     * if this device was turned on before and the viewer logged in again, it quietly ties the device to the new login.
   What it never does: no install prompt (viewer.js blocks it), no test message, no password change. The server decides what a viewer
   receives (only its own accounts, only the kinds it switched on); this file only draws what the server sends. */
(function () {
  'use strict';
  var LS = window.localStorage;
  function get(k, d) { try { var v = LS.getItem(k); return v === null ? d : v; } catch (e) { return d; } }
  function put(k, v) { try { LS.setItem(k, v); } catch (e) {} }
  function drop(k) { try { LS.removeItem(k); } catch (e) {} }

  var VN = window.VN = {};
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {});

  VN.isIOS = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  VN.standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone === true;
  VN.pushSupported = function () { return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window; };

  function keyBytes(text) {
    var pad = '='.repeat((4 - (text.length % 4)) % 4), raw = atob((text + pad).replace(/-/g, '+').replace(/_/g, '/')), out = new Uint8Array(raw.length);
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
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('Error ' + r.status)); return j; });
    });
  }
  VN.post = post;

  VN.currentSubscription = function () {
    if (!VN.pushSupported()) return Promise.resolve(null);
    return navigator.serviceWorker.ready.then(function (reg) { return reg.pushManager.getSubscription(); });
  };

  VN.deviceOn = function (viewerId) { return get('vn_on', '') === String(viewerId); };     // this browser was turned on by this viewer

  /* ask for permission, subscribe this browser, tell the server (it ties the device to this login) */
  VN.enablePush = function (viewerId) {
    if (!VN.pushSupported()) {
      return Promise.reject(new Error(VN.isIOS && !VN.standalone
        ? 'On iPhone, push messages only work from an app added to the Home Screen (iOS 16.4 or newer). Android phones work from the browser.'
        : 'This browser cannot receive push messages.'));
    }
    return Notification.requestPermission().then(function (perm) {
      if (perm !== 'granted') throw new Error('Permission was not given. Allow notifications for this site in the browser settings, then try again.');
      return Promise.all([navigator.serviceWorker.ready, fetch('/api/notifications?limit=1', { cache: 'no-store' }).then(function (r) { return r.json(); })]);
    }).then(function (both) {
      var reg = both[0], info = both[1];
      if (!info.key) throw new Error('The server has no push key yet. Ask the owner.');
      var want = keyBytes(info.key);
      viewerId = info.viewer;
      return reg.pushManager.getSubscription().then(function (old) {
        if (old && !sameBytes(old.options && old.options.applicationServerKey, want)) return old.unsubscribe().then(function () { return null; });
        return old;
      }).then(function (sub) { return sub || reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: want }); });
    }).then(function (sub) {
      return post('/api/push/subscribe', { subscription: sub.toJSON() }).then(function (r) { put('vn_on', String(viewerId)); return r; });
    });
  };

  VN.disablePush = function () {
    drop('vn_on');
    return VN.currentSubscription().then(function (sub) {
      if (!sub) return { ok: true };
      var endpoint = sub.endpoint;
      return sub.unsubscribe().then(function () { return post('/api/push/unsubscribe', { endpoint: endpoint }); });
    });
  };

  /* menu link: unread number */
  var badge = null;
  function addBadge() {
    var link = document.querySelector('#appnav a[href="/notifications"]');
    if (!link || badge) return;
    badge = document.createElement('span');
    badge.style.cssText = 'display:none;margin-left:5px;background:#bd2f26;color:#fff;border-radius:9px;padding:0 6px;font-size:12px;font-weight:600';
    link.appendChild(badge);
  }
  function showUnread(n) {
    if (!badge) return;
    n = Math.max(0, n || 0);
    badge.textContent = n > 99 ? '99+' : String(n);
    badge.style.display = n ? 'inline' : 'none';
  }
  VN.markSeen = function (last) { put('vn_seen', String(last)); showUnread(0); };   // the server counts what is newer than this

  /* sound while the page is open (a short beep for every kind, made in the browser: no file) */
  var ctx = null;
  VN.soundOn = function () { return get('vn_sound', '1') !== '0'; };
  VN.setSound = function (on) { put('vn_sound', on ? '1' : '0'); };
  function unlock() {
    try {
      if (!ctx) { var AC = window.AudioContext || window.webkitAudioContext; if (AC) ctx = new AC(); }
      if (ctx && ctx.state === 'suspended') ctx.resume();
    } catch (e) {}
  }
  ['pointerdown', 'keydown', 'touchstart'].forEach(function (ev) { window.addEventListener(ev, unlock, { passive: true }); });
  var TUNES = { signal: [[660, 0.12], [880, 0.18]], entry_ending: [[880, 0.08], [880, 0.08], [880, 0.08]], trade_opened: [[587, 0.12], [740, 0.12]], trade_closed: [[784, 0.12], [523, 0.2]],
    close_alert: [[880, 0.15], [660, 0.15], [880, 0.15]], take_profit: [[523, 0.1], [659, 0.1], [784, 0.2]], stop_loss: [[330, 0.2], [247, 0.3]],
    report: [[600, 0.15]], connection: [[300, 0.25], [300, 0.25]] };
  VN.beep = function (type) {
    if (!ctx || ctx.state !== 'running') return;
    var t = ctx.currentTime;
    (TUNES[type] || TUNES.report).forEach(function (n) {
      var o = ctx.createOscillator(), g = ctx.createGain();
      o.type = 'sine'; o.frequency.value = n[0];
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + n[1]);
      o.connect(g); g.connect(ctx.destination);
      o.start(t); o.stop(t + n[1] + 0.02);
      t += n[1] + 0.05;
    });
  };

  /* pop-up */
  var COLOR = { signal: 'var(--accent,#84a9ff)', entry_ending: 'var(--warn,#f0c060)', close_alert: 'var(--warn,#f0c060)', take_profit: 'var(--up,#50c990)',
    stop_loss: 'var(--down,#ff8077)', connection: 'var(--down,#ff8077)' };
  VN.clock = function (ms) {
    return new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Karachi', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(ms));
  };
  var box = null;
  function toast(n) {
    if (!box) {
      box = document.createElement('div');
      box.setAttribute('aria-live', 'polite');
      box.style.cssText = 'position:fixed;z-index:99999;top:10px;right:10px;width:min(360px,calc(100vw - 20px));display:grid;gap:8px;pointer-events:none';
      document.body.appendChild(box);
    }
    while (box.children.length >= 3) box.removeChild(box.firstChild);
    var d = document.createElement('div');
    d.style.cssText = 'pointer-events:auto;cursor:pointer;background:var(--card,#1a2534);color:var(--ink,#e8eef6);border-radius:10px;padding:10px 12px;' +
      'box-shadow:0 4px 18px rgba(0,0,0,.35);border-left:5px solid ' + (COLOR[n.type] || 'var(--accent,#84a9ff)') + ';font:15px system-ui,sans-serif;display:grid;gap:3px;position:relative';
    var h = document.createElement('b'); h.textContent = n.title;
    var p = document.createElement('span'); p.textContent = n.body; p.style.cssText = 'font-size:14px;color:var(--dim,#9aa8ba)';
    var s = document.createElement('small'); s.textContent = VN.clock(n.t) + ' Pakistan time'; s.style.color = 'var(--dim,#9aa8ba)';
    var x = document.createElement('button'); x.textContent = '\u00d7'; x.setAttribute('aria-label', 'Close');
    x.style.cssText = 'position:absolute;top:2px;right:6px;background:none;border:0;color:inherit;font-size:22px;cursor:pointer;padding:2px 6px;min-height:0';
    d.appendChild(h); d.appendChild(p); d.appendChild(s); d.appendChild(x);
    x.onclick = function (e) { e.stopPropagation(); if (d.parentNode) d.parentNode.removeChild(d); };
    d.onclick = function () { if (n.url && n.url !== location.pathname) location.href = n.url; else if (d.parentNode) d.parentNode.removeChild(d); };
    box.appendChild(d);
    setTimeout(function () { if (d.parentNode) d.parentNode.removeChild(d); }, n.type === 'signal' || n.type === 'close_alert' ? 15000 : 8000);
  }

  /* if this device was turned on by this viewer before (and the viewer logged in again since), tie the device to the new login */
  var synced = false;
  function resync(viewerId) {
    if (synced || viewerId == null || get('vn_on', '') !== String(viewerId) || !VN.pushSupported() || Notification.permission !== 'granted') return;
    synced = true;
    VN.currentSubscription().then(function (sub) {
      if (sub) return post('/api/push/subscribe', { subscription: sub.toJSON() });
    }).catch(function () {});
  }

  var busy = false;
  function poll() {
    if (busy || document.visibilityState !== 'visible') return;
    busy = true;
    var cursor = get('vn_last', null);
    var seen = get('vn_seen', null);
    fetch('/api/notifications/poll?since=' + (cursor === null ? 0 : cursor) + (seen === null ? '' : '&seen=' + seen), { cache: 'no-store' }).then(function (r) {
      if (r.status === 401) { location.href = '/login?as=viewer'; throw new Error('login'); }
      return r.json();
    }).then(function (j) {
      addBadge(); resync(j.viewer);
      if (seen === null) { put('vn_seen', String(j.last_id)); showUnread(0); } else showUnread(j.unread);     // a new device starts with nothing unread
      if (cursor === null || (parseInt(cursor, 10) > j.last_id && j.last_id >= 0)) { put('vn_last', String(j.last_id)); return; }
      if (!j.items.length) return;
      put('vn_last', String(j.items[j.items.length - 1].id));
      var fresh = j.items.filter(function (n) { return j.now - n.t < 120000; });
      fresh.forEach(toast);
      if (fresh.length && VN.soundOn()) VN.beep(fresh[fresh.length - 1].type);
      window.dispatchEvent(new CustomEvent('vn:items', { detail: j }));
    }).catch(function () {}).then(function () { busy = false; });
  }
  function start() { addBadge(); poll(); setInterval(poll, 2000); document.addEventListener('visibilitychange', poll); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
