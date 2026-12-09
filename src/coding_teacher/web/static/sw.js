// Service worker, served at /sw.js. Its only job: carry what the kid types into
// input() to the Python worker (sync-message). Every other request goes to the
// network untouched (no respondWith), so nothing is cached or changed here.
"use strict";
importScripts("/static/vendor/sync-message-0.0.12/index.js");

const syncListener = self.syncMessage.serviceWorkerFetchListener();

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  syncListener(event);
});
