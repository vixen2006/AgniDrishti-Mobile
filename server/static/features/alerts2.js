/* AgniDrishti — alert workflow v2, anomaly panel, source explanations.
   Feature module: registers on the window.AGNI bus, owns only its own DOM.
   Backend contracts: /api/alerts2 (+ /status, /history, /archive),
   /api/anomalies, /api/sources/{id}/anomalies, /api/sources/{id}/explain,
   /api/evidence/{source|alert}/{id}. Every fetch fails silently; in mock
   mode (?mock=1) the legacy alerts drawer is left untouched and the other
   sections fall back to small samples under features/mock/. */
(function () {
  "use strict";
  if (!window.AGNI) return;

  var MOCK = typeof window.MOCK_FORCED !== "undefined" && window.MOCK_FORCED;
  var MOCK_DIR = "features/mock/";
  var LEGACY_MATCH_KM = 1.5;   // legacy alert <-> alerts2 key pairing radius

  /* ---------------- shared helpers (app.js globals, guarded) ------------ */

  function $(id) { return document.getElementById(id); }
  function fn(name) { return typeof window[name] === "function" ? window[name] : null; }
  function St() { return window.state || {}; }

  function esc(s) {
    var f = fn("esc");
    if (f) return f(s);
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmt1(v) { var f = fn("fmt1"); return v == null ? "—" : (f ? f(+v) : (Math.round(v * 10) / 10).toFixed(1)); }
  function fmtInt(v) { var f = fn("fmtInt"); return f ? f(v) : (v == null ? "—" : String(v)); }
  function fmtDT(iso) { var f = fn("fmtDT"); return f ? f(iso) : (iso || "—"); }
  function fmtPct(v) { return v == null ? "—" : Math.round(v * 100) + "%"; }
  function toast(msg, ms) { var f = fn("toast"); if (f) f(msg, ms); else console.log("[alerts2]", msg); }
  function reducedMotion() { var f = fn("reducedMotion"); return f ? f() : false; }

  function getJSON(url) {
    var f = fn("fetchJSON");
    if (f) return f(url);
    return fetch(url).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status + " for " + url);
      return r.json();
    });
  }
  function postJSON(url, body) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }
  function mockJSON(name) { return getJSON(MOCK_DIR + name); }

  function kmBetween(lat1, lon1, lat2, lon2) {
    var dLat = (lat2 - lat1) * 111.2;
    var dLon = (lon2 - lon1) * 111.2 * Math.cos(((lat1 + lat2) / 2) * Math.PI / 180);
    return Math.sqrt(dLat * dLat + dLon * dLon);
  }

  function flyTo(lon, lat, zoom, marker) {
    var map = window.map;
    if (!map) return;
    if (marker && window.maplibregl) {
      var fm = window.focusMarker;
      if (!fm) {
        var el = document.createElement("div");
        el.className = "alert-focus";
        fm = window.focusMarker = new maplibregl.Marker({ element: el });
      }
      fm.setLngLat([lon, lat]).addTo(map);
    }
    var view = { center: [lon, lat], zoom: Math.max(map.getZoom(), zoom) };
    if (reducedMotion()) map.jumpTo(view);
    else map.flyTo(Object.assign({ essential: true, speed: 1.4 }, view));
  }

  function clsLabel(cls) {
    var L = window.CLASS_LABELS || {};
    return L[cls] || cls || "—";
  }
  function clsColor(cls) {
    var C = window.CLASS_COLORS || {};
    return C[cls] || C.unclassified || "#8A8F98";
  }
  function stopAll(e) { e.stopPropagation(); }

  /* ---------------- backend capability probe ---------------------------
     One /openapi.json read tells us which feature routers are mounted, so
     missing ones hide cleanly instead of producing 404 noise. When the probe
     itself fails we assume everything is present and rely on per-fetch
     failure handling. */

  var caps = { alerts2: true, anomalies: true, explain: true, evidence: true, probed: false };

  function probeCaps() {
    if (MOCK) { caps = { alerts2: false, anomalies: true, explain: true, evidence: false, probed: true }; return Promise.resolve(caps); }
    return getJSON("/openapi.json").then(function (spec) {
      var paths = Object.keys((spec && spec.paths) || {});
      var has = function (re) { return paths.some(function (p) { return re.test(p); }); };
      caps.alerts2 = has(/^\/api\/alerts2\/?$/);
      caps.anomalies = has(/^\/api\/anomalies\/?$/);
      caps.explain = has(/^\/api\/sources\/\{[^}]+\}\/explain$/);
      caps.evidence = has(/^\/api\/evidence\/source\/\{[^}]+\}$/);
      caps.probed = true;
      return caps;
    }).catch(function () { caps.probed = false; return caps; });
  }

  /* =====================================================================
     1. ALERT WORKFLOW (replaces the legacy drawer body when /api/alerts2 answers)
     ===================================================================== */

  var SEV = window.SEV_LABEL || { 3: "SEV 3 · CRITICAL", 2: "SEV 2 · HIGH", 1: "SEV 1 · WATCH", 0: "SEV 0 · INFO" };
  var STATUS_ORDER = ["open", "new", "acknowledged", "verified", "dismissed"];
  var OPEN_SET = { "new": 1, acknowledged: 1 };

  var A = {
    ready: false,        // we own the drawer body (first /api/alerts2 success)
    live: null,          // /api/alerts2?tier=all&status=open payload
    extra: {},           // status -> payload for verified / dismissed views
    archive: null,       // /api/alerts2/archive payload
    loading: null,       // "extra:<status>" | "archive" | null
    tab: "industrial",   // industrial | other | archive
    filter: "open",      // open | new | acknowledged | verified | dismissed
    selectedKey: null,
    keyByLegacy: {},     // legacy alert id -> alerts2 key (same location)
    legacyByKey: {},
    pending: {},         // key -> true while a status POST is in flight
    bar: null,
    wrapped: false
  };

  function loadAlerts2(isRefresh) {
    if (MOCK || !caps.alerts2) return Promise.resolve(null);
    return getJSON("/api/alerts2?tier=all&status=open").then(function (d) {
      if (!d || !Array.isArray(d.alerts)) throw new Error("bad alerts2 payload");
      A.live = d;
      A.extra = {};
      if (isRefresh) A.archive = null;
      if (!A.ready) takeOver();
      mapLegacy();
      renderAlerts2();
      applyChip();
      return d;
    }).catch(function (err) {
      if (!A.ready) {
        // routers absent (or backend offline) — legacy drawer stays as it is
        if (!/HTTP 404/.test(err.message)) console.warn("[alerts2] unavailable:", err.message);
        caps.alerts2 = false;
      }
      return null;
    });
  }

  /* app.js re-renders the legacy list on refresh/select and rewrites the
     header chip on every stats update; wrapping those two globals keeps the
     v2 view authoritative without editing app.js. Global function
     declarations are writable bindings, so identifier calls inside app.js
     resolve to the wrappers. */
  function takeOver() {
    A.ready = true;
    if (A.wrapped) return;
    A.wrapped = true;
    var origRender = fn("renderAlerts");
    window.renderAlerts = function () {
      if (!A.ready) { if (origRender) origRender.apply(this, arguments); return; }
      syncSelectionFromLegacy();
      renderAlerts2();
    };
    var origStats = fn("updateStatsUI");
    window.updateStatsUI = function () {
      if (origStats) origStats.apply(this, arguments);
      if (A.ready) applyChip();
    };
  }

  function allRows() {
    var rows = [];
    if (A.live) rows = rows.concat(A.live.alerts);
    Object.keys(A.extra).forEach(function (k) { rows = rows.concat(A.extra[k].alerts || []); });
    if (A.archive) rows = rows.concat(A.archive.alerts || []);
    return rows;
  }

  function mapLegacy() {
    A.keyByLegacy = {}; A.legacyByKey = {};
    var legacy = St().alerts || [];
    var rows = allRows();
    legacy.forEach(function (la) {
      var best = null, bestD = LEGACY_MATCH_KM;
      rows.forEach(function (r) {
        var d = kmBetween(la.lat, la.lon, r.lat, r.lon);
        if (d < bestD) { bestD = d; best = r; }
      });
      if (best) { A.keyByLegacy[la.id] = best.key; A.legacyByKey[best.key] = la.id; }
    });
  }

  function syncSelectionFromLegacy() {
    var id = St().selectedAlertId;
    if (id == null) return;
    var key = A.keyByLegacy[id];
    if (!key) {           // legacy list or v2 rows changed since the last pairing
      mapLegacy();
      key = A.keyByLegacy[id];
      if (!key) return;
    }
    A.selectedKey = key;
    var row = allRows().find(function (r) { return r.key === key; });
    if (!row) return;
    // make the selected row visible: switch to its tier tab and a matching filter
    var inArchive = A.archive && (A.archive.alerts || []).some(function (r) { return r.key === key; })
      && !(A.live && A.live.alerts.some(function (r) { return r.key === key; }));
    A.tab = inArchive ? "archive" : row.tier;
    if (!statusMatches(row.status, A.filter)) A.filter = OPEN_SET[row.status] ? "open" : row.status;
  }

  function statusMatches(status, filter) {
    return filter === "open" ? !!OPEN_SET[status] : status === filter;
  }

  function viewRows() {
    var base;
    if (A.tab === "archive") base = A.archive ? (A.archive.alerts || []) : [];
    else if (A.filter === "open" || OPEN_SET[A.filter]) base = A.live ? A.live.alerts : [];
    else base = A.extra[A.filter] ? (A.extra[A.filter].alerts || []) : [];
    return base.filter(function (r) {
      if (A.tab !== "archive" && r.tier !== A.tab) return false;
      return statusMatches(r.status, A.filter);
    }).sort(function (a, b) {
      return (b.severity - a.severity) || (new Date(b.last_seen || b.first_seen) - new Date(a.last_seen || a.first_seen));
    });
  }

  function tierCounts() {
    var base = (A.filter === "open" || OPEN_SET[A.filter]) ? (A.live ? A.live.alerts : [])
      : (A.extra[A.filter] ? A.extra[A.filter].alerts : []);
    var c = { industrial: 0, other: 0 };
    base.forEach(function (r) { if (statusMatches(r.status, A.filter)) c[r.tier === "industrial" ? "industrial" : "other"]++; });
    return c;
  }

  /* fetch whatever the current tab/filter needs but is not cached yet */
  function ensureViewData() {
    var need = null;
    if (A.tab === "archive" && !A.archive) need = "archive";
    else if (A.tab !== "archive" && !OPEN_SET[A.filter] && A.filter !== "open" && !A.extra[A.filter]) need = "extra:" + A.filter;
    if (!need || A.loading === need) return;
    A.loading = need;
    var url = need === "archive" ? "/api/alerts2/archive?days=30"
      : "/api/alerts2?tier=all&status=" + encodeURIComponent(A.filter);
    getJSON(url).then(function (d) {
      if (!d || !Array.isArray(d.alerts)) throw new Error("bad payload");
      if (need === "archive") A.archive = d; else A.extra[A.filter] = d;
      mapLegacy();
    }).catch(function (err) {
      if (need === "archive") A.archive = { alerts: [], error: err.message };
      else A.extra[A.filter] = { alerts: [], error: err.message };
    }).then(function () {
      if (A.loading === need) A.loading = null;
      renderAlerts2();
    });
  }

  /* ---------- drawer rendering ---------- */

  function ensureBar() {
    var drawer = $("alerts-drawer"), list = $("alerts-list");
    if (!drawer || !list) return null;
    if (A.bar && A.bar.isConnected) return A.bar;
    var bar = document.createElement("div");
    bar.className = "a2-bar";
    drawer.insertBefore(bar, list);
    A.bar = bar;
    return bar;
  }

  function renderBar() {
    var bar = ensureBar();
    if (!bar) return;
    var tc = tierCounts();
    var bs = (A.live && A.live.summary && A.live.summary.by_status) || {};
    var openN = (bs["new"] || 0) + (bs.acknowledged || 0);
    var chipCount = function (f) {
      if (f === "open") return openN;
      return bs[f] == null ? null : bs[f];
    };
    var tabs = [
      { id: "industrial", label: "Industrial", n: tc.industrial },
      { id: "other", label: "Other", n: tc.other },
      { id: "archive", label: "Archive", n: null }
    ];
    bar.innerHTML =
      '<div class="a2-tabs" role="tablist" aria-label="Alert tier">' +
        tabs.map(function (t) {
          return '<button role="tab" class="a2-tab' + (A.tab === t.id ? " active" : "") +
            '" data-tab="' + t.id + '" aria-selected="' + (A.tab === t.id) + '">' + t.label +
            (t.n != null ? ' <span class="a2-n">' + fmtInt(t.n) + "</span>" : "") + "</button>";
        }).join("") +
      "</div>" +
      '<div class="a2-chips" role="group" aria-label="Status filter">' +
        STATUS_ORDER.map(function (f) {
          var n = chipCount(f);
          return '<button class="a2-chip' + (A.filter === f ? " active" : "") + '" data-f="' + f +
            '" aria-pressed="' + (A.filter === f) + '">' + f +
            (n != null ? '<span class="a2-n">' + fmtInt(n) + "</span>" : "") + "</button>";
        }).join("") +
      "</div>" +
      '<div class="a2-note">Satellite detections are leads for field verification, not violation findings. ' +
        "Attribution is source-level (nearest registry source), not facility-level.</div>";
    bar.querySelectorAll(".a2-tab").forEach(function (b) {
      b.addEventListener("click", function () {
        A.tab = b.getAttribute("data-tab");
        renderAlerts2();
      });
    });
    bar.querySelectorAll(".a2-chip").forEach(function (b) {
      b.addEventListener("click", function () {
        A.filter = b.getAttribute("data-f");
        renderAlerts2();
      });
    });
  }

  function satsText(a) {
    var sats = (a.satellites || []).slice();
    var s = sats.length ? sats.join("+") : "—";
    if ((a.n_satellites || sats.length) >= 2) s += ' <span class="a2-ok">✓ confirmed</span>';
    else s += ' <span class="a2-dim">single sensor</span>';
    return s;
  }

  function nearestText(a) {
    if (a.nearest_source_id == null && a.nearest_source_km == null) return '<span class="a2-dim">no registry source nearby</span>';
    var name = a.nearest_source_name || ("source #" + a.nearest_source_id);
    var inReg = fn("sourceById") && window.sourceById(+a.nearest_source_id);
    var nm = inReg ? '<span class="lnk" data-src="' + esc(a.nearest_source_id) + '">' + esc(name) + "</span>" : esc(name);
    return "near " + nm + (a.nearest_source_km != null ? " (" + fmt1(a.nearest_source_km) + " km)" : "");
  }

  function actionsFor(a) {
    var acts = [];
    if (a.status === "new") acts.push(["acknowledged", "Acknowledge"], ["verified", "Verified"], ["dismissed", "Dismiss"]);
    else if (a.status === "acknowledged") acts.push(["verified", "Verified"], ["dismissed", "Dismiss"]);
    else if (a.status === "verified") acts.push(["dismissed", "Dismiss"]);
    else if (a.status === "dismissed") acts.push(["new", "Reopen"]);
    return acts;
  }

  function rowHTML(a, selected) {
    var sev = a.severity == null ? 0 : a.severity;
    var reasons = (a.reasons || []).filter(Boolean);
    var place = [a.district, a.state].filter(Boolean).join(", ");
    var pend = A.pending[a.key];
    return '<li class="alert-item a2-row' + (selected ? " selected" : "") + '" tabindex="0" data-key="' + esc(a.key) + '">' +
      '<div class="alert-top">' +
        '<span class="sev sev-' + sev + '">' + (SEV[sev] || ("SEV " + sev)) + "</span>" +
        '<span class="a2-tier a2-tier-' + esc(a.tier) + '">' + esc(a.tier) + "</span>" +
        '<span class="when" title="first seen">' + fmtDT(a.first_seen) + "</span>" +
      "</div>" +
      (a.note ? '<div class="alert-note">' + esc(a.note) + "</div>" : "") +
      '<div class="alert-meta">' + fmtInt(a.n_detections) + " det · max FRP " + fmt1(a.max_frp) + " MW" +
        (a.night ? " · night" : "") + " · " + satsText(a) + "</div>" +
      '<div class="alert-meta">' + nearestText(a) + "</div>" +
      '<div class="a2-foot">' +
        '<span class="a2-place">' + (place ? esc(place) : '<span class="a2-dim">jurisdiction n/a</span>') + "</span>" +
        '<span class="a2-status a2-st-' + esc(a.status) + '">' + esc(a.status) + "</span>" +
      "</div>" +
      (reasons.length ? '<div class="a2-reasons" title="' + esc(reasons.join(" · ")) + '">' + esc(reasons.join(" · ")) + "</div>" : "") +
      '<div class="a2-actions">' +
        actionsFor(a).map(function (x) {
          return '<button class="a2-act" data-status="' + x[0] + '"' + (pend ? " disabled" : "") + ">" + x[1] + "</button>";
        }).join("") +
        (caps.evidence ? '<a class="a2-act a2-ev" href="/api/evidence/alert/' + encodeURIComponent(a.key) +
          '" target="_blank" rel="noopener" title="Print-ready evidence pack (new tab)">Evidence ↗</a>' : "") +
        (a.status_updated_at ? '<span class="a2-upd" title="' + esc(a.status_note || "") + '">' +
          esc(a.status) + " " + fmtDT(a.status_updated_at) + "</span>" : "") +
      "</div>" +
    "</li>";
  }

  function renderAlerts2() {
    var list = $("alerts-list");
    if (!list || !A.ready) return;
    renderBar();
    ensureViewData();
    var rows = viewRows();
    var html = "";
    var loading = A.loading === (A.tab === "archive" ? "archive" : "extra:" + A.filter);
    if (loading) {
      html = '<li class="drawer-empty">Loading ' + (A.tab === "archive" ? "archive (30 d)" : A.filter + " alerts") + "…</li>";
    } else if (!rows.length) {
      var src = A.tab === "archive" ? A.archive : (OPEN_SET[A.filter] || A.filter === "open" ? A.live : A.extra[A.filter]);
      html = '<li class="drawer-empty">' + (src && src.error ? "Unavailable: " + esc(src.error)
        : A.tab === "archive" ? "No " + (A.filter === "open" ? "open" : A.filter) + " alerts in the 30-day archive."
        : "No " + (A.filter === "open" ? "open" : A.filter) + " " + A.tab + "-tier alerts in the last 24 h.") + "</li>";
    } else {
      if (A.tab === "archive") html += '<li class="a2-archive-note">Last 30 days incl. aged-out alerts (last seen &gt; 24 h ago), newest first.</li>';
      html += rows.map(function (a) { return rowHTML(a, a.key === A.selectedKey); }).join("");
    }
    list.innerHTML = html;
    wireRows(list, rows);
    var sel = list.querySelector(".a2-row.selected");
    if (sel && sel.scrollIntoView) sel.scrollIntoView({ block: "nearest" });
  }

  function wireRows(list, rows) {
    var byKey = {};
    rows.forEach(function (r) { byKey[r.key] = r; });
    list.querySelectorAll(".a2-row").forEach(function (li) {
      var a = byKey[li.getAttribute("data-key")];
      if (!a) return;
      li.addEventListener("click", function () { pickAlert(a); });
      li.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickAlert(a); }
      });
      var lnk = li.querySelector(".lnk");
      if (lnk) lnk.addEventListener("click", function (e) {
        e.stopPropagation();
        var props = window.sourceById && window.sourceById(+lnk.getAttribute("data-src"));
        if (props && fn("openSourcePanel")) window.openSourcePanel(props);
      });
      li.querySelectorAll(".a2-act[data-status]").forEach(function (b) {
        b.addEventListener("click", function (e) {
          e.stopPropagation();
          setStatus(a, b.getAttribute("data-status"));
        });
      });
      var ev = li.querySelector(".a2-ev");
      if (ev) ev.addEventListener("click", stopAll);
    });
  }

  function pickAlert(a) {
    A.selectedKey = a.key;
    var legacyId = A.legacyByKey[a.key];
    if (legacyId != null && fn("selectAlert")) {
      window.selectAlert(legacyId);       // flyTo + focus ring + (wrapped) re-render
      return;
    }
    St().selectedAlertId = null;
    renderAlerts2();
    flyTo(a.lon, a.lat, 8.6, true);
  }

  var STATUS_VERB = { acknowledged: "acknowledged", verified: "marked verified", dismissed: "dismissed", "new": "reopened" };

  function setStatus(a, status) {
    if (A.pending[a.key]) return;
    var prev = { status: a.status, status_updated_at: a.status_updated_at, status_note: a.status_note };
    A.pending[a.key] = true;
    // optimistic: every cached copy of this key follows immediately
    allRows().forEach(function (r) {
      if (r.key === a.key) { r.status = status; r.status_updated_at = new Date().toISOString(); }
    });
    bumpSummary(prev.status, status);
    renderAlerts2(); applyChip();
    postJSON("/api/alerts2/" + encodeURIComponent(a.key) + "/status",
      { status: status, note: null, by: "dashboard" }).then(function (upd) {
      if (upd && upd.key === a.key) {
        allRows().forEach(function (r) {
          if (r.key === a.key) Object.assign(r, upd);
        });
      }
      toast("Alert " + (STATUS_VERB[status] || status) + (statusMatches(status, A.filter) ? "" : " — moved out of the “" + A.filter + "” view"));
    }).catch(function (err) {
      allRows().forEach(function (r) { if (r.key === a.key) Object.assign(r, prev); });
      bumpSummary(status, prev.status);
      toast("Status update failed: " + err.message, 5000);
    }).then(function () {
      delete A.pending[a.key];
      renderAlerts2(); applyChip();
    });
  }

  function bumpSummary(from, to) {
    var bs = A.live && A.live.summary && A.live.summary.by_status;
    if (!bs) return;
    if (bs[from] != null) bs[from] = Math.max(0, bs[from] - 1);
    bs[to] = (bs[to] || 0) + 1;
  }

  function applyChip() {
    var chip = $("chip-alerts"), btn = $("chip-alerts-btn");
    if (!chip || !btn || !A.live) return;
    if (St().mode === "replay") return;   // app.js blanks the chip in replay
    var ind = 0, oth = 0;
    A.live.alerts.forEach(function (r) {
      if (!OPEN_SET[r.status]) return;
      if (r.tier === "industrial") ind++; else oth++;
    });
    chip.textContent = fmtInt(ind);
    btn.title = ind + " industrial-tier open · " + oth + " other";
    btn.setAttribute("aria-label", "Alerts: " + btn.title);
    btn.classList.toggle("alerting", ind > 0);
  }

  /* =====================================================================
     2. ANOMALIES PANEL (toolbar2 button)
     ===================================================================== */

  var N = { data: null, promise: null, panel: null, btn: null };

  /* the core app falls back to its mock snapshot when /api is unreachable;
     follow it with our samples (clearly labelled) instead of erroring */
  function sampleMode() { return MOCK || !!St().usedMock; }

  function anomaliesData() {
    if (N.data) return Promise.resolve(N.data);
    if (N.promise) return N.promise;
    var p = sampleMode() ? mockJSON("anomalies.json").then(function (d) { d.sample = true; return d; })
      : (caps.anomalies ? getJSON("/api/anomalies?months=12&min_z=2.5") : Promise.reject(new Error("anomalies router not mounted")));
    N.promise = p.then(function (d) {
      if (!d || !Array.isArray(d.items)) throw new Error("bad anomalies payload");
      N.data = d;
      return d;
    }).catch(function (err) { N.promise = null; throw err; });
    return N.promise;
  }

  function ensurePanel() {
    if (N.panel && N.panel.isConnected) return N.panel;
    var aside = document.createElement("aside");
    aside.id = "anom-panel";
    aside.className = "panel";
    aside.hidden = true;
    aside.setAttribute("aria-label", "Anomalies");
    aside.innerHTML =
      '<div class="drawer-head"><h2>Anomalies</h2>' +
      '<button class="btn-close" id="anom-close" aria-label="Close anomalies panel">✕</button></div>' +
      '<div id="anom-body"></div>';
    document.body.appendChild(aside);
    aside.querySelector("#anom-close").addEventListener("click", closeAnomalies);
    N.panel = aside;
    return aside;
  }

  function setBtnPressed(on) {
    if (N.btn) N.btn.setAttribute("aria-pressed", on ? "true" : "false");
  }

  function toggleAnomalies() {
    var p = ensurePanel();
    if (!p.hidden) { closeAnomalies(); return; }
    if (fn("closeInsights") && $("insights-panel") && !$("insights-panel").hidden) window.closeInsights();
    p.hidden = false;
    setBtnPressed(true);
    var body = $("anom-body");
    body.innerHTML = '<div class="sp-loading">Loading anomalies…</div>';
    anomaliesData().then(function (d) {
      if (p.hidden) return;
      renderAnomalies(d);
    }).catch(function (err) {
      body.innerHTML = '<div class="ins-note">Anomaly detection needs the backend (/api/anomalies): ' +
        esc(err.message) + "</div>";
    });
  }

  function closeAnomalies() {
    if (N.panel) N.panel.hidden = true;
    setBtnPressed(false);
  }

  function kindIcon(k) {
    return k === "dark" ? '<span class="an-ic an-dark" aria-label="gone dark">●</span>'
      : '<span class="an-ic an-surge" aria-label="surge">▲</span>';
  }
  function fmtZ(z) { return (z >= 0 ? "+" : "−") + Math.abs(+z).toFixed(1); }
  function baselineText(it) {
    return fmt1(it.baseline_mean) + "±" + fmt1(it.baseline_std);
  }
  function anomalyLine(it) {
    if (it.kind === "dark") {
      return "0 det for " + (it.months_dark || "≥3") + " mo (to " + esc(it.month) + ") vs baseline " + baselineText(it) + "/mo";
    }
    return esc(it.month) + " · " + fmtInt(it.n) + " vs baseline " + baselineText(it);
  }

  function renderAnomalies(d) {
    var body = $("anom-body");
    if (!body) return;
    var items = d.items || [];
    var nS = items.filter(function (i) { return i.kind !== "dark"; }).length;
    var nD = items.length - nS;
    var parts = [];
    parts.push('<div class="ins-note">' + esc(d.method || "Per-source same-calendar-month baseline across other years; industrial classes only.") +
      (d.sample ? " <strong>(sample data — backend offline)</strong>" : "") + "</div>");
    var w = d.window || {};
    var winTxt = w.from && w.to ? esc(w.from) + " → " + esc(w.to) : "trailing 12 archive months";
    parts.push('<div class="an-summary"><span>' + kindIcon("surge") + " surge " + fmtInt(nS) + "</span>" +
      "<span>" + kindIcon("dark") + " gone dark " + fmtInt(nD) + "</span>" +
      '<span class="a2-dim" title="' + esc(w.note || "") + '">|z| ≥ ' + (d.min_z != null ? d.min_z : 2.5) + " · " + winTxt + "</span></div>");
    if (w.note) parts.push('<div class="a2-method" style="margin:-2px 2px 6px">' + esc(w.note) + "</div>");
    parts.push('<div class="ins-note a2-dim" style="border:0;padding-top:0">A surge is a lead for field verification, not a violation; “dark” for an industrial source means detections stopped, not that the facility closed.</div>');
    if (!items.length) parts.push('<div class="sp-loading">No anomalies above threshold.</div>');
    items.forEach(function (it) {
      parts.push('<div class="ins-row an-row" role="button" tabindex="0" data-sid="' + esc(it.sid) + '">' +
        kindIcon(it.kind) +
        '<span class="ins-main"><span class="ins-name">' + esc(it.name || ("source #" + it.sid)) + "</span>" +
        '<span class="ins-meta"><span class="swatch" style="background:' + clsColor(it.cls) + '"></span>' +
        clsLabel(it.cls) + " · " + anomalyLine(it) + "</span></span>" +
        '<span class="an-z" title="z-score vs own baseline">z ' + fmtZ(it.z) + "</span></div>");
    });
    body.innerHTML = parts.join("");
    var byId = {};
    items.forEach(function (it) { byId[String(it.sid)] = it; });
    body.querySelectorAll(".an-row").forEach(function (row) {
      var go = function () { anomalyGo(byId[row.getAttribute("data-sid")]); };
      row.addEventListener("click", go);
      row.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); go(); }
      });
    });
  }

  function anomalyGo(it) {
    if (!it) return;
    var f = fn("sourceFeatureById") && window.sourceFeatureById(+it.sid);
    if (f && fn("focusSource")) { window.focusSource(f, 11); return; }
    if (it.lon != null) flyTo(it.lon, it.lat, 11, false);
    toast("Source #" + it.sid + " is not in the loaded registry snapshot.");
  }

  /* =====================================================================
     3. SOURCE PANEL ADDITIONS (explanation, MODIS, evidence, anomalies)
     ===================================================================== */

  var FEAT_LABEL = {
    months_per_year: "months / yr", night_frac: "night share", years_active: "years active",
    frp_mean: "FRP mean", frp_max: "FRP max", type2_frac: "type-2 share", n: "detections",
    area_cells: "area (cells)", modis_confirm_frac: "MODIS confirm", season_peak: "season peak",
    season_cv: "season CV", seasonality_cv: "season CV", n_per_year: "det / yr"
  };
  function featLabel(f) { return FEAT_LABEL[f] || String(f).replace(/_/g, " "); }
  function fmtVal(v) {
    if (v == null || isNaN(v)) return "—";
    v = +v;
    if (Math.abs(v) >= 1000) return fmtInt(Math.round(v));
    if (Number.isInteger(v)) return String(v);
    return (Math.round(v * 100) / 100).toString();
  }

  function contributionSVG(rows) {
    var W = 300, rowH = 17, top = 14, labelW = 116, valW = 34;
    var H = top + rowH * rows.length + 4;
    var plotL = labelW + 4, plotR = W - 2, cx = (plotL + plotR) / 2, half = (plotR - plotL) / 2 - valW;
    var maxAbs = Math.max.apply(null, rows.map(function (r) { return Math.abs(+r.contribution) || 0; }).concat([1e-9]));
    var out = ['<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Per-feature contribution to the class probability">'];
    out.push('<text class="ax" x="' + (cx - 6) + '" y="9" text-anchor="end">◀ seasonal</text>');
    out.push('<text class="ax" x="' + (cx + 6) + '" y="9">industrial ▶</text>');
    out.push('<line class="gridline" x1="' + cx + '" y1="' + (top - 2) + '" x2="' + cx + '" y2="' + (H - 2) + '"/>');
    rows.forEach(function (r, i) {
      var y = top + i * rowH, c = +r.contribution || 0;
      var ind = r.direction === "industrial";
      var len = Math.max(1, Math.abs(c) / maxAbs * half);
      var x = ind ? cx : cx - len;
      out.push('<text class="ax-strong" x="2" y="' + (y + 12) + '">' + esc(featLabel(r.feature)) + "</text>");
      out.push('<text class="ax" x="' + labelW + '" y="' + (y + 12) + '" text-anchor="end">' + esc(fmtVal(r.value)) + "</text>");
      out.push('<rect class="' + (ind ? "a2-bar-ind" : "a2-bar-sea") + '" x="' + x.toFixed(1) + '" y="' + (y + 3) +
        '" width="' + len.toFixed(1) + '" height="' + (rowH - 6) + '" rx="1.5"/>');
      var lab = (ind ? "+" : "−") + Math.abs(c).toFixed(2);
      out.push(ind
        ? '<text class="ax" x="' + (cx + len + 3).toFixed(1) + '" y="' + (y + 12) + '">' + lab + "</text>"
        : '<text class="ax" x="' + (cx - len - 3).toFixed(1) + '" y="' + (y + 12) + '" text-anchor="end">' + lab + "</text>");
    });
    out.push("</svg>");
    return out.join("");
  }

  function explainHTML(ex, p) {
    var proba = ex.proba || {};
    var pi = proba.persistent_industrial, ps = proba.seasonal_combustion;
    var parts = ['<div class="chart-block a2-explain"><h3>Explanation — why this class</h3>'];
    if (ex.label_override) {
      parts.push('<div class="a2-callout">Class shown (' + esc(clsLabel(ex.display_cls || p.cls)) +
        ") comes from an external registry label" + (p.label_source ? " (" + esc(p.label_source) + ")" : "") +
        "; the model’s own call is <strong>" + esc(ex.predicted || "—") + "</strong>.</div>");
    }
    parts.push('<div class="a2-proba">model: persistent industrial <b>' + fmtPct(pi) + "</b> · seasonal combustion <b>" + fmtPct(ps) + "</b></div>");
    var reasons = (ex.top_reasons || []).slice(0, 3);
    if (reasons.length) parts.push('<ul class="a2-reasons-list">' + reasons.map(function (r) { return "<li>" + esc(r) + "</li>"; }).join("") + "</ul>");
    var rows = (ex.contributions || []).slice().sort(function (a, b) { return Math.abs(b.contribution) - Math.abs(a.contribution); }).slice(0, 10);
    if (rows.length) parts.push('<div class="chart-wrap">' + contributionSVG(rows) + "</div>");
    parts.push('<div class="a2-method">' + esc(ex.method || "method unspecified") + "</div></div>");
    return parts.join("");
  }

  function modisHTML(frac, n) {
    if (frac == null || isNaN(frac)) return "";
    return '<div class="a2-modis"><span class="a2-modis-k">MODIS confirmation</span> ' + fmtPct(+frac) + " of active months" +
      (n != null ? " · " + fmtInt(+n) + " MODIS det" : "") +
      '<div class="a2-method">1 km MODIS detections within the 3×3-cell neighbourhood; independent sensor, 2015–2024.</div></div>';
  }

  function sourceAnomaliesHTML(items) {
    if (!items || !items.length) return "";
    return '<div class="chart-block a2-src-anoms"><h3>Anomalies — this source</h3>' +
      items.slice(0, 6).map(function (it) {
        return '<div class="a2-anom-mini">' + kindIcon(it.kind) + '<span class="a2-anom-txt">' + anomalyLine(it) +
          '</span><span class="an-z">z ' + fmtZ(it.z) + "</span></div>";
      }).join("") +
      (items.length > 6 ? '<div class="a2-dim a2-method">+' + (items.length - 6) + " more in the Anomalies panel</div>" : "") +
      '<div class="a2-method">same-calendar-month baseline from this source’s other years</div></div>';
  }

  function explainPromise(id) {
    if (sampleMode()) return mockJSON("explain.json").then(function (d) {
      if (!d || !d[String(id)]) throw new Error("no sample");
      return d[String(id)];
    });
    if (!caps.explain) return Promise.reject(new Error("explain router not mounted"));
    return getJSON("/api/sources/" + id + "/explain");
  }

  function sourceAnomaliesPromise(id) {
    if (sampleMode()) return anomaliesData().then(function (d) {
      return { items: d.items.filter(function (i) { return +i.sid === +id; }) };
    });
    if (!caps.anomalies) return Promise.reject(new Error("anomalies router not mounted"));
    return getJSON("/api/sources/" + id + "/anomalies");
  }

  function onSourcePanel(ev) {
    var p = ev && ev.props, body = ev && ev.body;
    if (!p || !body || p.id == null) return;
    var id = +p.id;

    // evidence pack — sits with the other panel action (View on satellite)
    if (caps.evidence && !MOCK) {
      var evb = document.createElement("a");
      evb.className = "a2-evidence";
      evb.href = "/api/evidence/source/" + id;
      evb.target = "_blank"; evb.rel = "noopener";
      evb.title = "Print-ready evidence pack for this source (new tab)";
      evb.textContent = "Evidence pack ↗";
      var sat = body.querySelector(".sp-sat");
      if (sat) sat.insertAdjacentElement("afterend", evb); else body.appendChild(evb);
    }

    var sec = document.createElement("div");
    sec.className = "a2-sp";
    body.appendChild(sec);
    var modisFrac = p.modis_confirm_frac, modisN = p.modis_n;
    var slots = { modis: "", explain: "", anoms: "" };
    var paint = function () {
      if (!sec.isConnected) return;   // panel moved on to another source
      sec.innerHTML = slots.modis + slots.explain + slots.anoms;
    };
    slots.modis = modisHTML(modisFrac, modisN);
    paint();

    explainPromise(id).then(function (ex) {
      if (!ex || !Array.isArray(ex.contributions)) return;
      slots.explain = explainHTML(ex, p);
      if (!slots.modis && ex.modis_confirm_frac != null) slots.modis = modisHTML(ex.modis_confirm_frac, modisN);
      paint();
    }).catch(function () { /* no explanation for this source */ });

    sourceAnomaliesPromise(id).then(function (d) {
      if (!d || !Array.isArray(d.items) || !d.items.length) return;
      slots.anoms = sourceAnomaliesHTML(d.items);
      paint();
    }).catch(function () { /* none */ });
  }

  /* =====================================================================
     wiring
     ===================================================================== */

  /* small public surface for other modules (and debugging):
     AGNI.alerts2.select(key) highlights + flies to an alert by key,
     AGNI.alerts2.reload() refetches, .data() returns the open payload. */
  AGNI.alerts2 = {
    ready: function () { return A.ready; },
    data: function () { return A.live; },
    reload: function () { return loadAlerts2(true); },
    select: function (key) {
      var row = allRows().find(function (r) { return r.key === key; });
      if (row) { $("alerts-drawer").hidden = false; pickAlert(row); }
      return !!row;
    },
    _debug: function () {
      return { tab: A.tab, filter: A.filter, selectedKey: A.selectedKey,
               keyByLegacy: A.keyByLegacy, nLive: A.live ? A.live.alerts.length : null };
    }
  };

  var booted = false;
  AGNI.on("dataLoaded", function () {
    if (booted) return;
    booted = true;
    probeCaps().then(function () { loadAlerts2(false); });
  });
  AGNI.on("refreshed", function () {
    if (!A.ready) return;
    loadAlerts2(true);
  });
  AGNI.on("sourcePanel", onSourcePanel);

  N.btn = AGNI.addButton({
    id: "btn-anomalies",
    label: "Anomalies",
    title: "Surges and gone-dark months vs each source's own seasonal baseline",
    pressed: false,
    onClick: toggleAnomalies
  });

  // opening Insights takes the same slot on the right — yield to it
  var insBtn = $("btn-insights");
  if (insBtn) insBtn.addEventListener("click", function () {
    var ip = $("insights-panel");
    if (ip && ip.hidden === false) closeAnomalies();
    else setTimeout(function () { if (ip && !ip.hidden) closeAnomalies(); }, 0);
  });

  // Escape closes the anomalies panel (before app.js's own Escape chain)
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !N.panel || N.panel.hidden) return;
    var sp = $("source-panel"), mm = $("model-modal");
    if ((sp && !sp.hidden) || (mm && !mm.hidden)) return;   // those stack above us
    closeAnomalies();
    e.stopPropagation();
  }, true);
})();
