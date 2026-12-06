/* Zaginieni — Frontend Application Logic */

(function () {
  "use strict";

  const state = {
    user: null,
    regions: {},
    missingPersons: [],
    alerts: [],
    lastAlertId: 0,
    unreadAlerts: 0,
    nearbyOnly: false,
    gpsCoords: null,
    regGpsCoords: null,
    profileGpsCoords: null,
    sightingGpsCoords: null,
    activePerson: null,
    swRegistration: null,
    sse: null,
    deferredInstallPrompt: null,
    pollTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  async function api(url, options = {}) {
    const opts = {
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    };
    const response = await fetch(url, opts);
    let data = {};
    try {
      data = await response.json();
    } catch {
      data = {};
    }
    if (!response.ok) {
      const err = new Error(data.error || `Błąd serwera (${response.status})`);
      err.status = response.status;
      throw err;
    }
    return data;
  }

  function showFeedback(el, message, type = "error") {
    el.textContent = message;
    el.className = `feedback ${type}`;
    el.classList.remove("hidden");
  }

  function hideFeedback(el) {
    el.classList.add("hidden");
    el.textContent = "";
  }

  function openModal(id) {
    const modal = $(id);
    if (modal) modal.classList.remove("hidden");
  }

  function closeModal(id) {
    const modal = $(id);
    if (modal) modal.classList.add("hidden");
  }

  function switchAuthTab(mode) {
    const isLogin = mode === "login";
    $("tabLogin").classList.toggle("active", isLogin);
    $("tabRegister").classList.toggle("active", !isLogin);
    $("tabLogin").setAttribute("aria-selected", String(isLogin));
    $("tabRegister").setAttribute("aria-selected", String(!isLogin));
    $("loginForm").classList.toggle("hidden", !isLogin);
    $("registerForm").classList.toggle("hidden", isLogin);
    hideFeedback($("authFeedback"));
  }

  function switchAppSection(sectionId) {
    document.querySelectorAll(".app-section").forEach((sec) => {
      sec.classList.toggle("hidden", sec.id !== sectionId);
    });
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.section === sectionId);
    });
    if (sectionId === "alertsSection") {
      state.unreadAlerts = 0;
      updateAlertsBadge();
    }
  }

  function updateAlertsBadge() {
    const badge = $("alertsBadge");
    if (state.unreadAlerts > 0) {
      badge.textContent = String(state.unreadAlerts);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  function populateVoivodeshipSelects() {
    const voivodeships = Object.keys(state.regions);
    const targets = [
      { select: $("regVoivodeship"), includeAll: false },
      { select: $("profVoivodeship"), includeAll: false },
      { select: $("filterVoivodeship"), includeAll: true },
    ];

    targets.forEach(({ select, includeAll }) => {
      const prev = select.value;
      select.innerHTML = "";
      if (includeAll) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "Wszystkie województwa";
        select.appendChild(opt);
      }
      voivodeships.forEach((v) => {
        const opt = document.createElement("option");
        opt.value = v;
        opt.textContent = v.charAt(0).toUpperCase() + v.slice(1);
        select.appendChild(opt);
      });
      if (prev && voivodeships.includes(prev)) {
        select.value = prev;
      }
    });

    updateCityDatalist($("regVoivodeship").value, $("regCityList"));
    updateCityDatalist($("profVoivodeship").value, $("profCityList"));
  }

  function updateCityDatalist(voivodeship, datalistEl) {
    const cities = state.regions[voivodeship] || [];
    datalistEl.innerHTML = "";
    cities.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c;
      datalistEl.appendChild(opt);
    });
  }

  function getBrowserPosition() {
    return new Promise((resolve, reject) => {
      if (!navigator.geolocation) {
        reject(new Error("Twoja przeglądarka nie obsługuje geolokalizacji."));
        return;
      }
      navigator.geolocation.getCurrentPosition(
        (pos) => resolve({ latitude: pos.coords.latitude, longitude: pos.coords.longitude }),
        (err) => {
          if (err.code === err.PERMISSION_DENIED) {
            reject(new Error("Odmówiono dostępu do lokalizacji w przeglądarce."));
          } else {
            reject(new Error("Nie udało się odczytać pozycji GPS."));
          }
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
      );
    });
  }

  async function detectLocationInto(statusEl, onResolved) {
    statusEl.textContent = "Pobieranie pozycji GPS...";
    try {
      const coords = await getBrowserPosition();
      const res = await api("/api/locate", {
        method: "POST",
        body: JSON.stringify(coords),
      });
      const loc = res.location;
      statusEl.textContent = `Wykryto: ${loc.city}, woj. ${loc.voivodeship} (~${loc.distance_km} km)`;
      onResolved(loc, coords);
    } catch (err) {
      statusEl.textContent = err.message;
    }
  }

  function renderAuthState() {
    const loggedIn = Boolean(state.user);
    $("authView").classList.toggle("hidden", loggedIn);
    $("appView").classList.toggle("hidden", !loggedIn);
    $("guestHeaderActions").classList.toggle("hidden", loggedIn);
    $("authHeaderActions").classList.toggle("hidden", !loggedIn);

    if (!loggedIn) {
      $("headerStatusText").textContent = "System alertów i powiadomień w tle";
      disconnectRealtime();
      syncServiceWorkerConfig(false);
      return;
    }

    const u = state.user;
    $("headerStatusText").textContent = `Zalogowano: ${u.first_name} ${u.last_name} (${u.city}, ${u.voivodeship})`;
    $("activeRegionSummary").textContent =
      `Twój region alertów: ${u.city}, woj. ${u.voivodeship}` +
      (u.latitude && u.longitude ? ` (GPS: ${u.latitude.toFixed(3)}, ${u.longitude.toFixed(3)})` : "");

    // Sync profile form fields
    $("profVoivodeship").value = u.voivodeship;
    updateCityDatalist(u.voivodeship, $("profCityList"));
    $("profCity").value = u.city;
    $("profNotifEnabled").checked = Boolean(u.notifications_enabled);
    $("profBgSyncEnabled").checked = Boolean(u.background_sync_enabled);

    renderProfileSummary();
    updateNotificationStatusUI();
    loadMissingPersons();
    loadAlerts();
    connectRealtime();
    syncServiceWorkerConfig(Boolean(u.background_sync_enabled));
  }

  function renderProfileSummary() {
    const u = state.user;
    if (!u) return;
    const rows = [
      ["Imię i nazwisko", `${u.first_name} ${u.last_name}`],
      ["Nazwa użytkownika", `@${u.username}`],
      ["Numer telefonu", u.phone],
      ["Adres e-mail", u.email],
      ["Województwo", u.voivodeship],
      ["Miasto", u.city],
      [
        "Zapisana lokalizacja GPS",
        u.latitude != null && u.longitude != null
          ? `${Number(u.latitude).toFixed(4)}, ${Number(u.longitude).toFixed(4)}`
          : "Nie ustawiono",
      ],
    ];

    $("profileSummary").innerHTML = rows
      .map(
        ([label, value]) => `
        <div class="profile-row">
          <span class="muted-text">${escapeHtml(label)}</span>
          <strong>${escapeHtml(value)}</strong>
        </div>`
      )
      .join("");
  }

  async function loadMissingPersons() {
    if (!state.user) return;
    const params = new URLSearchParams();
    const q = $("filterSearch").value.trim();
    const v = $("filterVoivodeship").value;
    const c = $("filterCity").value.trim();
    if (q) params.set("q", q);
    if (v) params.set("voivodeship", v);
    if (c) params.set("city", c);
    if (state.nearbyOnly) params.set("nearby", "1");
    if (state.gpsCoords) {
      params.set("lat", String(state.gpsCoords.latitude));
      params.set("lon", String(state.gpsCoords.longitude));
    }

    try {
      const data = await api(`/api/missing?${params.toString()}`);
      state.missingPersons = data.missing_persons || [];
      renderMissingPersons();
    } catch (err) {
      if (err.status === 401) {
        state.user = null;
        renderAuthState();
      }
    }
  }

  function renderMissingPersons() {
    const grid = $("missingGrid");
    const empty = $("missingEmpty");
    if (state.missingPersons.length === 0) {
      grid.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");

    grid.innerHTML = state.missingPersons
      .map((person) => {
        const pillClass = person.alert_level.includes("REGIONALNY") ? "alert-pill regional" : "alert-pill";
        const distBadge =
          person.distance_km != null
            ? `<span class="person-distance">~${escapeHtml(person.distance_km)} km stąd</span>`
            : "";
        return `
        <article class="person-card" data-person-id="${person.id}">
          <div class="person-media">
            <img src="${escapeHtml(person.photo_url)}" alt="Zdjęcie: ${escapeHtml(person.full_name)}" loading="lazy" />
            ${distBadge}
          </div>
          <div class="person-body">
            <div class="person-title-row">
              <h3>${escapeHtml(person.full_name)}, ${escapeHtml(person.age)} lat</h3>
              <span class="${pillClass}">${escapeHtml(person.alert_level)}</span>
            </div>
            <div class="person-meta">
              <span><strong>Zaginiono:</strong> ${escapeHtml(person.city)}, woj. ${escapeHtml(person.voivodeship)}</span>
              <span><strong>Ostatnio widziano:</strong> ${escapeHtml(person.last_seen_date)} — ${escapeHtml(person.last_seen_place)}</span>
              <span><strong>Wzrost / rysopis:</strong> ${escapeHtml(person.height_cm)} cm, włosy: ${escapeHtml(person.hair_color)}, oczy: ${escapeHtml(person.eye_color)}</span>
              <span><strong>Ubiór:</strong> ${escapeHtml(person.clothing)}</span>
            </div>
            <p class="person-desc">${escapeHtml(person.description)}</p>
          </div>
          <div class="person-actions">
            <button type="button" class="btn btn-warning btn-sighting" data-id="${person.id}">
              Widziałem / Widziałam
            </button>
            <button type="button" class="btn btn-emergency btn-112" data-id="${person.id}">
              Alarm 112
            </button>
            <button type="button" class="btn btn-outline btn-details" data-id="${person.id}">
              Szczegółowy opis i zgłoszenia (${escapeHtml(person.sightings_count || 0)})
            </button>
          </div>
        </article>`;
      })
      .join("");
  }

  function openPersonDetails(personId) {
    const person = state.missingPersons.find((p) => p.id === personId);
    if (!person) return;
    state.activePerson = person;

    $("detailsAlertLevel").textContent = person.alert_level;
    $("detailsAlertLevel").className = person.alert_level.includes("REGIONALNY")
      ? "alert-pill regional"
      : "alert-pill";
    $("detailsName").textContent = `${person.full_name} (${person.age} lat)`;
    $("detailsPhoto").src = person.photo_url;
    $("detailsPhoto").alt = `Zdjęcie ${person.full_name}`;

    const specs = [
      ["Numer sprawy", person.case_number],
      ["Data zaginięcia", person.last_seen_date],
      ["Miejsce", `${person.city}, woj. ${person.voivodeship}`],
      ["Dokładna lokalizacja", person.last_seen_place],
      ["Wzrost / budowa", `${person.height_cm} cm, ${person.build}`],
      ["Oczy / włosy", `${person.eye_color} / ${person.hair_color}`],
      ["Znaki szczególne", person.distinguishing_marks],
      ["Ubiór w dniu zaginięcia", person.clothing],
    ];
    $("detailsSpecs").innerHTML = specs
      .map(([k, v]) => `<div><dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd></div>`)
      .join("");
    $("detailsDescription").textContent = person.description;

    const sightings = person.recent_sightings || [];
    $("detailsSightingsList").innerHTML =
      sightings.length === 0
        ? "<li>Brak zarejestrowanych obserwacji od użytkowników.</li>"
        : sightings
            .map(
              (s) =>
                `<li><strong>${escapeHtml(s.location_text)}</strong> (${escapeHtml(s.observed_at)}) — ${escapeHtml(s.details)}</li>`
            )
            .join("");

    openModal("detailsModal");
  }

  function openSightingModal(personId) {
    const person = state.missingPersons.find((p) => p.id === personId);
    if (!person) return;
    state.activePerson = person;
    state.sightingGpsCoords = null;
    $("sightingPersonId").value = String(person.id);
    $("sightingPersonLabel").textContent = `Dotyczy osoby: ${person.full_name} (${person.city}, woj. ${person.voivodeship})`;
    $("sightingLocation").value = "";
    $("sightingTime").value = "";
    $("sightingDetails").value = "";
    $("sightingGpsStatus").textContent = "";
    hideFeedback($("sightingFeedback"));
    openModal("sightingModal");
  }

  function openEmergencyModal(personId = null) {
    const person = personId ? state.missingPersons.find((p) => p.id === personId) : null;
    if (person) {
      $("emergencyCaseBox").innerHTML = `
        <strong>Dane do przekazania dyspozytorowi 112:</strong><br/>
        Osoba: <strong>${escapeHtml(person.full_name)}</strong> (${escapeHtml(person.age)} lat)<br/>
        Nr sprawy: <strong>${escapeHtml(person.case_number)}</strong><br/>
        Miejsce zaginięcia: ${escapeHtml(person.city)}, ${escapeHtml(person.last_seen_place)}
      `;
    } else {
      $("emergencyCaseBox").innerHTML =
        "<strong>Centrum Powiadamiania Ratunkowego: 112</strong><br/>Podaj dyspozytorowi swoje położenie oraz rysopis zauważonej osoby zaginionej.";
    }
    openModal("emergencyModal");
  }

  async function loadAlerts() {
    if (!state.user) return;
    try {
      const data = await api("/api/alerts");
      state.alerts = data.alerts || [];
      if (state.alerts.length > 0) {
        state.lastAlertId = Math.max(state.lastAlertId, ...state.alerts.map((a) => a.id));
      }
      renderAlerts();
      syncServiceWorkerConfig(Boolean(state.user.background_sync_enabled));
    } catch {
      // handled silently if offline
    }
  }

  function renderAlerts() {
    const list = $("alertsList");
    if (state.alerts.length === 0) {
      list.innerHTML = `<div class="card empty-state"><p>Brak alertów w historii.</p></div>`;
      return;
    }

    list.innerHTML = state.alerts
      .map(
        (a) => `
        <article class="alert-item ${escapeHtml(a.severity)}">
          <div>
            <h3>${escapeHtml(a.title)}</h3>
            <p>${escapeHtml(a.message)}</p>
            <p class="muted-text">Region: ${escapeHtml(a.city)}, woj. ${escapeHtml(a.voivodeship)} • ${escapeHtml(a.created_at)}</p>
          </div>
          <a href="tel:112" class="btn btn-emergency btn-sm">112</a>
        </article>`
      )
      .join("");
  }

  function showLiveBanner(alert) {
    $("liveBannerTitle").textContent = alert.title || "NOWY ALERT";
    $("liveBannerMsg").textContent = alert.message || "";
    $("liveBanner").classList.remove("hidden");
  }

  function handleIncomingAlert(alert) {
    if (!alert || !alert.id) return;
    const exists = state.alerts.some((a) => a.id === alert.id);
    if (!exists) {
      state.alerts.unshift(alert);
      state.lastAlertId = Math.max(state.lastAlertId, alert.id);
      state.unreadAlerts += 1;
      updateAlertsBadge();
      renderAlerts();
      showLiveBanner(alert);
    }

    if (
      state.user &&
      state.user.notifications_enabled &&
      "Notification" in window &&
      Notification.permission === "granted"
    ) {
      if (state.swRegistration && state.swRegistration.active) {
        state.swRegistration.active.postMessage({
          type: "SHOW_ALERT_NOTIFICATION",
          alert,
        });
      } else {
        new Notification(alert.title || "Alert Zaginieni", {
          body: alert.message,
          icon: "/static/icons/icon-192.svg",
        });
      }
    }
  }

  function connectRealtime() {
    disconnectRealtime();
    if (!state.user) return;

    if ("EventSource" in window) {
      const sse = new EventSource("/api/events");
      state.sse = sse;
      sse.addEventListener("connected", () => {
        $("sseStateText").textContent = "Połączono na żywo (SSE)";
      });
      sse.addEventListener("alert", (evt) => {
        try {
          const alert = JSON.parse(evt.data);
          handleIncomingAlert(alert);
          loadMissingPersons();
        } catch {
          // ignore malformed payload
        }
      });
      sse.onerror = () => {
        $("sseStateText").textContent = "Ponowne łączenie w tle...";
      };
    }

    state.pollTimer = setInterval(async () => {
      if (!state.user) return;
      try {
        const data = await api(`/api/alerts?since_id=${state.lastAlertId}`);
        const newAlerts = data.alerts || [];
        if (newAlerts.length > 0) {
          [...newAlerts].reverse().forEach(handleIncomingAlert);
          loadMissingPersons();
        }
      } catch {
        // ignore offline ticks
      }
    }, 20000);
  }

  function disconnectRealtime() {
    if (state.sse) {
      state.sse.close();
      state.sse = null;
    }
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  async function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) {
      $("swStateText").textContent = "Nieobsługiwane w tej przeglądarce";
      $("bgStatusLabel").textContent = "Tło: tylko karta";
      return;
    }

    try {
      const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
      state.swRegistration = reg;
      $("swStateText").textContent = "Aktywny (działa w tle)";
      $("bgStatusLabel").textContent = "Tło: aktywne";

      if ("periodicSync" in reg) {
        try {
          const status = await navigator.permissions.query({ name: "periodic-background-sync" });
          if (status.state === "granted") {
            await reg.periodicSync.register("zaginieni-alert-sync", { minInterval: 15 * 60 * 1000 });
          }
        } catch {
          // Periodic sync optional on desktop browsers
        }
      }

      navigator.serviceWorker.addEventListener("message", (event) => {
        const msg = event.data || {};
        if (msg.type === "NEW_ALERTS" && Array.isArray(msg.alerts)) {
          [...msg.alerts].reverse().forEach(handleIncomingAlert);
        } else if (msg.type === "NAVIGATE") {
          if (msg.hash === "#emergency112") {
            openEmergencyModal();
          } else if (msg.hash === "#alerts") {
            switchAppSection("alertsSection");
          }
        }
      });
    } catch {
      $("swStateText").textContent = "Błąd rejestracji SW";
    }
  }

  function syncServiceWorkerConfig(enabled) {
    if (!state.swRegistration) return;
    const target = state.swRegistration.active || navigator.serviceWorker.controller;
    if (target) {
      target.postMessage({
        type: "SET_CONFIG",
        voivodeship: state.user ? state.user.voivodeship : "",
        lastAlertId: state.lastAlertId || 0,
        enabled: Boolean(enabled && state.user),
      });
    }
  }

  function updateNotificationStatusUI() {
    if (!("Notification" in window)) {
      $("notifPermState").textContent = "Niedostępne";
      return;
    }
    const map = {
      granted: "Włączone (zezwolono)",
      denied: "Zablokowane w przeglądarce",
      default: "Oczekuje na zgodę",
    };
    $("notifPermState").textContent = map[Notification.permission] || Notification.permission;
  }

  async function requestNotificationPermission() {
    if (!("Notification" in window)) return;
    const perm = await Notification.requestPermission();
    updateNotificationStatusUI();
    if (perm === "granted") {
      syncServiceWorkerConfig(true);
    }
  }

  function wireEvents() {
    // Header & hero auth buttons
    $("btnHeaderLogin").addEventListener("click", () => {
      switchAuthTab("login");
      $("loginUsername").focus();
    });
    $("btnHeaderRegister").addEventListener("click", () => {
      switchAuthTab("register");
      $("regFirstName").focus();
    });
    $("btnHeroLogin").addEventListener("click", () => {
      switchAuthTab("login");
      $("loginUsername").focus();
    });
    $("btnHeroRegister").addEventListener("click", () => {
      switchAuthTab("register");
      $("regFirstName").focus();
    });
    $("tabLogin").addEventListener("click", () => switchAuthTab("login"));
    $("tabRegister").addEventListener("click", () => switchAuthTab("register"));
    $("btnSwitchToRegister").addEventListener("click", () => switchAuthTab("register"));
    $("btnSwitchToLogin").addEventListener("click", () => switchAuthTab("login"));

    $("regVoivodeship").addEventListener("change", (e) => {
      updateCityDatalist(e.target.value, $("regCityList"));
    });
    $("profVoivodeship").addEventListener("change", (e) => {
      updateCityDatalist(e.target.value, $("profCityList"));
    });

    // GPS in Registration
    $("btnRegLocate").addEventListener("click", () => {
      detectLocationInto($("regLocateStatus"), (loc, coords) => {
        $("regVoivodeship").value = loc.voivodeship;
        updateCityDatalist(loc.voivodeship, $("regCityList"));
        $("regCity").value = loc.city;
        state.regGpsCoords = coords;
      });
    });

    // Login submit
    $("loginForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      hideFeedback($("authFeedback"));
      try {
        const res = await api("/api/login", {
          method: "POST",
          body: JSON.stringify({
            username: $("loginUsername").value,
            password: $("loginPassword").value,
          }),
        });
        state.user = res.user;
        $("loginForm").reset();
        renderAuthState();
      } catch (err) {
        showFeedback($("authFeedback"), err.message, "error");
      }
    });

    // Register submit
    $("registerForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      hideFeedback($("authFeedback"));
      const payload = {
        first_name: $("regFirstName").value,
        last_name: $("regLastName").value,
        username: $("regUsername").value,
        phone: $("regPhone").value,
        email: $("regEmail").value,
        voivodeship: $("regVoivodeship").value,
        city: $("regCity").value,
        password: $("regPassword").value,
      };
      if (state.regGpsCoords) {
        payload.latitude = state.regGpsCoords.latitude;
        payload.longitude = state.regGpsCoords.longitude;
      }
      try {
        const res = await api("/api/register", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        state.user = res.user;
        $("registerForm").reset();
        renderAuthState();
      } catch (err) {
        showFeedback($("authFeedback"), err.message, "error");
      }
    });

    // Logout buttons
    const handleLogout = async () => {
      await api("/api/logout", { method: "POST" });
      state.user = null;
      state.missingPersons = [];
      state.alerts = [];
      renderAuthState();
      switchAuthTab("login");
    };
    $("btnHeaderLogout").addEventListener("click", handleLogout);
    $("btnProfileLogout").addEventListener("click", handleLogout);

    // App navigation
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchAppSection(btn.dataset.section));
    });

    // Filters
    $("filterSearch").addEventListener("input", () => loadMissingPersons());
    $("filterVoivodeship").addEventListener("change", () => loadMissingPersons());
    $("filterCity").addEventListener("input", () => loadMissingPersons());
    $("btnToggleNearby").addEventListener("click", async () => {
      if (!state.nearbyOnly && !state.gpsCoords && state.user && state.user.latitude == null) {
        try {
          state.gpsCoords = await getBrowserPosition();
        } catch {
          // fallback to user city/voivodeship
        }
      }
      state.nearbyOnly = !state.nearbyOnly;
      $("btnToggleNearby").classList.toggle("btn-primary", state.nearbyOnly);
      $("btnToggleNearby").classList.toggle("btn-secondary", !state.nearbyOnly);
      loadMissingPersons();
    });

    $("btnUseGpsFilter").addEventListener("click", () => {
      detectLocationInto($("activeRegionSummary"), (loc, coords) => {
        state.gpsCoords = coords;
        state.nearbyOnly = true;
        $("btnToggleNearby").classList.add("btn-primary");
        $("btnToggleNearby").classList.remove("btn-secondary");
        loadMissingPersons();
      });
    });

    // Missing person card actions (event delegation)
    $("missingGrid").addEventListener("click", (e) => {
      const btn = e.target.closest("button");
      if (!btn) return;
      const id = Number(btn.dataset.id);
      if (btn.classList.contains("btn-details")) {
        openPersonDetails(id);
      } else if (btn.classList.contains("btn-sighting")) {
        openSightingModal(id);
      } else if (btn.classList.contains("btn-112")) {
        openEmergencyModal(id);
      }
    });

    $("btnDetailsSighting").addEventListener("click", () => {
      if (!state.activePerson) return;
      closeModal("detailsModal");
      openSightingModal(state.activePerson.id);
    });
    $("btnDetails112").addEventListener("click", () => {
      closeModal("detailsModal");
      openEmergencyModal(state.activePerson ? state.activePerson.id : null);
    });

    // Sighting modal GPS & submit
    $("btnSightingLocate").addEventListener("click", () => {
      detectLocationInto($("sightingGpsStatus"), (loc, coords) => {
        state.sightingGpsCoords = coords;
        if (!$("sightingLocation").value.trim()) {
          $("sightingLocation").value = `${loc.city}, woj. ${loc.voivodeship} (GPS)`;
        }
      });
    });

    $("sightingForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      hideFeedback($("sightingFeedback"));
      const payload = {
        missing_person_id: Number($("sightingPersonId").value),
        location_text: $("sightingLocation").value,
        observed_at: $("sightingTime").value,
        details: $("sightingDetails").value,
      };
      if (state.sightingGpsCoords) {
        payload.latitude = state.sightingGpsCoords.latitude;
        payload.longitude = state.sightingGpsCoords.longitude;
      }
      try {
        const res = await api("/api/sightings", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showFeedback($("sightingFeedback"), "Dziękujemy! Zgłoszenie obserwacji zostało zapisane i wysłane do alertów.", "success");
        await loadMissingPersons();
        if (res.alert) handleIncomingAlert(res.alert);
        setTimeout(() => closeModal("sightingModal"), 900);
      } catch (err) {
        showFeedback($("sightingFeedback"), err.message, "error");
      }
    });

    // Profile GPS & submit
    $("btnProfileLocate").addEventListener("click", () => {
      detectLocationInto($("profileLocateStatus"), (loc, coords) => {
        $("profVoivodeship").value = loc.voivodeship;
        updateCityDatalist(loc.voivodeship, $("profCityList"));
        $("profCity").value = loc.city;
        state.profileGpsCoords = coords;
      });
    });

    $("profileForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      hideFeedback($("profileFeedback"));
      const payload = {
        voivodeship: $("profVoivodeship").value,
        city: $("profCity").value,
        notifications_enabled: $("profNotifEnabled").checked,
        background_sync_enabled: $("profBgSyncEnabled").checked,
      };
      if (state.profileGpsCoords) {
        payload.latitude = state.profileGpsCoords.latitude;
        payload.longitude = state.profileGpsCoords.longitude;
      }
      try {
        const res = await api("/api/profile", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        state.user = res.user;
        renderAuthState();
        showFeedback($("profileFeedback"), "Zapisano zmiany województwa, miasta i ustawień powiadomień.", "success");
      } catch (err) {
        showFeedback($("profileFeedback"), err.message, "error");
      }
    });

    // Delete account
    $("btnOpenDeleteAccount").addEventListener("click", () => openModal("deleteAccountModal"));
    $("btnConfirmDeleteAccount").addEventListener("click", async () => {
      await api("/api/account", { method: "DELETE" });
      closeModal("deleteAccountModal");
      state.user = null;
      state.missingPersons = [];
      state.alerts = [];
      renderAuthState();
      switchAuthTab("register");
      showFeedback($("authFeedback"), "Twoje konto zostało trwale usunięte.", "success");
    });

    // Notifications & test alert
    $("btnEnableNotifications").addEventListener("click", requestNotificationPermission);
    $("btnSendTestAlert").addEventListener("click", async () => {
      await requestNotificationPermission();
      const res = await api("/api/alerts/test", { method: "POST", body: JSON.stringify({}) });
      if (res.alert) {
        handleIncomingAlert(res.alert);
      }
    });

    // Banner & modals close
    $("btnCloseBanner").addEventListener("click", () => $("liveBanner").classList.add("hidden"));
    document.querySelectorAll("[data-close-modal]").forEach((el) => {
      el.addEventListener("click", () => closeModal(el.dataset.closeModal));
    });

    // PWA install prompt
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredInstallPrompt = e;
      $("btnInstallPwa").classList.remove("hidden");
    });
    $("btnInstallPwa").addEventListener("click", async () => {
      if (!state.deferredInstallPrompt) return;
      state.deferredInstallPrompt.prompt();
      await state.deferredInstallPrompt.userChoice;
      state.deferredInstallPrompt = null;
      $("btnInstallPwa").classList.add("hidden");
    });
  }

  async function init() {
    wireEvents();
    await registerServiceWorker();

    try {
      const regData = await api("/api/regions");
      state.regions = regData.voivodeships || {};
      populateVoivodeshipSelects();
    } catch {
      state.regions = {};
    }

    try {
      const meData = await api("/api/me");
      state.user = meData.user;
    } catch {
      state.user = null;
    }

    renderAuthState();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
