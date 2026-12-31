// Browser notifications of the Studio (V-111, part 1). Only shows what the Studio on the PC sent and opens
// «Ждут меня» on a click; it caches nothing and does not touch the page's requests (its scope is /static/ only).
'use strict';

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));

self.addEventListener('push', event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data ? event.data.text() : '' }; }
  const title = typeof data.title === 'string' && data.title ? data.title : 'BuildBible';
  event.waitUntil(self.registration.showNotification(title, {
    body: typeof data.body === 'string' ? data.body : '',
    tag: typeof data.tag === 'string' ? data.tag : undefined,
    // The same item again (a conversation that ended again, a second test) still rings, not only replaces the old one.
    renotify: typeof data.tag === 'string' && !!data.tag,
    icon: '/static/icon-192.png',
    badge: '/static/icon-badge.png',
    data: { url: typeof data.url === 'string' && data.url.startsWith('/') && !data.url.startsWith('//') ? data.url : '/' },
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const url = new URL(event.notification.data && event.notification.data.url || '/', self.location.origin);
  const wait = url.searchParams.get('wait');
  event.waitUntil((async () => {
    // An open Studio takes the item itself; otherwise a new window opens on it.
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const open = windows.find(w => { const at = new URL(w.url); return at.origin === self.location.origin && at.pathname === '/'; });
    if (open) {
      open.postMessage({ bb: 'open-attention', wait });
      return open.focus();
    }
    return self.clients.openWindow(url.href);
  })());
});
