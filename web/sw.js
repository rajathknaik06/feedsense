// Service worker: app shell + models + rules cached for fully offline use.
const CACHE = "feedsense-v1";
const SHELL = ["/", "/index.html", "/app.js", "/engine.js", "/styles.css", "/manifest.json", "/demo_samples.json", "/icons/icon-192.png", "/icons/icon-512.png",
  "/data/models.json", "/data/advisory_rules.json", "/data/feed_targets.json", "/data/silage_rules.json",
  "/data/i18n_en.json", "/data/i18n_hi.json", "/data/i18n_kn.json", "/data/i18n_ta.json", "/data/i18n_te.json"];

self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;      // API calls always go to the network
  e.respondWith(caches.match(req).then((hit) => {
    const net = fetch(req).then((res) => { if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req, copy)); } return res; }).catch(() => hit);
    return hit || net;                                                                                           // cache first, refresh in background
  }));
});
