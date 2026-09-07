# AgniDrishti — Architecture

As built and running (FastAPI + MapLibre, Python 3.12). For the strategy-level architecture that preceded this build see the playbook §6; where the build diverged (no PostGIS, no LightGBM multiclass, no OSM at runtime) this document describes what exists.

---

## 1. System diagram

```mermaid
flowchart LR
  subgraph Ingest["Ingest"]
    A1["FIRMS annual India archives<br/>VIIRS-SNPP 2015-2024 (keyless)<br/>+ MODIS C6.1 2015-2024"]
    A2["FIRMS NRT area API<br/>NOAA-20 / NOAA-21 / SNPP / MODIS<br/>MAP_KEY (.env)"]
    A3["Keyless 24 h South Asia CSVs<br/>(fallback tier 2)"]
    A4["data/raw/live/*.csv<br/>(fallback tier 3: last snapshot)"]
  end
  subgraph Labels["External labels (pipeline.fetch_labels)"]
    L1["EOG / World Bank flares 2024"]
    L2["GIHS v3 (Zenodo)"]
    L3["Climate TRACE v6 assets"]
    L4["SentinelKilnDB (CC BY-NC)"]
    L5["GEM steel tracker (names)"]
    L6["geoBoundaries ADM1 / ADM2"]
  end
  subgraph Registry["Offline build (pipeline/)"]
    B1["build_registry<br/>0.01° cells ≥15 det → connected components<br/>→ 3,074 sources + monthly series"]
    B2["train<br/>HistGradientBoosting binary<br/>10 temporal / radiative / geometric features"]
    B3["explain (SHAP) · modis_confirm ·<br/>anomalies · geo · grap · replay ·<br/>enrich_names · chips (CDSE)"]
  end
  subgraph Live["Live path (hourly)"]
    C1["feeds.fetch_detections<br/>tiered degradation"]
    C2["live: cell + 8-neighbour registry join<br/>→ classify detections<br/>→ cluster quiet-cell alerts (tier, severity, reasons)"]
  end
  subgraph Serve["server/ (FastAPI, port 8000)"]
    D1["app.py core API<br/>stats · sources · timeline · insights ·<br/>live · replay · metrics · chips · refresh · KML"]
    D2["routes_alerts (sqlite triage, anomalies)"]
    D3["routes_explain (SHAP, MODIS merge)"]
    D4["routes_jurisdiction (states, reports, GRAP)"]
    D5["routes_evidence (print dossiers)"]
  end
  subgraph UI["server/static (MapLibre GL)"]
    E1["app.js core: map, legend, source panel,<br/>timeline, 3D skyline, insights, model modal"]
    E2["features/jurisdiction.js · demo.js · alerts2.js<br/>(extension bus + toolbar)"]
  end
  A1 --> B1 --> B2 --> B3
  Labels --> B2
  L6 --> B3
  A2 --> C1
  A3 -. fallback .-> C1
  A4 -. fallback .-> C1
  C1 --> C2
  B1 -. cells_index / background_cells .-> C2
  B2 & B3 & C2 --> D1
  D1 --- D2 & D3 & D4 & D5
  D1 --> E1 --> E2
  D2 & D3 & D4 & D5 --> E2
```

---

## 2. Data flow

1. **Archive → registry (one-off, ~12 s after download).** `pipeline.download_firms` pulls the keyless annual India CSVs (VIIRS-SNPP 2015–2024; ~450 MB). `pipeline.build_registry` reads 5,945,275 detections, aggregates onto 0.01° cells (~1.1 km, absorbing 375 m pixel jitter), keeps cells with ≥15 detections (74,384 cells), merges adjacent cells by connected components (cores ≥30 detections; components >150 cells are split into 0.1° blocks so the agricultural belt never becomes one source) → **3,074 sources**, 1,495,600 in-registry detections, plus `source_monthly.csv` (120-month series), `cells_index.csv` (cell → source for the live join) and `background_cells.csv` (historical activity for alerting).
2. **Labels → model → classes.** `pipeline.fetch_labels` builds 87,185 label points (EOG 226, GIHS 1,053, Climate TRACE 605, SentinelKilnDB 85,301). `pipeline.train` joins labels to sources, builds seasonal training examples by distant supervision, trains a binary HistGradientBoosting model on `log_n, years_active, months_per_year, night_frac, log_frp_mean, log_frp_max, dets_per_ym, area_cells, season_top2, season_entropy` (2,619 training sources, 524 holdout, accuracy 0.990), then classifies all 3,074 and layers flare/kiln/heavy-industry overlays → `sources_classified.csv`, `metrics.json`, `model.pkl`.
3. **Enrichment (optional stages, artifacts bundled).** `explain` (SHAP for every source), `modis_confirm` (MODIS co-detection per source), `geo` (state/district per source + simplified boundaries), `anomalies` (seasonality-aware surge/dark for 878 industrial sources), `grap` (NCR kiln sites vs CAQM Stage-III/IV windows), `enrich_names` (GEM + Climate TRACE names), `chips` (Sentinel-2 chips from Copernicus Data Space), `replay` (8–14 Nov 2024 snapshot).
4. **Live loop (hourly, ≤3 h latency).** `pipeline.feeds` tries, per satellite, MAP_KEY area API → keyless 24 h CSV → last cached CSV → unavailable, never logging the key. `pipeline.live` joins each detection to the registry (cell or 8 neighbours), classifies it by its source's class (`new` if unregistered), clusters detections in historically quiet cells into **alerts** (stable key, satellites, tier industrial/other by 10 km proximity, score, severity 0–3, reasons, state/district) → `live.geojson`, `alerts.json`, `live_meta.json`. `server.app` runs this on startup demand (`POST /api/refresh`) and every 3,600 s; feature routers get `on_live_refresh()`.
5. **Serve.** Everything is loaded into process memory at startup (`server/core.py` `_state`); the API is JSON/GeoJSON/HTML/KML; the dashboard is static files under `/`; chips under `/chips`.

---

## 3. Module map

### `pipeline/`

| Module | Purpose | Writes |
|---|---|---|
| `config.py` | Paths, India bbox (68–97.5 E, 6–37.5 N), cell size 0.01°, thresholds (15 / 30 / 150 / 3), keyless feed URLs, class list | — |
| `download_firms.py` | Keyless annual archive download; probes NOAA-20 naming variants | `data/raw/firms/*_India.csv` |
| `fetch_labels.py` | Normalises EOG, GIHS (Type==0 only), Climate TRACE (steel/cement/coal power/refinery), SentinelKilnDB (parquet range requests, no image bytes) | `data/raw/labels/labels_points.csv`, `SUMMARY.json` |
| `build_registry.py` | Cells → connected components → sources, temporal features, monthly series | `sources.csv`, `source_monthly.csv`, `cells_index.csv`, `background_cells.csv`, `registry_meta.json` |
| `train.py` | Label join, distant supervision, binary model, overlays, holdout metrics | `sources_classified.csv`, `metrics.json`, `model.pkl` |
| `feeds.py` | Tiered NRT feed fetch with key masking; 24 h window parity | `data/raw/live/<sat>.csv` |
| `live.py` | Registry join, detection classification, alert clustering/scoring (ALERTS v2 contract) | `live.geojson`, `alerts.json`, `live_meta.json` |
| `explain.py` | SHAP TreeExplainer (fallback: counterfactual) explanations for all sources | `explanations.json` |
| `modis_confirm.py` | MODIS Terra+Aqua co-detection per source (3×3 cells) | `modis_confirm.csv` (+ merged columns) |
| `geo.py` | geoBoundaries ADM1/ADM2 point-in-polygon with 2 km snap; simplified boundaries | `source_jurisdiction.csv`, `boundaries/*.geojson`, `adm_cache.pkl` |
| `anomalies.py` | Per-source same-calendar-month z-scores (sqrt scale, sd floor 0.5); surge / dark | `anomalies.json` |
| `grap.py` | NCR kiln sources + SentinelKilnDB sites vs 12 CAQM Stage-III/IV windows (2023-24, 2024-25) | `grap_kilns.json` |
| `enrich_names.py` | Facility names from GEM steel tracker + Climate TRACE within 2 km | updates `sources_classified.csv` (`name`, `name_src`) |
| `chips.py` | Sentinel-2 L2A true-colour + SWIR chips via CDSE Process API (password grant from `.env`) | `chips/{sid}_tc.png`, `{sid}_swir.png`, `chips_meta.json` |
| `replay.py` | Peak-season replay classified like the live path (no alerting) | `replay.geojson`, `replay_meta.json` |

### `server/`

| Module | Purpose |
|---|---|
| `core.py` | `ROOT/DATA/PROCESSED/STATIC`, shared `_state` dict, `_lock`, `load_env()` (reads `.env`, never shipped) |
| `app.py` | FastAPI app (gzip), startup loaders (sources, timeline, insights, live, replay, metrics), hourly poll thread, core endpoints, KML export, **auto-discovery of `routes_*.py`**, static mounts |
| `routes_alerts.py` | ALERTS v2: sqlite-persisted triage (`alerts.db`: `alerts`, `history`), archive, anomalies API |
| `routes_explain.py` | Per-source SHAP explanation; merges MODIS fields into `_state` in place |
| `routes_jurisdiction.py` | States/districts, boundaries, state focus data, print-ready weekly report (HTML + JSON), GRAP payload; tags every source and live detection with state/district |
| `routes_evidence.py` | Self-contained HTML evidence packs for a source or an alert (inline CSS, no JS) |

### `server/static/`

| File | Purpose |
|---|---|
| `index.html` | Shell: header (Search, **Timeline**, **Insights**, **3D**, **Model**, **Refresh**, theme ◐), `#toolbar2` (feature buttons), legend with class checkboxes + **Live 24 h / Peak-season replay** segment, basemap **Map / Satellite**, timeline bar, insights/alerts/source panels, model modal; `FEATURE_STYLES` / `FEATURE_SCRIPTS` markers |
| `app.js` | Core: MapLibre map (OpenFreeMap positron/dark styles, Esri World Imagery, AWS Terrarium terrain), layers, legend, source panel (stats, seasonality SVG, 120-month sparkline, chips), timeline animation, 3D skyline, insights, model modal, refresh, staleness banner, search, mock fallback, **extension bus `window.AGNI`** |
| `style.css` | Theme tokens (light/dark), panels, charts |
| `features/jurisdiction.js/.css` | Toolbar **States · Reports · GRAP kilns**; state focus panel; reports modal; GRAP panel + halos |
| `features/demo.js/.css` | Toolbar **▶ Demo · Ask · ?**; 7-scene guided demo; NL query (states, regions, classes); onboarding tour; shortcuts and camera bookmarks 1–6 |
| `features/alerts2.js/.css` | Alerts drawer v2 (tabs Industrial / Other / Archive, status chips, actions, evidence link); toolbar **Anomalies** panel; source-panel additions (Explanation, MODIS confirmation, Anomalies — this source, Evidence pack) |
| `mock/`, `features/mock/` | Offline sample payloads (`?mock=1`, or automatic when an API call fails) |

---

## 4. API (one line each)

| Method & path | Returns |
|---|---|
| `GET /api/stats` | Registry counts by class, total in-registry detections, live fetched_at / n_detections / n_alerts |
| `GET /api/sources` | GeoJSON FeatureCollection of all 3,074 sources (class, confidence, label source, name, signature stats, 12-month seasonality, first/last seen, state/district, MODIS fields) |
| `GET /api/sources/{sid}` | One source's properties + 120-month detection history |
| `GET /api/timeline` | Zero-filled 120-month counts per source + monthly totals (map animation) |
| `GET /api/insights` | Newly active 2024 and gone-dark lists with counts and the definition note |
| `GET /api/live` | Live 24 h detections as GeoJSON (class, matched source, alert flag) |
| `GET /api/alerts` | Legacy v1 alert list (from `alerts.json`) |
| `GET /api/replay` | Peak-season replay meta + GeoJSON (404 if not built) |
| `GET /api/metrics` | Holdout report, confusion matrix, features, FIRMS `type` sanity check, registry meta |
| `GET /api/chips/{sid}` | Sentinel-2 chip URLs + acquisition date for a source (null when none) |
| `POST /api/refresh` | Runs `pipeline.live` under the lock, reloads, calls feature `on_live_refresh()` |
| `GET /api/export/sources.kml` | KML: one folder per class + alerts folder (GIS overlay, PS deliverable ii) |
| `GET /api/alerts2?tier=&status=` | Triaged alerts (tier industrial/other/all; status open/new/acknowledged/verified/dismissed/all) + summary |
| `GET /api/alerts2/archive?days=30` | Aged-out alerts too, newest first (cap 500) |
| `GET /api/alerts2/{key}` | One alert with its detections and triage history |
| `POST /api/alerts2/{key}/status` | Body `{status, note, by}` → persists a status change to sqlite |
| `GET /api/alerts2/{key}/history` | Triage history rows |
| `GET /api/anomalies?months=12&min_z=2.5` | Surge / dark items in the trailing archive window above the z threshold |
| `GET /api/sources/{sid}/anomalies` | Anomaly items for one source |
| `GET /api/sources/{sid}/explain` | SHAP contributions, probabilities, top reasons, label-override flag, method string |
| `GET /api/explain/meta` | Method, class medians, generation time |
| `GET /api/jurisdictions` | States with source / industrial / live / alert counts |
| `GET /api/jurisdictions/{state}` | One state with district rows and source ids |
| `GET /api/boundaries/states` | Simplified state polygons (GeoJSON) |
| `GET /api/boundaries/districts/{state}` | Simplified districts of one state |
| `GET /api/report/index` | States available for reporting |
| `GET /api/report/{state}.json` | Weekly report data as JSON |
| `GET /api/report/{state}?weeks=1` | Print-ready HTML "Industrial Thermal Activity Report — State" |
| `GET /api/grap` | NCR kiln sources + kiln sites vs GRAP Stage-III/IV windows, totals, per-district table |
| `GET /api/evidence/source/{sid}` | Print-ready HTML evidence pack for a source |
| `GET /api/evidence/alert/{key}` | Print-ready HTML evidence pack for an alert |
| `GET /chips/{file}` | Static Sentinel-2 chip PNGs |
| `GET /` | The dashboard (`index.html?mock=1` forces offline sample data) |

---

## 5. Data sources and licences

| Source | Used for | Access | Licence / terms |
|---|---|---|---|
| NASA FIRMS — VIIRS-SNPP annual India archives 2015–2024; MODIS C6.1 archives | Registry, model, replay, MODIS confirmation, GRAP | Keyless anonymous HTTP | Free; attribution to NASA FIRMS / LANCE requested |
| NASA FIRMS — NRT area API (VIIRS NOAA-20 / NOAA-21 / SNPP, MODIS) and keyless 24 h South Asia CSVs | Live path | MAP_KEY (free, in `.env`) with keyless fallback | Free; attribution |
| EOG / World Bank VIIRS global flare catalogue 2024 | Flare labels (India rows) | Direct XLSX | CC BY 4.0 (attribution) |
| Global Industrial Heat Source dataset v3 (Ma et al. 2024, Zenodo 8308133) | Heavy-industry labels (Type==0 only) | Direct download | CC BY 4.0 |
| Climate TRACE v6 assets (iron-and-steel, cement, coal power, refining; India) | Heavy-industry labels + subtypes + names | Free API | CC BY 4.0 |
| Global Energy Monitor — Global Iron & Steel Tracker | Facility names (23 sources) | Form-gated xlsx | CC BY 4.0 |
| SentinelKilnDB (IIT Gandhinagar, HuggingFace) | Kiln labels (260 sources); 5,318 NCR kiln sites for GRAP | Parquet range requests (no image bytes) | **CC BY-NC 4.0 — prototype use only; must be licensed or replaced for commercial use** |
| geoBoundaries IND ADM1 / ADM2 (gbOpen) | State / district assignment, boundary overlays | Free download | Open, attribution required (see geoboundaries.org for the release terms) |
| Copernicus Data Space Ecosystem — Sentinel-2 L2A | 120 chips for 60 sources | Free account (credentials in `.env`) | Copernicus open data licence; free tier 10,000 PU + 10,000 requests / month |
| CAQM / PIB / press orders for GRAP Stage-III/IV windows | GRAP window dates (URL per window in `grap_kilns.json`) | Public web | Public records; one unconfirmed Dec-2024 spell deliberately excluded |
| OpenFreeMap (positron / dark styles) | Basemap | Public tiles | Free; OSM data ODbL (attribution) |
| Esri World Imagery | Satellite basemap + evidence-pack tile grid | Public tiles | Esri terms; attribution "Imagery © Esri, Maxar, Earthstar Geographics" |
| AWS Terrain Tiles (Terrarium) | 3D terrain / hillshade | Public S3 | Open data (Mapzen / AWS) |
| Google Fonts (Archivo, IBM Plex Sans/Mono); MapLibre GL 4.7.1 via unpkg | UI typography; map engine | CDN | OFL fonts; MapLibre BSD-3 |

Not used, deliberately: VIIRS Nightfire live feed (licence-gated since Jan 2025), live Overpass/OSM, commercial Sentinel Hub trial.

---

## 6. Extension bus and plugin routers (how to add a feature)

The core was frozen early; every later capability (alerts v2, anomalies, explanations, evidence, jurisdictions, reports, GRAP, demo, Ask, tour) was added **without editing the core files**, through two symmetrical seams.

### Backend: `server/routes_<name>.py`

`server/app.py` iterates the package with `pkgutil`, imports every module named `routes_*`, and `include_router()`s any that expose `router` (an `APIRouter`). Optional hooks:

- `on_startup()` — called after the core loaders; read/merge into `server.core._state` (e.g. `routes_explain` merges `modis_n` / `modis_confirm_frac` into every source's property dict in place, so the core `/api/sources` serves them).
- `on_live_refresh()` — called after every successful `pipeline.live` run (manual **Refresh** or the hourly poll); e.g. `routes_alerts` upserts the new `alerts.json` rows into sqlite by stable key, `routes_jurisdiction` re-tags live features with state/district.
- Take `server.core._lock` around anything that re-runs a pipeline step.

Template:

```python
# server/routes_hello.py
from fastapi import APIRouter
from server.core import PROCESSED, _state

router = APIRouter()

def on_startup() -> None:
    _state["hello"] = {"n_sources": len(_state["sources_props"])}

def on_live_refresh() -> None:
    pass  # re-derive anything that depends on live.geojson / alerts.json

@router.get("/api/hello")
def hello():
    return _state["hello"]
```

Contracts live in module docstrings (`ALERTS v2`, `EXPLAIN`, `FEEDS`), and every payload that judges will read carries its own `method` / `note` string.

### Frontend: `server/static/features/<name>.js` (+ `.css`)

`index.html` has two markers — `FEATURE_STYLES` and `FEATURE_SCRIPTS` — after which a feature appends one `<link>` and one `<script>`. `app.js` exposes `window.AGNI`:

- `AGNI.on(event, fn)` / `AGNI.emit(event, payload)` — events emitted by the core: `dataLoaded {stats, sources, live, alerts}`, `layersAdded`, `sourcePanel {props, body}`, `refreshed`, `demo`; the core comment also reserves `modeChanged`, `timeline`, `view3d`.
- `AGNI.addButton({id, label, title, onClick, pressed?})` — appends a button to `#toolbar2` (the second row) and unhides it. Order is mount order, not script order: `alerts2.js` adds **Anomalies** at script load, `demo.js` adds **▶ Demo · Ask · ?** on `DOMContentLoaded`, and `jurisdiction.js` adds **States · Reports · GRAP kilns** in its `boot()` on the `dataLoaded` event — so the rendered row reads **Anomalies · ▶ Demo · Ask · ? · States · Reports · GRAP kilns** (see `docs/agni-demo.png`).
- Feature code reaches core behaviour through globals guarded by capability checks (`openSourcePanel`, `viewOnSatellite`, `setMode`, `setBasemap`, `setView3d`, `openTimeline`, `sourceById`, …), so a missing core function degrades to a no-op rather than an error.
- On the `sourcePanel` event a feature may append blocks to the panel body — this is how **Explanation — why this class**, **MODIS confirmation**, **Anomalies — this source** and **Evidence pack ↗** got there.
- Each feature ships a `features/mock/<name>.json` so it renders in `?mock=1` / offline mode and labels itself "sample data".

Conventions for contributors: never touch `app.js` for a feature; never call a live third-party API from the browser other than tile servers; every panel that shows a satellite-derived finding carries the honesty line (leads, source-level, ≤3 h); keep `Esc` semantics (a feature's panel closes itself in the capture phase before the core's Escape chain runs).
