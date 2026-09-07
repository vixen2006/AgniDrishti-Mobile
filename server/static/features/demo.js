/* AgniDrishti — guided demo · "Ask" natural-language query · onboarding tour
   · keyboard shortcuts & camera bookmarks.

   Feature module: registers through window.AGNI and drives app.js only via
   its public globals (state, map, setMode, setBasemap, setView3d, openTimeline,
   closeTimeline, toggleInsights, openSourcePanel, viewOnSatellite, api, toast…).
   Works in mock mode (index.html?mock=1); every fetch goes through api() which
   falls back to the mock payloads, and the KPI scene has a static fallback. */
(function () {
  "use strict";
  if (!window.AGNI) return;

  var G = window;
  var $ = function (id) { return document.getElementById(id); };
  var noop = function () {};

  function has(name) { return typeof G[name] === "function"; }
  function rm() {
    return has("reducedMotion") ? G.reducedMotion()
      : matchMedia("(prefers-reduced-motion: reduce)").matches;
  }
  function say(msg, ms) { if (has("toast")) G.toast(msg, ms); }
  function esc(s) {
    if (has("esc")) return G.esc(s);
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmtInt(v) {
    if (has("fmtInt")) return G.fmtInt(v);
    return v == null ? "—" : String(v);
  }
  var CLASS_LABELS = G.CLASS_LABELS || {
    flare: "Gas flare", heavy_industry: "Heavy industry", kiln: "Brick kiln",
    agri_seasonal: "Agri (seasonal)", unclassified: "Unclassified"
  };
  var CLASS_COLORS = G.CLASS_COLORS || {};
  var CLASS_ORDER = G.CLASS_ORDER || ["flare", "heavy_industry", "kiln", "agri_seasonal", "unclassified"];

  /* strip diacritics ("Gujarāt" -> "gujarat") and squash punctuation */
  function norm(s) {
    return String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "")
      .toLowerCase().replace(/[^a-z0-9&#\s]/g, " ").replace(/\s+/g, " ").trim();
  }

  /* ------------------------------------------------------------------ */
  /* camera helpers                                                      */
  /* ------------------------------------------------------------------ */

  function cam(view, speed) {
    var map = G.map;
    if (!map) return;
    var v = Object.assign({}, view);
    // a flight that starts mid-way through the 3D toggle's pitch ease would
    // otherwise freeze the camera at a half-tilted angle
    var on3d = !!(G.state && G.state.view3d);
    if (v.pitch === undefined) v.pitch = on3d ? (G.PITCH_3D || 58) : 0;
    if (v.bearing === undefined && !on3d) v.bearing = 0;
    if (rm()) { map.jumpTo(v); return; }
    map.flyTo(Object.assign({ essential: true, speed: speed || 1.0, curve: 1.3 }, v));
  }
  function fitPoints(coords, maxZoom) {
    var map = G.map;
    if (!map || !coords.length) return;
    if (coords.length === 1) { cam({ center: coords[0], zoom: maxZoom || 10 }); return; }
    var w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
    coords.forEach(function (c) {
      w = Math.min(w, c[0]); e = Math.max(e, c[0]);
      s = Math.min(s, c[1]); n = Math.max(n, c[1]);
    });
    map.fitBounds([[w, s], [e, n]], {
      padding: { top: 90, bottom: 90, left: 260, right: 360 },
      maxZoom: maxZoom || 10, duration: rm() ? 0 : 1400, essential: true
    });
  }

  var BOOKMARKS = [
    { key: "1", name: "National view", center: [78.5, 22.5], zoom: 4.6 },
    { key: "2", name: "Jharia coalfield", center: [86.41, 23.75], zoom: 10 },
    { key: "3", name: "Punjab stubble belt", center: [75.5, 30.5], zoom: 6.5 },
    { key: "4", name: "Jamnagar refinery flares", center: [69.86, 22.35], zoom: 11 },
    { key: "5", name: "NCR brick-kiln belt", center: [77.4, 28.6], zoom: 9 },
    { key: "6", name: "Odisha industrial belt", center: [85.2, 21.0], zoom: 8 }
  ];
  function goBookmark(i) {
    var b = BOOKMARKS[i];
    if (!b || !G.map) return;
    cam({ center: b.center, zoom: b.zoom }, 1.2);
    say("Bookmark " + b.key + " — " + b.name, 1800);
  }

  /* ------------------------------------------------------------------ */
  /* shared data helpers                                                 */
  /* ------------------------------------------------------------------ */

  var lastPanelProps = null;            // what the source panel last showed
  AGNI.on("sourcePanel", function (p) { if (p && p.props) lastPanelProps = p.props; });

  function sources() {
    return (G.state && G.state.sources && G.state.sources.features) || [];
  }
  function featureById(id) {
    return sources().find(function (f) { return f.properties.id === id; }) || null;
  }
  /* the source the demo and the tour open: sid 80 (Jharia, GIHS) when present,
     otherwise the busiest heavy-industry source in the loaded registry */
  function demoSource() {
    var f80 = featureById(80);
    if (f80 && f80.properties.cls === "heavy_industry") return f80;
    var best = null;
    sources().forEach(function (f) {
      if (f.properties.cls !== "heavy_industry") return;
      if (!best || (+f.properties.n || 0) > (+best.properties.n || 0)) best = f;
    });
    return best || f80 || sources()[0] || null;
  }

  /* class visibility goes through the legend checkboxes so app.js keeps
     state.enabled and the layer filters in sync; falls back to state+filter */
  function setClasses(wantSet) {
    var boxes = document.querySelectorAll("#legend-classes input[data-cls]");
    if (boxes.length) {
      boxes.forEach(function (inp) {
        var want = wantSet.has(inp.getAttribute("data-cls"));
        if (inp.checked !== want) {
          inp.checked = want;
          inp.dispatchEvent(new Event("change", { bubbles: true }));
        }
      });
      return;
    }
    if (!G.state) return;
    G.state.enabled = new Set(wantSet);
    if (G.map && has("classFilterExpr")) {
      ["src-circles", "src-columns"].forEach(function (l) {
        if (G.map.getLayer(l)) G.map.setFilter(l, G.classFilterExpr());
      });
    }
  }
  function setLiveVisible(on) {
    var t = $("toggle-live");
    if (t && t.checked !== on) {
      t.checked = on;
      t.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }
  function timelineOpen() { var b = $("timeline-bar"); return !!b && !b.hidden; }
  function insightsOpen() { var p = $("insights-panel"); return !!p && !p.hidden; }
  function ensureInsights(open) {
    if (insightsOpen() === open) return;
    if (open) { if (has("toggleInsights")) G.toggleInsights(); }
    else if (has("closeInsights")) G.closeInsights();
    else if (has("toggleInsights")) G.toggleInsights();
  }
  function closeSourcePanel() { var p = $("source-panel"); if (p) p.hidden = true; }
  function closeAlerts() { var d = $("alerts-drawer"); if (d) d.hidden = true; }
  function tlStep(ym) {
    var t = G.state && G.state.timeline, d = t && t.data;
    if (!d || !d.months) return false;
    var i = d.months.indexOf(ym);
    if (i < 0) return false;
    var sl = $("tl-slider");
    if (!sl) return false;
    sl.value = i;
    sl.dispatchEvent(new Event("input", { bubbles: true }));  // pauses + sets month
    return true;
  }

  /* warm the caches app.js reads (state.replay / timeline.data / insights /
     metrics) so every demo transition is synchronous and abort-safe */
  function prefetch() {
    var s = G.state;
    if (!s || !has("api")) return Promise.resolve();
    var jobs = [];
    if (!s.replay) jobs.push(G.api("replay", "/api/replay").then(function (r) {
      if (r && r.geojson && !s.replay) s.replay = r;
    }).catch(noop));
    if (!s.timeline.data) jobs.push(G.api("timeline", "/api/timeline").then(function (d) {
      if (d && Array.isArray(d.months) && d.months.length && Array.isArray(d.totals) &&
          d.sources && !s.timeline.data) s.timeline.data = d;
    }).catch(noop));
    if (!s.insights) jobs.push(G.api("insights", "/api/insights").then(function (d) {
      if (d && d.counts && !s.insights) s.insights = d;
    }).catch(noop));
    if (!s.metrics) jobs.push(G.api("metrics", "/api/metrics").then(function (m) {
      if (m && !s.metrics) s.metrics = m;
    }).catch(noop));
    return Promise.all(jobs);
  }

  /* ------------------------------------------------------------------ */
  /* 1. guided demo                                                      */
  /* ------------------------------------------------------------------ */

  var NATIONAL_FLAT = { center: [78.5, 22.5], zoom: 4.6, pitch: 0, bearing: 0 };
  var NATIONAL_3D = { center: [78.5, 22.0], zoom: 4.7, pitch: 58, bearing: -10 };

  function kpiCaption() {
    var s = G.state || {};
    var m = s.metrics;
    var acc = m && m.holdout_report && m.holdout_report.accuracy;
    var n = (m && m.n_sources) || (s.stats && s.stats.n_sources) || 3074;
    var accTxt = (acc != null && isFinite(acc)) ? (acc * 100).toFixed(1) + "%" : "99%";
    return accTxt + " holdout accuracy · " + fmtInt(n) + " sources classified · " +
      "near-real-time: ≤3 h measured latency · ₹0 data cost. " +
      "Open data end to end — every call explainable, every lead field-verifiable.";
  }

  function sceneTwoCaption(p) {
    if (!p) return "Each source carries a 10-year signature — months active per year, night share, fire power, seasonality — that no single detection can show.";
    var mpy = p.months_per_year != null ? (Math.round(+p.months_per_year * 10) / 10) : null;
    var yrs = p.years_active;
    var night = p.night_frac != null ? Math.round(+p.night_frac * 100) + "%" : null;
    var who = /jharia|coal/i.test(p.name || "") || (p.subtype && /coal/i.test(p.subtype))
      ? "Jharia coalfield" : (p.name || ("Source #" + p.id));
    return who + " — the classifier reads a 10-year signature: active " +
      (mpy != null ? mpy + " of 12 months a year" : "year-round") +
      (yrs ? " across " + yrs + " years" : "") +
      (night ? ", " + night + " of detections at night" : "") +
      ". That is industry, not a harvest.";
  }

  var SCENES = [
    {
      title: "Cold open", dur: 4000,
      caption: "Every dot is a fire NASA saw in the last 24 hours. FIRMS shows dots — it cannot tell you what any of them is.",
      run: function () {
        if (has("closeTimeline") && timelineOpen()) G.closeTimeline();
        if (has("setView3d")) G.setView3d(false);
        if (has("setMode")) G.setMode("live");
        if (has("setBasemap")) G.setBasemap("map");
        ensureInsights(false); closeSourcePanel(); closeAlerts();
        if (has("closeModelModal") && $("model-modal") && !$("model-modal").hidden) G.closeModelModal();
        setLiveVisible(true);
        cam(NATIONAL_FLAT, 1.2);
      }
    },
    {
      title: "Classification reveal", dur: 6000,
      caption: function (ctx) { return sceneTwoCaption(ctx.src && ctx.src.properties); },
      run: function (ctx) {
        setClasses(new Set(CLASS_ORDER));
        var f = ctx.src;
        cam({ center: f ? f.geometry.coordinates : [86.41, 23.75], zoom: 9, pitch: 0, bearing: 0 }, 1.1);
        if (f && has("openSourcePanel")) G.openSourcePanel(f.properties);
      }
    },
    {
      title: "Satellite proof", dur: 6000,
      caption: "Satellite proof: high-resolution imagery under the same detections shows the pits and seams. The signature said industry; the imagery agrees — a source-level lead, not a factory-level finding.",
      run: function (ctx) {
        var f = ctx.src;
        if (f && has("viewOnSatellite")) G.viewOnSatellite(f.properties);
        else if (has("setBasemap")) G.setBasemap("sat");
      }
    },
    {
      title: "Peak-season replay", dur: 6000,
      caption: "Peak-season replay, November. Same satellite, same dots — the classifier separates the season from the industry that burns all year.",
      run: function () {
        closeSourcePanel();
        if (has("setBasemap")) G.setBasemap("map");
        if (has("setMode")) G.setMode("replay");
        cam({ center: [75.5, 30.5], zoom: 6.5, pitch: 0, bearing: 0 }, 1.0);
      }
    },
    {
      title: "Thermal skyline", dur: 10000,
      caption: "Ten years as a skyline — each column is a source, its height that month's detections. June 2019: monsoon, the farms are quiet, industry keeps burning…",
      run: function (ctx) {
        if (has("setMode")) G.setMode("live");
        if (has("setView3d")) G.setView3d(true);
        cam(NATIONAL_3D, 0.9);
        if (has("openTimeline")) G.openTimeline();
        ctx.whenTimeline(function () { tlStep("2019-06"); });
      },
      steps: [{
        at: 5000,
        caption: "…November 2019: the stubble season lights up the north for a few weeks. The industrial skyline has not moved.",
        run: function (ctx) { ctx.whenTimeline(function () { tlStep("2019-11"); }); }
      }]
    },
    {
      title: "Change intelligence", dur: 5000,
      caption: "Change intelligence: sources newly active in 2024 and sources gone dark — leads for a field visit, not conclusions. An agri source going dark means a changed burning practice, not a shutdown.",
      run: function () {
        if (has("closeTimeline")) G.closeTimeline();
        if (has("setView3d")) G.setView3d(false);
        cam(NATIONAL_FLAT, 1.0);
        ensureInsights(true);
      }
    },
    {
      title: "What it adds up to", dur: 6000,
      caption: function () { return kpiCaption(); },
      run: function () {
        ensureInsights(false); closeSourcePanel(); closeAlerts();
      }
    }
  ];

  var demo = {
    running: false, paused: false, idx: -1, sceneStart: 0, pausedAt: 0,
    fired: null, ticker: null, snap: null, src: null, polls: [], btn: null
  };

  var capEl = null;
  function buildCaption() {
    if (capEl) return capEl;
    capEl = document.createElement("div");
    capEl.id = "agni-cap";
    capEl.hidden = true;
    capEl.setAttribute("role", "status");
    capEl.setAttribute("aria-live", "polite");
    capEl.innerHTML =
      '<div class="cap-top"><span class="cap-brand">AgniDrishti · guided demo</span>' +
      '<span class="cap-count" id="agni-cap-count"></span></div>' +
      '<div class="cap-title" id="agni-cap-title"></div>' +
      '<div class="cap-text" id="agni-cap-text"></div>' +
      '<div class="cap-progress"><i id="agni-cap-bar"></i></div>' +
      '<div class="cap-ctl">' +
        '<button type="button" data-act="back" title="Previous scene (←)">‹ Back</button>' +
        '<button type="button" data-act="pause" id="agni-cap-pause" title="Pause / resume (Space)">Pause</button>' +
        '<button type="button" data-act="next" title="Next scene (→)">Next ›</button>' +
        '<span class="cap-spacer"></span>' +
        '<button type="button" data-act="stop" class="cap-stop" title="Stop and restore the view (Esc)">Stop <kbd>Esc</kbd></button>' +
      "</div>";
    capEl.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-act]");
      if (!b) return;
      var act = b.getAttribute("data-act");
      if (act === "stop") stopDemo("Demo stopped — view restored");
      else if (act === "next") nextScene();
      else if (act === "back") prevScene();
      else if (act === "pause") togglePause();
    });
    document.body.appendChild(capEl);
    return capEl;
  }

  function snapshot() {
    var s = G.state, map = G.map;
    var sp = $("source-panel"), ins = $("insights-panel"), al = $("alerts-drawer"), mm = $("model-modal");
    return {
      mode: s.mode, basemap: s.basemap, view3d: s.view3d,
      timelineOpen: timelineOpen(), tlIdx: s.timeline.idx, tlPlaying: s.timeline.playing,
      enabled: new Set(s.enabled), liveVisible: s.liveVisible,
      panels: {
        source: !!sp && !sp.hidden, insights: !!ins && !ins.hidden,
        alerts: !!al && !al.hidden, model: !!mm && !mm.hidden
      },
      sourceProps: lastPanelProps,
      camera: map ? {
        center: map.getCenter(), zoom: map.getZoom(),
        pitch: map.getPitch(), bearing: map.getBearing()
      } : null
    };
  }

  function restore(snap) {
    if (!snap) return;
    var map = G.map;
    if (map) { try { map.stop(); } catch (e) { /* no-op */ } }
    if (has("closeTimeline") && !snap.timelineOpen && timelineOpen()) G.closeTimeline();
    if (has("setMode")) G.setMode(snap.mode);
    if (has("setBasemap")) G.setBasemap(snap.basemap);
    if (has("setView3d")) G.setView3d(snap.view3d);
    setClasses(snap.enabled);
    setLiveVisible(snap.liveVisible);
    if (snap.timelineOpen && has("openTimeline")) {
      G.openTimeline();
      var sl = $("tl-slider");
      if (sl && G.state.timeline.data) {
        sl.value = snap.tlIdx;
        sl.dispatchEvent(new Event("input", { bubbles: true }));
        if (snap.tlPlaying && has("timelinePlay")) G.timelinePlay();
      }
    }
    // panels
    if (snap.panels.source && snap.sourceProps && has("openSourcePanel")) {
      G.openSourcePanel(snap.sourceProps);
    } else {
      closeSourcePanel();
    }
    ensureInsights(snap.panels.insights);
    var al = $("alerts-drawer");
    if (al) al.hidden = !snap.panels.alerts;
    var mm = $("model-modal");
    if (mm) {
      if (snap.panels.model && mm.hidden && has("openModelModal")) G.openModelModal();
      else if (!snap.panels.model && !mm.hidden && has("closeModelModal")) G.closeModelModal();
    }
    // camera last: jumpTo cancels the pitch ease setView3d started
    if (map && snap.camera) {
      map.jumpTo({
        center: snap.camera.center, zoom: snap.camera.zoom,
        pitch: snap.camera.pitch, bearing: snap.camera.bearing
      });
    }
    // belt & braces: a replay fetch that resolves late could flip the mode
    setTimeout(function () {
      if (!demo.running && G.state && G.state.mode !== snap.mode && has("setMode")) G.setMode(snap.mode);
    }, 2500);
  }

  function ctxFor() {
    return {
      src: demo.src,
      whenTimeline: function (fn) {
        // wait for state.timeline.data (prefetched → immediate); polls are
        // cleared on stop so a late resolve can never touch a restored view
        var tries = 0;
        var id = setInterval(function () {
          tries++;
          var ok = G.state && G.state.timeline.data && !$("tl-slider").disabled && timelineOpen();
          if (ok || tries > 40 || !demo.running) {
            clearInterval(id);
            if (ok && demo.running) fn();
          }
        }, 100);
        demo.polls.push(id);
      }
    };
  }
  function clearPolls() {
    demo.polls.forEach(clearInterval);
    demo.polls = [];
  }

  function setCaption(text, title, idx) {
    var el = buildCaption();
    $("agni-cap-count").textContent = "Scene " + (idx + 1) + " / " + SCENES.length;
    $("agni-cap-title").textContent = title || "";
    $("agni-cap-text").textContent = text || "";
  }

  function enterScene(i) {
    if (!demo.running) return;
    if (i >= SCENES.length) { finishDemo(); return; }
    if (i < 0) i = 0;
    clearPolls();
    demo.idx = i;
    demo.fired = {};
    demo.sceneStart = performance.now();
    if (demo.paused) { demo.pausedAt = demo.sceneStart; }
    var sc = SCENES[i];
    var ctx = ctxFor();
    var text = typeof sc.caption === "function" ? sc.caption(ctx) : sc.caption;
    setCaption(text, sc.title, i);
    var bar = $("agni-cap-bar");
    bar.style.transition = "none";
    bar.style.width = "0%";
    try { sc.run(ctx); } catch (e) { console.error("[demo] scene " + (i + 1), e); }
  }
  function nextScene() { if (demo.running) enterScene(demo.idx + 1); }
  function prevScene() { if (demo.running) enterScene(Math.max(0, demo.idx - 1)); }

  function tick() {
    if (!demo.running || demo.paused) return;
    var sc = SCENES[demo.idx];
    if (!sc) return;
    var elapsed = performance.now() - demo.sceneStart;
    var bar = $("agni-cap-bar");
    if (bar) bar.style.width = Math.min(100, (elapsed / sc.dur) * 100).toFixed(1) + "%";
    (sc.steps || []).forEach(function (st, k) {
      if (demo.fired[k] || elapsed < st.at) return;
      demo.fired[k] = true;
      if (st.caption) $("agni-cap-text").textContent = st.caption;
      try { if (st.run) st.run(ctxFor()); } catch (e) { console.error("[demo] step", e); }
    });
    if (elapsed >= sc.dur) nextScene();
  }

  function togglePause() {
    if (!demo.running) return;
    demo.paused = !demo.paused;
    var b = $("agni-cap-pause");
    if (demo.paused) {
      demo.pausedAt = performance.now();
      if (b) b.textContent = "Resume";
      capEl.classList.add("paused");
    } else {
      demo.sceneStart += performance.now() - demo.pausedAt;
      if (b) b.textContent = "Pause";
      capEl.classList.remove("paused");
    }
  }

  function startDemo() {
    if (demo.running) { stopDemo("Demo stopped — view restored"); return; }
    if (!G.state || !G.state.sources) { say("Data still loading — try the demo in a moment", 3000); return; }
    closeAsk(); closeHelp(); if (tour.open) endTour(false);
    demo.snap = snapshot();
    demo.src = demoSource();
    demo.running = true;
    demo.paused = false;
    demo.idx = -1;
    if (demo.btn) demo.btn.setAttribute("aria-pressed", "true");
    document.body.classList.add("agni-demo-on");
    buildCaption().hidden = false;
    capEl.classList.remove("paused");
    var pb = $("agni-cap-pause"); if (pb) pb.textContent = "Pause";
    prefetch();                       // scene 1 needs nothing; later scenes do
    demo.ticker = setInterval(tick, 100);
    enterScene(0);
    AGNI.emit("demo", { running: true });
  }

  function teardownDemo() {
    clearInterval(demo.ticker);
    demo.ticker = null;
    clearPolls();
    demo.running = false;
    demo.paused = false;
    demo.idx = -1;
    if (capEl) capEl.hidden = true;
    if (demo.btn) demo.btn.setAttribute("aria-pressed", "false");
    document.body.classList.remove("agni-demo-on");
    AGNI.emit("demo", { running: false });
  }
  function stopDemo(msg) {
    if (!demo.running) return;
    var snap = demo.snap;
    teardownDemo();
    restore(snap);
    demo.snap = null;
    if (msg) say(msg, 2600);
  }
  function finishDemo() { stopDemo("Demo finished — your previous view is back"); }

  /* ------------------------------------------------------------------ */
  /* 2. "Ask" — natural-language query over the loaded data              */
  /* ------------------------------------------------------------------ */

  /* name, approx. centre, zoom — used when neither AGNI.stateFocus nor a
     per-source "state" property is available (e.g. mock mode) */
  var STATES = [
    ["Andaman and Nicobar Islands", 92.8, 11.5, 6.0], ["Andhra Pradesh", 80.0, 15.9, 6.2],
    ["Arunachal Pradesh", 94.5, 28.1, 6.6], ["Assam", 92.9, 26.1, 6.8], ["Bihar", 85.8, 25.9, 7.0],
    ["Chandigarh", 76.78, 30.73, 11.0], ["Chhattisgarh", 82.0, 21.2, 6.4], ["Delhi", 77.09, 28.64, 9.4],
    ["Dadra and Nagar Haveli and Daman and Diu", 72.9, 20.3, 9.0], ["Goa", 74.0, 15.35, 9.0],
    ["Gujarat", 71.3, 22.4, 6.3], ["Haryana", 76.1, 29.2, 7.2], ["Himachal Pradesh", 77.3, 31.8, 7.2],
    ["Jammu and Kashmir", 75.1, 33.7, 6.9], ["Jharkhand", 85.6, 23.7, 7.0], ["Karnataka", 76.3, 15.0, 6.2],
    ["Kerala", 76.2, 10.5, 6.8], ["Ladakh", 77.5, 34.5, 6.4], ["Lakshadweep", 72.9, 10.5, 7.0],
    ["Madhya Pradesh", 78.4, 23.9, 5.9], ["Maharashtra", 76.8, 18.9, 6.0], ["Manipur", 93.9, 24.7, 8.0],
    ["Meghalaya", 91.3, 25.5, 7.8], ["Mizoram", 92.9, 23.3, 7.8], ["Nagaland", 94.3, 26.1, 8.0],
    ["Odisha", 84.5, 20.4, 6.5], ["Puducherry", 79.8, 11.94, 10.0], ["Punjab", 75.4, 31.0, 7.2],
    ["Rajasthan", 73.9, 26.6, 5.9], ["Sikkim", 88.5, 27.6, 9.0], ["Tamil Nadu", 78.3, 10.9, 6.4],
    ["Telangana", 79.3, 17.9, 6.8], ["Tripura", 91.7, 23.7, 8.3], ["Uttar Pradesh", 80.9, 27.0, 6.2],
    ["Uttarakhand", 79.3, 30.1, 7.3], ["West Bengal", 87.8, 24.0, 6.4]
  ];
  var STATE_ALIASES = {
    "up": "Uttar Pradesh", "mp": "Madhya Pradesh", "tn": "Tamil Nadu", "ap": "Andhra Pradesh",
    "wb": "West Bengal", "hp": "Himachal Pradesh", "jk": "Jammu and Kashmir", "j&k": "Jammu and Kashmir",
    "uk": "Uttarakhand", "cg": "Chhattisgarh", "ts": "Telangana", "ka": "Karnataka", "mh": "Maharashtra",
    "bengal": "West Bengal", "orissa": "Odisha", "new delhi": "Delhi", "nct of delhi": "Delhi",
    "chattisgarh": "Chhattisgarh", "pondicherry": "Puducherry", "andaman": "Andaman and Nicobar Islands",
    "daman": "Dadra and Nagar Haveli and Daman and Diu", "kashmir": "Jammu and Kashmir",
    "uttaranchal": "Uttarakhand", "bangalore": "Karnataka", "mumbai": "Maharashtra", "chennai": "Tamil Nadu",
    "kolkata": "West Bengal", "hyderabad": "Telangana", "ahmedabad": "Gujarat"
  };
  var REGIONS = {
    "ncr": { name: "NCR", center: [77.4, 28.6], zoom: 8 },
    "national capital region": { name: "NCR", center: [77.4, 28.6], zoom: 8 },
    "jharia": { name: "Jharia coalfield", center: [86.41, 23.75], zoom: 10 },
    "dhanbad": { name: "Jharia coalfield", center: [86.41, 23.75], zoom: 10 },
    "jamnagar": { name: "Jamnagar refinery flares", center: [69.86, 22.35], zoom: 11 },
    "bombay high": { name: "Bombay High offshore", center: [72.3, 19.4], zoom: 8 },
    "india": { name: "national view", center: [78.5, 22.5], zoom: 4.6 },
    "national": { name: "national view", center: [78.5, 22.5], zoom: 4.6 }
  };

  var CLASS_PATTERNS = [
    ["kiln", /\b(bricks?|kilns?)\b/],
    ["flare", /\b(flares?|flaring|gas|oil ?fields?|refiner(?:y|ies)|offshore)\b/],
    ["heavy_industry", /\b(heavy|industr(?:y|ial|ies)|steel|coal(?:fields?)?|smelters?|cement|power plants?|plants?|factor(?:y|ies))\b/],
    ["agri_seasonal", /\b(agri\w*|farms?|farming|stubble|crops?|seasonal|paddy|harvest|residue)\b/],
    ["unclassified", /\b(unclassified|unknown|unlabell?ed)\b/]
  ];

  function findState(q) {
    var best = null;
    STATES.forEach(function (st) {
      var key = norm(st[0]);
      var re = new RegExp("\\b" + key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b");
      if (re.test(q) && (!best || key.length > best.key.length)) best = { key: key, name: st[0], st: st };
    });
    Object.keys(STATE_ALIASES).forEach(function (a) {
      var re = a.length <= 3
        ? new RegExp("\\bin " + a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b")
        : new RegExp("\\b" + a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b");
      if (re.test(q) && (!best || a.length > best.key.length)) {
        var name = STATE_ALIASES[a];
        best = { key: a, name: name, st: STATES.find(function (s) { return s[0] === name; }) };
      }
    });
    return best;
  }
  function findRegion(q) {
    var best = null;
    Object.keys(REGIONS).forEach(function (k) {
      var re = new RegExp("\\b" + k + "\\b");
      if (re.test(q) && (!best || k.length > best.key.length)) best = { key: k, r: REGIONS[k] };
    });
    return best;
  }

  /* sources tagged with this state (property injected by the jurisdiction
     module), matched diacritic-insensitively */
  function sourcesInState(name) {
    var key = norm(name);
    return sources().filter(function (f) { return f.properties.state && norm(f.properties.state) === key; });
  }
  function hasStateProps() {
    return sources().some(function (f) { return !!f.properties.state; });
  }

  function focusState(name, st) {
    var inState = sourcesInState(name);
    var actual = inState.length ? inState[0].properties.state : name;
    if (typeof AGNI.stateFocus === "function") {
      try { AGNI.stateFocus(actual); return { how: "jurisdiction module" }; }
      catch (e) { console.warn("[ask] AGNI.stateFocus failed", e); }
    }
    if (inState.length) {
      fitPoints(inState.map(function (f) { return f.geometry.coordinates; }), 9);
      return { how: inState.length + " sources tagged " + actual };
    }
    if (st) { cam({ center: [st[1], st[2]], zoom: st[3] }, 1.1); return { how: "approximate state centre — jurisdiction data not loaded" }; }
    return null;
  }

  function nameMatches(q) {
    var ql = norm(q);
    if (ql.length < 3) return [];
    var out = sources().filter(function (f) {
      var n = f.properties.name;
      return n && norm(n).indexOf(ql) !== -1;
    });
    out.sort(function (a, b) { return (+b.properties.n || 0) - (+a.properties.n || 0); });
    return out.slice(0, 6);
  }

  var VERB_STRIP = /^(?:please\s+)?(?:show me|show|find|go to|goto|open|where is|where s|locate|zoom to|zoom in on|fly to|take me to|look at|display|filter|list|give me)\s+/;

  /* parse + apply. Returns {understood: [labels], notes: [str], list: [features]} */
  function runQuery(raw) {
    var q = norm(raw);
    var out = { understood: [], notes: [], list: [], raw: raw };
    if (!q) return out;
    var s = G.state;
    if (!s || !s.sources) { out.notes.push("Data is still loading."); return out; }

    /* --- reset --- */
    if (/^(reset|clear|start over|home|show everything|show all)$/.test(q) || /\breset (view|everything|all)\b/.test(q)) {
      if (has("closeTimeline") && timelineOpen()) G.closeTimeline();
      if (has("setView3d")) G.setView3d(false);
      if (has("setMode")) G.setMode("live");
      if (has("setBasemap")) G.setBasemap("map");
      ensureInsights(false); closeSourcePanel();
      setClasses(new Set(CLASS_ORDER)); setLiveVisible(true);
      cam(NATIONAL_FLAT, 1.2);
      out.understood.push("reset to the national live view, all classes on");
      return out;
    }

    /* --- source by id --- */
    var idm = q.match(/(?:#|\bsid\s*|\bsource\s*#?\s*|\bid\s*)(\d{1,6})\b/);
    if (idm) {
      var f = featureById(+idm[1]);
      if (f) {
        if (has("focusSource")) G.focusSource(f, 11); else cam({ center: f.geometry.coordinates, zoom: 11 });
        out.understood.push("open source #" + idm[1] + (f.properties.name ? " (" + f.properties.name + ")" : ""));
        return out;
      }
      out.notes.push("No source #" + idm[1] + " in the loaded registry.");
    }

    /* --- view / mode verbs --- */
    var did = false;
    if (/\b(2 ?d|flat|no 3d|3d off)\b/.test(q)) { if (has("setView3d")) G.setView3d(false); out.understood.push("3D off"); did = true; }
    else if (/\b(3 ?d|three ?d|terrain|skyline|columns?)\b/.test(q)) { if (has("setView3d")) G.setView3d(true); out.understood.push("3D skyline on"); did = true; }
    if (/\b(replay|peak ?season|december|november|burning season)\b/.test(q)) { if (has("setMode")) G.setMode("replay"); out.understood.push("peak-season replay"); did = true; }
    else if (/\b(live|24 ?h(?:ours?)?|right now|today|latest)\b/.test(q)) { if (has("setMode")) G.setMode("live"); out.understood.push("live 24 h feed"); did = true; }
    if (/\b(close|hide|stop) (the )?timeline\b/.test(q)) { if (has("closeTimeline")) G.closeTimeline(); out.understood.push("timeline closed"); did = true; }
    else if (/\b(timeline|time ?machine|archive|history|animat(?:e|ion)|decade)\b/.test(q)) { if (has("openTimeline") && !timelineOpen()) G.openTimeline(); out.understood.push("10-year timeline"); did = true; }
    if (/\b(satellite|imagery|esri|aerial)\b/.test(q) && !/\bsatellite detections?\b/.test(q)) { if (has("setBasemap")) G.setBasemap("sat"); out.understood.push("satellite basemap"); did = true; }
    else if (/\b(street map|plain map|map view|basemap map|back to map)\b/.test(q)) { if (has("setBasemap")) G.setBasemap("map"); out.understood.push("street basemap"); did = true; }
    if (/\b(insights?|change intelligence|gone dark|newly active|what changed)\b/.test(q)) { ensureInsights(true); out.understood.push("change intelligence panel"); did = true; }
    if (/\balerts?\b/.test(q)) { var d = $("alerts-drawer"); if (d) d.hidden = false; if (has("setMode")) G.setMode("live"); out.understood.push("alerts drawer"); did = true; }
    if (/\b(model|metrics|accuracy|confusion|holdout|how accurate)\b/.test(q)) { if (has("openModelModal")) G.openModelModal(); out.understood.push("model validation"); did = true; }
    if (/\b(dark|light) (mode|theme)\b/.test(q) || /^theme$/.test(q)) {
      var want = /\bdark\b/.test(q) ? "dark" : (/\blight\b/.test(q) ? "light" : null);
      var cur = document.documentElement.getAttribute("data-theme");
      if (!want || want !== cur) { var tb = $("btn-theme"); if (tb) tb.click(); }
      out.understood.push((want || "toggled") + " theme"); did = true;
    }
    if (/\b(help|shortcuts?|hotkeys?)\b/.test(q)) { openHelp(); out.understood.push("shortcuts help"); return out; }
    if (/\b(tour|onboarding|walkthrough)\b/.test(q)) { startTour(); out.understood.push("onboarding tour"); return out; }
    if (/\bdemo\b/.test(q)) { setTimeout(startDemo, 150); out.understood.push("guided demo"); return out; }

    /* --- classes --- */
    var classes = [];
    CLASS_PATTERNS.forEach(function (cp) { if (cp[1].test(q)) classes.push(cp[0]); });
    var wantsAll = /\b(all classes|every class|all sources|everything|all types)\b/.test(q);
    var hide = /\b(hide|remove|without|drop|exclude|turn off|no|hidden)\b/.test(q);
    var add = /\b(also|add|include|and show|plus)\b/.test(q);

    /* --- state / region --- */
    var st = findState(q);
    var rg = findRegion(q);

    /* --- ranking --- */
    var rank = q.match(/\b(biggest|largest|top|busiest|most active|most detections|rank(?:ed)?|leading)\b\s*(\d{1,2})?/);

    /* --- residual text → named source --- */
    var stripped = q.replace(VERB_STRIP, "");
    var residual = stripped;
    CLASS_PATTERNS.forEach(function (cp) { residual = residual.replace(cp[1], " "); });
    if (st) residual = residual.replace(new RegExp("\\b(in |for |of |from )?" + st.key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b"), " ");
    if (rg) residual = residual.replace(new RegExp("\\b" + rg.key + "\\b"), " ");
    residual = residual.replace(/\b(only|just|show|hide|remove|without|drop|exclude|all|the|and|or|in|for|of|from|near|around|biggest|largest|top|busiest|most|active|detections|rank(?:ed)?|leading|sources?|source|please|me|3d|2d|live|replay|timeline|satellite|map|insights?|alerts?|model|list|give)\b/g, " ")
      .replace(/\d+/g, " ").replace(/\s+/g, " ").trim();

    if (residual.length >= 3 && !rank) {
      var hits = nameMatches(stripped) ;
      if (!hits.length) hits = nameMatches(residual);
      if (hits.length) {
        var top = hits[0];
        if (has("focusSource")) G.focusSource(top, 11); else cam({ center: top.geometry.coordinates, zoom: 11 });
        out.understood.push("open " + (top.properties.name || "source #" + top.properties.id));
        if (hits.length > 1) { out.list = hits; out.notes.push("Other matches — click to open."); }
        return out;
      }
      if (!st && !rg) {
        out.notes.push("Nothing in the loaded registry is named “" + residual + "”" +
          (classes.length ? " — applied the class cue instead." : "."));
      }
    }

    /* --- apply class filter --- */
    if (wantsAll) { setClasses(new Set(CLASS_ORDER)); out.understood.push("all classes on"); did = true; }
    else if (classes.length) {
      var enabled = new Set(s.enabled);
      if (hide) { classes.forEach(function (c) { enabled.delete(c); }); out.understood.push("hide " + classes.map(function (c) { return CLASS_LABELS[c]; }).join(", ")); }
      else if (add) { classes.forEach(function (c) { enabled.add(c); }); out.understood.push("also show " + classes.map(function (c) { return CLASS_LABELS[c]; }).join(", ")); }
      else { enabled = new Set(classes); out.understood.push("show only " + classes.map(function (c) { return CLASS_LABELS[c]; }).join(", ")); }
      if (!enabled.size) out.notes.push("That would hide every class — kept the last one visible.");
      if (!enabled.size) enabled.add(classes[0]);
      setClasses(enabled);
      did = true;
    }

    /* --- ranking list --- */
    if (rank) {
      var N = Math.max(1, Math.min(20, +(rank[2] || 5)));
      var pool = sources().slice();
      var lbl = "sources";
      if (classes.length) { pool = pool.filter(function (f) { return classes.indexOf(f.properties.cls) !== -1; }); lbl = classes.map(function (c) { return CLASS_LABELS[c].toLowerCase(); }).join("/"); }
      if (st) {
        if (hasStateProps()) {
          var inSt = sourcesInState(st.name);
          var keys = new Set(inSt.map(function (f) { return f.properties.id; }));
          pool = pool.filter(function (f) { return keys.has(f.properties.id); });
          lbl += " in " + st.name;
        } else {
          out.notes.push("Per-source state tags are not loaded — ranked nationally, then flew to " + st.name + ".");
        }
      }
      pool.sort(function (a, b) { return (+b.properties.n || 0) - (+a.properties.n || 0); });
      out.list = pool.slice(0, N);
      out.understood.push("top " + N + " " + lbl + " by 10-year detections");
      if (out.list.length) fitPoints(out.list.map(function (f) { return f.geometry.coordinates; }), 9);
      if (st && !hasStateProps()) focusState(st.name, st.st);
      did = true;
      return out;
    }

    /* --- fly to state / region --- */
    if (st) {
      var r = focusState(st.name, st.st);
      out.understood.push("fly to " + st.name + (r && r.how ? " (" + r.how + ")" : ""));
      did = true;
    } else if (rg) {
      cam({ center: rg.r.center, zoom: rg.r.zoom }, 1.1);
      out.understood.push("fly to " + rg.r.name);
      did = true;
    }

    if (!did) out.notes.push("I could not map that to an action.");
    return out;
  }

  /* ---- popover UI ---- */
  var askEl = null, askBtn = null;
  var TRY = ["show only kilns", "hide agri", "flares in Gujarat", "biggest 5 heavy industry",
             "show Tata Steel", "3d", "replay", "timeline", "satellite", "reset"];

  function buildAsk() {
    if (askEl) return askEl;
    askEl = document.createElement("div");
    askEl.id = "agni-ask";
    askEl.className = "panel";
    askEl.hidden = true;
    askEl.setAttribute("role", "dialog");
    askEl.setAttribute("aria-label", "Ask AgniDrishti");
    askEl.innerHTML =
      '<form id="agni-ask-form" autocomplete="off">' +
        '<input id="agni-ask-in" type="text" placeholder="Ask… e.g. show only kilns in Punjab" aria-label="Natural-language query" spellcheck="false">' +
        '<button type="submit">Go</button>' +
        '<button type="button" class="btn-close" id="agni-ask-close" aria-label="Close">✕</button>' +
      "</form>" +
      '<div id="agni-ask-out" class="ask-out" hidden></div>' +
      '<div class="ask-try"><span class="ask-try-k">Try:</span> ' +
        TRY.map(function (t) { return '<button type="button" class="ask-chip">' + esc(t) + "</button>"; }).join("") +
      "</div>" +
      '<div class="ask-foot">Canned intents parsed locally over the loaded registry — no language model, no network. ' +
      "The strip below the box always states what was understood.</div>";
    document.body.appendChild(askEl);
    $("agni-ask-form").addEventListener("submit", function (e) {
      e.preventDefault();
      submitAsk($("agni-ask-in").value);
    });
    $("agni-ask-close").addEventListener("click", closeAsk);
    askEl.querySelectorAll(".ask-chip").forEach(function (b) {
      b.addEventListener("click", function () {
        $("agni-ask-in").value = b.textContent;
        submitAsk(b.textContent);
      });
    });
    return askEl;
  }

  function submitAsk(text) {
    var res = runQuery(text);
    renderAsk(res);
  }

  function renderAsk(res) {
    var out = $("agni-ask-out");
    if (!out) return;
    var parts = [];
    if (res.understood.length) {
      parts.push('<div class="ask-und"><span class="k">I understood:</span> ' + esc(res.understood.join(" · ")) + "</div>");
    } else if (res.raw) {
      parts.push('<div class="ask-und ask-miss"><span class="k">I didn’t understand</span> “' + esc(res.raw) + '”.</div>');
      parts.push('<div class="ask-hint">Try: <em>show only kilns</em> · <em>hide agri</em> · <em>flares in Gujarat</em> · ' +
        "<em>biggest 5 heavy industry</em> · <em>show Tata Steel</em> · <em>3d</em> · <em>replay</em> · <em>timeline</em> · <em>satellite</em> · <em>reset</em></div>");
    }
    res.notes.forEach(function (n) { parts.push('<div class="ask-note">' + esc(n) + "</div>"); });
    if (res.list && res.list.length) {
      parts.push('<ol class="ask-list">');
      res.list.forEach(function (f) {
        var p = f.properties;
        parts.push('<li><button type="button" class="ask-row" data-sid="' + p.id + '">' +
          '<span class="swatch" style="background:' + (CLASS_COLORS[p.cls] || "#8A8F98") + '"></span>' +
          '<span class="ask-row-name">' + esc(p.name || ("Unnamed source #" + p.id)) + "</span>" +
          '<span class="ask-row-meta">' + esc(CLASS_LABELS[p.cls] || p.cls) + " · " + fmtInt(+p.n) +
          (p.state ? " · " + esc(p.state) : "") + "</span></button></li>");
      });
      parts.push("</ol>");
    }
    out.innerHTML = parts.join("");
    out.hidden = !parts.length;
    out.querySelectorAll(".ask-row").forEach(function (b) {
      b.addEventListener("click", function () {
        var f = featureById(+b.getAttribute("data-sid"));
        if (!f) return;
        if (has("focusSource")) G.focusSource(f, 11); else cam({ center: f.geometry.coordinates, zoom: 11 });
      });
    });
  }

  function positionAsk() {
    if (!askEl || askEl.hidden || !askBtn) return;
    var r = askBtn.getBoundingClientRect();
    var vw = window.innerWidth, vh = window.innerHeight;
    // right-align to the button, but never let the popover run off the left
    // edge (on a 390 px toolbar the Ask button can sit in the left half)
    var w = askEl.offsetWidth || Math.min(440, vw - 24);
    var right = Math.max(8, vw - r.right);
    right = Math.min(right, Math.max(8, vw - w - 8));
    askEl.style.right = right + "px";
    askEl.style.left = "auto";
    if (r.top > vh / 2) {          // toolbar docked at the bottom (mobile)
      askEl.style.top = "auto";
      askEl.style.bottom = Math.max(8, vh - r.top + 6) + "px";
    } else {
      askEl.style.bottom = "auto";
      askEl.style.top = (r.bottom + 6) + "px";
    }
  }
  function openAsk() {
    buildAsk();
    askEl.hidden = false;
    if (askBtn) askBtn.setAttribute("aria-pressed", "true");
    positionAsk();
    var inp = $("agni-ask-in");
    inp.focus(); inp.select();
  }
  function closeAsk() {
    if (!askEl || askEl.hidden) return;
    askEl.hidden = true;
    if (askBtn) askBtn.setAttribute("aria-pressed", "false");
  }
  function toggleAsk() { if (askEl && !askEl.hidden) closeAsk(); else openAsk(); }
  window.addEventListener("resize", positionAsk);

  /* ------------------------------------------------------------------ */
  /* 3. onboarding tour + "?" help                                       */
  /* ------------------------------------------------------------------ */

  var TOUR_KEY = "agni_tour_done";
  var TOUR_FORCED = /(?:^|[?&])tour=1(?:&|$)/.test(location.search);

  var TOUR_STEPS = [
    {
      target: "#legend", title: "Five source classes",
      text: "Every dot is a persistent thermal source classified from its 10-year FIRMS history — flare, heavy industry, brick kiln, seasonal agriculture, or unclassified. Untick a class to hide it, and switch between the live 24 h feed and the peak-season replay."
    },
    {
      target: "#topbar .actions", title: "Header tools",
      text: "Search a named source · Timeline animates 2015–2024 month by month · Insights lists newly-active and gone-dark sources · 3D extrudes the thermal skyline · Model shows validation · Refresh pulls the near-real-time (≤3 h) feed."
    },
    {
      target: "#source-panel", title: "The 10-year signature", prep: "openSource",
      text: "Click any dot for its record: class and confidence, detections, months active per year, night share, fire radiative power, seasonality and monthly history. Detections are leads for field verification — not violations."
    },
    {
      target: ["#btn-3d", "#btn-timeline"], title: "Skyline & time machine",
      text: "3D turns each source into a column (height = detections) and Timeline replays the decade on it. Keyboard: T timeline · ⇧3 3D · 1–6 camera bookmarks · D guided demo · A ask · ? all shortcuts."
    }
  ];

  var tour = { open: false, idx: 0, el: null, spot: null, card: null, openedPanel: false };

  function buildTour() {
    if (tour.el) return;
    var root = document.createElement("div");
    root.id = "agni-tour";
    root.hidden = true;
    root.innerHTML =
      '<div class="tour-spot" id="agni-tour-spot"></div>' +
      '<div class="tour-card panel" id="agni-tour-card" role="dialog" aria-modal="false" aria-labelledby="agni-tour-title">' +
        '<div class="tour-step" id="agni-tour-step"></div>' +
        '<h3 id="agni-tour-title"></h3>' +
        '<p id="agni-tour-text"></p>' +
        '<div class="tour-ctl">' +
          '<button type="button" data-act="skip" class="tour-skip">Skip</button>' +
          '<span class="tour-dots" id="agni-tour-dots"></span>' +
          '<button type="button" data-act="back">Back</button>' +
          '<button type="button" data-act="next" class="tour-next" id="agni-tour-next">Next</button>' +
        "</div>" +
      "</div>";
    document.body.appendChild(root);
    tour.el = root; tour.spot = $("agni-tour-spot"); tour.card = $("agni-tour-card");
    root.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-act]");
      if (!b) return;
      var a = b.getAttribute("data-act");
      if (a === "skip") endTour(true);
      else if (a === "next") tourNext();
      else if (a === "back") tourStep(tour.idx - 1);
    });
    window.addEventListener("resize", function () { if (tour.open) layoutTour(); });
  }

  function targetRect(sel) {
    var sels = Array.isArray(sel) ? sel : [sel];
    var rect = null;
    sels.forEach(function (s) {
      var el = document.querySelector(s);
      if (!el) return;
      var r = el.getBoundingClientRect();
      if (!r.width && !r.height) return;
      if (!rect) rect = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
      else {
        rect.left = Math.min(rect.left, r.left); rect.top = Math.min(rect.top, r.top);
        rect.right = Math.max(rect.right, r.right); rect.bottom = Math.max(rect.bottom, r.bottom);
      }
    });
    return rect;
  }

  function layoutTour() {
    var step = TOUR_STEPS[tour.idx];
    if (!step) return;
    var pad = 8, vw = window.innerWidth, vh = window.innerHeight;
    var r = targetRect(step.target);
    var spot = tour.spot, card = tour.card;
    var cw = Math.min(320, vw - 24), ch = card.offsetHeight || 200;
    if (!r) {                                  // target hidden (mobile legend)
      spot.style.left = (vw / 2) + "px"; spot.style.top = (vh / 2) + "px";
      spot.style.width = "0px"; spot.style.height = "0px";
      card.style.left = ((vw - cw) / 2) + "px"; card.style.top = ((vh - ch) / 2) + "px";
      return;
    }
    spot.style.left = (r.left - pad) + "px"; spot.style.top = (r.top - pad) + "px";
    spot.style.width = (r.right - r.left + pad * 2) + "px";
    spot.style.height = (r.bottom - r.top + pad * 2) + "px";
    var gap = 14, x, y;
    var fits = function (x0, y0) { return x0 >= 8 && y0 >= 8 && x0 + cw <= vw - 8 && y0 + ch <= vh - 8; };
    var cands = [
      [r.right + gap, Math.min(Math.max(8, r.bottom - ch), vh - ch - 8)],   // right, bottom-aligned
      [r.right + gap, r.top],                                               // right, top-aligned
      [r.left - cw - gap, r.top],                                           // left
      [Math.min(Math.max(8, r.right - cw), vw - cw - 8), r.bottom + gap],   // below, right-aligned
      [Math.max(8, r.left), r.bottom + gap],                                // below, left-aligned
      [Math.max(8, r.left), r.top - ch - gap]                               // above
    ];
    var pick = null;
    for (var i = 0; i < cands.length; i++) { if (fits(cands[i][0], cands[i][1])) { pick = cands[i]; break; } }
    if (!pick) pick = [Math.max(8, Math.min(vw - cw - 8, r.left)), Math.max(8, Math.min(vh - ch - 8, r.bottom + gap))];
    x = pick[0]; y = pick[1];
    card.style.left = x + "px"; card.style.top = y + "px";
  }

  function tourStep(i) {
    if (i < 0) i = 0;
    if (i >= TOUR_STEPS.length) { endTour(true); return; }
    var prev = TOUR_STEPS[tour.idx];
    if (prev && prev.prep === "openSource" && tour.openedPanel && i !== tour.idx) {
      closeSourcePanel(); tour.openedPanel = false;
    }
    tour.idx = i;
    var step = TOUR_STEPS[i];
    if (step.prep === "openSource") {
      var sp = $("source-panel");
      if (sp && sp.hidden) {
        var f = demoSource();
        if (f && has("openSourcePanel")) { G.openSourcePanel(f.properties); tour.openedPanel = true; }
      }
    }
    $("agni-tour-step").textContent = "Step " + (i + 1) + " of " + TOUR_STEPS.length;
    $("agni-tour-title").textContent = step.title;
    $("agni-tour-text").textContent = step.text;
    $("agni-tour-dots").innerHTML = TOUR_STEPS.map(function (_, k) {
      return '<i class="' + (k === i ? "on" : "") + '"></i>';
    }).join("");
    var nb = $("agni-tour-next");
    nb.textContent = i === TOUR_STEPS.length - 1 ? "Done" : "Next";
    tour.card.querySelector('[data-act="back"]').disabled = i === 0;
    layoutTour();
    requestAnimationFrame(layoutTour);      // once fonts / panel content settle
    nb.focus();
  }
  function tourNext() { tourStep(tour.idx + 1); }

  function startTour() {
    if (demo.running) return;
    buildTour();
    closeAsk(); closeHelp();
    tour.open = true;
    tour.openedPanel = false;
    tour.el.hidden = false;
    document.body.classList.add("agni-tour-on");
    tourStep(0);
  }
  function endTour(remember) {
    if (!tour.open) return;
    tour.open = false;
    tour.el.hidden = true;
    document.body.classList.remove("agni-tour-on");
    if (tour.openedPanel) { closeSourcePanel(); tour.openedPanel = false; }
    if (remember) {
      try { localStorage.setItem(TOUR_KEY, "1"); } catch (e) { /* private mode */ }
      say("Press ? any time for shortcuts · D runs the guided demo", 3500);
    }
  }
  function tourWanted() {
    if (TOUR_FORCED) return true;
    try { return !localStorage.getItem(TOUR_KEY); } catch (e) { return false; }
  }

  /* ---- help modal ---- */
  var helpEl = null, helpReturn = null;
  var SHORTCUTS = [
    ["?", "This help"],
    ["D", "Start / stop the 90-second guided demo"],
    ["A", "Ask — natural-language query"],
    ["T", "Toggle the 10-year timeline"],
    ["⇧ 3", "Toggle 3D terrain & thermal skyline"],
    ["1", "Bookmark — national view"],
    ["2", "Bookmark — Jharia coalfield"],
    ["3", "Bookmark — Punjab stubble belt"],
    ["4", "Bookmark — Jamnagar refinery flares"],
    ["5", "Bookmark — NCR brick-kiln belt"],
    ["6", "Bookmark — Odisha industrial belt"],
    ["Esc", "Stop demo · close help, tour, Ask, or the top-most panel"],
    ["Space · ← →", "During the demo: pause / previous / next scene"]
  ];
  function buildHelp() {
    if (helpEl) return helpEl;
    helpEl = document.createElement("div");
    helpEl.id = "agni-help";
    helpEl.className = "modal-overlay";
    helpEl.hidden = true;
    helpEl.setAttribute("role", "dialog");
    helpEl.setAttribute("aria-modal", "true");
    helpEl.setAttribute("aria-labelledby", "agni-help-title");
    helpEl.innerHTML =
      '<div class="modal help-modal">' +
        '<div class="modal-head"><h2 id="agni-help-title">Keyboard shortcuts &amp; help</h2>' +
        '<button type="button" class="btn-close" id="agni-help-close" aria-label="Close help">✕</button></div>' +
        '<div class="modal-body">' +
          '<table class="help-table"><tbody>' +
          SHORTCUTS.map(function (r) {
            return "<tr><td>" + r[0].split(" · ").map(function (k) {
              return k.split(" ").map(function (kk) { return "<kbd>" + esc(kk) + "</kbd>"; }).join(" ");
            }).join(' <span class="help-or">or</span> ') + "</td><td>" + esc(r[1]) + "</td></tr>";
          }).join("") +
          "</tbody></table>" +
          '<div class="help-actions">' +
            '<button type="button" id="agni-help-demo">▶ Run guided demo</button>' +
            '<button type="button" id="agni-help-tour">Replay onboarding tour</button>' +
            '<button type="button" id="agni-help-ask">Ask a question</button>' +
          "</div>" +
          '<div class="help-note">Shortcuts are ignored while typing in a search or Ask box. ' +
          "Satellite detections are leads for field verification, not violation findings; the live feed is near-real-time (≤3 h).</div>" +
        "</div>" +
      "</div>";
    document.body.appendChild(helpEl);
    $("agni-help-close").addEventListener("click", closeHelp);
    $("agni-help-demo").addEventListener("click", function () { closeHelp(); startDemo(); });
    $("agni-help-tour").addEventListener("click", function () { closeHelp(); startTour(); });
    $("agni-help-ask").addEventListener("click", function () { closeHelp(); openAsk(); });
    var press = false;
    helpEl.addEventListener("mousedown", function (e) { press = e.target === helpEl; });
    helpEl.addEventListener("click", function (e) { if (press && e.target === helpEl) closeHelp(); press = false; });
    return helpEl;
  }
  function helpOpen() { return !!helpEl && !helpEl.hidden; }
  function openHelp() {
    buildHelp();
    closeAsk();
    helpReturn = document.activeElement;
    helpEl.hidden = false;
    $("agni-help-close").focus();
  }
  function closeHelp() {
    if (!helpOpen()) return;
    helpEl.hidden = true;
    if (helpReturn && helpReturn.focus) helpReturn.focus();
    helpReturn = null;
  }
  function trapHelpTab(e) {
    if (!helpOpen() || e.key !== "Tab") return;
    var f = helpEl.querySelectorAll('button, [href], input, [tabindex]:not([tabindex="-1"])');
    if (!f.length) return;
    var first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    else if (!helpEl.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
  }

  /* ------------------------------------------------------------------ */
  /* keyboard                                                            */
  /* ------------------------------------------------------------------ */

  /* registered at script time — before app.js adds its DOMContentLoaded
     Escape handler — so stopImmediatePropagation() keeps one Esc from also
     closing an unrelated panel behind the demo / help / tour */
  document.addEventListener("keydown", function (e) {
    var t = e.target, tag = t && t.tagName;
    var typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable);
    var eat = function () { e.preventDefault(); e.stopImmediatePropagation(); };

    if (e.key === "Tab" && helpOpen()) { trapHelpTab(e); return; }

    if (e.key === "Escape") {
      if (helpOpen()) { closeHelp(); eat(); return; }
      if (tour.open) { endTour(true); eat(); return; }
      if (askEl && !askEl.hidden) { closeAsk(); eat(); return; }
      if (demo.running) { stopDemo("Demo stopped — view restored"); eat(); return; }
      return;                                   // app.js handles the rest
    }
    if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (helpOpen()) return;

    if (e.key === "?") { openHelp(); eat(); return; }

    if (tour.open) {
      if (e.key === "ArrowRight" || e.key === "Enter") { tourNext(); eat(); }
      else if (e.key === "ArrowLeft") { tourStep(tour.idx - 1); eat(); }
      return;
    }
    if (demo.running) {
      if (e.key === " ") { togglePause(); eat(); }
      else if (e.key === "ArrowRight") { nextScene(); eat(); }
      else if (e.key === "ArrowLeft") { prevScene(); eat(); }
      else if (e.key.toLowerCase() === "d") { stopDemo("Demo stopped — view restored"); eat(); }
      return;
    }
    var mm = $("model-modal");
    if (mm && !mm.hidden) return;

    if (e.shiftKey && e.code === "Digit3") {        // ⇧3 → 3D
      if (has("setView3d") && G.state) G.setView3d(!G.state.view3d);
      eat(); return;
    }
    if (!e.shiftKey && /^[1-6]$/.test(e.key)) { goBookmark(+e.key - 1); eat(); return; }
    var k = e.key.toLowerCase();
    if (k === "d") { startDemo(); eat(); }
    else if (k === "t") { if (has("toggleTimeline")) G.toggleTimeline(); eat(); }
    else if (k === "a") { toggleAsk(); eat(); }
  });

  /* ------------------------------------------------------------------ */
  /* wiring                                                              */
  /* ------------------------------------------------------------------ */

  function mount() {
    demo.btn = AGNI.addButton({
      id: "btn-demo", label: "▶ Demo", title: "90-second guided demo (D) — Esc stops and restores your view",
      onClick: startDemo, pressed: false
    });
    askBtn = AGNI.addButton({
      id: "btn-ask", label: "Ask", title: "Ask in plain English (A) — e.g. “show only kilns in Punjab”",
      onClick: toggleAsk, pressed: false
    });
    AGNI.addButton({
      id: "btn-help", label: "?", title: "Keyboard shortcuts & help (?)",
      onClick: openHelp
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();

  var tourScheduled = false;
  AGNI.on("dataLoaded", function () {
    if (tourScheduled) return;
    tourScheduled = true;
    if (!tourWanted()) return;
    var fire = function () { setTimeout(function () { if (!demo.running) startTour(); }, 900); };
    // the globe cold open (app.js) owns the first seconds; the tour follows it
    if (AGNI.coldOpen && AGNI.coldOpen.active()) {
      var fired = false;
      var fallback = setTimeout(function () { if (!fired) { fired = true; fire(); } }, 12000);
      AGNI.on("coldOpen", function (e) {
        if (fired || !e || e.phase !== "done") return;
        fired = true; clearTimeout(fallback); fire();
      });
    } else {
      fire();
    }
  });

  /* console / other modules */
  AGNI.demo = {
    start: startDemo, stop: function () { stopDemo(); }, next: nextScene, prev: prevScene,
    isRunning: function () { return demo.running; }, bookmarks: BOOKMARKS, goBookmark: goBookmark,
    ask: runQuery, openAsk: openAsk, tour: startTour, endTour: endTour, help: openHelp, closeHelp: closeHelp,
    snapshot: snapshot
  };
})();
