/* Paper Terminal service worker (step 9).
   Two jobs: (1) show Web Push messages that the server sends, even when the app is closed, and open the right page when one is tapped;
   (2) let the app install, with a plain offline page when the phone has no connection.
   It never stores prices, trades or API answers: live data must always come fresh from the server. */
const CACHE = 'pt-shell-v1';
const OFFLINE = '/offline';

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll([OFFLINE, '/icons/192.png'])).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.mode !== 'navigate') return;                 // only page loads; everything else goes straight to the network
  event.respondWith(fetch(req).catch(() => caches.match(OFFLINE)));
});

self.addEventListener('push', (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch (e) { d = { title: 'Paper Terminal', body: event.data ? event.data.text() : '' }; }
  const title = d.title || 'Paper Terminal';
  const urgent = d.type === 'signal' || d.type === 'entry_ending' || d.type === 'close_alert' || d.type === 'stop_loss';
  event.waitUntil(self.registration.showNotification(title, {
    body: d.body || '',
    icon: '/icons/192.png',
    badge: '/icons/badge.png',
    tag: d.tag || undefined,
    renotify: !!d.tag,
    requireInteraction: urgent,
    timestamp: d.t || Date.now(),
    data: { url: d.url || '/notifications' }
  }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || '/notifications', self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
    for (const c of list) {
      if (c.url.startsWith(self.location.origin) && 'focus' in c) {
        return c.focus().then((f) => ('navigate' in f ? f.navigate(url) : f));
      }
    }
    return self.clients.openWindow(url);
  }));
});

/* The push service replaced the device address: subscribe again and tell the server. */
self.addEventListener('pushsubscriptionchange', (event) => {
  event.waitUntil((async () => {
    try {
      const key = (await (await fetch('/api/notifications?limit=1')).json()).key;
      if (!key) return;
      const pad = '='.repeat((4 - (key.length % 4)) % 4);
      const raw = atob((key + pad).replace(/-/g, '+').replace(/_/g, '/'));
      const sub = await self.registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: Uint8Array.from([...raw].map((ch) => ch.charCodeAt(0)))
      });
      await fetch('/api/push/subscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subscription: sub.toJSON() }) });
    } catch (e) { /* the owner can turn notifications on again on the Notifications page */ }
  })());
});
