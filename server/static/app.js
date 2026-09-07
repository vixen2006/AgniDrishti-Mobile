/* AgniDrishti dashboard — single-page map UI.
   Talks to /api/*; falls back to ./mock/*.json (or the embedded copy in
   mock/mockdata.js, loaded on demand, when even that fetch is blocked,
   e.g. on file://). */
"use strict";

/* ---------------- constants ---------------- */

var CLASS_COLORS = {
  flare: "#E8703A",
  heavy_industry: "#C74634",
  kiln: "#B8860B",
  agri_seasonal: "#5B8C3E",
  unclassified: "#8A8F98"
};
var CLASS_LABELS = {
  flare: "Gas flare",
  heavy_industry: "Heavy industry",
  kiln: "Brick kiln",
  agri_seasonal: "Agri (seasonal)",
  unclassified: "Unclassified"
};
var CLASS_ORDER = ["flare", "heavy_industry", "kiln", "agri_seasonal", "unclassified"];
var MAP_STYLES = {
  light: "https://tiles.openfreemap.org/styles/positron",
  dark: "https://tiles.openfreemap.org/styles/dark"
};
/* Esri World Imagery — inline raster style so the basemap swap goes through
   the exact same setStyle path as the theme toggle */
var SAT_STYLE = {
  version: 8,
  name: "esri-world-imagery",
  sources: {
    esri: {
      type: "raster",
      tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
      tileSize: 256,
      maxzoom: 19,
      attribution: "Imagery © Esri, Maxar, Earthstar Geographics"
    }
  },
  layers: [{ id: "esri-imagery", type: "raster", source: "esri" }]
};
var MOCK_FORCED = /(?:^|[?&])mock=1(?:&|$)/.test(location.search);
var STALE_MS = 3 * 3600 * 1000;
var MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
var MONTH_FULL = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/* ---- 3D terrain + thermal skyline ---- */
/* free AWS Terrarium tiles; registered twice because MapLibre warns (and
   renders worse) when 3D terrain and a hillshade layer share one source */
var DEM_SOURCE = {
  type: "raster-dem",
  tiles: ["https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"],
  encoding: "terrarium",
  tileSize: 256,
  maxzoom: 15,
  attribution: "Terrain: Mapzen / AWS Terrain Tiles"
};
var TERRAIN_EXAGGERATION = 1.6;
var PITCH_3D = 58;
/* columns are a national / regional view — past COLUMNS_HIDE_Z they would be
   city-sized, so circles take over; they return once below COLUMNS_SHOW_Z */
var COLUMNS_HIDE_Z = 8.5;
var COLUMNS_SHOW_Z = 8.2;
/* column height, metres per sqrt(detection): Jharia (n ~ 96 000) tops out
   near 340 km at national zoom; a 100-detection source is an 11 km stub */
var HEIGHT_K = 1100;
/* one month holds roughly 1/40 of a decade total — monthly counts are
   scaled up so the timeline skyline stays legible (tn = 900 -> 132 km) */
var TL_HEIGHT_K = 4 * HEIGHT_K;
var COLUMN_STUB_M = 1500;    // dormant sources stay as 1.5 km ghosts
var HEX_HALF_WIDTH_PX = 5;   // footprint half-width on screen at a band's mid zoom
var EMPTY_FC = { type: "FeatureCollection", features: [] };
/* alert detections draw as two circle layers (core + rippling halo) instead
   of one DOM marker per detection: ~370 markers each cost a projection per
   frame and, with terrain on, a GPU depth read-back every 100 ms */
var ALERT_LAYERS = ["alert-halo", "alert-core"];
var HOVER_LAYERS = ALERT_LAYERS.concat(["src-circles", "src-columns", "live-dots"]);
var ALERT_PULSE_MS = 1800;       // one halo ripple per beat (the old CSS period)
var ALERT_PULSE_RISE_MS = 1350;  // expand-and-fade portion of each beat
var ALERT_R0 = 4;                // halo starts at the core radius…
var ALERT_R1 = 15;               // …and ripples out to this
var HOVER_THROTTLE_MS = 60;      // pointer-cursor hit test cadence

/* ---- globe projection (MapLibre 5) + cold open ---- */
/* ?globe=0 boots flat with no launch animation (screenshots, weak GPUs) */
var GLOBE_FORCED_OFF = /(?:^|[?&])globe=0(?:&|$)/.test(location.search);
/* vertical-perspective below z5, mercator above z6; the morph in between is
   MapLibre's own zoom-driven projection transition (the built-in "globe"
   preset only flattens at z11-12, far too late for a national dashboard) */
var GLOBE_PROJECTION = {
  type: ["interpolate", ["linear"], ["zoom"], 5, "vertical-perspective", 6, "mercator"]
};
var FLAT_PROJECTION = { type: "mercator" };
/* 3D stays on mercator: MapLibre 5 does draw terrain on the globe, but it
   switches the sky/fog off there (the skyline's horizon was tuned against
   them) and the subdivided globe mesh costs frame time at pitch 58 */
var GLOBE_WITH_3D = false;
var INDIA_VIEW = { center: [78.5, 22.5], zoom: 4.6 };
var COLD_OPEN = {
  zoom: 2.05,            // the whole Earth in a 900 px viewport
  start: [54.5, 14],     // 24 deg west of India: the spin carries India to centre
  spinMs: 2500,
  flyMs: 2800,
  minDelayMs: 700,       // let the first basemap tiles paint before the spin
  graceMs: 2500          // spin anyway if the registry is slower than the basemap
};

function reducedMotion() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/* ---------------- state ---------------- */

var state = {
  stats: null,
  sources: null,      // GeoJSON FC
  live: null,         // GeoJSON FC
  alerts: null,       // array
  replay: null,       // {meta, geojson} — cached after first fetch
  metrics: null,      // /api/metrics payload — cached after first fetch
  mode: "live",       // "live" | "replay" — which dataset feeds the detections layer
  basemap: "map",     // "map" | "sat" — street style vs Esri imagery
  insights: null,     // /api/insights payload — cached after first fetch
  timeline: {
    data: null,       // /api/timeline payload — cached after first fetch
    active: false,    // bar open + per-month radii applied
    idx: 0,
    playing: false,
    timer: null,
    fc: null,         // legacy slot — per-month "tn" now lives in feature-state
    cur: null         // Map id -> tn last pushed through setFeatureState
  },
  view3d: false,      // "3D" toggle — terrain, pitched camera, skyline columns
  globe: !GLOBE_FORCED_OFF,  // "Globe" toggle — projection preference (3D forces flat)
  coldOpen: "idle",   // idle | armed | spin | fly | done — the launch animation
  columns: {
    fc: null,         // hexagon FC in use; its features share property objects with baseFC
    baseFC: null,     // registry FC the hexagons were built from
    band: null,       // integer zoom band the footprints were sized for
    cache: {},        // band -> hexagon FC, so each zoom band is built once
    cacheBase: null,  // registry FC the cache belongs to
    visible: false    // columns currently drawn instead of circles
  },
  enabled: new Set(CLASS_ORDER),
  liveVisible: true,
  selectedAlertId: null,
  usedMock: false,
  layersAdded: false
};

/* ---------------- extension bus (feature modules in features/*.js) ---------
   window.AGNI.on(event, fn) / AGNI.emit(event, payload). Events emitted here:
   dataLoaded {stats,sources,live,alerts} · layersAdded · sourcePanel {props}
   · refreshed · modeChanged {mode} · timeline {active, idx, month} · view3d {on}
   · coldOpen {phase: spin | done} (AGNI.coldOpen.active() while it runs)
   Feature modules may also register a toolbar button via AGNI.addButton(). */
window.AGNI = window.AGNI || (function () {
  var handlers = {};
  return {
    on: function (ev, fn) { (handlers[ev] = handlers[ev] || []).push(fn); },
    emit: function (ev, payload) {
      (handlers[ev] || []).forEach(function (fn) {
        try { fn(payload); } catch (e) { console.error("[AGNI:" + ev + "]", e); }
      });
    },
    addButton: function (opts) {   // {id, label, title, onClick, pressed?}
      var bar = document.getElementById("toolbar2");
      if (!bar) return null;
      var b = document.createElement("button");
      b.id = opts.id; b.textContent = opts.label; b.title = opts.title || "";
      if (opts.pressed !== undefined) b.setAttribute("aria-pressed", String(!!opts.pressed));
      b.addEventListener("click", opts.onClick);
      bar.appendChild(b); bar.hidden = false;
      return b;
    }
  };
})();
AGNI.coldOpen = {
  active: function () {
    return state.coldOpen === "armed" || state.coldOpen === "spin" || state.coldOpen === "fly";
  }
};

var map = null;
var styleReady = false;
var alertMarkers = [];        // legacy DOM markers — stays empty, see ALERT_LAYERS
var alertPulseTimer = null;
var alertPulseStep = null;
var focusMarker = null;
var livePopup = null;

/* ---------------- data access ---------------- */

var MOCK_FILES = {
  stats: "stats.json",
  sources: "sources.json",
  live: "live.json",
  alerts: "alerts.json",
  source_detail: "source_detail.json",
  replay: "replay.json",
  metrics: "metrics.json",
  timeline: "timeline.json",
  insights: "insights.json"
};

function fetchJSON(url, opts) {
  return fetch(url, opts).then(function (r) {
    if (!r.ok) throw new Error("HTTP " + r.status + " for " + url);
    return r.json();
  });
}

/* mock/mockdata.js (~540 KB) is only pulled in when a ./mock/*.json fetch
   fails (file://, offline demo) — never on a normal API-backed load */
var embeddedMockPromise = null;
function loadEmbeddedMock() {
  if (window.__AGNI_MOCK__) return Promise.resolve(window.__AGNI_MOCK__);
  if (!embeddedMockPromise) {
    embeddedMockPromise = new Promise(function (resolve, reject) {
      var s = document.createElement("script");
      s.src = "mock/mockdata.js";
      s.async = true;
      s.onload = function () {
        if (window.__AGNI_MOCK__) resolve(window.__AGNI_MOCK__);
        else reject(new Error("embedded mock payload missing"));
      };
      s.onerror = function () { reject(new Error("embedded mock unavailable")); };
      document.head.appendChild(s);
    });
  }
  return embeddedMockPromise;
}

function loadMock(key) {
  return fetchJSON("./mock/" + MOCK_FILES[key]).catch(function (err) {
    return loadEmbeddedMock().then(function (m) {
      if (m && m[key]) return m[key];
      throw err;
    }, function () { throw err; });
  });
}

/* GET an API path; on failure (or ?mock=1) use the mock payload. */
function api(key, path, opts) {
  var p = MOCK_FORCED
    ? Promise.reject(new Error("mock forced"))
    : fetchJSON(path, opts);
  return p.catch(function (err) {
    if (!MOCK_FORCED) console.warn("API unavailable, using mock:", path, err.message);
    state.usedMock = true;
    return loadMock(key);
  });
}

/* ---------------- formatting ---------------- */

var nfInt = new Intl.NumberFormat("en-IN");

function fmtInt(v) { return v == null ? "—" : nfInt.format(v); }
function fmtPct(v) { return Math.round(v * 100) + "%"; }
function fmt1(v) { return (Math.round(v * 10) / 10).toFixed(1); }

function fmtDT(iso) {
  if (!iso) return "—";
  var d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata", day: "2-digit", month: "short",
    hour: "2-digit", minute: "2-digit", hour12: false
  }) + " IST";
}

function fmtTime(iso) {
  if (!iso) return "—";
  var d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false
  }) + " IST";
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

/* ---------------- theme ---------------- */

function currentTheme() {
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("agni_theme", t); } catch (e) {}
  // on satellite the theme affects panels only — imagery stays put
  if (map && state.basemap !== "sat") {
    swapStyle();                       // full swap; styledata re-adds our layers
  } else if (map) {
    if (state.view3d) applyTerrain();  // no swap on imagery, but the sky follows the theme
    applySky();                        // …and so does the globe's atmosphere
    updateAlertPaint();                // alert red is a theme token
  }
}

/* every setStyle drops our sources/layers AND resets terrain (MapLibre's
   Style._load calls setTerrain(null)); clearing terrain up front keeps the
   renderer from holding a Terrain bound to the outgoing style's source cache
   while the new style is fetched. The styledata path puts everything back. */
function prepareStyleSwap() {
  state.layersAdded = false;
  styleReady = false;
  try {
    if (map.getTerrain()) map.setTerrain(null);
  } catch (e) { /* style mid-load — the incoming style resets terrain anyway */ }
}

/* ---------------- basemap (street / satellite) ---------------- */

function currentMapStyle() {
  // fresh copy each time: MapLibre keeps the object it is handed as its
  // stylesheet and setSky() writes into it, so a shared SAT_STYLE would
  // carry the 3D sky into every later (flat) satellite load
  return state.basemap === "sat" ? Object.assign({}, SAT_STYLE) : MAP_STYLES[currentTheme()];
}

function setBasemap(b) {
  if (state.basemap === b) return;
  state.basemap = b;
  syncBasemapSeg();
  if (!map) return;
  swapStyle();  // overlays re-add via styledata
}

function syncBasemapSeg() {
  document.querySelectorAll("#seg-basemap .seg-btn").forEach(function (b) {
    var on = b.getAttribute("data-basemap") === state.basemap;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

function viewOnSatellite(p) {
  var f = sourceFeatureById(+p.id);
  var coords = f ? f.geometry.coordinates
    : (p.lon != null ? [+p.lon, +p.lat] : null);
  setBasemap("sat");
  if (map && coords) {
    // with 3D on this becomes a terrain flyover; flat mode keeps the plain zoom
    var view = state.view3d
      ? { center: coords, zoom: 13.5, pitch: 60, bearing: -20 }
      : { center: coords, zoom: 14 };
    if (reducedMotion()) map.jumpTo(view);
    else map.flyTo(Object.assign({ essential: true, speed: 1.2 }, view));
  }
}

/* ---------------- style loading ---------------- */

/* Street styles are fetched as JSON (every URL inside them is absolute) so
   the projection can be written into the stylesheet before MapLibre loads
   it: Style._load resets the projection to whatever the style declares, and
   a setProjection() afterwards would reload every tile in the new
   projection. Falls back to the plain URL (flat first frame, applyProjection
   catches up on styledata) if the fetch fails or stalls. */
var styleJSONCache = {};
var STYLE_FETCH_MS = 4000;

function resolveStyle(spec) {
  if (typeof spec !== "string") return Promise.resolve(spec);
  if (styleJSONCache[spec]) return Promise.resolve(styleJSONCache[spec]);
  var timeout = new Promise(function (resolve) {
    setTimeout(function () { resolve(spec); }, STYLE_FETCH_MS);
  });
  var fetched = fetchJSON(spec).then(function (json) {
    if (!json || json.version !== 8 || !json.layers) throw new Error("not a style");
    styleJSONCache[spec] = json;
    return json;
  }).catch(function (err) {
    console.warn("style JSON unavailable, loading by URL:", err.message);
    return spec;
  });
  return Promise.race([fetched, timeout]);
}

/* the object handed to MapLibre: a fresh copy carrying projectionWanted() */
function styleForMap(st) {
  if (typeof st === "string") { projectionApplied = null; return st; }
  return withProjection(st);
}

var styleSwapSeq = 0;
function swapStyle() {
  var seq = ++styleSwapSeq;
  resolveStyle(currentMapStyle()).then(function (st) {
    if (seq !== styleSwapSeq || !map) return;   // a later toggle superseded this one
    prepareStyleSwap();
    // diff:false forces a full style swap so 'style.load' fires and our
    // layers are re-added (diff mode drops them without firing the event)
    map.setStyle(styleForMap(st), { diff: false });
  });
}

/* ---------------- projection (globe / flat) ---------------- */

function projectionWanted() {
  return (state.globe && (GLOBE_WITH_3D || !state.view3d)) ? GLOBE_PROJECTION : FLAT_PROJECTION;
}

var projectionApplied = null;   // JSON of the projection the live style carries

function withProjection(style) {
  var want = projectionWanted();
  projectionApplied = JSON.stringify(want);
  return Object.assign({}, style, { projection: want });
}

/* reconcile the live style with projectionWanted(): the Globe / 3D toggles
   between swaps, and URL-loaded styles that came up flat. setProjection is
   an instant swap that reloads every source's tiles, hence the bookkeeping. */
function applyProjection() {
  if (!map || !styleReady) return;
  var want = projectionWanted();
  var key = JSON.stringify(want);
  if (key !== projectionApplied) {
    try {
      map.setProjection(want);
      projectionApplied = key;
    } catch (e) { /* style mid-swap; addLayersNow calls back in */ }
  }
  applySky();
}

function setGlobe(on) {
  on = !!on;
  if (state.globe === on) return;
  state.globe = on;
  syncGlobeBtn();
  applyProjection();
}

function toggleGlobe() { setGlobe(!state.globe); }

function syncGlobeBtn() {
  var b = $("btn-globe");
  if (!b) return;
  b.setAttribute("aria-pressed", state.globe ? "true" : "false");
}

/* sky for the current mode: the 3D horizon gradient, the globe's atmosphere
   glow, or none at all on a flat map */
function applySky() {
  if (!map || !styleReady || typeof map.setSky !== "function") return;
  try {
    if (state.view3d) map.setSky(skySpec());
    else if (projectionWanted() === GLOBE_PROJECTION) map.setSky(globeSkySpec());
    else if (map.getSky()) map.setSky(undefined);
  } catch (e) { /* style mid-swap */ }
}

/* MapLibre's globe atmosphere is a fixed scattering shader; the blend is
   the only knob, so the light theme keeps it faint over the paper backdrop
   and the sky/fog colours match the container so a pitched flat view (past
   z6, 3D off) shows no horizon band */
function globeSkySpec() {
  var space = spaceColor();
  return {
    "sky-color": space,
    "horizon-color": space,
    "fog-color": space,
    "fog-ground-blend": 1,
    "horizon-fog-blend": 1,
    "sky-horizon-blend": 1,
    "atmosphere-blend": currentTheme() === "dark" ? 0.85 : 0.5
  };
}

function spaceColor() {
  var v = getComputedStyle(document.documentElement).getPropertyValue("--space");
  return (v && v.trim()) || (currentTheme() === "dark" ? "#05070C" : "#E3DDD2");
}

/* ---------------- cold open: spinning globe -> India ---------------- */

function coldOpenWanted() {
  return state.globe && !GLOBE_FORCED_OFF && !reducedMotion();
}

/* spin once the registry dots are on the globe (or after a short grace
   period when the data is slower than the basemap), then dive into India.
   Not map 'load': at z2 that waits for every tile on the planet (~4 s cold).
   Any gesture ends the show where it is; programmatic flights other panels
   start cancel the ease themselves and are caught by the early moveend. */
function armColdOpen() {
  state.coldOpen = "armed";
  var created = performance.now(), started = false;
  function go() {
    if (started || state.coldOpen !== "armed") return;
    var since = performance.now() - created, painted = false;
    try {   // registry dots on and the basemap's first tiles in
      painted = state.layersAdded && map.isSourceLoaded("sources") && map.areTilesLoaded();
    } catch (e) { /* mid-swap */ }
    if (since < COLD_OPEN.minDelayMs || (!painted && since < COLD_OPEN.graceMs)) {
      setTimeout(go, 120);
      return;
    }
    started = true;
    startColdOpen();
  }
  map.once("render", go);
  var box = map.getCanvasContainer();
  ["mousedown", "touchstart", "wheel", "keydown"].forEach(function (ev) {
    box.addEventListener(ev, interruptColdOpen, { passive: true, capture: true });
  });
  map.on("movestart", function (e) { if (e && e.originalEvent) interruptColdOpen(); });
}

function startColdOpen() {
  if (!map || state.coldOpen !== "armed") return;
  state.coldOpen = "spin";
  AGNI.emit("coldOpen", { phase: "spin" });
  var t0 = performance.now();
  map.once("moveend", function () {
    if (state.coldOpen !== "spin") return;
    // an early end means a gesture or another flight took the camera
    if (performance.now() - t0 < COLD_OPEN.spinMs - 150) { endColdOpen(); return; }
    state.coldOpen = "fly";
    map.once("moveend", function () { if (state.coldOpen === "fly") endColdOpen(); });
    map.easeTo({
      center: INDIA_VIEW.center, zoom: INDIA_VIEW.zoom,
      duration: COLD_OPEN.flyMs, essential: true,
      easing: function (t) { return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; }
    });
  });
  map.easeTo({
    center: [INDIA_VIEW.center[0], COLD_OPEN.start[1]],
    duration: COLD_OPEN.spinMs, essential: true,
    easing: function (t) { return Math.sin(t * Math.PI / 2); }   // eases out into the dive
  });
}

function interruptColdOpen() {
  var ph = state.coldOpen;
  if (ph !== "armed" && ph !== "spin" && ph !== "fly") return;
  state.coldOpen = "done";        // before stop(): its moveend must not chain the dive
  if (ph !== "armed") { try { map.stop(); } catch (e) { /* no-op */ } }
  AGNI.emit("coldOpen", { phase: "done" });
}

function endColdOpen() {
  if (state.coldOpen === "done") return;
  state.coldOpen = "done";
  AGNI.emit("coldOpen", { phase: "done" });
}

/* ---------------- map ---------------- */

function initMap() {
  if (typeof maplibregl === "undefined") {
    toast("Basemap library unavailable (offline?) — panels still work.", 6000);
    return;
  }
  // the style JSON comes first so the globe is in the stylesheet from the
  // first frame (data loads in parallel; maybeAddLayers waits for the map)
  resolveStyle(currentMapStyle()).then(function (st) {
    if (!map) createMap(styleForMap(st));
  });
}

function createMap(style) {
  var cold = coldOpenWanted();
  map = new maplibregl.Map({
    container: "map",
    style: style,
    center: cold ? COLD_OPEN.start : INDIA_VIEW.center,
    zoom: cold ? COLD_OPEN.zoom : INDIA_VIEW.zoom
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");

  // 'style.load' does not re-fire on setStyle in maplibre 4.x — 'styledata'
  // does (initial load included). maybeAddLayers is idempotent and retries
  // on the next styledata if the style is not ready yet.
  // 'styledata' fires many times per style swap (every source / layer
  // change); the re-add itself runs once — afterwards this is a no-op
  map.on("styledata", function () {
    styleReady = true;
    if (!state.layersAdded) maybeAddLayers();
  });

  map.on("click", function (e) {
    if (!state.layersAdded) return;
    var layers = HOVER_LAYERS.filter(function (l) { return map.getLayer(l); });
    var feats = map.queryRenderedFeatures(e.point, { layers: layers });
    if (!feats.length) return;
    var al = feats.find(function (f) { return ALERT_LAYERS.indexOf(f.layer.id) !== -1; });
    if (al) { selectAlertFeature(al); return; }
    var src = feats.find(function (f) {
      return f.layer.id === "src-circles" || f.layer.id === "src-columns";
    });
    if (src) { openSourcePanel(src.properties); return; }
    showLivePopup(feats[0], e.lngLat);
  });

  // one throttled hit test for the pointer cursor, instead of a delegated
  // mouseenter/mouseleave pair per layer (each re-queried the map on every
  // mousemove — and with terrain on a query reads back GPU depth)
  var hoverPoint = null, hoverTimer = null, hoverLast = 0, hoverOn = false;
  function hoverTest() {
    hoverTimer = null;
    hoverLast = performance.now();
    if (!hoverPoint || !state.layersAdded) return;
    var layers = HOVER_LAYERS.filter(function (l) { return map.getLayer(l); });
    var hit = false;
    try {
      hit = layers.length > 0 &&
        map.queryRenderedFeatures(hoverPoint, { layers: layers }).length > 0;
    } catch (err) { /* style mid-swap */ }
    if (hit !== hoverOn) {
      hoverOn = hit;
      map.getCanvas().style.cursor = hit ? "pointer" : "";
    }
  }
  map.on("mousemove", function (e) {
    hoverPoint = e.point;
    if (hoverTimer) return;
    var wait = Math.max(0, HOVER_THROTTLE_MS - (performance.now() - hoverLast));
    hoverTimer = setTimeout(hoverTest, wait);
  });
  map.on("mouseout", function () {
    hoverPoint = null;
    if (hoverOn) { hoverOn = false; map.getCanvas().style.cursor = ""; }
  });

  // skyline columns swap with circles at city scale and re-size per zoom band
  map.on("zoomend", syncColumns);

  map.on("error", function (e) {
    // tile/style errors are non-fatal; log only
    if (e && e.error) console.warn("map error:", e.error.message || e.error);
  });

  if (cold) armColdOpen();
}

function firstSymbolLayerId() {
  var layers = map.getStyle().layers || [];
  for (var i = 0; i < layers.length; i++) {
    if (layers[i].type === "symbol") return layers[i].id;
  }
  return undefined;
}

function classFilterExpr() {
  return ["in", ["get", "cls"], ["literal", Array.from(state.enabled)]];
}

/* one palette for circles and skyline columns */
function classColorExpr() {
  return [
    "match", ["get", "cls"],
    "flare", CLASS_COLORS.flare,
    "heavy_industry", CLASS_COLORS.heavy_industry,
    "kiln", CLASS_COLORS.kiln,
    "agri_seasonal", CLASS_COLORS.agri_seasonal,
    CLASS_COLORS.unclassified
  ];
}

/* the FeatureCollection currently feeding the detections ("live") layer */
function currentDetectionsFC() {
  return (state.mode === "replay" && state.replay)
    ? state.replay.geojson
    : state.live;
}

function maybeAddLayers() {
  if (!map || state.layersAdded || !state.sources || !state.live) return;
  if (!styleReady) return;

  try {
    addLayersNow();
    state.layersAdded = true;
    if (state.timeline.active) reapplyTimelineToMap();  // survive style swaps
    AGNI.emit("layersAdded");
  } catch (err) {
    // style mid-swap; a later styledata event retries (getSource/getLayer
    // guards make the retry safe after a partial add)
    console.warn("layer add deferred:", err.message);
  }
}

/* base (n-driven) circle paint — shared by first add and timeline restore;
   on satellite imagery the dots get a white stroke + a touch more opacity */
function baseCirclePaint() {
  var sat = state.basemap === "sat";
  return {
    radius: [
      "interpolate", ["linear"], ["sqrt", ["get", "n"]],
      3.87, 4,     /* n = 15  -> 4 px  */
      50, 14       /* n = 2500 -> 14 px */
    ],
    opacity: sat ? 0.95 : 0.85,
    strokeColor: sat ? "#FFFFFF"
      : (currentTheme() === "dark" ? "#14171E" : "#FAF7F2"),
    strokeOpacity: sat ? 1 : 0.9
  };
}

function addLayersNow() {
  applyProjection();   // URL-loaded styles come up flat; toggles flipped mid-swap
  var before = firstSymbolLayerId();
  var base = baseCirclePaint();

  // promoteId: the timeline drives per-month radii / heights through
  // feature-state keyed by registry id, so a tick never re-uploads data
  if (!map.getSource("sources")) {
    map.addSource("sources", { type: "geojson", data: state.sources, promoteId: "id" });
  }
  if (!map.getSource("live")) {
    map.addSource("live", { type: "geojson", data: currentDetectionsFC() });
  }
  // DEM sources are created by applyTerrain() when 3D turns on and removed
  // by clearTerrain() when it turns off — flat mode holds no terrain tiles

  // skyline columns: decide up front whether they (not circles) draw now
  var cols = columnsWanted();
  state.columns.visible = cols;
  if (cols && columnsStale()) buildColumnsFC();
  if (!map.getSource("columns")) {
    map.addSource("columns", {
      type: "geojson",
      data: (cols && state.columns.fc) ? state.columns.fc : EMPTY_FC,
      promoteId: "id"
    });
  }

  if (!map.getLayer("src-circles")) map.addLayer({
    id: "src-circles",
    type: "circle",
    source: "sources",
    filter: classFilterExpr(),
    layout: { visibility: cols ? "none" : "visible" },
    paint: {
      "circle-color": classColorExpr(),
      "circle-radius": base.radius,
      "circle-opacity": base.opacity,
      "circle-stroke-width": 1,
      "circle-stroke-color": base.strokeColor,
      "circle-stroke-opacity": base.strokeOpacity
    }
  }, before);

  if (!map.getLayer("src-columns")) map.addLayer({
    id: "src-columns",
    type: "fill-extrusion",
    source: "columns",
    filter: classFilterExpr(),
    layout: { visibility: cols ? "visible" : "none" },
    paint: {
      "fill-extrusion-color": columnColorExpr(),
      "fill-extrusion-opacity": 0.88,
      "fill-extrusion-base": 0,
      "fill-extrusion-height": columnHeightExpr()
    }
  }, before);

  if (!map.getLayer("live-dots")) map.addLayer({
    id: "live-dots",
    type: "circle",
    source: "live",
    filter: ["!=", ["get", "is_alert"], true],
    layout: {
      visibility: (state.liveVisible && !state.timeline.active) ? "visible" : "none"
    },
    paint: {
      "circle-color": [
        "case", ["==", ["get", "daynight"], "N"], "#FFBE5C", "#DE9E3C"
      ],
      "circle-opacity": [
        "case", ["==", ["get", "daynight"], "N"], 0.95, 0.7
      ],
      "circle-radius": [
        "interpolate", ["linear"], ["zoom"], 4, 2, 8, 3.5, 12, 5
      ]
    }
  }, before);

  var alertsOn = alertsVisible();
  var alertCol = alertColor();
  if (!map.getLayer("alert-halo")) map.addLayer({
    id: "alert-halo",
    type: "circle",
    source: "live",
    filter: ["==", ["get", "is_alert"], true],
    layout: { visibility: alertsOn ? "visible" : "none" },
    paint: {
      "circle-radius": ALERT_R0,
      "circle-color": alertCol,
      "circle-opacity": 0,
      "circle-stroke-width": 2,
      "circle-stroke-color": alertCol,
      "circle-stroke-opacity": 0.9
    }
  }, before);

  if (!map.getLayer("alert-core")) map.addLayer({
    id: "alert-core",
    type: "circle",
    source: "live",
    filter: ["==", ["get", "is_alert"], true],
    layout: { visibility: alertsOn ? "visible" : "none" },
    paint: {
      "circle-radius": ALERT_R0,
      "circle-color": alertCol,
      "circle-stroke-width": 1.5,
      "circle-stroke-color": base.strokeColor
    }
  }, before);

  if (state.view3d) applyTerrain();  // terrain / hillshade / sky per style
  applySky();                        // globe atmosphere / 3D sky / none
  syncAlertLayer();                  // (re)start the halo ripple if alerts show
  updateLegend3dNote();
}

function refreshMapData() {
  if (!map) return;
  var s = map.getSource("sources");
  var l = map.getSource("live");
  var det = currentDetectionsFC();
  if (s && state.sources) {
    s.setData(state.sources);
    if (state.timeline.active) {
      state.timeline.cur = null;       // re-push every tn against the fresh registry
      timelineSetMonth(state.timeline.idx);
    }
  }
  if (l && det) l.setData(det);
  invalidateColumns();                 // hexagons must follow the new registry
  syncColumns();
  syncAlertLayer();
  maybeAddLayers();
}

function showLivePopup(feat, lngLat) {
  var p = feat.properties;
  var html =
    "FRP " + fmt1(+p.frp) + " MW · " + esc(p.satellite) +
    " · " + (p.daynight === "N" ? "night" : "day") + "<br>" +
    esc(p.cls) + " · " + fmtDT(p.acq_datetime);
  if (livePopup) livePopup.remove();
  livePopup = new maplibregl.Popup({ closeButton: false, offset: 8 })
    .setLngLat(lngLat).setHTML(html).addTo(map);
}

/* ---------------- alert markers ---------------- */

/* alert detections are drawn from the "live" source by ALERT_LAYERS. This
   keeps the historical entry point (mode / timeline / refresh paths call it)
   and reconciles layer visibility plus the halo ripple; any legacy DOM
   markers are dropped so nothing costs a per-frame projection. */
function rebuildAlertMarkers() {
  alertMarkers.forEach(function (m) { m.remove(); });
  alertMarkers = [];
  syncAlertLayer();
}

function alertsVisible() {
  return state.mode !== "replay" &&    // alerts are live-only
    !state.timeline.active &&          // temporal view is archive-only
    !!(map && state.live);
}

function alertColor() {
  var v = getComputedStyle(document.documentElement).getPropertyValue("--sev3");
  return (v && v.trim()) || "#B93425";
}

function syncAlertLayer() {
  if (!map) return;
  var on = alertsVisible();
  try {
    ALERT_LAYERS.forEach(function (l) {
      if (map.getLayer(l)) map.setLayoutProperty(l, "visibility", on ? "visible" : "none");
    });
  } catch (e) { /* style mid-swap; addLayersNow sets visibility on re-add */ }
  if (on && map.getLayer("alert-halo")) startAlertPulse();
  else stopAlertPulse();
}

function updateAlertPaint() {
  if (!map) return;
  var c = alertColor();
  try {
    if (map.getLayer("alert-halo")) {
      map.setPaintProperty("alert-halo", "circle-color", c);
      map.setPaintProperty("alert-halo", "circle-stroke-color", c);
    }
    if (map.getLayer("alert-core")) {
      map.setPaintProperty("alert-core", "circle-color", c);
      map.setPaintProperty("alert-core", "circle-stroke-color", baseCirclePaint().strokeColor);
    }
  } catch (e) { /* style mid-swap */ }
}

/* halo ripple: snap to the core radius, then expand and fade over
   ALERT_PULSE_RISE_MS through MapLibre's paint transitions — two property
   writes per beat, no per-frame JS. Paused while the tab is hidden; a static
   ring under prefers-reduced-motion (as the CSS animation was). */
function setHaloPaint(radius, opacity, ms) {
  var tr = { duration: ms, delay: 0 };
  map.setPaintProperty("alert-halo", "circle-radius-transition", tr);
  map.setPaintProperty("alert-halo", "circle-stroke-opacity-transition", tr);
  map.setPaintProperty("alert-halo", "circle-radius", radius);
  map.setPaintProperty("alert-halo", "circle-stroke-opacity", opacity);
}

function alertPulseBeat() {
  if (!map || !map.getLayer("alert-halo") || document.hidden) return;
  try {
    setHaloPaint(ALERT_R0, 0.9, 0);
    clearTimeout(alertPulseStep);
    alertPulseStep = setTimeout(function () {
      alertPulseStep = null;
      if (!map || !map.getLayer("alert-halo")) return;
      try { setHaloPaint(ALERT_R1, 0, ALERT_PULSE_RISE_MS); } catch (e) { /* mid-swap */ }
    }, 50);
  } catch (e) { /* style mid-swap; the next beat retries */ }
}

function startAlertPulse() {
  if (reducedMotion()) {
    stopAlertPulse();
    try { setHaloPaint(11, 0.55, 0); } catch (e) { /* mid-swap */ }
    return;
  }
  if (alertPulseTimer) return;
  alertPulseTimer = setInterval(alertPulseBeat, ALERT_PULSE_MS);
  alertPulseBeat();
}

function stopAlertPulse() {
  clearInterval(alertPulseTimer);
  clearTimeout(alertPulseStep);
  alertPulseTimer = null;
  alertPulseStep = null;
}

/* click on an alert detection: open its alert (nearest-alert fallback for
   snapshots that predate alert_id) */
function selectAlertFeature(f) {
  var p = f.properties || {};
  if (p.alert_id != null && p.alert_id !== "") { selectAlert(+p.alert_id); return; }
  var c = f.geometry && f.geometry.coordinates;
  var a = c ? nearestAlert(c[1], c[0]) : null;
  if (a) selectAlert(a.id);
}

function nearestAlert(lat, lon) {
  var best = null, bestD = Infinity;
  (state.alerts || []).forEach(function (a) {
    var d = Math.pow(a.lat - lat, 2) + Math.pow(a.lon - lon, 2);
    if (d < bestD) { bestD = d; best = a; }
  });
  return best;
}

/* ---------------- stats / header ---------------- */

function $(id) { return document.getElementById(id); }

function updateStatsUI() {
  var s = state.stats;
  if (!s) return;
  $("chip-sources").textContent = fmtInt(s.n_sources);
  $("chip-live").textContent = fmtInt(s.live && s.live.n_detections);
  var na = s.live ? s.live.n_alerts : 0;
  $("chip-alerts").textContent = fmtInt(na);
  $("chip-alerts-btn").classList.toggle("alerting", na > 0);
  $("chip-updated").textContent = fmtTime(s.live && s.live.fetched_at);
  checkStale();
}

function checkStale() {
  var s = state.stats;
  var el = $("stale-notice");
  if (state.mode === "replay") { el.hidden = true; return; }  // replay banner owns the slot
  if (!s) { el.hidden = true; return; }
  var fa = s.live && s.live.fetched_at;
  if (!fa) {
    $("stale-ts").textContent = "never";
    el.hidden = false;
    return;
  }
  var age = Date.now() - new Date(fa).getTime();
  if (age > STALE_MS) {
    $("stale-ts").textContent = fmtDT(fa);
    el.hidden = false;
  } else {
    el.hidden = true;
  }
}

/* ---------------- legend ---------------- */

function buildLegend() {
  var wrap = $("legend-classes");
  wrap.innerHTML = "";
  var counts = (state.stats && state.stats.by_class) || {};
  CLASS_ORDER.forEach(function (cls) {
    var row = document.createElement("label");
    row.className = "legend-row";
    row.innerHTML =
      '<input type="checkbox" checked data-cls="' + cls + '">' +
      '<span class="swatch" style="background:' + CLASS_COLORS[cls] + '"></span>' +
      '<span class="lbl">' + CLASS_LABELS[cls] + "</span>" +
      '<span class="cnt">' + (counts[cls] != null ? fmtInt(counts[cls]) : "") + "</span>";
    row.querySelector("input").addEventListener("change", function (e) {
      if (e.target.checked) state.enabled.add(cls);
      else state.enabled.delete(cls);
      if (map) {
        ["src-circles", "src-columns"].forEach(function (l) {
          if (map.getLayer(l)) map.setFilter(l, classFilterExpr());
        });
      }
    });
    wrap.appendChild(row);
  });
  $("legend-live-cnt").textContent =
    state.live ? fmtInt(state.live.features.length) : "";
}

/* ---------------- live / replay mode ---------------- */

function setMode(mode) {
  if (state.mode === mode) return;
  if (mode !== "replay") {
    state.mode = "live";
    applyMode();
    return;
  }
  if (state.replay) {
    state.mode = "replay";
    applyMode();
    return;
  }
  api("replay", "/api/replay").then(function (r) {
    if (!r || !r.geojson) throw new Error("bad replay payload");
    state.replay = r;
    state.mode = "replay";
    applyMode();
  }).catch(function (err) {
    toast("Replay unavailable: " + err.message, 5000);
    applyMode();  // re-sync segmented control to the still-live state
  });
}

function applyMode() {
  var replay = state.mode === "replay";
  var meta = replay && state.replay ? state.replay.meta : null;

  document.querySelectorAll("#seg-mode .seg-btn").forEach(function (b) {
    var on = b.getAttribute("data-mode") === state.mode;
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });

  if (map) {
    var l = map.getSource("live");
    var det = currentDetectionsFC();
    if (l && det) l.setData(det);
  }
  rebuildAlertMarkers();  // clears markers in replay, restores them in live

  var rb = $("btn-refresh");
  if (replay) {
    $("alerts-drawer").hidden = true;  // alerts are live-only
    $("chip-live-k").textContent = "Replay";
    $("chip-live").textContent = fmtInt(meta && meta.n_detections);
    $("chip-alerts").textContent = "—";
    $("chip-alerts-btn").classList.remove("alerting");
    $("toggle-live-lbl").textContent = "Replay detections";
    $("legend-live-cnt").textContent = meta ? fmtInt(meta.n_detections) : "";
    $("replay-window").textContent =
      meta ? meta.window_start + " to " + meta.window_end : "—";
    $("replay-notice").hidden = false;
    $("stale-notice").hidden = true;
    rb.disabled = true;
    rb.title = "switch to Live to refresh";
  } else {
    $("chip-live-k").textContent = "Live 24 h";
    $("toggle-live-lbl").textContent = "Live detections (24 h)";
    $("legend-live-cnt").textContent =
      state.live ? fmtInt(state.live.features.length) : "";
    $("replay-notice").hidden = true;
    rb.disabled = false;
    rb.title = "Fetch latest detections";
    updateStatsUI();  // restores live chip values, alert badge, staleness
  }
}

/* ---------------- alerts drawer ---------------- */

var SEV_LABEL = { 3: "SEV 3 · CRITICAL", 2: "SEV 2 · HIGH", 1: "SEV 1 · WATCH", 0: "SEV 0 · INFO" };

function sourceById(id) {
  if (id == null || !state.sources) return null;
  var f = sourceFeatureById(id);
  return f ? f.properties : null;
}

function sourceFeatureById(id) {
  if (id == null || !state.sources) return null;
  return state.sources.features.find(function (x) {
    return x.properties.id === id;
  }) || null;
}

/* fly to a registry feature and open its panel (insights rows, search hits) */
function focusSource(f, zoom) {
  if (map && f.geometry) {
    var view = { center: f.geometry.coordinates, zoom: zoom };
    if (reducedMotion()) map.jumpTo(view);
    else map.flyTo(Object.assign({ essential: true, speed: 1.6 }, view));
  }
  openSourcePanel(f.properties);
}

function renderAlerts() {
  var list = $("alerts-list");
  list.innerHTML = "";
  var alerts = (state.alerts || []).slice().sort(function (a, b) {
    return b.severity - a.severity || new Date(b.first_seen) - new Date(a.first_seen);
  });
  if (!alerts.length) {
    var li = document.createElement("li");
    li.className = "drawer-empty";
    li.textContent = "No active alerts in the last 24 h.";
    list.appendChild(li);
    return;
  }
  alerts.forEach(function (a) {
    var li = document.createElement("li");
    li.className = "alert-item" + (a.id === state.selectedAlertId ? " selected" : "");
    li.setAttribute("tabindex", "0");
    var near = "";
    var ns = sourceById(a.nearest_source_id);
    if (ns) {
      near = ' · near <span class="lnk" data-src="' + ns.id + '">' +
        esc(ns.name || "source #" + ns.id) + "</span> (" + fmt1(a.nearest_source_km) + " km)";
    } else if (a.nearest_source_km == null) {
      near = " · no known source nearby";
    }
    li.innerHTML =
      '<div class="alert-top"><span class="sev sev-' + a.severity + '">' +
      SEV_LABEL[a.severity] + '</span><span class="when">' + fmtDT(a.first_seen) + "</span></div>" +
      '<div class="alert-note">' + esc(a.note) + "</div>" +
      '<div class="alert-meta">' + a.n_detections + " det · max FRP " +
      fmt1(a.max_frp) + " MW" + near + "</div>";
    li.addEventListener("click", function () { selectAlert(a.id); });
    li.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectAlert(a.id); }
    });
    var lnk = li.querySelector(".lnk");
    if (lnk) {
      lnk.addEventListener("click", function (e) {
        e.stopPropagation();
        var props = sourceById(+lnk.getAttribute("data-src"));
        if (props) openSourcePanel(props);
      });
    }
    list.appendChild(li);
  });
}

function selectAlert(id) {
  var a = (state.alerts || []).find(function (x) { return x.id === id; });
  if (!a) return;
  state.selectedAlertId = id;
  $("alerts-drawer").hidden = false;
  renderAlerts();
  if (map) {
    if (!focusMarker) {
      var el = document.createElement("div");
      el.className = "alert-focus";
      focusMarker = new maplibregl.Marker({ element: el });
    }
    focusMarker.setLngLat([a.lon, a.lat]).addTo(map);
    var view = { center: [a.lon, a.lat], zoom: Math.max(map.getZoom(), 8.6) };
    if (reducedMotion()) map.jumpTo(view);
    else map.flyTo(Object.assign({ essential: true, speed: 1.4 }, view));
  }
}

/* ---------------- source panel ---------------- */

function parseProps(p) {
  // properties from queryRenderedFeatures arrive JSON-stringified for arrays
  var out = Object.assign({}, p);
  if (typeof out.seasonality === "string") {
    try { out.seasonality = JSON.parse(out.seasonality); } catch (e) { out.seasonality = null; }
  }
  return out;
}

function openSourcePanel(rawProps) {
  var p = parseProps(rawProps);
  var panel = $("source-panel");
  panel.hidden = false;
  $("sp-name").textContent = p.name || ("Unnamed source #" + p.id);
  var color = CLASS_COLORS[p.cls] || CLASS_COLORS.unclassified;

  var sub = [];
  if (p.subtype) sub.push(esc(p.subtype));
  if (p.label_source) sub.push("label: " + esc(p.label_source));
  sub.push("id " + p.id);

  var body = $("sp-body");
  body.innerHTML =
    '<div class="badge-row">' +
      '<span class="cls-badge"><span class="swatch" style="background:' + color + '"></span>' +
      (CLASS_LABELS[p.cls] || esc(p.cls)) + "</span>" +
      '<span class="conf">' + fmtPct(+p.confidence) + " conf</span>" +
    "</div>" +
    '<div class="sp-sub">' + sub.join(" · ") + "</div>" +
    '<button class="sp-sat" title="Switch to Esri imagery and zoom in">' +
      "View on satellite</button>" +
    '<div class="stat-grid">' +
      statCell("Detections", fmtInt(+p.n)) +
      statCell("Years active", p.years_active) +
      statCell("Months / yr", fmt1(+p.months_per_year)) +
      statCell("Night share", fmtPct(+p.night_frac)) +
      statCell("FRP mean", fmt1(+p.frp_mean) + ' <small>MW</small>') +
      statCell("FRP max", fmt1(+p.frp_max) + ' <small>MW</small>') +
    "</div>" +
    '<div id="sp-chips"></div>' +
    '<div class="chart-block"><h3>Seasonality — share of detections by month</h3>' +
      '<div class="chart-wrap" id="sp-season"></div></div>' +
    '<div class="chart-block"><h3 id="sp-monthly-title">Monthly detections</h3>' +
      '<div class="chart-wrap" id="sp-spark"><div class="sp-loading">Loading history…</div></div></div>' +
    '<div class="sp-dates">first seen ' + esc(p.first_seen) +
      " · last seen " + esc(p.last_seen) +
      " · " + fmtInt(+p.area_cells) + " grid cells</div>";

  body.querySelector(".sp-sat").addEventListener("click", function () {
    viewOnSatellite(p);
  });

  // Sentinel-2 chips (only exist for pre-fetched industrial sources; the
  // endpoint is cheap, so probe it and stay silent when there is nothing)
  if (!MOCK_FORCED) {
    fetchJSON("/api/chips/" + p.id).then(function (c) {
      if ($("source-panel").hidden || (!c.tc && !c.swir)) return;
      var el = $("sp-chips");
      if (!el) return;
      var imgs = [];
      if (c.tc) imgs.push('<figure><img src="' + esc(c.tc) +
        '" alt="Sentinel-2 true colour"><figcaption>True colour</figcaption></figure>');
      if (c.swir) imgs.push('<figure><img src="' + esc(c.swir) +
        '" alt="Sentinel-2 SWIR composite"><figcaption>SWIR (heat)</figcaption></figure>');
      el.innerHTML = '<div class="chart-block"><h3>Sentinel-2 — most recent clear view' +
        (c.acquired ? " · acquired " + esc(c.acquired) : "") + "</h3>" +
        '<div class="chip-row">' + imgs.join("") + "</div></div>";
    }).catch(function () { /* no chips for this source */ });
  }

  if (Array.isArray(p.seasonality) && p.seasonality.length === 12) {
    $("sp-season").innerHTML = seasonalitySVG(p.seasonality, color);
  } else {
    $("sp-season").innerHTML = '<div class="sp-loading">No seasonality data.</div>';
  }

  api("source_detail", "/api/sources/" + p.id).then(function (detail) {
    if ($("source-panel").hidden) return;
    var monthly = detail && detail.monthly;
    if (!monthly || !monthly.length) throw new Error("no monthly data");
    // mock fallback reuses one detail file for any id — note it if ids differ
    var mocked = !detail.properties || detail.properties.id !== p.id;
    $("sp-monthly-title").textContent = "Monthly detections — " +
      monthly[0].ym + " to " + monthly[monthly.length - 1].ym +
      (mocked && state.usedMock ? " (sample)" : "");
    renderSparkline($("sp-spark"), monthly, color);
  }).catch(function (err) {
    console.warn("detail load failed:", err.message);
    var el = $("sp-spark");
    if (el) el.innerHTML = '<div class="sp-loading">Monthly history unavailable.</div>';
  });
  AGNI.emit("sourcePanel", { props: p, body: body });
}

function statCell(k, v) {
  return '<div class="stat-cell"><div class="k">' + k + '</div><div class="v">' + v + "</div></div>";
}

/* ---------------- charts (inline SVG, no libraries) ---------------- */

function roundedTopBar(x, y, w, h, r) {
  if (h <= r) r = Math.max(0, h - 0.5);
  var x2 = x + w, yb = y + h;
  return "M" + x + "," + yb + " L" + x + "," + (y + r) +
    " Q" + x + "," + y + " " + (x + r) + "," + y +
    " L" + (x2 - r) + "," + y +
    " Q" + x2 + "," + y + " " + x2 + "," + (y + r) +
    " L" + x2 + "," + yb + " Z";
}

function seasonalitySVG(vals, color) {
  var W = 300, H = 92, chartTop = 12, baseY = 72, labelY = 86;
  var max = Math.max.apply(null, vals.concat([0.0001]));
  var slot = W / 12;
  var bw = Math.min(21, slot - 4);
  var iMax = vals.indexOf(Math.max.apply(null, vals));
  var parts = [];
  parts.push('<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Seasonality by month">');
  parts.push('<line class="gridline" x1="0" y1="' + baseY + '" x2="' + W + '" y2="' + baseY + '"/>');
  vals.forEach(function (v, i) {
    var h = Math.max(1.5, (v / max) * (baseY - chartTop));
    var x = i * slot + (slot - bw) / 2;
    var y = baseY - h;
    parts.push('<path d="' + roundedTopBar(x, y, bw, h, 3) + '" fill="' + color +
      '" fill-opacity="0.9"><title>' + MONTH_FULL[i] + " — " + fmtPct(v) +
      " of detections</title></path>");
    parts.push('<text class="ax" x="' + (i * slot + slot / 2) + '" y="' + labelY +
      '" text-anchor="middle">' + MONTHS[i] + "</text>");
    if (i === iMax && v > 0.02) {
      parts.push('<text class="ax-strong" x="' + (i * slot + slot / 2) + '" y="' + (y - 3.5) +
        '" text-anchor="middle">' + fmtPct(v) + "</text>");
    }
  });
  parts.push("</svg>");
  return parts.join("");
}

function renderSparkline(container, monthly, color) {
  var W = 300, H = 80, padL = 4, padR = 34, top = 10, baseY = 64, labelY = 77;
  var n = monthly.length;
  var max = Math.max.apply(null, monthly.map(function (m) { return m.n; }).concat([1]));
  var xAt = function (i) { return padL + (i / Math.max(1, n - 1)) * (W - padL - padR); };
  var yAt = function (v) { return baseY - (v / max) * (baseY - top); };
  var line = "", area = "";
  monthly.forEach(function (m, i) {
    var pt = xAt(i).toFixed(1) + "," + yAt(m.n).toFixed(1);
    line += (i ? " L" : "M") + pt;
    area += (i ? " L" : "M") + pt;
  });
  area += " L" + xAt(n - 1).toFixed(1) + "," + baseY + " L" + xAt(0).toFixed(1) + "," + baseY + " Z";
  var lastX = xAt(n - 1), lastY = yAt(monthly[n - 1].n);

  var svg =
    '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Monthly detection history">' +
    '<line class="gridline" x1="' + padL + '" y1="' + baseY + '" x2="' + (W - padR) + '" y2="' + baseY + '"/>' +
    '<line class="gridline" x1="' + padL + '" y1="' + top + '" x2="' + (W - padR) + '" y2="' + top + '" stroke-dasharray="none" opacity="0.6"/>' +
    '<text class="ax" x="' + padL + '" y="' + (top - 2) + '">max ' + fmtInt(max) + "</text>" +
    '<path d="' + area + '" fill="' + color + '" fill-opacity="0.1"/>' +
    '<path d="' + line + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>' +
    '<line id="spark-cross" class="gridline" x1="0" x2="0" y1="' + top + '" y2="' + baseY + '" visibility="hidden"/>' +
    '<circle id="spark-hover" r="3.5" fill="' + color + '" stroke="var(--panel)" stroke-width="2" visibility="hidden"/>' +
    '<circle cx="' + lastX.toFixed(1) + '" cy="' + lastY.toFixed(1) + '" r="4" fill="' + color + '" stroke="var(--panel)" stroke-width="2"/>' +
    '<text class="ax-strong" x="' + (lastX + 7).toFixed(1) + '" y="' + (lastY + 3).toFixed(1) + '">' + fmtInt(monthly[n - 1].n) + "</text>" +
    '<text class="ax" x="' + padL + '" y="' + labelY + '">' + monthly[0].ym + "</text>" +
    '<text class="ax" x="' + (W - padR) + '" y="' + labelY + '" text-anchor="end">' + monthly[n - 1].ym + "</text>" +
    "</svg>";

  container.innerHTML = svg;
  var tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.hidden = true;
  container.appendChild(tip);

  var svgEl = container.querySelector("svg");
  var cross = container.querySelector("#spark-cross");
  var dot = container.querySelector("#spark-hover");

  svgEl.addEventListener("mousemove", function (e) {
    var rect = svgEl.getBoundingClientRect();
    var px = ((e.clientX - rect.left) / rect.width) * W;
    var i = Math.round(((px - padL) / (W - padL - padR)) * (n - 1));
    i = Math.max(0, Math.min(n - 1, i));
    var x = xAt(i), y = yAt(monthly[i].n);
    cross.setAttribute("x1", x); cross.setAttribute("x2", x);
    cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x); dot.setAttribute("cy", y);
    dot.setAttribute("visibility", "visible");
    tip.textContent = monthly[i].ym + " · " + fmtInt(monthly[i].n) + " det";
    tip.style.left = ((x / W) * rect.width) + "px";
    tip.style.top = ((y / H) * rect.height) + "px";
    tip.hidden = false;
  });
  svgEl.addEventListener("mouseleave", function () {
    cross.setAttribute("visibility", "hidden");
    dot.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

/* ---------------- model metrics modal ---------------- */

var modalReturnFocus = null;

function clsDisplay(cls) {
  var s = String(cls).replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function registryYearSpan(registry) {
  var years = [];
  ((registry && registry.input_files) || []).forEach(function (f) {
    var m = String(f).match(/(?:19|20)\d{2}/g);
    if (m) m.forEach(function (y) { years.push(+y); });
  });
  if (!years.length) return "";
  var lo = Math.min.apply(null, years), hi = Math.max.apply(null, years);
  return lo === hi ? String(lo) : lo + "–" + hi;
}

function openModelModal() {
  var overlay = $("model-modal");
  modalReturnFocus = document.activeElement;
  overlay.hidden = false;
  if (state.metrics) {
    renderMetrics(state.metrics);
  } else {
    $("mm-body").innerHTML = '<div class="sp-loading">Loading model metrics…</div>';
    api("metrics", "/api/metrics").then(function (m) {
      state.metrics = m;
      if (!$("model-modal").hidden) renderMetrics(m);
    }).catch(function (err) {
      $("mm-body").innerHTML =
        '<div class="sp-loading">Model metrics unavailable: ' + esc(err.message) + "</div>";
    });
  }
  $("btn-model-close").focus();
}

function closeModelModal() {
  $("model-modal").hidden = true;
  if (modalReturnFocus && modalReturnFocus.focus) modalReturnFocus.focus();
  modalReturnFocus = null;
}

function renderMetrics(m) {
  var hr = m.holdout_report || {};
  var reg = m.registry || {};
  var classes = m.classes ||
    Object.keys(hr).filter(function (k) {
      return k !== "accuracy" && k !== "macro avg" && k !== "weighted avg";
    });
  var span = registryYearSpan(reg);
  var parts = [];

  /* (a) headline */
  parts.push('<div class="stat-grid mm-headline">');
  parts.push(statCell("Holdout accuracy",
    hr.accuracy != null ? (hr.accuracy * 100).toFixed(1) + "%" : "—"));
  parts.push(statCell("Training sources", fmtInt(m.n_train)));
  parts.push(statCell("Sources classified", fmtInt(m.n_sources)));
  parts.push(statCell("In-registry detections",
    fmtInt(reg.total_detections) + (span ? ' <small>' + span + "</small>" : "")));
  parts.push("</div>");

  /* (b) per-class holdout table */
  parts.push('<h3 class="mm-h3">Holdout — per class</h3>');
  parts.push('<div class="mm-scroll"><table class="mm-table"><thead><tr>' +
    "<th>Class</th><th>Precision</th><th>Recall</th><th>F1</th><th>Support</th>" +
    "</tr></thead><tbody>");
  classes.forEach(function (cls) {
    var r = hr[cls];
    if (!r) return;
    parts.push("<tr><td>" + esc(clsDisplay(cls)) + "</td>" +
      "<td>" + (+r.precision).toFixed(3) + "</td>" +
      "<td>" + (+r.recall).toFixed(3) + "</td>" +
      "<td>" + (+r["f1-score"]).toFixed(3) + "</td>" +
      "<td>" + fmtInt(r.support) + "</td></tr>");
  });
  parts.push("</tbody></table></div>");

  /* (c) confusion matrix */
  var cm = m.confusion_matrix;
  if (cm && cm.length) {
    var cmMax = Math.max.apply(null, cm.map(function (row) {
      return Math.max.apply(null, row);
    }).concat([1]));
    parts.push('<h3 class="mm-h3">Confusion matrix — actual ↓ / predicted →</h3>');
    parts.push('<div class="mm-scroll"><div class="cm-grid" style="grid-template-columns:auto repeat(' +
      cm.length + ',minmax(72px,auto))">');
    parts.push('<span class="cm-lab"></span>');
    classes.forEach(function (cls) {
      parts.push('<span class="cm-lab">' + esc(clsDisplay(cls)) + "</span>");
    });
    cm.forEach(function (row, i) {
      parts.push('<span class="cm-lab cm-lab-row">' + esc(clsDisplay(classes[i])) + "</span>");
      row.forEach(function (v) {
        var heat = Math.round((v / cmMax) * 30);
        parts.push('<span class="cm-cell" style="background:color-mix(in srgb, var(--accent) ' +
          heat + '%, transparent)">' + fmtInt(v) + "</span>");
      });
    });
    parts.push("</div></div>");
  }

  /* (d) FIRMS-gap callout */
  var st = m.sanity_type2;
  if (st) {
    parts.push('<div class="mm-callout">FIRMS&#39; own <span class="mono">type</span> attribute labels <strong>' +
      fmtInt(st.kiln_sites_firms_types_as_vegetation) + " of " + fmtInt(st.kiln_sites_total) +
      "</strong> thermally-active kiln sites as vegetation fires — kiln and flare classes come from " +
      "external registries (EOG, SentinelKilnDB), while the model separates persistent-industrial " +
      "from seasonal combustion on temporal features alone</div>");
  }

  /* (e) feature chips */
  if (m.features && m.features.length) {
    parts.push('<h3 class="mm-h3">Model features</h3><div class="feat-chips">');
    m.features.forEach(function (f) {
      parts.push('<span class="feat-chip">' + esc(f) + "</span>");
    });
    parts.push("</div>");
  }

  $("mm-body").innerHTML = parts.join("");
}

function trapModalTab(e) {
  var modal = $("model-modal");
  if (modal.hidden || e.key !== "Tab") return;
  var focusables = modal.querySelectorAll(
    'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])');
  if (!focusables.length) return;
  var first = focusables[0], last = focusables[focusables.length - 1];
  if (e.shiftKey && document.activeElement === first) {
    e.preventDefault(); last.focus();
  } else if (!e.shiftKey && document.activeElement === last) {
    e.preventDefault(); first.focus();
  } else if (!modal.contains(document.activeElement)) {
    e.preventDefault(); first.focus();
  }
}

/* ---------------- 10-year time machine ---------------- */

var TL_TICK_MS = 180;

function tlMonthLabel(ym) {
  var p = String(ym).split("-");
  return (MONTH_FULL[+p[1] - 1] || p[1]) + " " + p[0];
}

function toggleTimeline() {
  if (!$("timeline-bar").hidden) closeTimeline();
  else openTimeline();
}

function openTimeline() {
  $("timeline-bar").hidden = false;
  $("btn-timeline").classList.add("active");
  $("btn-timeline").setAttribute("aria-pressed", "true");
  if (state.timeline.data) { activateTimeline(); return; }
  $("tl-month").textContent = "Loading…";
  $("tl-total").textContent = "";
  api("timeline", "/api/timeline").then(function (d) {
    if (!d || !Array.isArray(d.months) || !d.months.length ||
        !Array.isArray(d.totals) || !d.sources) {
      throw new Error("bad timeline payload");
    }
    state.timeline.data = d;
    if (!$("timeline-bar").hidden) activateTimeline();
  }).catch(function (err) {
    toast("Timeline unavailable: " + err.message, 5000);
    closeTimeline();
  });
}

function activateTimeline() {
  var t = state.timeline;
  $("tl-slider").max = t.data.months.length - 1;
  t.active = true;
  t.cur = null;           // the first timelineSetMonth pushes every source's tn
  if (map && map.getLayer("live-dots")) {
    map.setLayoutProperty("live-dots", "visibility", "none");
  }
  rebuildAlertMarkers();  // hides the alert layers while the timeline is active
  applyTimelinePaint();
  syncColumns();
  timelineSetMonth(0);
  var pb = $("tl-play");
  if (reducedMotion()) {
    pb.disabled = true;
    pb.title = "Autoplay off (reduced motion) — use the slider";
  } else {
    pb.disabled = false;
    timelinePlay();
  }
}

/* per-month count of the feature being painted. It lives in feature-state,
   not in a cloned FeatureCollection: a tick then costs a few thousand
   setFeatureState calls plus a paint-buffer refresh, instead of stringifying
   and re-tiling ~3 MB of GeoJSON twice every 180 ms. */
function tlCountExpr() {
  return ["coalesce", ["feature-state", "tn"], 0];
}

/* push month i's counts into feature-state on both the point and hexagon
   sources. Only ids whose value differs from the last push are written
   (about a third of sources change between consecutive months); full=true —
   or a lost style — rewrites everything. */
function applyTimelineState(i, full) {
  var t = state.timeline, d = t.data;
  if (!map || !d || !state.sources || !state.layersAdded) return;
  var hasSrc = !!map.getSource("sources");
  var hasCol = !!map.getSource("columns");
  if (!hasSrc && !hasCol) return;
  if (full || !t.cur) { t.cur = new Map(); full = true; }
  var cur = t.cur, feats = state.sources.features;
  try {
    for (var k = 0; k < feats.length; k++) {
      var id = feats[k].properties.id;
      var arr = d.sources[String(id)];
      var tn = arr ? (arr[i] || 0) : 0;      // absent sid = all zeros
      if (!full && cur.get(id) === tn) continue;
      cur.set(id, tn);
      var st = { tn: tn };
      if (hasSrc) map.setFeatureState({ source: "sources", id: id }, st);
      if (hasCol) map.setFeatureState({ source: "columns", id: id }, st);
    }
  } catch (err) {
    t.cur = null;  // style mid-swap: the next call starts from scratch
  }
}

function clearTimelineState() {
  state.timeline.cur = null;
  if (!map) return;
  ["sources", "columns"].forEach(function (s) {
    try { if (map.getSource(s)) map.removeFeatureState({ source: s }); }
    catch (e) { /* style mid-swap */ }
  });
}

function applyTimelinePaint() {
  if (!map || !map.getLayer("src-circles")) return;
  var base = baseCirclePaint();
  var tn = tlCountExpr();
  map.setPaintProperty("src-circles", "circle-radius", [
    "interpolate", ["linear"], ["sqrt", tn],
    0, 1.5,      /* dormant -> ghost dot */
    1, 3.5,
    10, 9,       /* tn = 100 */
    30, 16       /* tn = 900 */
  ]);
  map.setPaintProperty("src-circles", "circle-opacity",
    ["case", ["==", tn, 0], 0.15, base.opacity]);
  map.setPaintProperty("src-circles", "circle-stroke-opacity",
    ["case", ["==", tn, 0], 0, base.strokeOpacity]);
  applyColumnPaint();  // tn-driven heights, dormant ghosts
}

function restoreBasePaint() {
  if (!map || !map.getLayer("src-circles")) return;
  var base = baseCirclePaint();
  map.setPaintProperty("src-circles", "circle-radius", base.radius);
  map.setPaintProperty("src-circles", "circle-opacity", base.opacity);
  map.setPaintProperty("src-circles", "circle-stroke-opacity", base.strokeOpacity);
  applyColumnPaint();  // back to decade totals
}

/* a basemap/theme setStyle rebuilt the layers — put the temporal view back */
function reapplyTimelineToMap() {
  applyTimelinePaint();
  applyTimelineState(state.timeline.idx, true);  // fresh sources hold no state yet
  if (map.getLayer("live-dots")) {
    map.setLayoutProperty("live-dots", "visibility", "none");
  }
}

function timelineSetMonth(i) {
  var t = state.timeline, d = t.data;
  if (!d) return;
  i = Math.max(0, Math.min(d.months.length - 1, i));
  t.idx = i;
  $("tl-slider").value = i;
  $("tl-month").textContent = tlMonthLabel(d.months[i]);
  $("tl-total").textContent = fmtInt(d.totals[i]) + " det";
  applyTimelineState(i, false);
}

function timelinePlay() {
  var t = state.timeline;
  if (t.playing || !t.data || reducedMotion()) return;
  t.playing = true;
  $("tl-play").textContent = "❚❚";
  $("tl-play").setAttribute("aria-label", "Pause animation");
  t.timer = setInterval(function () {
    timelineSetMonth((t.idx + 1) % t.data.months.length);  // loop
  }, TL_TICK_MS);
}

function timelinePause() {
  var t = state.timeline;
  clearInterval(t.timer);
  t.timer = null;
  t.playing = false;
  $("tl-play").textContent = "▶";
  $("tl-play").setAttribute("aria-label", "Play animation");
}

function closeTimeline() {
  var t = state.timeline;
  timelinePause();
  t.active = false;
  t.fc = null;
  clearTimelineState();
  $("timeline-bar").hidden = true;
  $("btn-timeline").classList.remove("active");
  $("btn-timeline").setAttribute("aria-pressed", "false");
  if (map) {
    restoreBasePaint();  // n-based radii and decade heights return
    if (map.getLayer("live-dots")) {
      map.setLayoutProperty("live-dots", "visibility",
        state.liveVisible ? "visible" : "none");
    }
    syncColumns();
  }
  updateLegend3dNote();
  rebuildAlertMarkers();  // alert layers return
}

/* ---------------- 3D terrain flyover ---------------- */

function toggle3d() { setView3d(!state.view3d); }

function setView3d(on) {
  if (state.view3d === on) return;
  state.view3d = on;
  var b = $("btn-3d");
  b.classList.toggle("active", on);
  b.setAttribute("aria-pressed", on ? "true" : "false");
  if (map) {
    if (on) {
      applyProjection();  // 3D runs flat (GLOBE_WITH_3D) — swap before the terrain goes on
      applyTerrain();  // adds the DEM sources; if the style is mid-swap, addLayersNow retries
      var up = { pitch: PITCH_3D };
      if (reducedMotion()) map.jumpTo(up);
      else map.easeTo(Object.assign({ duration: 1000, essential: true }, up));
    } else {
      clearTerrain();
      applyProjection();  // back onto the globe once the terrain is gone
      var flat = { pitch: 0, bearing: 0 };
      if (reducedMotion()) map.jumpTo(flat);
      else map.easeTo(Object.assign({ duration: 800, essential: true }, flat));
    }
    syncColumns();
  }
  updateLegend3dNote();
}

/* terrain + hillshade + sky for the current style. Idempotent; called from
   the 3D toggle and from addLayersNow after every style swap. */
function applyTerrain() {
  if (!map || !state.view3d) return;
  try {
    if (!map.getSource("dem")) map.addSource("dem", DEM_SOURCE);
    if (!map.getSource("dem-hs")) map.addSource("dem-hs", DEM_SOURCE);
  } catch (e) {
    return;  // style mid-swap: addLayersNow calls back in once it has loaded
  }
  if (!map.getTerrain()) {
    map.setTerrain({ source: "dem", exaggeration: TERRAIN_EXAGGERATION });
  }
  // hillshade only on street styles — imagery drapes over the mesh by itself
  if (state.basemap !== "sat") {
    if (!map.getLayer("dem-hillshade")) map.addLayer(hillshadeLayer(), hillshadeAnchorId());
  } else if (map.getLayer("dem-hillshade")) {
    map.removeLayer("dem-hillshade");
  }
  if (typeof map.setSky === "function") map.setSky(skySpec());
}

function clearTerrain() {
  if (!map) return;
  try {
    if (map.getTerrain()) map.setTerrain(null);
    if (map.getLayer("dem-hillshade")) map.removeLayer("dem-hillshade");
    // undefined, not null: null fails the style-spec validator, undefined
    // resets to MapLibre's transparent sky
    if (typeof map.setSky === "function" && map.getSky()) map.setSky(undefined);
    // drop the DEM sources too, so their tiles (and the worker-side DEM
    // data) are released instead of staying resident behind a flat map;
    // in-flight tiles finish first — detaching a source mid-request makes
    // MapLibre log the aborted loads as errors
    if (map.areTilesLoaded()) dropDemSources();
    else map.once("idle", dropDemSources);
  } catch (e) { /* style mid-swap — the incoming style starts flat anyway */ }
}

function dropDemSources() {
  if (!map || state.view3d) return;  // 3D came back on before the map went idle
  try {
    ["dem-hs", "dem"].forEach(function (id) {
      if (map.getSource(id)) map.removeSource(id);
    });
  } catch (e) { /* style mid-swap — the incoming style has no DEM anyway */ }
}

function hillshadeLayer() {
  var dark = currentTheme() === "dark";
  return {
    id: "dem-hillshade",
    type: "hillshade",
    source: "dem-hs",
    paint: {
      "hillshade-exaggeration": dark ? 0.45 : 0.32,
      "hillshade-shadow-color": dark ? "#04060A" : "#4E463B",
      "hillshade-highlight-color": dark ? "#2E3441" : "#FFFFFF",
      "hillshade-accent-color": dark ? "#000000" : "#6B6152"
    }
  };
}

/* hillshade sits under water, lines and labels but over the flat land fills
   (Terrarium tiles carry bathymetry, so water must cover the sea floor) */
function hillshadeAnchorId() {
  var layers = map.getStyle().layers || [];
  for (var i = 0; i < layers.length; i++) {
    var l = layers[i];
    if (l.type === "line" || l.type === "symbol" ||
        (l.type === "fill" && /water/i.test(l.id))) return l.id;
  }
  return undefined;
}

function skySpec() {
  var dark = currentTheme() === "dark";
  var sat = state.basemap === "sat";
  return {
    "sky-color": dark ? "#0B1220" : (sat ? "#7FA6CC" : "#BCD2E6"),
    "horizon-color": dark ? "#1C222D" : (sat ? "#D9D2C4" : "#EFE9DF"),
    "fog-color": dark ? "#14171E" : (sat ? "#B8B0A2" : "#FAF7F2"),
    "fog-ground-blend": 0.78,
    "horizon-fog-blend": 0.7,
    "sky-horizon-blend": 0.8,
    "atmosphere-blend": ["interpolate", ["linear"], ["zoom"], 0, 0.9, 10, 0.9, 13, 0.35]
  };
}

/* ---------------- thermal skyline (extruded columns) ---------------- */

/* the FC whose property objects the hexagons share — always the registry
   now that the timeline's per-month counts are feature-state */
function columnsBaseFC() {
  return state.sources;
}

function hexBand(z) { return Math.max(3, Math.min(8, Math.floor(z))); }

/* footprint radius in degrees of longitude for a zoom band: a fixed pixel
   half-width at the band's middle zoom (512 px tiles -> 78 271 m/px at z0),
   so columns stay ~7-14 px wide across the band */
function hexRadiusDeg(band) {
  var mpp = 78271.517 / Math.pow(2, band + 0.5);
  return HEX_HALF_WIDTH_PX * mpp / 111320;
}

/* flat-top hexagon, regular on screen: latitude extent shrinks by cos(lat)
   to undo the Mercator stretch */
function hexagon(lon, lat, rDeg) {
  var dLat = rDeg * Math.cos(lat * Math.PI / 180);
  var ring = [];
  for (var k = 0; k < 6; k++) {
    var a = k * Math.PI / 3;
    ring.push([
      +(lon + rDeg * Math.cos(a)).toFixed(5),
      +(lat + dLat * Math.sin(a)).toFixed(5)
    ]);
  }
  ring.push(ring[0]);
  return ring;
}

function columnsStale() {
  return !state.columns.fc ||
    state.columns.baseFC !== columnsBaseFC() ||
    state.columns.band !== hexBand(map.getZoom());
}

function buildColumnsFC() {
  var base = columnsBaseFC();
  if (!base) return null;
  var band = hexBand(map.getZoom());
  var cols = state.columns;
  if (cols.cacheBase !== base) { cols.cache = {}; cols.cacheBase = base; }
  var fc = cols.cache[band];
  if (!fc) {                       // each zoom band is built once per registry
    var r = hexRadiusDeg(band);
    fc = cols.cache[band] = {
      type: "FeatureCollection",
      features: base.features.map(function (f) {
        var c = f.geometry.coordinates;
        return {
          type: "Feature",
          geometry: { type: "Polygon", coordinates: [hexagon(c[0], c[1], r)] },
          properties: f.properties  // shared by reference, on purpose
        };
      })
    };
  }
  cols.fc = fc;
  cols.baseFC = base;
  cols.band = band;
  return fc;
}

function invalidateColumns() {
  state.columns.fc = null;
  state.columns.baseFC = null;
  state.columns.band = null;
  state.columns.cache = {};
  state.columns.cacheBase = null;
}

/* should columns (not circles) draw right now? zoom hysteresis so a flight
   that grazes the threshold does not flicker between the two */
function columnsWanted() {
  if (!state.view3d || !map) return false;
  var z = map.getZoom();
  return state.columns.visible ? z <= COLUMNS_HIDE_Z : z <= COLUMNS_SHOW_Z;
}

/* reconcile the circles / columns layers with the 3D state and zoom band */
function syncColumns() {
  if (!map || !state.layersAdded || !map.getLayer("src-columns")) return;
  var want = columnsWanted();
  var src = map.getSource("columns");
  if (want && src && columnsStale()) {
    buildColumnsFC();                 // cache hit unless this band is new
    if (state.columns.fc) src.setData(state.columns.fc);
  }
  if (want !== state.columns.visible) {
    state.columns.visible = want;
    map.setLayoutProperty("src-columns", "visibility", want ? "visible" : "none");
    map.setLayoutProperty("src-circles", "visibility", want ? "none" : "visible");
  }
  updateLegend3dNote();
}

function columnHeightExpr() {
  if (state.timeline.active) {
    return ["max", COLUMN_STUB_M, ["*", TL_HEIGHT_K, ["sqrt", tlCountExpr()]]];
  }
  return ["*", HEIGHT_K, ["sqrt", ["coalesce", ["get", "n"], 0]]];
}

function columnColorExpr() {
  var byClass = classColorExpr();
  if (!state.timeline.active) return byClass;
  // fill-extrusion-opacity cannot be data-driven and colour alpha is ignored
  // by the extrusion shader, so dormant months read as a neutral ghost tint
  var ghost = state.basemap === "sat" ? "#9A968E"
    : (currentTheme() === "dark" ? "#3A3F4A" : "#D2CCC1");
  return ["case", ["==", tlCountExpr(), 0], ghost, byClass];
}

function applyColumnPaint() {
  if (!map || !map.getLayer("src-columns")) return;
  map.setPaintProperty("src-columns", "fill-extrusion-height", columnHeightExpr());
  map.setPaintProperty("src-columns", "fill-extrusion-color", columnColorExpr());
}

function updateLegend3dNote() {
  var el = $("legend-3d-note");
  if (!el) return;
  el.hidden = !(state.view3d && state.columns.visible);
  el.textContent = state.timeline.active
    ? "column height = detections this month"
    : "column height = detections (2015\u20132024)";
}

/* ---------------- insights (change intelligence) ---------------- */

var INS_FRAMING = "Derived from first/last detection within the 2015–2024 " +
  "registry — field verification required before any operational conclusion.";

function toggleInsights() {
  if (!$("insights-panel").hidden) { closeInsights(); return; }
  $("insights-panel").hidden = false;
  $("btn-insights").classList.add("active");
  $("btn-insights").setAttribute("aria-pressed", "true");
  if (state.insights) { renderInsights(state.insights); return; }
  $("ins-body").innerHTML =
    '<div class="sp-loading">Loading change intelligence…</div>';
  api("insights", "/api/insights").then(function (d) {
    if (!d || !d.counts) throw new Error("bad insights payload");
    state.insights = d;
    if (!$("insights-panel").hidden) renderInsights(d);
  }).catch(function (err) {
    $("ins-body").innerHTML =
      '<div class="sp-loading">Insights unavailable: ' + esc(err.message) + "</div>";
  });
}

function closeInsights() {
  $("insights-panel").hidden = true;
  $("btn-insights").classList.remove("active");
  $("btn-insights").setAttribute("aria-pressed", "false");
}

function insightRow(e, dateKey) {
  var color = CLASS_COLORS[e.cls] || CLASS_COLORS.unclassified;
  return '<div class="ins-row" role="button" tabindex="0" data-sid="' + esc(e.sid) + '">' +
    '<span class="swatch" style="background:' + color + '"></span>' +
    '<span class="ins-main"><span class="ins-name">' +
      esc(e.name || ("source #" + e.sid)) + "</span>" +
    '<span class="ins-meta">' + (CLASS_LABELS[e.cls] || esc(e.cls)) +
      " · " + fmtInt(+e.n) + " det · " +
      (dateKey === "first_seen" ? "first seen " : "last seen ") +
      esc(e[dateKey]) + "</span></span>" +
    "</div>";
}

function renderInsights(d) {
  var parts = [];
  parts.push('<div class="ins-note">' + esc(d.note || INS_FRAMING) + "</div>");

  parts.push('<h3 class="ins-h3">Newly active 2024 <span class="ins-cnt">' +
    fmtInt(d.counts.new_2024) + "</span></h3>");
  if (d.new_2024 && d.new_2024.length) {
    d.new_2024.forEach(function (e) { parts.push(insightRow(e, "first_seen")); });
  } else {
    parts.push('<div class="sp-loading">None in the registry.</div>');
  }

  parts.push('<h3 class="ins-h3">Gone dark <span class="ins-cnt">' +
    fmtInt(d.counts.gone_dark) + "</span></h3>");
  if (d.gone_dark && d.gone_dark.length) {
    // industrial rows first; an agri source going dark usually means changed
    // burning practice (e.g. enforcement), not a facility shutdown
    var gd = d.gone_dark.slice().sort(function (a, b) {
      var ind = function (e) { return e.cls === "agri_seasonal" ? 1 : 0; };
      return ind(a) - ind(b) || (+b.n) - (+a.n);
    });
    if (gd.some(function (e) { return e.cls === "agri_seasonal"; })) {
      parts.push('<div class="ins-note">Agri (green) rows more likely reflect ' +
        "changed burning practice than a shutdown.</div>");
    }
    gd.forEach(function (e) { parts.push(insightRow(e, "last_seen")); });
  } else {
    parts.push('<div class="sp-loading">None in the registry.</div>');
  }

  $("ins-body").innerHTML = parts.join("");
  $("ins-body").querySelectorAll(".ins-row").forEach(function (row) {
    var go = function () { insightGo(+row.getAttribute("data-sid")); };
    row.addEventListener("click", go);
    row.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); go(); }
    });
  });
}

function insightGo(sid) {
  var f = sourceFeatureById(sid);
  if (f) { focusSource(f, 11); return; }
  // sid not in the loaded registry — fly to the entry's own coords
  var d = state.insights;
  var e = d && (d.new_2024 || []).concat(d.gone_dark || []).find(function (x) {
    return +x.sid === sid;
  });
  if (e && map && e.lon != null) {
    var view = { center: [+e.lon, +e.lat], zoom: 11 };
    if (reducedMotion()) map.jumpTo(view);
    else map.flyTo(Object.assign({ essential: true, speed: 1.6 }, view));
  }
}

/* ---------------- source search ---------------- */

var searchHits = [];
var searchIdx = -1;

function searchMatches(q) {
  if (!state.sources) return [];
  var ql = q.toLowerCase();
  var out = [];
  state.sources.features.forEach(function (f) {
    var p = f.properties;
    var hay = ((p.name || "") + " #" + p.id + " " + p.cls + " " +
      (CLASS_LABELS[p.cls] || "")).toLowerCase();
    if (hay.indexOf(ql) !== -1) out.push(f);
  });
  out.sort(function (a, b) {          // named above unnamed, then busiest first
    var an = a.properties.name ? 0 : 1;
    var bn = b.properties.name ? 0 : 1;
    return (an - bn) || ((+b.properties.n || 0) - (+a.properties.n || 0));
  });
  return out.slice(0, 8);
}

function renderSearchResults() {
  var box = $("search-results");
  if (!searchHits.length) { closeSearch(); return; }
  box.innerHTML = searchHits.map(function (f, i) {
    var p = f.properties;
    var color = CLASS_COLORS[p.cls] || CLASS_COLORS.unclassified;
    return '<div class="search-item' + (i === searchIdx ? " active" : "") +
      '" role="option" data-i="' + i + '" aria-selected="' +
      (i === searchIdx ? "true" : "false") + '">' +
      '<span class="swatch" style="background:' + color + '"></span>' +
      '<span class="si-name">' + esc(p.name || ("Unnamed source #" + p.id)) + "</span>" +
      '<span class="si-meta">' + (CLASS_LABELS[p.cls] || esc(p.cls)) +
      " · " + fmtInt(+p.n) + "</span></div>";
  }).join("");
  box.hidden = false;
  $("src-search").setAttribute("aria-expanded", "true");
  box.querySelectorAll(".search-item").forEach(function (el) {
    // mousedown, so the pick lands before the input's blur closes the box
    el.addEventListener("mousedown", function (ev) {
      ev.preventDefault();
      pickSearchResult(+el.getAttribute("data-i"));
    });
  });
}

function closeSearch() {
  $("search-results").hidden = true;
  $("src-search").setAttribute("aria-expanded", "false");
  searchHits = [];
  searchIdx = -1;
}

function pickSearchResult(i) {
  var f = searchHits[i];
  if (!f) return;
  closeSearch();
  $("src-search").blur();
  focusSource(f, 11);
}

function onSearchInput() {
  var q = $("src-search").value.trim();
  if (!q) { closeSearch(); return; }
  searchHits = searchMatches(q);
  searchIdx = searchHits.length ? 0 : -1;
  renderSearchResults();
}

function onSearchKeydown(e) {
  if (e.key === "Escape") {
    e.stopPropagation();  // don't let the global handler close panels too
    closeSearch();
    e.target.blur();
    return;
  }
  if (!searchHits.length) return;
  if (e.key === "ArrowDown") {
    e.preventDefault();
    searchIdx = (searchIdx + 1) % searchHits.length;
    renderSearchResults();
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    searchIdx = (searchIdx - 1 + searchHits.length) % searchHits.length;
    renderSearchResults();
  } else if (e.key === "Enter") {
    e.preventDefault();
    pickSearchResult(searchIdx < 0 ? 0 : searchIdx);
  }
}

/* ---------------- refresh ---------------- */

function doRefresh() {
  if (state.mode === "replay") return;  // button is disabled; belt & braces
  var btn = $("btn-refresh");
  btn.disabled = true;
  btn.textContent = "Refreshing…";
  var post = MOCK_FORCED
    ? Promise.reject(new Error("mock forced"))
    : fetchJSON("/api/refresh", { method: "POST" });
  post.catch(function (err) {
      if (err && /HTTP 429/.test(err.message)) return { rateLimited: true };
      state.usedMock = true; return null;
    })
    .then(function (res) {
      /* Refresh must show new data. On a static host these three are edge-cached
         (s-maxage), so re-requesting the same URLs returns what is already on
         screen; a unique query makes the CDN treat it as a fresh key. Ordinary
         page loads keep the cache and stay fast. */
      var bust = "?_=" + Date.now();
      return Promise.all([
        api("stats", "/api/stats" + bust),
        api("live", "/api/live" + bust),
        api("alerts", "/api/alerts" + bust)
      ]).then(function (r) { return { res: res, stats: r[0], live: r[1], alerts: r[2] }; });
    })
    .then(function (out) {
      state.stats = out.stats;
      state.live = out.live;
      state.alerts = out.alerts;
      updateStatsUI();
      buildLegend();
      refreshMapData();
      rebuildAlertMarkers();
      renderAlerts();
      AGNI.emit("refreshed", out.res);
      toast(out.res && out.res.rateLimited
        ? "Live feed was refreshed less than a minute ago — showing the current snapshot"
        : out.res ? "Live feed refreshed — " + fmtInt(out.res.live.n_detections) +
        " detections, " + fmtInt(out.res.live.n_alerts) + " alerts"
        : "API offline — snapshot reloaded from mock data");
    })
    .catch(function (err) {
      toast("Refresh failed: " + err.message);
    })
    .then(function () {
      btn.disabled = false;
      btn.textContent = "Refresh";
    });
}

/* ---------------- toast ---------------- */

var toastTimer = null;
function toast(msg, ms) {
  var el = $("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function () { el.hidden = true; }, ms || 3200);
}

/* ---------------- boot ---------------- */

function loadAll() {
  return Promise.all([
    api("stats", "/api/stats"),
    api("sources", "/api/sources"),
    api("live", "/api/live"),
    api("alerts", "/api/alerts")
  ]).then(function (r) {
    state.stats = r[0];
    state.sources = r[1];
    state.live = r[2];
    state.alerts = r[3];
    updateStatsUI();
    buildLegend();
    renderAlerts();
    maybeAddLayers();
    rebuildAlertMarkers();
    AGNI.emit("dataLoaded", { stats: state.stats, sources: state.sources, live: state.live, alerts: state.alerts });
    if (state.alerts.length && innerWidth > 760) $("alerts-drawer").hidden = false;
    if (state.usedMock && !MOCK_FORCED) {
      toast("API unreachable — showing mock snapshot", 5000);
    }
  }).catch(function (err) {
    console.error(err);
    toast("Failed to load data: " + err.message, 8000);
  });
}

document.addEventListener("DOMContentLoaded", function () {
  $("btn-theme").addEventListener("click", function () {
    applyTheme(currentTheme() === "dark" ? "light" : "dark");
  });
  $("btn-refresh").addEventListener("click", doRefresh);
  $("btn-model").addEventListener("click", openModelModal);
  $("btn-model-close").addEventListener("click", closeModelModal);
  // close on an overlay click, but only when the press STARTED on the overlay
  // (guards against click-through right after open and drag-out from the modal)
  var overlayPress = false;
  $("model-modal").addEventListener("mousedown", function (e) {
    overlayPress = e.target === $("model-modal");
  });
  $("model-modal").addEventListener("click", function (e) {
    if (overlayPress && e.target === $("model-modal")) closeModelModal();
    overlayPress = false;
  });
  document.querySelectorAll("#seg-mode .seg-btn").forEach(function (b) {
    b.addEventListener("click", function () {
      setMode(b.getAttribute("data-mode"));
    });
  });
  document.querySelectorAll("#seg-basemap .seg-btn").forEach(function (b) {
    b.addEventListener("click", function () {
      setBasemap(b.getAttribute("data-basemap"));
    });
  });
  var gb = $("btn-globe");
  if (gb) { gb.addEventListener("click", toggleGlobe); syncGlobeBtn(); }
  $("btn-timeline").addEventListener("click", toggleTimeline);
  $("btn-tl-close").addEventListener("click", closeTimeline);
  $("tl-play").addEventListener("click", function () {
    if (state.timeline.playing) timelinePause();
    else timelinePlay();
  });
  $("tl-slider").addEventListener("input", function (e) {
    timelinePause();  // dragging the slider pauses playback
    timelineSetMonth(+e.target.value);
  });
  $("btn-insights").addEventListener("click", toggleInsights);
  $("btn-ins-close").addEventListener("click", closeInsights);
  $("btn-3d").addEventListener("click", toggle3d);
  $("src-search").addEventListener("input", onSearchInput);
  $("src-search").addEventListener("keydown", onSearchKeydown);
  $("src-search").addEventListener("blur", function () {
    setTimeout(closeSearch, 120);  // let a result mousedown land first
  });
  $("chip-alerts-btn").addEventListener("click", function () {
    var d = $("alerts-drawer");
    d.hidden = !d.hidden;
  });
  $("btn-alerts-close").addEventListener("click", function () {
    $("alerts-drawer").hidden = true;
  });
  $("btn-sp-close").addEventListener("click", function () {
    $("source-panel").hidden = true;
  });
  $("toggle-live").addEventListener("change", function (e) {
    state.liveVisible = e.target.checked;
    if (map && map.getLayer("live-dots")) {
      map.setLayoutProperty("live-dots", "visibility",
        state.liveVisible ? "visible" : "none");
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Tab") { trapModalTab(e); return; }
    if (e.key !== "Escape") return;
    if (!$("model-modal").hidden) closeModelModal();
    else if (!$("source-panel").hidden) $("source-panel").hidden = true;
    else if (!$("insights-panel").hidden) closeInsights();
    else if (!$("alerts-drawer").hidden) $("alerts-drawer").hidden = true;
    else if (!$("timeline-bar").hidden) closeTimeline();
  });

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stopAlertPulse();   // no paint transitions off-screen
    else syncAlertLayer();
  });

  // publish the header's bottom edge and the secondary toolbar's height as
  // CSS variables: the header wraps to 2-3 rows below ~1300 px and toolbar2
  // grows with every feature module, so fixed top offsets would leave the
  // floating panels under one or the other (style.css derives --panel-top)
  function publishLayoutVars() {
    var root = document.documentElement.style;
    var tb = $("topbar"), t2 = $("toolbar2");
    if (tb) root.setProperty("--topbar-bottom", Math.round(tb.getBoundingClientRect().bottom) + "px");
    root.setProperty("--toolbar2-h",
      (t2 && !t2.hidden ? Math.round(t2.getBoundingClientRect().height) : 0) + "px");
  }
  if (window.ResizeObserver) {
    var layoutRO = new ResizeObserver(publishLayoutVars);
    layoutRO.observe($("topbar"));
    layoutRO.observe($("toolbar2"));
  }
  addEventListener("resize", publishLayoutVars);
  publishLayoutVars();

  initMap();
  loadAll();
  setInterval(checkStale, 60000);
});
