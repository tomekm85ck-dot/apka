/* Service Worker for Zaginieni: offline cache + background alert monitoring */

const CACHE_NAME = "zaginieni-shell-v1";
const STATE_CACHE_KEY = "/__zaginieni_sw_state__";
const APP_SHELL = [
  "/",
  "/manifest.json",
  "/static/styles.css",
  "/static/app.js",
  "/static/icons/icon-192.svg",
  "/static/icons/icon-512.svg",
  "/static/portraits/person-1.svg",
  "/static/portraits/person-2.svg",
  "/static/portraits/person-3.svg",
  "/static/portraits/person-4.svg",
  "/static/portraits/person-5.svg",
  "/static/portraits/person-6.svg",
];

let bgTimer = null;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
      )
      .then(() => self.clients.claim())
      .then(() => ensureBackgroundTimer())
  );
});

async function readSwState() {
  try {
    const cache = await caches.open(CACHE_NAME);
    const resp = await cache.match(STATE_CACHE_KEY);
    if (!resp) return { voivodeship: "", lastAlertId: 0, enabled: false };
    return await resp.json();
  } catch {
    return { voivodeship: "", lastAlertId: 0, enabled: false };
  }
}

async function writeSwState(state) {
  const cache = await caches.open(CACHE_NAME);
  await cache.put(
    STATE_CACHE_KEY,
    new Response(JSON.stringify(state), {
      headers: { "Content-Type": "application/json" },
    })
  );
}

async function showAlertNotification(alert) {
  if (!self.registration || Notification.permission !== "granted") return;
  const title = alert.title || "ALERT ZAGINIENI";
  const options = {
    body: alert.message || "Sprawdź nowe zgłoszenie w aplikacji Zaginieni.",
    icon: "/static/icons/icon-192.svg",
    badge: "/static/icons/icon-192.svg",
    tag: `zaginieni-alert-${alert.id || Date.now()}`,
    renotify: true,
    requireInteraction: alert.severity === "critical",
    vibrate: [250, 100, 250, 100, 350],
    data: {
      url: "/#alerts",
      alertId: alert.id || null,
      missingPersonId: alert.missing_person_id || null,
    },
    actions: [
      { action: "open", title: "Otwórz alert" },
      { action: "call112", title: "Numer 112" },
    ],
  };
  await self.registration.showNotification(title, options);
}

async function checkAlertsInBackground() {
  const state = await readSwState();
  if (!state.enabled) return;

  const params = new URLSearchParams();
  if (state.voivodeship) params.set("voivodeship", state.voivodeship);
  params.set("since_id", String(state.lastAlertId || 0));

  try {
    const response = await fetch(`/api/alerts?${params.toString()}`, {
      credentials: "include",
      cache: "no-store",
    });
    if (!response.ok) return;
    const data = await response.json();
    const alerts = Array.isArray(data.alerts) ? data.alerts : [];
    if (alerts.length === 0) return;

    let maxId = state.lastAlertId || 0;
    // Alerts come DESC; notify oldest-to-newest up to 3 at once
    const ordered = [...alerts].reverse();
    for (const alert of ordered.slice(-3)) {
      if (alert.id > maxId) maxId = alert.id;
      await showAlertNotification(alert);
    }
    state.lastAlertId = Math.max(maxId, ...alerts.map((a) => a.id));
    await writeSwState(state);

    const clientList = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of clientList) {
      client.postMessage({ type: "NEW_ALERTS", alerts });
    }
  } catch {
    // Ignore transient network errors when offline
  }
}

function ensureBackgroundTimer() {
  if (bgTimer !== null) return;
  bgTimer = setInterval(() => {
    checkAlertsInBackground();
  }, 30000);
}

self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type === "SET_CONFIG") {
    event.waitUntil(
      readSwState().then((prev) =>
        writeSwState({
          voivodeship: data.voivodeship ?? prev.voivodeship,
          lastAlertId: Math.max(prev.lastAlertId || 0, data.lastAlertId || 0),
          enabled: Boolean(data.enabled),
        }).then(() => ensureBackgroundTimer())
      )
    );
  } else if (data.type === "CHECK_ALERTS_NOW") {
    event.waitUntil(checkAlertsInBackground());
  } else if (data.type === "SHOW_ALERT_NOTIFICATION" && data.alert) {
    event.waitUntil(showAlertNotification(data.alert));
  }
});

self.addEventListener("periodicsync", (event) => {
  if (event.tag === "zaginieni-alert-sync") {
    event.waitUntil(checkAlertsInBackground());
  }
});

self.addEventListener("sync", (event) => {
  if (event.tag === "zaginieni-background-check") {
    event.waitUntil(checkAlertsInBackground());
  }
});

self.addEventListener("push", (event) => {
  let payload = { title: "Alert Zaginieni", message: "Nowa informacja o osobie zaginionej.", severity: "critical" };
  try {
    if (event.data) payload = event.data.json();
  } catch {
    // fallback payload
  }
  event.waitUntil(showAlertNotification(payload));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const targetUrl =
    event.action === "call112"
      ? "/#emergency112"
      : (event.notification.data && event.notification.data.url) || "/#alerts";

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if ("focus" in client) {
          client.postMessage({ type: "NAVIGATE", hash: targetUrl.replace("/", "") });
          return client.focus();
        }
      }
      return self.clients.openWindow(targetUrl);
    })
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) {
    return;
  }
  if (url.pathname.startsWith("/api/")) {
    return;
  }
  event.respondWith(
    caches.match(event.request).then((cached) => {
      const networkFetch = fetch(event.request)
        .then((res) => {
          if (res.ok) {
            const clone = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
          }
          return res;
        })
        .catch(() => cached);
      return cached || networkFetch;
    })
  );
});
