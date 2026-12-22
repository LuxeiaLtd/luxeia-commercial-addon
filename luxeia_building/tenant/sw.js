// The phone app's service worker: it shows the alerts the building sends to this phone (push.py), even
// when the app is closed, and opens the app at the right page when one is tapped. Nothing is cached:
// the app always comes fresh from the building.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = {}; }
  e.waitUntil(self.registration.showNotification(d.title || 'My flat', {
    body: d.body || '',
    tag: d.tag || undefined,          // a newer alert about the same thing replaces the older
    renotify: Boolean(d.tag),
    icon: '/app/icon-192.png',
    badge: '/app/badge-96.png',
    requireInteraction: d.kind === 'alert',
    data: { url: d.url || '/' },
  }));
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || '/', self.location.origin).href;
  e.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const here = open.find((c) => c.url.startsWith(self.location.origin));
    if (here) { await here.focus(); return here.navigate(url); }
    return self.clients.openWindow(url);
  })());
});
