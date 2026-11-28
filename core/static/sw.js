// Ascend's one service worker, served from /sw.js so its scope is the whole
// suite. Just enough for an installable app and push notifications: it caches
// only the icons. Pages, CSS, JS and data always come from the network, so a
// change on the Mac is never hidden behind a stale cache. Registered only on
// a real hosted domain (see core/templates/core/macros.html), never localhost.
const CACHE_NAME = "ascend-icons-v1";
const CACHED = [
  "/core/static/icons/icon-192.png",
  "/core/static/icons/icon-512.png",
  "/core/static/icons/apple-touch-icon.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(CACHED)));
  self.skipWaiting();
});

// Drops every older cache, including AutoApply's "auto-apply-shell-v*".
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (CACHED.includes(url.pathname)) {
    event.respondWith(caches.match(event.request).then((cached) => cached || fetch(event.request)));
  }
});

// The 10 AM summary and the other pushes sent by the server (core/push.py). The payload is
// JSON: {title, body, url}.
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = {};
  }
  const title = data.title || "Ascend";
  const url = data.url || "/";
  event.waitUntil(
    self.registration.showNotification(title, {
      body: data.body || "",
      icon: "/core/static/icons/icon-192.png",
      badge: "/core/static/icons/icon-192.png",
      data: { url },
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientsList) => {
      for (const client of clientsList) {
        if (client.url.includes(url) && "focus" in client) return client.focus();
      }
      if (self.clients.openWindow) return self.clients.openWindow(url);
    })
  );
});
