const CACHE_NAME = "musiquita-shell-v65";
const core = ["/", "/static/icon.svg", "/static/icon-192.png", "/manifest.webmanifest",
  ...["app.js", "api.js", "player.js", "style.css", "view.css", "skins.css", "stage.js", "light.css", "mode.js", "guide.js", "finish.js", "widgets.js", "insights.js", "karaoke.js", "reorder.js"]
    .map(name => "/static/v65/" + name)];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE_NAME).then(c => c.addAll(core)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(
    keys.filter(k => k.startsWith("musiquita-shell-") && k !== CACHE_NAME).map(k => caches.delete(k))
  )).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const request = e.request;
  if (request.method !== "GET") return;
  const u = new URL(request.url);
  if (u.pathname.startsWith("/api/") || u.pathname.startsWith("/rest/")) return;
  if (u.origin !== self.location.origin || u.search) return;
  if (u.pathname === "/") {
    e.respondWith(fetch(request).catch(async () => (await caches.open(CACHE_NAME)).match("/")));
    return;
  }
  if (!core.includes(u.pathname) && !/^\/static\/v65\/[a-z0-9-]+\.(js|css)$/.test(u.pathname)) return;
  e.respondWith((async () => {
    const cache = await caches.open(CACHE_NAME);
    const cached = await cache.match(request);
    if (cached) return cached;
    const res = await fetch(request);
    if (res.ok && res.type === "basic" && res.status === 200) {
      await cache.put(request, res.clone()).catch(() => {});
    }
    return res;
  })());
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil((async () => {
    const tabs = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (!tabs.length) return self.clients.openWindow("/");
    // Solo hace caso la pestaña cuya lista ha terminado.
    if (e.action === "seguir") for (const tab of tabs) tab.postMessage({ type: "mk-seguir" });
    await tabs[0].focus().catch(() => {});
  })());
});
