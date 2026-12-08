const CACHE_NAME = "race-atlas-shell-v15";
const APP_SHELL = ["/", "/static/manifest.webmanifest", "/static/icon.svg"];

self.addEventListener("install", (event) => {
    event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL)));
    self.skipWaiting();
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)))
        )
    );
    self.clients.claim();
});

self.addEventListener("fetch", (event) => {
    const url = new URL(event.request.url);
    if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) {
        return;
    }
    event.respondWith(
        fetch(event.request).catch(async () => {
            const cached = await caches.match(event.request);
            if (cached) return cached;
            return Response.error();
        })
    );
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    event.waitUntil(
        self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
            const appClient = clients.find((client) => new URL(client.url).origin === self.location.origin);
            if (appClient) return appClient.focus();
            return self.clients.openWindow("/");
        })
    );
});

self.addEventListener("push", (event) => {
    let payload = {};
    try {
        payload = event.data ? event.data.json() : {};
    } catch (error) {
        payload = { body: event.data?.text() || "Race Atlas has a new race update." };
    }
    event.waitUntil(self.registration.showNotification(payload.title || "Race Atlas", {
        body: payload.body || "There is a race update for you.",
        icon: "/static/icon.svg",
        data: { url: payload.url || "/" }
    }));
});
