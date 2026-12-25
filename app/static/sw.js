"use strict";
/* Shows warnings from the tracker, even when the page is closed. */
self.addEventListener("push", e => {
  let m = {};
  try { m = e.data.json(); } catch { /* still has to show something */ }
  e.waitUntil(self.registration.showNotification(m.title || "My tags", { body: m.body || "Open your tracker.", icon: "/icon.png" }));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window" }).then(open => open.length ? open[0].focus() : self.clients.openWindow("/")));
});
