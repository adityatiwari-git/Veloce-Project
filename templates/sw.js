{% load static %}/* Veloce service worker: never cache account or portfolio responses. */
const CACHE_NAME = "veloce-static-v3";
const OFFLINE_URL = "/offline/";
const STATIC_ASSETS = [
  OFFLINE_URL,
  "{% static 'css/app.css' %}",
  "{% static 'js/app.js' %}",
  "{% static 'js/preview.js' %}",
  "{% static 'manifest.json' %}",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then(async (cache) => {
    // The offline document is required; a failed install leaves the old worker active.
    await cache.add(new Request(OFFLINE_URL, { cache: "reload", credentials: "same-origin" }));
    await Promise.all(STATIC_ASSETS.filter((url) => url !== OFFLINE_URL)
      .map((url) => cache.add(new Request(url, { cache: "reload" })).catch(() => {})));
    await self.skipWaiting();
  }));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith("veloce-static-") && key !== CACHE_NAME)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

async function offlineNavigation() {
  try {
    const cache = await caches.open(CACHE_NAME);
    const page = await cache.match(OFFLINE_URL);
    if (page) return page;
  } catch (_error) {}
  return new Response("You appear to be offline. Reconnect and retry.", {
    status: 503,
    headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
  });
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // All navigations remain network-only. Only a generic offline notice may be
  // served from Cache Storage, including when the failed route is private.
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(offlineNavigation));
    return;
  }
  if (STATIC_ASSETS.includes(url.pathname) && url.pathname !== OFFLINE_URL) {
    event.respondWith(caches.open(CACHE_NAME).then((cache) => cache.match(req))
      .then((hit) => hit || fetch(req)));
  }
});
