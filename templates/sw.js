{% load static %}/* Veloce service worker: caches standalone /offline/ and hashed static assets only. */
const CACHE_NAME = "veloce-static-v2";
const STATIC_ASSETS = [
  "/offline/",
  "{% static 'css/app.css' %}",
  "{% static 'js/app.js' %}",
  "{% static 'manifest.json' %}",
];
const NEVER_CACHE_PREFIXES = [
  "/auth/",
  "/dashboard/",
  "/create/",
  "/preview/",
  "/billing/",
  "/ops/",
  "/admin/",
  "/api/",
  "/health/",
  "/portfolio/",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (NEVER_CACHE_PREFIXES.some((prefix) => url.pathname.startsWith(prefix))) return;

  if (url.pathname.startsWith("/static/")) {
    event.respondWith(caches.match(req).then((hit) => hit || fetch(req)));
    return;
  }
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(() => caches.match("/offline/")));
  }
});
