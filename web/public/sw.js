// Traen's push service worker — the FALLBACK delivery path.
//
// Safari and iOS 18.4+ Home Screen web apps use Declarative Web Push: the browser
// displays the server's JSON itself and never registers this file. Every other
// browser (Chrome, Firefox, Edge) receives the SAME JSON here and shows the
// `notification` member as-is. Push and the tap on a notification are all this
// worker does — no fetch handler, no caching, nothing between the app and the API.
//
// The payload contract (traen/integrations/webpush.py):
//   { "web_push": 8030, "notification": { "title", "body", "navigate", "tag", "icon", "lang", "data" } }

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let payload = null;
  try {
    payload = event.data ? event.data.json() : null;
  } catch {
    payload = null;
  }
  const n = payload && payload.notification;
  if (!n || !n.title) return;
  event.waitUntil(
    self.registration.showNotification(n.title, {
      body: n.body || "",
      tag: n.tag || undefined,
      icon: n.icon || "/icon-192.png",
      lang: n.lang || "en",
      silent: n.silent === true,
      data: Object.assign({ navigate: n.navigate || "/" }, n.data || {}),
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.navigate) || "/";
  event.waitUntil(
    (async () => {
      // A window of the app this worker controls is moved to the notification's page and focused: the
      // first that moves. Only a controlled window can be moved (`navigate` refuses any other, a tab
      // hard-reloaded past the worker, say), so the others are not asked. `navigate` may answer null
      // although it moved the window (a change of the hash alone): that window is focused itself. With
      // no window that moves, or none that can be focused, the page opens in a new window, never in a
      // window left on another screen.
      for (const client of await self.clients.matchAll({ type: "window" })) {
        if (typeof client.navigate !== "function") continue;
        let moved;
        try {
          moved = (await client.navigate(target)) || client;
        } catch {
          continue;
        }
        try {
          return await moved.focus();
        } catch {
          break;
        }
      }
      return self.clients.openWindow(target);
    })(),
  );
});
