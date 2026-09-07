/* AgniDrishti — jurisdiction / weekly-report / GRAP-kiln feature module.
   Loads after app.js and talks to it only through its globals (map, state,
   classFilterExpr, openSourcePanel, focusSource, sourceFeatureById,
   sourceById, statCell, toast, fetchJSON, esc, fmtInt, CLASS_*) and the
   window.AGNI bus. When the jurisdiction API is missing (mock mode, offline,
   router not mounted) the module stays completely idle — no buttons, no
   layers. */
(function () {
  "use strict";
  if (!window.AGNI) return;

  var SRC_STATES = "jur-states", L_SFILL = "jur-states-fill", L_SLINE = "jur-states-line";
  var SRC_DIST = "jur-districts", L_DFILL = "jur-districts-fill", L_DLINE = "jur-districts-line";
  var SRC_GRAP = "jur-grap", L_GRAP = "grap-kilns";
  var SOURCE_LAYERS = ["src-circles", "src-columns", "live-dots"];
  var INDUSTRIAL = ["flare", "heavy_industry", "kiln"];
  var NCR_BBOX = [76.0, 27.3, 78.6, 29.6];          // fallback if /api/grap has no points
  var INDIA_VIEW = { center: [78.5, 22.5], zoom: 4.6 };
  var HOVER_MAX_Z = 8.5;                            // state hover label only at regional scale
  var RANK_CAP = 60;

  var J = {
    booted: false, ready: false,
    statesFC: null, bbox: {},        // /api/boundaries/states + per-state bbox
    statesOn: true,                  // toolbar toggle (boundary visibility)
    focus: null, distFocus: null,    // focused state name / district name
    front: "state",                  // which of the two panels is in front
    jurList: null, jurDetail: {}, districts: {},
    reportIndex: null, reportWeeks: 1, modalReturn: null,
    grap: null, grapOn: false,
    hover: null,                     // {src, id} carrying the hover feature-state
    els: {}, btns: {}
  };

  /* ---------------- small helpers ---------------- */

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }
  function mapOK() { return typeof map !== "undefined" && !!map && state.layersAdded; }
  function isDark() { return document.documentElement.getAttribute("data-theme") === "dark"; }
  function accent() {
    var v = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim();
    return v || "#C2501B";
  }
  function lineColor() {
    if (state.basemap === "sat") return "rgba(255,255,255,0.82)";
    return isDark() ? "#B4B9C2" : "#4E535C";
  }
  function motion() { return typeof reducedMotion === "function" && reducedMotion(); }
  function setPressed(b, on) { if (b) b.setAttribute("aria-pressed", on ? "true" : "false"); }
  function industrialCount(by) {
    return INDUSTRIAL.reduce(function (s, k) { return s + (+(by && by[k]) || 0); }, 0);
  }
  function reportURL(name, weeks, json) {
    return "/api/report/" + encodeURIComponent(name) + (json ? ".json" : "") +
      "?weeks=" + (weeks || 1);
  }
  function cell(k, v) {
    if (typeof statCell === "function") return statCell(k, v);
    return '<div class="stat-cell"><div class="k">' + k + '</div><div class="v">' + v + "</div></div>";
  }
  function openInTab(url) { window.open(url, "_blank", "noopener"); }
  function onActivate(node, fn) {
    node.addEventListener("click", fn);
    node.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); fn(ev); }
    });
  }

  /* ---------------- geometry (bbox + point-in-polygon) ---------------- */

  function eachRing(geom, fn) {
    if (!geom) return;
    if (geom.type === "Polygon") geom.coordinates.forEach(fn);
    else if (geom.type === "MultiPolygon") geom.coordinates.forEach(function (p) { p.forEach(fn); });
  }
  function bboxOf(geom) {
    var b = [Infinity, Infinity, -Infinity, -Infinity];
    eachRing(geom, function (r) {
      for (var i = 0; i < r.length; i++) {
        var x = r[i][0], y = r[i][1];
        if (x < b[0]) b[0] = x; if (y < b[1]) b[1] = y;
        if (x > b[2]) b[2] = x; if (y > b[3]) b[3] = y;
      }
    });
    return b;
  }
  function inRing(x, y, r) {
    var inside = false;
    for (var i = 0, j = r.length - 1; i < r.length; j = i++) {
      var xi = r[i][0], yi = r[i][1], xj = r[j][0], yj = r[j][1];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  function inPolygon(x, y, rings) {
    if (!inRing(x, y, rings[0])) return false;
    for (var k = 1; k < rings.length; k++) if (inRing(x, y, rings[k])) return false;
    return true;
  }
  function inGeom(x, y, geom) {
    if (!geom) return false;
    if (geom.type === "Polygon") return inPolygon(x, y, geom.coordinates);
    if (geom.type === "MultiPolygon") {
      for (var i = 0; i < geom.coordinates.length; i++) {
        if (inPolygon(x, y, geom.coordinates[i])) return true;
      }
    }
    return false;
  }
  function inBBox(x, y, b) { return !!b && x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3]; }
  function stateAt(x, y) {
    var fs = J.statesFC.features;
    for (var i = 0; i < fs.length; i++) {
      var n = fs[i].properties.state;
      if (inBBox(x, y, J.bbox[n]) && inGeom(x, y, fs[i].geometry)) return n;
    }
    return null;
  }
  function stateFeature(name) {
    if (!J.statesFC) return null;
    return J.statesFC.features.find(function (f) { return f.properties.state === name; }) || null;
  }
  function fitBBox(b, maxZoom) {
    if (!map || !b || !isFinite(b[0])) return;
    var wide = innerWidth > 1000;
    map.fitBounds([[b[0], b[1]], [b[2], b[3]]], {
      padding: wide ? { top: 120, bottom: 80, left: 330, right: 360 } : 36,
      maxZoom: maxZoom || 10,
      duration: motion() ? 0 : 900,
      essential: true
    });
  }

  /* ---------------- state filter on the app's layers ----------------
     app.js owns src-circles / src-columns (class filter) and live-dots
     (is_alert filter). While a state is focused we wrap those filters in an
     ["all", …] with a state clause; app.js resets the class filter from the
     legend checkboxes, so we re-apply after every change there and after
     every layersAdded. Live/replay features may not carry "state" — those
     pass through rather than vanish. */

  function stateClause(name) { return ["==", ["get", "state"], name]; }
  function passThroughClause(name) {
    return ["any", ["!", ["has", "state"]], ["==", ["get", "state"], name]];
  }
  function applyStateFilter() {
    if (!mapOK()) return;
    var cls = classFilterExpr();
    var f = J.focus;
    ["src-circles", "src-columns"].forEach(function (l) {
      if (!map.getLayer(l)) return;
      try { map.setFilter(l, f ? ["all", cls, stateClause(f)] : cls); }
      catch (e) { console.warn("[jurisdiction] setFilter " + l + ":", e.message); }
    });
    if (map.getLayer("live-dots")) {
      var base = ["!=", ["get", "is_alert"], true];
      try { map.setFilter("live-dots", f ? ["all", base, passThroughClause(f)] : base); }
      catch (e) { console.warn("[jurisdiction] setFilter live-dots:", e.message); }
    }
  }

  /* registry features normally arrive with "state"/"district" from the
     jurisdiction router's on_startup hook. If they do not (router hook
     failed, older snapshot) assign the state in-browser from the same
     boundary polygons so state focus still works. */
  function ensureSourceStates() {
    var feats = state.sources && state.sources.features;
    if (!feats || !feats.length || !J.statesFC) return;
    if (feats.some(function (f) { return f.properties && ("state" in f.properties); })) return;
    var t0 = performance.now();
    var byId = {};
    feats.forEach(function (f) {
      var c = f.geometry && f.geometry.coordinates;
      var s = c ? stateAt(c[0], c[1]) : null;
      f.properties.state = s;
      byId[f.properties.id] = s;
    });
    var tl = state.timeline && state.timeline.fc;
    if (tl) tl.features.forEach(function (f) {
      f.properties.state = byId[f.properties.id] == null ? null : byId[f.properties.id];
    });
    if (map && map.getSource("sources")) {
      var src = map.getSource("sources");
      src.setData((state.timeline.active && tl) ? tl : state.sources);
      var cols = map.getSource("columns");
      if (cols && state.columns && state.columns.fc) cols.setData(state.columns.fc);
    }
    console.info("[jurisdiction] assigned states to " + feats.length + " sources in-browser (" +
      Math.round(performance.now() - t0) + " ms)");
  }

  /* ---------------- map layers ---------------- */

  function beforeId() { return map.getLayer("src-circles") ? "src-circles" : undefined; }
  function setFS(src, id, st) {
    try { if (map && map.getSource(src) && id != null) map.setFeatureState({ source: src, id: id }, st); }
    catch (e) { /* source mid-swap */ }
  }
  function removeLayers(layers, src) {
    if (!map) return;
    try {
      layers.forEach(function (l) { if (map.getLayer(l)) map.removeLayer(l); });
      if (src && map.getSource(src)) map.removeSource(src);
    } catch (e) { /* style mid-swap; the incoming style drops them anyway */ }
  }
  function hovExpr() { return ["boolean", ["feature-state", "hover"], false]; }
  function focExpr() { return ["boolean", ["feature-state", "focus"], false]; }

  function addStateLayers() {
    if (!map || !J.statesFC) return;
    try {
      if (!map.getSource(SRC_STATES)) {
        map.addSource(SRC_STATES, { type: "geojson", data: J.statesFC, promoteId: "state" });
      }
      var vis = J.statesOn ? "visible" : "none";
      var acc = accent();
      if (!map.getLayer(L_SFILL)) map.addLayer({
        id: L_SFILL, type: "fill", source: SRC_STATES,
        layout: { visibility: vis },
        paint: {
          "fill-color": acc,
          "fill-opacity": ["case", focExpr(), 0.06, hovExpr(), 0.05, 0]
        }
      }, beforeId());
      if (!map.getLayer(L_SLINE)) map.addLayer({
        id: L_SLINE, type: "line", source: SRC_STATES,
        layout: { visibility: vis, "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": ["case", ["any", focExpr(), hovExpr()], acc, lineColor()],
          // zoom interpolate must stay top-level; the feature-state case is
          // nested as the output at each stop
          "line-width": ["interpolate", ["linear"], ["zoom"],
            4, ["case", focExpr(), 2.2, hovExpr(), 1.6, 0.8],
            10, ["case", focExpr(), 2.8, hovExpr(), 2.2, 1.5]],
          "line-opacity": ["interpolate", ["linear"], ["zoom"], 5, 0.9, 7, 0.8, 10, 0.45]
        }
      }, beforeId());
      if (J.focus) setFS(SRC_STATES, J.focus, { focus: true });
    } catch (e) {
      console.warn("[jurisdiction] state layers deferred:", e.message);
    }
  }
  function setStatesVisible(on) {
    if (!map) return;
    [L_SFILL, L_SLINE].forEach(function (l) {
      if (map.getLayer(l)) map.setLayoutProperty(l, "visibility", on ? "visible" : "none");
    });
  }

  function addDistrictLayers() {
    var fc = J.focus && J.districts[J.focus];
    if (!map || !fc) return;
    try {
      var s = map.getSource(SRC_DIST);
      if (!s) map.addSource(SRC_DIST, { type: "geojson", data: fc, promoteId: "district" });
      else s.setData(fc);
      var acc = accent();
      if (!map.getLayer(L_DFILL)) map.addLayer({
        id: L_DFILL, type: "fill", source: SRC_DIST,
        paint: { "fill-color": acc, "fill-opacity": ["case", focExpr(), 0.10, hovExpr(), 0.05, 0] }
      }, beforeId());
      if (!map.getLayer(L_DLINE)) map.addLayer({
        id: L_DLINE, type: "line", source: SRC_DIST,
        layout: { "line-join": "round" },
        paint: {
          "line-color": ["case", ["any", focExpr(), hovExpr()], acc, lineColor()],
          "line-width": ["case", focExpr(), 1.8, hovExpr(), 1.2, 0.7],
          "line-dasharray": [2, 2],
          "line-opacity": 0.75
        }
      }, beforeId());
      if (J.distFocus) setFS(SRC_DIST, J.distFocus, { focus: true });
    } catch (e) {
      console.warn("[jurisdiction] district layers deferred:", e.message);
    }
  }
  function removeDistrictLayers() {
    removeLayers([L_DFILL, L_DLINE], SRC_DIST);
    J.distFocus = null;
  }
  function loadDistricts(name) {
    if (J.districts[name]) { addDistrictLayers(); return; }
    fetchJSON("/api/boundaries/districts/" + encodeURIComponent(name)).then(function (fc) {
      if (!fc || !Array.isArray(fc.features)) throw new Error("bad payload");
      J.districts[name] = fc;
      if (J.focus === name) addDistrictLayers();
    }).catch(function (err) {
      console.info("[jurisdiction] district boundaries unavailable:", err.message);
    });
  }

  function grapFC() {
    var feats = ((J.grap && J.grap.kilns) || []).filter(function (k) {
      return +k.n_in_stage3plus > 0 && k.lon != null && k.lat != null;
    }).map(function (k) {
      return {
        type: "Feature",
        geometry: { type: "Point", coordinates: [+k.lon, +k.lat] },
        properties: {
          sid: k.sid, n_in_stage3plus: +k.n_in_stage3plus,
          days_in_stage3plus: +k.days_in_stage3plus, n_total: +k.n_total,
          district: k.district, state: k.state
        }
      };
    });
    // kiln-site cells (SentinelKilnDB sites grouped by 0.01-deg cell): the
    // registry only holds kilns with >=15 detections, so these carry the
    // real NCR picture; weaker attribution, flagged in the panel note
    var cells = (J.grap && J.grap.kiln_sites && J.grap.kiln_sites.top_cells) || [];
    cells.forEach(function (c) {
      if (!(+c.n_in_stage3plus > 0) || c.lon == null) return;
      feats.push({
        type: "Feature",
        geometry: { type: "Point", coordinates: [+c.lon, +c.lat] },
        properties: {
          kind: "cell", sid: null, n_in_stage3plus: +c.n_in_stage3plus,
          days_in_stage3plus: +c.days_in_stage3plus, n_total: +c.n_total,
          n_sites: +c.n_sites, night: +c.night_in_stage3plus || 0,
          district: c.district, state: c.state
        }
      });
    });
    return { type: "FeatureCollection", features: feats };
  }
  function addGrapLayer() {
    if (!map || !J.grapOn || !J.grap) return;
    try {
      if (!map.getSource(SRC_GRAP)) map.addSource(SRC_GRAP, { type: "geojson", data: grapFC() });
      if (!map.getLayer(L_GRAP)) map.addLayer({   // no beforeId: sits over everything
        id: L_GRAP, type: "circle", source: SRC_GRAP,
        paint: {
          "circle-color": "#E8B25C",
          "circle-opacity": 0.22,
          "circle-radius": ["interpolate", ["linear"], ["sqrt", ["get", "n_in_stage3plus"]],
            1, 7,      /* 1 detection   -> 7 px  */
            3, 11,     /* 9 detections  -> 11 px */
            7, 18,     /* ~50           -> 18 px */
            15, 30],   /* 225+          -> 30 px */
          "circle-stroke-color": "#B8860B",
          "circle-stroke-width": 2,
          "circle-stroke-opacity": 0.95
        }
      });
    } catch (e) {
      console.warn("[jurisdiction] GRAP layer deferred:", e.message);
    }
  }
  function removeGrapLayer() { removeLayers([L_GRAP], SRC_GRAP); }

  /* ---------------- hover label + click routing ---------------- */

  function q(pt, layer) {
    try { return map.queryRenderedFeatures(pt, { layers: [layer] })[0] || null; }
    catch (e) { return null; }
  }
  function setHover(src, id) {
    if (J.hover && (J.hover.src !== src || J.hover.id !== id)) {
      setFS(J.hover.src, J.hover.id, { hover: false });
    }
    if (src) setFS(src, id, { hover: true });
    J.hover = src ? { src: src, id: id } : null;
  }
  function hideHover() {
    setHover(null);
    if (J.els.hover) J.els.hover.hidden = true;
  }
  function onMove(e) {
    if (!J.ready || !mapOK()) return;
    var z = map.getZoom(), txt = "";
    if (J.focus && map.getLayer(L_DFILL)) {
      var d = q(e.point, L_DFILL);
      if (d) {
        setHover(SRC_DIST, d.properties.district);
        txt = "<b>" + esc(d.properties.district) + "</b> · " + esc(J.focus) +
          " · " + fmtInt(+d.properties.n_sources) + " sources";
      }
    }
    if (!txt && J.statesOn && z <= HOVER_MAX_Z && map.getLayer(L_SFILL)) {
      var s = q(e.point, L_SFILL);
      if (s) {
        setHover(SRC_STATES, s.properties.state);
        txt = "<b>" + esc(s.properties.state) + "</b> · " + fmtInt(+s.properties.n_sources) +
          " sources · " + fmtInt(+s.properties.n_industrial) + " industrial";
      }
    }
    if (!txt) { hideHover(); return; }
    var h = J.els.hover, oe = e.originalEvent;
    h.innerHTML = txt;
    h.hidden = false;
    var x = oe.clientX + 14, y = oe.clientY + 16;
    if (x + h.offsetWidth > innerWidth - 8) x = oe.clientX - h.offsetWidth - 10;
    if (y + h.offsetHeight > innerHeight - 8) y = oe.clientY - h.offsetHeight - 10;
    h.style.left = x + "px";
    h.style.top = y + "px";
  }
  function onClick(e) {
    if (!J.ready || !mapOK()) return;
    // app.js owns clicks on its own layers (source panel / live popup);
    // Alt+click still focuses the state so dense states stay reachable
    // (Shift is taken: MapLibre's box-zoom handler suppresses that click)
    var own = SOURCE_LAYERS.filter(function (l) { return map.getLayer(l); });
    var force = !!(e.originalEvent && e.originalEvent.altKey);
    try {
      if (!force && own.length && map.queryRenderedFeatures(e.point, { layers: own }).length) return;
    } catch (err) { return; }
    if (J.grapOn && map.getLayer(L_GRAP)) {
      var g = q(e.point, L_GRAP);
      if (g && g.properties.kind === "cell") {
        var gp = g.properties;
        toast(esc(gp.district) + ", " + esc(gp.state) + " · " + fmtInt(+gp.n_sites) + " kiln site" +
          (+gp.n_sites === 1 ? "" : "s") + " · " + fmtInt(+gp.n_in_stage3plus) + " detections on " +
          fmtInt(+gp.days_in_stage3plus) + " Stage-III/IV days (" + fmtInt(+gp.night) + " at night)", 6000);
        return;
      }
      if (g) { grapGo(+g.properties.sid, false); return; }
    }
    if (!J.statesOn || !map.getLayer(L_SFILL)) return;
    var s = q(e.point, L_SFILL);
    if (!s) return;
    var name = s.properties.state;
    if (!name) return;
    if (name !== J.focus) focusState(name);
    else if (J.els.statePanel.hidden) { J.front = "state"; syncPanels(); }
  }
  function bindMap() {
    if (J.mapBound || !map) return;
    J.mapBound = true;
    map.on("mousemove", onMove);
    map.on("mouseout", hideHover);
    map.on("click", onClick);
    map.on("mouseenter", L_GRAP, function () { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", L_GRAP, function () { map.getCanvas().style.cursor = ""; });
  }

  /* ---------------- state focus ---------------- */

  function syncPanels() {
    var sp = J.els.statePanel, gp = J.els.grapPanel;
    var grapReady = J.grapOn && !!J.grap;
    sp.hidden = !(J.focus && (J.front === "state" || !grapReady));
    gp.hidden = !(grapReady && (J.front === "grap" || !J.focus));
  }

  function focusState(name) {
    var f = stateFeature(name);
    if (!f) return;
    if (J.focus && J.focus !== name) setFS(SRC_STATES, J.focus, { focus: false });
    if (J.distFocus) { setFS(SRC_DIST, J.distFocus, { focus: false }); J.distFocus = null; }
    J.focus = name;
    setFS(SRC_STATES, name, { focus: true });
    applyStateFilter();
    fitBBox(J.bbox[name], 10);
    loadDistricts(name);
    J.front = "state";
    syncPanels();
    renderStatePanel(name);
  }

  function clearFocus(zoomOut) {
    if (!J.focus) return;
    setFS(SRC_STATES, J.focus, { focus: false });
    J.focus = null;
    removeDistrictLayers();
    applyStateFilter();
    syncPanels();
    if (zoomOut && map) {
      if (motion()) map.jumpTo(INDIA_VIEW);
      else map.flyTo(Object.assign({ essential: true, speed: 1.2 }, INDIA_VIEW));
    }
  }

  function focusDistrict(dname) {
    var fc = J.focus && J.districts[J.focus];
    if (!fc) { toast("District boundaries unavailable for this state", 2500); return; }
    var f = fc.features.find(function (x) { return x.properties.district === dname; });
    if (!f) return;
    if (J.distFocus) setFS(SRC_DIST, J.distFocus, { focus: false });
    J.distFocus = dname;
    setFS(SRC_DIST, dname, { focus: true });
    fitBBox(bboxOf(f.geometry), 11);
  }

  function getJurList() {
    if (J.jurList) return Promise.resolve(J.jurList);
    return fetchJSON("/api/jurisdictions").then(function (d) {
      if (!d || !Array.isArray(d.states)) throw new Error("bad payload");
      J.jurList = d;
      return d;
    }).catch(function () { return null; });
  }
  function getJurDetail(name) {
    if (J.jurDetail[name]) return Promise.resolve(J.jurDetail[name]);
    return fetchJSON("/api/jurisdictions/" + encodeURIComponent(name)).then(function (d) {
      if (!d || d.by_class == null) throw new Error("bad payload");
      J.jurDetail[name] = d;
      return d;
    }).catch(function () { return clientDetail(name); });   // not cached on purpose
  }
  /* in-browser fallback when /api/jurisdictions/{state} is unavailable */
  function clientDetail(name) {
    var by = {}, n = 0;
    ((state.sources && state.sources.features) || []).forEach(function (f) {
      if (f.properties.state === name) { n++; by[f.properties.cls] = (by[f.properties.cls] || 0) + 1; }
    });
    var feat = stateFeature(name), b = J.bbox[name];
    var pip = function (lon, lat) { return !!feat && inBBox(lon, lat, b) && inGeom(lon, lat, feat.geometry); };
    var nLive = 0;
    ((state.live && state.live.features) || []).forEach(function (f) {
      var c = f.geometry && f.geometry.coordinates;
      if (c && pip(c[0], c[1])) nLive++;
    });
    var nAl = 0;
    (state.alerts || []).forEach(function (a) { if (a.lon != null && pip(+a.lon, +a.lat)) nAl++; });
    return { state: name, n_sources: n, by_class: by, districts: null,
             n_live: nLive, n_alerts: nAl, _client: true };
  }

  var METHOD_NOTE = "Sources are assigned to the geoBoundaries ADM1/ADM2 polygon containing " +
    "their registry centroid; live = detections in the latest near-real-time (≤3 h) FIRMS " +
    "snapshot; open alerts = status new or acknowledged. Satellite detections are leads for " +
    "field verification, not violation findings.";

  function renderStatePanel(name) {
    var body = $("jur-sp-body");
    body.innerHTML = '<div class="jur-title">' + esc(name) + "</div>" +
      '<div class="sp-loading">Loading jurisdiction data…</div>';
    Promise.all([getJurList(), getJurDetail(name)]).then(function (r) {
      if (J.focus !== name) return;
      var list = r[0], det = r[1];
      var entry = list ? list.states.find(function (s) { return s.state === name; }) : null;
      var by = det.by_class || {};
      var nInd = (entry && entry.n_industrial != null) ? entry.n_industrial : industrialCount(by);
      var nLive = entry ? entry.n_live : det.n_live;
      var nAlerts = entry ? entry.n_alerts : det.n_alerts;
      var parts = [];
      parts.push('<div class="jur-title">' + esc(name) + "</div>");
      parts.push('<div class="jur-sub">ADM1 · geoBoundaries' +
        (det._client ? " · counts computed in-browser" : "") + "</div>");
      parts.push('<div class="stat-grid">' +
        cell("Sources", fmtInt(det.n_sources)) +
        cell("Industrial", fmtInt(nInd)) +
        cell("Live 24 h", nLive == null ? "—" : fmtInt(nLive)) +
        cell("Open alerts", nAlerts == null ? "—" : fmtInt(nAlerts)) + "</div>");
      parts.push('<h3 class="jur-h3">By class</h3>');
      CLASS_ORDER.forEach(function (cls) {
        parts.push('<div class="jur-cls-row"><span class="swatch" style="background:' +
          CLASS_COLORS[cls] + '"></span><span class="lbl">' + CLASS_LABELS[cls] +
          '</span><span class="cnt">' + fmtInt(by[cls] || 0) + "</span></div>");
      });
      if (det.districts && det.districts.length) {
        var ds = det.districts.slice().sort(function (a, b) { return b.n_sources - a.n_sources; });
        parts.push('<h3 class="jur-h3">Districts <span class="ins-cnt">' + fmtInt(ds.length) + "</span></h3>");
        parts.push('<div class="jur-scroll"><table class="mm-table jur-table"><thead><tr>' +
          "<th>District</th><th>Sources</th><th>Indus.</th><th>Live</th></tr></thead><tbody>");
        ds.forEach(function (d) {
          parts.push('<tr tabindex="0" data-d="' + esc(d.district) + '" title="Zoom to district"><td>' +
            esc(d.district) + "</td><td>" + fmtInt(d.n_sources) + "</td><td>" +
            fmtInt(industrialCount(d.by_class)) + "</td><td>" +
            (d.n_live == null ? "—" : fmtInt(d.n_live)) + "</td></tr>");
        });
        parts.push("</tbody></table></div>");
      } else if (det._client) {
        parts.push('<div class="sp-loading">District table needs the jurisdiction API.</div>');
      } else {
        parts.push('<div class="sp-loading">No district rows for this state.</div>');
      }
      parts.push('<div class="jur-actions">' +
        '<a class="jur-btn primary" target="_blank" rel="noopener" href="' +
        reportURL(name, J.reportWeeks) + '" title="Print-ready weekly report (new tab)">Weekly report ↗</a>' +
        '<button class="jur-btn" id="jur-clear" title="Remove the state filter and zoom out">Clear state</button></div>');
      parts.push('<div class="ins-note">' + METHOD_NOTE + "</div>");
      body.innerHTML = parts.join("");
      $("jur-clear").addEventListener("click", function () { clearFocus(true); });
      body.querySelectorAll("tr[data-d]").forEach(function (tr) {
        onActivate(tr, function () { focusDistrict(tr.getAttribute("data-d")); });
      });
    }).catch(function (err) {
      body.innerHTML = '<div class="jur-title">' + esc(name) + "</div>" +
        '<div class="sp-loading">Jurisdiction data unavailable: ' + esc(err.message) + "</div>" +
        '<div class="jur-actions"><button class="jur-btn" id="jur-clear">Clear state</button></div>';
      $("jur-clear").addEventListener("click", function () { clearFocus(true); });
    });
  }

  function toggleStates() {
    J.statesOn = !J.statesOn;
    setPressed(J.btns.states, J.statesOn);
    setStatesVisible(J.statesOn);
    if (!J.statesOn) hideHover();
  }

  /* ---------------- reports modal ---------------- */

  function openReports() {
    var m = J.els.modal;
    J.modalReturn = document.activeElement;
    m.hidden = false;
    $("jur-mm-close").focus();
    if (J.reportIndex) { renderReports(); return; }
    $("jur-mm-body").innerHTML = '<div class="sp-loading">Loading report index…</div>';
    fetchJSON("/api/report/index").then(function (d) {
      if (!d || !Array.isArray(d.states)) throw new Error("bad payload");
      J.reportIndex = d;
      J.reportWeeks = +d.default_weeks || 1;
      if (!m.hidden) renderReports();
    }).catch(function (err) {
      $("jur-mm-body").innerHTML =
        '<div class="sp-loading">Report index unavailable: ' + esc(err.message) + "</div>";
    });
  }
  function closeReports() {
    J.els.modal.hidden = true;
    if (J.modalReturn && J.modalReturn.focus) J.modalReturn.focus();
    J.modalReturn = null;
  }
  function renderReports() {
    var d = J.reportIndex, w = J.reportWeeks;
    var rows = d.states.slice().sort(function (a, b) {
      return (b.n_industrial - a.n_industrial) || (b.n_sources - a.n_sources);
    });
    var parts = [];
    parts.push('<div class="jur-mm-top"><div class="ins-note jur-mm-note">Print-ready HTML report ' +
      "per state — sources by class, detections in the period, open alerts by tier and severity, " +
      "anomalies, gone-dark and newly-active sources, with method notes. Opens in a new tab; " +
      "use the browser print dialog for PDF.</div>" +
      '<div class="seg jur-seg" role="group" aria-label="Report period">' +
      [1, 2, 4].map(function (k) {
        return '<button class="seg-btn' + (k === w ? " active" : "") + '" data-w="' + k +
          '" aria-pressed="' + (k === w) + '">' + k + (k === 1 ? " week" : " weeks") + "</button>";
      }).join("") + "</div></div>");
    if (!rows.length) {
      parts.push('<div class="jur-mm-empty">No states in the report index.</div>');
    } else {
      parts.push('<div class="mm-scroll jur-scroll"><table class="mm-table jur-table"><thead><tr>' +
        "<th>State / UT</th><th>Sources</th><th>Industrial</th><th></th></tr></thead><tbody>");
      rows.forEach(function (s) {
        var canFocus = !!stateFeature(s.state);
        parts.push('<tr data-report="' + esc(s.state) + '" title="Open the report in a new tab"><td>' +
          esc(s.state) + "</td><td>" + fmtInt(s.n_sources) + "</td><td>" + fmtInt(s.n_industrial) +
          '</td><td><a target="_blank" rel="noopener" href="' + reportURL(s.state, w) +
          '">Report ↗</a><a class="jur-json" target="_blank" rel="noopener" href="' +
          reportURL(s.state, w, true) + '">JSON</a>' +
          (canFocus ? '<button class="jur-focus" data-state="' + esc(s.state) +
            '" title="Focus this state on the map">Focus</button>' : "") + "</td></tr>");
      });
      parts.push("</tbody></table></div>");
    }
    var body = $("jur-mm-body");
    body.innerHTML = parts.join("");
    body.querySelectorAll(".jur-seg .seg-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        J.reportWeeks = +b.getAttribute("data-w");
        renderReports();
      });
    });
    body.querySelectorAll("tr[data-report]").forEach(function (tr) {
      tr.addEventListener("click", function (ev) {
        if (ev.target.closest("a, button")) return;   // anchors / Focus handle themselves
        openInTab(reportURL(tr.getAttribute("data-report"), J.reportWeeks));
      });
    });
    body.querySelectorAll(".jur-focus").forEach(function (b) {
      b.addEventListener("click", function () {
        closeReports();
        focusState(b.getAttribute("data-state"));
      });
    });
  }

  /* ---------------- GRAP / kiln compliance ---------------- */

  function toggleGrap() {
    if (J.grapOn && J.grap && J.els.grapPanel.hidden) { J.front = "grap"; syncPanels(); return; }
    if (J.grapOn) grapOff(); else grapOn();
  }

  function grapOn() {
    J.grapOn = true;
    setPressed(J.btns.grap, true);
    if (J.grap) { grapActivate(); return; }
    fetchJSON("/api/grap").then(function (d) {
      if (!d || !Array.isArray(d.kilns)) throw new Error("bad payload");
      J.grap = d;
      if (J.grapOn) grapActivate();
    }).catch(function (err) {
      toast("GRAP kiln data unavailable: " + err.message, 5000);
      grapOff();
    });
  }
  function grapActivate() {
    addGrapLayer();
    renderGrapPanel();
    J.front = "grap";
    syncPanels();
    flyToNCR();
  }
  function grapOff() {
    J.grapOn = false;
    setPressed(J.btns.grap, false);
    removeGrapLayer();
    J.front = "state";
    syncPanels();
  }
  function flyToNCR() {
    var pts = grapFC().features, b;
    if (pts.length >= 3) {
      b = [Infinity, Infinity, -Infinity, -Infinity];
      pts.forEach(function (f) {
        var c = f.geometry.coordinates;
        if (c[0] < b[0]) b[0] = c[0]; if (c[1] < b[1]) b[1] = c[1];
        if (c[0] > b[2]) b[2] = c[0]; if (c[1] > b[3]) b[3] = c[1];
      });
      b = [b[0] - 0.15, b[1] - 0.15, b[2] + 0.15, b[3] + 0.15];
    } else {
      b = NCR_BBOX.slice();
    }
    fitBBox(b, 9);
  }
  function grapGo(sid, fly) {
    var f = typeof sourceFeatureById === "function" ? sourceFeatureById(sid) : null;
    if (f) {
      if (fly) focusSource(f, Math.max(map ? map.getZoom() : 0, 12));
      else openSourcePanel(f.properties);
      return;
    }
    var k = ((J.grap && J.grap.kilns) || []).find(function (x) { return +x.sid === sid; });
    if (k && map && k.lon != null) {
      var view = { center: [+k.lon, +k.lat], zoom: 12 };
      if (motion()) map.jumpTo(view); else map.flyTo(Object.assign({ essential: true, speed: 1.4 }, view));
      toast("Kiln source #" + sid + " is not in the loaded registry snapshot", 3000);
    }
  }
  function renderGrapPanel() {
    var g = J.grap, body = $("jur-gp-body"), parts = [];
    var active = (g.kilns || []).filter(function (k) { return +k.n_in_stage3plus > 0; })
      .sort(function (a, b) { return b.n_in_stage3plus - a.n_in_stage3plus; });
    var t = g.totals || {};
    var ks = g.kiln_sites || {}, kt = ks.totals || {};
    if (g.note) parts.push('<div class="mm-callout jur-note">' + esc(g.note) + "</div>");
    var hasDays = t.stage3plus_days_in_archive != null;
    if (kt.detections_in_stage3plus != null) {
      parts.push('<h3 class="jur-h3">Kiln sites in NCR <span class="ins-cnt">SentinelKilnDB</span></h3>');
      parts.push('<div class="stat-grid">' +
        cell("Kiln sites", fmtInt(ks.n_sites_ncr)) +
        cell("Cells active III/IV", fmtInt(kt.cells_active_in_stage3plus) +
          ' <small>of ' + fmtInt(ks.n_cells) + "</small>") +
        cell("Detections III/IV", fmtInt(kt.detections_in_stage3plus) +
          ' <small>' + fmtInt(kt.night_in_stage3plus) + " at night</small>") +
        (hasDays ? cell("III/IV days", fmtInt(t.stage3plus_days_in_archive) + ' <small>in archive</small>') : "") +
        "</div>");
      if (ks.note) parts.push('<div class="ins-note">' + esc(ks.note) + "</div>");
      var bd = (ks.by_district || []).slice().sort(function (a, b) {
        return (b.detections_in_stage3plus - a.detections_in_stage3plus) ||
          (b.cells_active_in_stage3plus - a.cells_active_in_stage3plus);
      }).slice(0, 8);
      if (bd.length) {
        parts.push('<table class="mm-table jur-table"><thead><tr><th>District</th><th>Sites</th>' +
          "<th>Active cells</th><th>Det. III/IV</th></tr></thead><tbody>");
        bd.forEach(function (d) {
          parts.push("<tr><td>" + esc(d.district) + ' <small class="jur-dim">' + esc(d.state) + "</small></td><td>" +
            fmtInt(d.n_sites) + "</td><td>" + fmtInt(d.cells_active_in_stage3plus) + "</td><td>" +
            fmtInt(d.detections_in_stage3plus) + "</td></tr>");
        });
        parts.push("</tbody></table>");
      }
      var tc = (ks.top_cells || []).filter(function (c) { return +c.n_in_stage3plus > 0; }).slice(0, 12);
      if (tc.length) {
        parts.push('<h3 class="jur-h3">Most active kiln cells <span class="ins-cnt">' + fmtInt(tc.length) + "</span></h3>");
        tc.forEach(function (c, i) {
          parts.push('<div class="ins-row jur-rank" role="button" tabindex="0" data-lat="' + (+c.lat) +
            '" data-lon="' + (+c.lon) + '"><span class="jur-rank-n">' + (i + 1) + '</span><span class="ins-main">' +
            '<span class="ins-name">' + esc(c.district) + ", " + esc(c.state) + " · " + fmtInt(c.n_sites) +
            " kiln" + (+c.n_sites === 1 ? "" : "s") + '</span><span class="ins-meta"><strong>' +
            fmtInt(c.n_in_stage3plus) + "</strong> det on " + fmtInt(c.days_in_stage3plus) +
            " d in Stage III/IV · " + fmtInt(c.night_in_stage3plus || 0) + " at night · " +
            fmtInt(c.n_total) + " in 2023–24</span></span></div>");
        });
      }
    }
    parts.push('<h3 class="jur-h3">Registry kiln sources in NCR <span class="ins-cnt">' + fmtInt(t.kilns_ncr) + "</span></h3>");
    parts.push('<div class="stat-grid' + (hasDays ? "" : " jur-grid3") + '">' +
      cell("Registry kilns", fmtInt(t.kilns_ncr)) +
      cell("Active III/IV", fmtInt(t.kilns_active_in_stage3plus)) +
      cell("Detections", fmtInt(t.detections_in_stage3plus)) +
      (hasDays ? cell("III/IV days", fmtInt(t.stage3plus_days_in_archive) + ' <small>in archive</small>') : "") +
      "</div>");
    parts.push('<h3 class="jur-h3">Stage III / IV windows <span class="ins-cnt">' +
      fmtInt((g.stages || []).length) + "</span></h3>");
    parts.push('<table class="mm-table jur-table jur-stages"><thead><tr>' +
      "<th>Season</th><th>Stage</th><th>Window</th><th>Src</th></tr></thead><tbody>");
    var outside = 0;
    (g.stages || []).forEach(function (s) {
      var host = "";
      try { host = new URL(s.source_url).hostname.replace(/^www\./, ""); } catch (e) {}
      var out = s.in_archive === false;
      if (out) outside++;
      var tip = [s.note, s.days != null ? s.days + " days" : null].filter(Boolean).join(" · ");
      parts.push('<tr class="' + (out ? "jur-dim" : "") + '" title="' + esc(tip) + '"><td>' +
        esc(s.season) + "</td><td>" + esc(String(s.stage)) + '</td><td class="mono">' +
        esc(s.from) + " → " + esc(s.to) + (out ? "†" : "") + "</td><td>" +
        (s.source_url ? '<a href="' + esc(s.source_url) + '" target="_blank" rel="noopener" title="' +
          esc(host || s.source_url) + '" aria-label="Source order">↗</a>' : "—") + "</td></tr>");
    });
    if (!(g.stages || []).length) parts.push('<tr><td colspan="4">No stage windows listed.</td></tr>');
    parts.push("</tbody></table>");
    if (outside) {
      parts.push('<div class="jur-foot">† outside the 2015–2024 VIIRS archive — listed for ' +
        "completeness, not scored</div>");
    }
    var ranked = (g.kilns || []).slice().sort(function (a, b) {
      return (b.n_in_stage3plus - a.n_in_stage3plus) || (b.n_total - a.n_total);
    });
    parts.push('<h3 class="jur-h3">NCR kilns, ranked <span class="ins-cnt">' +
      fmtInt(active.length) + " of " + fmtInt(ranked.length) + " active</span></h3>");
    parts.push('<div class="jur-legend"><span class="jur-halo"></span>halo = detections inside ' +
      "Stage-III/IV windows (size = count) · click a row or halo to open the source</div>");
    var show = ranked.slice(0, RANK_CAP);
    show.forEach(function (k, i) {
      var p = typeof sourceById === "function" ? sourceById(+k.sid) : null;
      var nm = (p && p.name) || k.name || ("Kiln source #" + k.sid);
      var where = [k.district, k.state].filter(Boolean).join(", ");
      var n3 = +k.n_in_stage3plus || 0;
      var meta = n3
        ? "<strong>" + fmtInt(n3) + "</strong> det on " + fmtInt(+k.days_in_stage3plus) +
          " d in Stage III/IV · " + fmtInt(+k.n_total) + " in 2023–24"
        : "no detections in Stage III/IV windows · " + fmtInt(+k.n_total) + " in 2023–24";
      parts.push('<div class="ins-row jur-rank' + (n3 ? "" : " jur-dim") +
        '" role="button" tabindex="0" data-sid="' + (+k.sid) + '">' +
        '<span class="jur-rank-n">' + (i + 1) + '</span><span class="ins-main">' +
        '<span class="ins-name">' + esc(nm) + '</span><span class="ins-meta">' +
        (where ? esc(where) + " · " : "") + meta + "</span></span></div>");
    });
    if (ranked.length > show.length) {
      parts.push('<div class="sp-loading">Showing top ' + show.length + " of " + fmtInt(ranked.length) + ".</div>");
    }
    if (!ranked.length) {
      parts.push('<div class="sp-loading">No kiln-class registry source falls inside the NCR.</div>');
    } else if (!active.length) {
      parts.push('<div class="sp-loading">No NCR kiln source had detections inside a Stage-III/IV window.</div>');
    }
    if (g.ncr_definition) parts.push('<div class="ins-note">' + esc(g.ncr_definition) + "</div>");
    body.innerHTML = parts.join("");
    body.querySelectorAll(".jur-rank").forEach(function (row) {
      onActivate(row, function () {
        if (row.hasAttribute("data-lat")) {
          var view = { center: [+row.getAttribute("data-lon"), +row.getAttribute("data-lat")], zoom: 13 };
          if (motion()) map.jumpTo(view); else map.flyTo(Object.assign({ essential: true, speed: 1.4 }, view));
          return;
        }
        grapGo(+row.getAttribute("data-sid"), true);
      });
    });
  }

  /* ---------------- DOM ---------------- */

  function buildDOM() {
    var hv = el("div", "jur-hover");
    hv.id = "jur-hover"; hv.hidden = true; hv.setAttribute("aria-hidden", "true");
    document.body.appendChild(hv);
    J.els.hover = hv;

    var sp = el("aside", "panel");
    sp.id = "jur-state-panel"; sp.hidden = true; sp.setAttribute("aria-label", "State focus");
    sp.innerHTML = '<div class="drawer-head"><h2>State focus</h2>' +
      '<button class="btn-close" id="jur-sp-close" aria-label="Close state panel">✕</button></div>' +
      '<div class="jur-body" id="jur-sp-body"></div>';
    document.body.appendChild(sp);
    J.els.statePanel = sp;
    $("jur-sp-close").addEventListener("click", function () { clearFocus(false); });

    var gp = el("aside", "panel");
    gp.id = "jur-grap-panel"; gp.hidden = true; gp.setAttribute("aria-label", "GRAP kiln compliance");
    gp.innerHTML = '<div class="drawer-head"><h2>GRAP kiln compliance · NCR</h2>' +
      '<button class="btn-close" id="jur-gp-close" aria-label="Close GRAP panel">✕</button></div>' +
      '<div class="jur-body" id="jur-gp-body"></div>';
    document.body.appendChild(gp);
    J.els.grapPanel = gp;
    $("jur-gp-close").addEventListener("click", grapOff);

    var md = el("div", "modal-overlay");
    md.id = "jur-modal"; md.hidden = true;
    md.setAttribute("role", "dialog"); md.setAttribute("aria-modal", "true");
    md.setAttribute("aria-labelledby", "jur-mm-title");
    md.innerHTML = '<div class="modal"><div class="modal-head"><h2 id="jur-mm-title">Weekly reports by state</h2>' +
      '<button class="btn-close" id="jur-mm-close" aria-label="Close reports dialog">✕</button></div>' +
      '<div class="modal-body" id="jur-mm-body"></div></div>';
    document.body.appendChild(md);
    J.els.modal = md;
    $("jur-mm-close").addEventListener("click", closeReports);
    var press = false;
    md.addEventListener("mousedown", function (e) { press = e.target === md; });
    md.addEventListener("click", function (e) { if (press && e.target === md) closeReports(); press = false; });

    // Escape closes our modal first (capture phase, so app.js's own Escape
    // handler does not also close an unrelated panel underneath)
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || J.els.modal.hidden) return;
      e.stopPropagation();
      closeReports();
    }, true);

    // app.js rebuilds the legend checkboxes on refresh, so delegate: after
    // its own handler resets the class filter, put the state clause back
    var lc = $("legend-classes");
    if (lc) lc.addEventListener("change", function () { if (J.focus) applyStateFilter(); });
  }

  function addButtons() {
    J.btns.states = AGNI.addButton({
      id: "btn-jur-states", label: "States", pressed: J.statesOn,
      title: "State boundaries — hover for counts, click a state to focus it (Alt+click over a busy area)",
      onClick: toggleStates
    });
    J.btns.reports = AGNI.addButton({
      id: "btn-jur-reports", label: "Reports",
      title: "Print-ready weekly industrial thermal activity report per state",
      onClick: openReports
    });
    J.btns.grap = AGNI.addButton({
      id: "btn-jur-grap", label: "GRAP kilns", pressed: false,
      title: "Brick kilns in NCR thermally active during GRAP Stage-III/IV windows",
      onClick: toggleGrap
    });
  }

  /* ---------------- boot ---------------- */

  function boot() {
    if (typeof MOCK_FORCED !== "undefined" && MOCK_FORCED) {
      console.info("[jurisdiction] mock mode — module idle");
      return;
    }
    fetchJSON("/api/boundaries/states").then(function (fc) {
      if (!fc || fc.type !== "FeatureCollection" || !Array.isArray(fc.features) || !fc.features.length) {
        throw new Error("bad boundaries payload");
      }
      fc.features = fc.features.filter(function (f) {
        return f && f.geometry && f.properties && typeof f.properties.state === "string";
      });
      fc.features.forEach(function (f) { J.bbox[f.properties.state] = bboxOf(f.geometry); });
      J.statesFC = fc;
      J.ready = true;
      buildDOM();
      addButtons();
      ensureSourceStates();
      if (map) {
        bindMap();
        if (state.layersAdded) { addStateLayers(); applyStateFilter(); }
      }
    }).catch(function (err) {
      console.info("[jurisdiction] boundaries unavailable — feature hidden:", err.message);
    });
  }

  AGNI.on("dataLoaded", function () {
    if (J.booted) { if (J.ready) ensureSourceStates(); return; }
    J.booted = true;
    boot();
  });

  // every style swap (theme / basemap) rebuilds the app's layers; ours follow
  AGNI.on("layersAdded", function () {
    if (!J.ready || !map) return;
    bindMap();
    addStateLayers();
    if (J.focus) addDistrictLayers();
    applyStateFilter();
    addGrapLayer();
  });

  AGNI.on("refreshed", function () {
    if (!J.ready) return;
    J.jurList = null;          // live / alert counts per state have moved
    J.jurDetail = {};
    applyStateFilter();
    if (J.focus) renderStatePanel(J.focus);
  });

  AGNI.on("sourcePanel", function (ev) {
    if (!J.ready || !ev || !ev.props || !ev.body) return;
    var p = ev.props, st = p.state || null, di = p.district || null;
    if (!st && !di) return;
    var div = el("div", "jur-sp");
    div.innerHTML = "jurisdiction: " + esc([di, st].filter(Boolean).join(", ")) +
      (st && stateFeature(st) ? ' · <span class="lnk" role="button" tabindex="0">focus state</span>' : "");
    var lnk = div.querySelector(".lnk");
    if (lnk) onActivate(lnk, function () { focusState(st); });
    ev.body.appendChild(div);
  });
})();
