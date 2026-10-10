(function () {
  "use strict";

  const API_BASE = "";
  const state = {
    connected: false,
    running: false,
    currentPage: 1,
    pageSize: 50,
    currentSection: "live",
    detectionBuffer: [],
    classCounts: {},
    totalDetections: 0,
    mode: null,
    browserEvents: []
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => document.querySelectorAll(sel);

  /* ========== SOCKET ========== */
  let socket = null;

  function connectSocket() {
    socket = io({ transports: ["websocket", "polling"] });

    socket.on("connect", () => {
      state.connected = true;
      updateConnectionStatus(true);
      socket.emit("subscribe", { source_id: "camera_0" });
    });

    socket.on("disconnect", () => {
      state.connected = false;
      updateConnectionStatus(false);
    });

    socket.on("frame", (data) => {
      if (data.source_id !== "camera_0") return;
      renderFrame(data);
    });

    socket.on("stats", (data) => {
      $("#current-fps").textContent = data.fps || "0.0";
      $("#current-detections").textContent = data.detections_count || 0;
    });

    socket.on("connected", () => {
      console.log("[IRIS] WebSocket connected");
    });
  }

  function updateConnectionStatus(connected) {
    const el = $("#connection-status");
    el.dataset.status = connected ? "connected" : "disconnected";
    el.querySelector(".status-text").textContent = connected ? "CONNECTED" : "DISCONNECTED";
  }

  /* ========== VIDEO ========== */
  function renderFrame(data) {
    const img = $("#video-stream");
    const overlay = $("#video-placeholder");
    img.src = "data:image/jpeg;base64," + data.frame;
    img.classList.add("active");
    overlay.classList.add("hidden");

    renderDetections(data.detections || []);
  }

  function renderDetections(detections) {
    const list = $("#detection-list");
    const countEl = $("#detection-count");
    countEl.textContent = detections.length;

    if (detections.length === 0) {
      list.innerHTML = '<div class="detection-empty">NO OBJECTS DETECTED</div>';
      return;
    }

    const sorted = detections.slice().sort((a, b) => b.confidence - a.confidence);
    list.innerHTML = sorted
      .map(
        (d) => `
      <div class="detection-item" role="listitem">
        <span class="det-class">${esc(d.class_name)}</span>
        <span class="det-conf">${(d.confidence * 100).toFixed(1)}%</span>
      </div>`
      )
      .join("");

    detections.forEach((d) => {
      state.classCounts[d.class_name] = (state.classCounts[d.class_name] || 0) + 1;
    });
    state.totalDetections += detections.length;

    renderClassBreakdown();
  }

  function renderClassBreakdown() {
    const container = $("#class-breakdown");
    const entries = Object.entries(state.classCounts).sort((a, b) => b[1] - a[1]);
    if (entries.length === 0) {
      container.innerHTML = '<div class="class-empty">NO DATA</div>';
      return;
    }
    const max = entries[0][1];
    container.innerHTML = entries
      .map(
        ([name, count], i) => `
      <div class="class-row">
        <span class="cls-name">${esc(name)}</span>
        <span class="cls-count">${count}</span>
        <div class="class-bar">
          <div class="class-bar-fill${i % 2 === 1 ? " alt" : ""}" style="width:${(count / max) * 100}%"></div>
        </div>
      </div>`
      )
      .join("");
  }

  /* ========== NAVIGATION ========== */
  function initNav() {
    $$(".nav-link").forEach((link) => {
      link.addEventListener("click", (e) => {
        e.preventDefault();
        const section = link.dataset.section;
        navigateTo(section);
      });
    });

    window.addEventListener("hashchange", () => {
      const hash = location.hash.slice(1);
      if (hash) navigateTo(hash);
    });

    const initial = location.hash.slice(1) || "live";
    navigateTo(initial);
  }

  function navigateTo(section) {
    if (!["live", "events", "stats", "sessions"].includes(section)) section = "live";
    state.currentSection = section;

    $$(".section").forEach((s) => s.classList.remove("active"));
    const target = $("#" + section);
    if (target) target.classList.add("active");

    $$(".nav-link").forEach((l) => {
      l.classList.toggle("active", l.dataset.section === section);
    });

    history.replaceState(null, "", "#" + section);

    if (section === "events") loadEvents();
    if (section === "stats") loadStats();
    if (section === "sessions") loadSessions();
  }

  /* ========== API ========== */
  async function api(path, options) {
    try {
      const res = await fetch(API_BASE + path, {
        headers: { "Content-Type": "application/json" },
        ...options
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: res.statusText }));
        throw new Error(err.error || res.statusText);
      }
      const data = await res.json();
      if (data && data.database) updateDbStatus(data.database);
      return data;
    } catch (e) {
      console.error("[IRIS API]", path, e.message);
      throw e;
    }
  }

  function updateDbStatus(db) {
    const el = $("#db-status");
    if (!el) return;
    if (db && db.connected) {
      el.dataset.status = "connected";
      el.querySelector(".status-text").textContent = "DB CONNECTED";
    } else {
      el.dataset.status = "memory";
      el.querySelector(".status-text").textContent = "MEMORY MODE";
    }
  }

  function serveMode() {
    return !!(state.mode && state.mode.detection === "local");
  }

  async function initMode() {
    try {
      const mode = await api("/api/mode");
      state.mode = mode;
      updateDbStatus(mode.database);

      if (mode.detection === "local") {
        $("#btn-start").querySelector(".btn-text").textContent = "START CAMERA + AI";
        $("#btn-stop").querySelector(".btn-text").textContent = "STOP CAMERA";
        const sub = document.querySelector(".placeholder-sub");
        if (sub) sub.textContent = "IN-BROWSER AI — CAMERA STAYS ON YOUR DEVICE";
      }
    } catch (e) {
      console.error("[IRIS] Failed to load mode", e);
    }
  }

  async function startDetection() {
    if (serveMode()) {
      state.classCounts = {};
      state.totalDetections = 0;
      state.browserEvents = [];
      renderClassBreakdown();
      if (window.RTBROWSER) window.RTBROWSER.start();
      return;
    }
    try {
      await api("/api/cameras/camera_0/start", { method: "POST" });
      state.running = true;
      $("#btn-start").disabled = true;
      $("#btn-stop").disabled = false;
      state.classCounts = {};
      state.totalDetections = 0;
      renderClassBreakdown();
    } catch (e) {
      alert("Failed to start detection: " + e.message);
    }
  }

  async function stopDetection() {
    if (serveMode()) {
      if (window.RTBROWSER) window.RTBROWSER.stop();
      return;
    }
    try {
      await api("/api/cameras/camera_0/stop", { method: "POST" });
      state.running = false;
      $("#btn-start").disabled = false;
      $("#btn-stop").disabled = true;
    } catch (e) {
      alert("Failed to stop detection: " + e.message);
    }
  }

  /* ========== EVENTS ========== */
  async function loadEvents() {
    const tbody = $("#events-body");
    const limit = parseInt($("#event-limit").value, 10);
    const offset = (state.currentPage - 1) * limit;

    tbody.innerHTML = '<tr class="loading-row"><td colspan="6">LOADING EVENTS...</td></tr>';

    try {
      let events;
      if (serveMode() && state.browserEvents.length > 0) {
        events = state.browserEvents.slice(offset, offset + limit);
      } else {
        const data = await api(`/api/events?limit=${limit}&offset=${offset}`);
        events = data.events || [];
      }

      if (events.length === 0) {
        tbody.innerHTML = '<tr class="loading-row"><td colspan="6">NO EVENTS RECORDED</td></tr>';
        updatePagination(0, limit);
        return;
      }

      tbody.innerHTML = events
        .map((ev, i) => {
          const ts = formatTimestamp(ev.timestamp);
          const bbox = `${ev.x_min},${ev.y_min} → ${ev.x_max},${ev.y_max}`;
          return `<tr>
            <td class="col-num">${offset + i + 1}</td>
            <td>${ts}</td>
            <td class="col-class">${esc(ev.object_class)}</td>
            <td class="col-conf">${(ev.confidence * 100).toFixed(1)}%</td>
            <td class="col-bbox">${bbox}</td>
            <td>${esc(ev.source_id)}</td>
          </tr>`;
        })
        .join("");

      updatePagination(events.length, limit);
    } catch (e) {
      tbody.innerHTML = `<tr class="loading-row"><td colspan="6">ERROR: ${esc(e.message)}</td></tr>`;
    }
  }

  function updatePagination(count, limit) {
    $("#page-info").textContent = `PAGE ${state.currentPage}`;
    $("#prev-page").disabled = state.currentPage <= 1;
    $("#next-page").disabled = count < limit;
  }

  /* ========== STATS ========== */
  async function loadStats() {
    const hours = parseInt($("#stats-hours").value, 10);
    try {
      if (serveMode() && state.browserEvents.length > 0) {
        const events = state.browserEvents;
        const dist = {};
        let confSum = 0;
        events.forEach((ev) => {
          dist[ev.object_class] = (dist[ev.object_class] || 0) + 1;
          confSum += ev.confidence;
        });
        animateNumber($("#stat-total"), events.length);
        animateNumber($("#stat-classes"), Object.keys(dist).length);
        $("#stat-confidence").textContent = ((confSum / events.length) * 100).toFixed(2) + "%";
        $("#stat-session").textContent = state.running ? "LIVE" : "IDLE";
        renderChart(dist);
        return;
      }

      const stats = await api(`/api/stats?hours=${hours}`);

      animateNumber($("#stat-total"), stats.total_events || 0);
      animateNumber($("#stat-classes"), stats.unique_classes || 0);
      $("#stat-confidence").textContent = ((stats.avg_confidence || 0) * 100).toFixed(2) + "%";
      $("#stat-session").textContent = state.running ? "LIVE" : "IDLE";

      renderChart(stats.class_distribution || {});
    } catch (e) {
      console.error("[IRIS] Failed to load stats", e);
    }
  }

  function renderChart(distribution) {
    const container = $("#class-distribution");
    const entries = Object.entries(distribution).sort((a, b) => b[1] - a[1]);

    if (entries.length === 0) {
      container.innerHTML = '<div class="chart-empty">NO DETECTION DATA AVAILABLE</div>';
      return;
    }

    const max = entries[0][1];
    container.innerHTML = entries
      .map(
        ([name, count], i) => `
      <div class="chart-bar-row">
        <div class="chart-bar-label">${esc(name)}</div>
        <div class="chart-bar-track">
          <div class="chart-bar-fill${i % 2 === 1 ? " alt" : ""}" style="width:${(count / max) * 100}%"></div>
        </div>
        <div class="chart-bar-value">${count}</div>
      </div>`
      )
      .join("");
  }

  /* ========== SESSIONS ========== */
  async function loadSessions() {
    const container = $("#sessions-list");
    container.innerHTML = '<div class="loading-state">LOADING SESSIONS...</div>';

    try {
      const data = await api("/api/sessions?limit=20");
      const sessions = data.sessions || [];

      if (sessions.length === 0) {
        container.innerHTML = '<div class="loading-state">NO SESSIONS RECORDED</div>';
        return;
      }

      container.innerHTML = sessions
        .map((s) => {
          const start = formatTimestamp(s.started_at);
          const end = s.ended_at ? formatTimestamp(s.ended_at) : "—";
          const badgeClass = s.status || "active";
          return `<div class="session-entry ${esc(badgeClass)}">
            <div class="session-id">${esc(String(s.session_id).slice(0, 8))}</div>
            <div class="session-detail">
              <div class="detail-row">STARTED: <strong>${start}</strong></div>
              <div class="detail-row">ENDED: <strong>${end}</strong></div>
              <div class="detail-row">DETECTIONS: <strong>${s.total_detections}</strong></div>
              <div class="detail-row">SOURCE: <strong>${esc(s.source_id)}</strong></div>
            </div>
            <span class="session-badge ${esc(badgeClass)}">${esc((s.status || "active").toUpperCase())}</span>
          </div>`;
        })
        .join("");
    } catch (e) {
      container.innerHTML = `<div class="loading-state">ERROR: ${esc(e.message)}</div>`;
    }
  }

  /* ========== UTILS ========== */
  function esc(str) {
    const div = document.createElement("div");
    div.textContent = String(str);
    return div.innerHTML;
  }

  function formatTimestamp(ts) {
    if (!ts) return "—";
    const d = new Date(ts);
    if (isNaN(d)) return String(ts);
    return d.toLocaleString("en-IN", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false
    });
  }

  function animateNumber(el, target) {
    const start = parseInt(el.textContent, 10) || 0;
    if (start === target) {
      el.textContent = target;
      return;
    }
    const duration = 400;
    const t0 = performance.now();
    function step(now) {
      const p = Math.min((now - t0) / duration, 1);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(start + (target - start) * eased);
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  /* ========== BROWSER DETECTION HOOKS ========== */
  window.RTOD = {
    renderDetections: renderDetections,
    socketConnected: () => state.connected,
    pushBrowserEvent: (ev) => {
      state.browserEvents.unshift(ev);
      if (state.browserEvents.length > 300) state.browserEvents.length = 300;
      if (state.currentSection === "events") loadEvents();
      if (state.currentSection === "stats") loadStats();
    },
    markBrowserActive: () => {
      state.running = true;
      $("#btn-start").disabled = true;
      $("#btn-stop").disabled = false;
      $("#stat-session").textContent = "LIVE";
    },
    markBrowserIdle: () => {
      state.running = false;
      $("#btn-start").disabled = false;
      $("#btn-stop").disabled = true;
      $("#stat-session").textContent = "IDLE";
      $("#current-source").textContent = "CAMERA_0";
    }
  };

  /* ========== INIT ========== */
  function init() {
    initNav();
    connectSocket();
    initMode();

    $("#btn-start").addEventListener("click", startDetection);
    $("#btn-stop").addEventListener("click", stopDetection);

    $("#btn-refresh-events").addEventListener("click", loadEvents);
    $("#event-limit").addEventListener("change", () => {
      state.currentPage = 1;
      loadEvents();
    });
    $("#prev-page").addEventListener("click", () => {
      if (state.currentPage > 1) {
        state.currentPage--;
        loadEvents();
      }
    });
    $("#next-page").addEventListener("click", () => {
      state.currentPage++;
      loadEvents();
    });

    $("#btn-refresh-stats").addEventListener("click", loadStats);
    $("#stats-hours").addEventListener("change", loadStats);

    $("#btn-refresh-sessions").addEventListener("click", loadSessions);

    console.log("[IRIS] Interface initialized");
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();