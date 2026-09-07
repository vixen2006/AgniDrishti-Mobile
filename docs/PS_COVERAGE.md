# AgniDrishti — Problem-Statement Coverage

PS **SIH26162** · NTRO · *AI-Based Detection and Classification of Industrial Fires and Persistent Thermal Sources Using NASA FIRMS, OSM & Satellite Data* · theme Disaster Management.

This document maps the PS text — its two expected deliverables and every source type it names — to what is built, with the on-screen proof, the endpoint, the metric, and an honest **gap** column. Nothing here is planned-tense unless marked *gap*.

Evidence locations: `docs/*.png` screenshots · API under `http://127.0.0.1:8000/api/...` · artifacts in `data/processed/`.

---

## A. Expected deliverables

### (i) Classification / segregation of industrial fires from forest and other natural fires

| PS requirement | Built | Proof (screen / endpoint / file) | Metric | Gap / caveat |
|---|---|---|---|---|
| Detect **persistent thermal sources** from FIRMS | 10-year VIIRS-SNPP archive (5,945,275 detections, 2015–2024) aggregated on 0.01° cells (≥15 detections), adjacent cells merged by connected components → **3,074 sources** (2,918 point sources + 156 regional agricultural blocks) | `agni-light.png`, `agni-dark.png` · `GET /api/sources`, `/api/stats` · `registry_meta.json`, `sources_classified.csv` | 74,384 registry cells; 1,495,600 in-registry detections; build 11.9 s | NOAA-20 archive files are probed but the served registry is VIIRS-SNPP only; archive ends 2024-12-31 |
| **Classify** industrial vs natural/seasonal from temporal signature | HistGradientBoosting binary model (persistent_industrial vs seasonal_combustion) on 10 temporal/radiative/geometric features — never FIRMS' `type` | header **Model** → `agni-model.png` · `GET /api/metrics` · `metrics.json`, `model.pkl` | holdout accuracy **0.990** (524 held out of 2,619); persistent-industrial F1 **0.973**, seasonal F1 **0.994**; confusion [[89,3],[2,430]] | Binary model; kiln / flare / heavy-industry *display* classes come from external registry overlays (see §C) |
| Segregate **industrial** from **forest / other natural** fires | Two mechanisms: (1) the registry only admits recurrent sources, so one-off wildfires never become sources and appear in the live feed as **Unregistered** ("new") detections; (2) recurrent seasonal burning is classified `seasonal_combustion` (legend label **Agri (seasonal)**; panels and reports say **Agricultural / seasonal**) | `[Legend]` class checkboxes; live legend row; `GET /api/live` (`cls: "new"`) | 2,196 seasonal sources; live 2026-09-06: 296 of 776 detections unregistered | The seasonal class is "seasonal combustion" — recurrent forest-fire areas (e.g. central-Indian March–April burning) fall in it alongside crop residue; **there is no separate `forest` class** |
| **Explain** each classification | SHAP TreeExplainer attributions (log-odds) for all 3,074 sources; plain-English top reasons quoting the source's value vs class medians; label-override flag | source panel **Explanation — why this class** → `agni-alerts-explain.png` · `GET /api/sources/{id}/explain`, `/api/explain/meta` · `explanations.json` | 3,074 explained; method string embedded in every payload | — |
| **Validate** against independent evidence | MODIS C6.1 Terra+Aqua co-detection per source (independent 1 km sensor); Sentinel-2 true-colour + SWIR chips; FIRMS `type` sanity check | source panel **MODIS confirmation** line; **Sentinel-2 — most recent clear view** → `agni-chips.png` · `GET /api/chips/{id}` · `modis_confirm_meta.json`, `chips/chips_meta.json` | 827,666 MODIS detections, 243,255 matched; kiln 98.5% / agri 99.8% / heavy 72.8% / flare 66.7% of sources with MODIS co-detections; 120 chips for 60 sources; **259 of 260** kiln sites typed as vegetation by FIRMS | Chips are "most recent clear view" (acquisition date shown), never live fire imagery; only 60 of 878 industrial sources have chips |
| **Alert** on abnormal industrial thermal events | Live path (≤3 h, measured 1.2–2.9 h): detections in historically quiet cells → clustered alerts with tier (industrial / other), severity 0–3, score, multi-satellite confirmation, reasons; sqlite triage lifecycle | header **Alerts** drawer → `agni-alerts-explain.png` · `GET /api/alerts2`, `/archive`, `POST /api/alerts2/{key}/status` · `alerts.json`, `alerts.db` | live 2026-09-06: 776 detections, 2 alerts (tier other, severity 1) | No field-verified false-positive rate yet; monsoon boards show severity 0–1 |
| Detect **change** over time | Insights (newly active 2024 / gone dark) and seasonality-aware anomalies (surge / dark z-scores vs the source's own same-month baseline) | header **Insights** · toolbar **Anomalies** · `GET /api/insights`, `/api/anomalies`, `/api/sources/{id}/anomalies` · `anomalies.json` | 2 newly active, 59 gone dark; 3,110 anomaly source-months over 878 industrial sources (2,768 surge / 342 dark) | Anomalies are archive-based (to 2024-12); agricultural sources excluded by design |

### (ii) GIS-based solution for storage & visualisation as map overlays

| PS requirement | Built | Proof | Gap / caveat |
|---|---|---|---|
| **Map overlays** of classified sources and live detections | MapLibre GL dashboard: five class layers, live 24 h layer, alert halos, peak-season replay layer, 3D terrain + extruded "thermal skyline", 120-month timeline animation, satellite basemap, state/district boundaries, GRAP kiln halos | `agni-light.png`, `agni-satellite.png`, `agni-3d-flyover.png`, `agni-timeline.png`, `agni-replay.png`, `agni-grap.png` | Vector data is served as GeoJSON from memory, not as vector tiles |
| **Storage** of sources, detections, alerts | Registry CSVs + monthly series, classified sources, live GeoJSON snapshot, replay GeoJSON, explanations/anomalies/GRAP JSON, alert triage in **sqlite** (`alerts.db`), simplified boundaries GeoJSON | `data/processed/*` · `GET /api/sources/{id}` (120-month history) | No PostGIS yet (the playbook architecture planned it); single-process file store is adequate for 3,074 sources and one agency, not for multi-tenant deployment |
| **Interoperable export** for other GIS | **KML** export of all sources (styled per class, one folder per class) + current alerts | `GET /api/export/sources.kml` (3,074 placemarks + alerts) | No Shapefile/GeoPackage export yet; GeoJSON is available through the API but not as a one-click download |
| **Jurisdictional** views | State/district assignment for every source and live detection (geoBoundaries ADM1/ADM2), state focus panel, district table, print-ready weekly state report | toolbar **States**, **Reports** · `GET /api/jurisdictions`, `/api/boundaries/*`, `/api/report/{state}` · `source_jurisdiction.csv` | Sources in 30 states/UTs, 375 districts; offshore flares beyond ~2 km of the coast stay unassigned |
| **Evidence** artefacts | Print-ready HTML evidence pack per source and per alert (identity, imagery grid, chips, signature, SHAP reasons, anomalies, detections, triage history) | source panel **Evidence pack ↗**; alert **Evidence ↗** · `GET /api/evidence/source/{id}`, `/api/evidence/alert/{key}` | HTML for printing to PDF; no server-side PDF generation |

---

## B. Source types named in the PS description

The PS description names industrial contexts (refineries, petrochemical, thermal power, steel, mining, LNG) and the confusable classes FIRMS cannot separate (industrial fires, gas flares, agricultural burning, mining activity, wildfires). Line by line:

| PS term | How AgniDrishti represents it | Evidence | Count in registry | Gap / caveat |
|---|---|---|---|---|
| **Refineries** | `heavy_industry` with subtype `refinery` (Climate TRACE oil-and-gas-refining) and `flare` with subtype `oil_downstream` (EOG 2024) | bookmark `4` **Jamnagar refinery flares**; source sub-line "refinery · label: ClimateTRACE" | 2 refinery-subtype heavy sources; 16 oil-downstream flares | Refineries without a Climate TRACE record show as unnamed heavy industry |
| **Petrochemical** | Not a separate subtype; petrochemical complexes appear as GIHS-verified `heavy_industry` (or as `flare` where EOG lists the flare) | Dahej (Gujarat) shows as three unnamed GIHS heavy-industry sources (ids 399, 396, 856); Hazira as **ArcelorMittal Nippon Steel Hazira plant** (id 332) plus two EOG flares (ids 570, 1496) | counted within 585 heavy industry | **Gap:** no petrochemical label source was joined; classification is "heavy industry", not "petrochemical" |
| **Thermal power** | `heavy_industry` subtype `power` (Climate TRACE electricity-generation, coal-burning only) | e.g. **Bokaro Steel City Thermal Power Station**, **Mettur Siscol power station** (named in today's alert reasons) | 14 power-subtype sources | Only coal-burning plants were fetched from Climate TRACE; gas plants rarely produce VIIRS detections anyway |
| **Steel** | `heavy_industry` subtype `steel` (Climate TRACE iron-and-steel) + names from the GEM Global Iron & Steel Tracker | **Search sources…** → *Tata Steel Jamshedpur steel plant*, *Tata Steel Kalinganagar*, *NMDC Nagarnar*, *Electrosteel Bokaro* | 18 steel-subtype sources; 23 GEM-named | — |
| **Mining** (coalfield fires, open-cast heat) | `heavy_industry` via the GIHS heat-source catalogue — Jharia (id 80, GIHS_20458, 96,327 detections, 12.0 months/yr, 87% night) is the demo's showcase | bookmark `2`; `agni-satellite.png`, `agni-chips.png` | counted within 585 heavy industry | **Gap:** *mining activity is not a separate class*; a coal-seam fire and a steel plant both read "heavy industry". Separating them needs a mining-lease layer (e.g. CMPDI/GSI) not yet joined |
| **LNG terminals** | No LNG-specific label; an LNG terminal enters the registry only if its flare is in the EOG catalogue (`flare`) or its site is a GIHS heat source (`heavy_industry`) | — | not separately countable | **Gap:** LNG coverage is incidental via GEM/Climate TRACE/GIHS/EOG labels; no terminal inventory (e.g. GEM Gas Infrastructure Tracker) is joined yet |
| **Gas flares** | `flare` from the EOG/World Bank 2024 VIIRS flare catalogue (India rows), subtypes upstream / oil_downstream | legend **Gas flare**; bookmark `4`; **Ask** → `bombay high` | **33** flare sources (17 upstream, 16 oil_downstream) | Offshore flares with no ADM boundary within ~2 km carry `state = null`; VIIRS Nightfire live feed is licence-gated and not used |
| **Agricultural burning** | `agri_seasonal` (model class seasonal_combustion via distant supervision): strongly seasonal, low persistence, far from industrial labels; 156 regional blocks for the contiguous belt; peak-season replay 8–14 Nov 2024 | bookmark `3` **Punjab stubble belt**; `agni-replay.png`; `agni-3d-nov2019.png` | **2,196** sources (Punjab alone hosts 1,092 of all sources) | "Gone dark" for an agri source = changed burning practice, never a shutdown (UI says so) |
| **Mining activity** (as a confusable class) | See *Mining* above | — | — | **Gap** as above |
| **Wildfires / forest fires** | Segregated by exclusion: transient wildfires do not recur in a cell and therefore never enter the registry; in the live feed they appear as **Unregistered** detections and, if in a quiet cell, may raise an *other*-tier alert; recurrent forest-fire areas fall in the seasonal class | live legend; alerts drawer tab **Other** | live 2026-09-06: 296 unregistered detections | **Gap:** no `forest` class and no land-cover raster (ESA WorldCover / GHSL, planned in the playbook) to label an unregistered detection as forest vs cropland vs built-up |
| **Brick kilns** (not named in the PS, but the largest Indian source class FIRMS mislabels) | `kiln` from SentinelKilnDB (CC BY-NC) overlay; GRAP Stage-III/IV compliance leads for the NCR | bookmark `5`; toolbar **GRAP kilns**; `agni-grap.png` | **260** kiln sources; 5,318 NCR kiln sites; 510 cells active in Stage-III/IV windows, 800 detections, 12 windows | Non-commercial licence; a ~1 km cell can hold several kilns and November crop fires |
| **OSM** (named in the PS title) | Evaluated, not in the runtime: 0 of 261 sampled Indian factory footprints carried a name; the public Overpass API rate-limited within minutes. Industrial context comes from GIHS / Climate TRACE / EOG / SentinelKilnDB; alert tiering uses 10 km proximity to registry sources | `pipeline/live.py` (`INDUSTRIAL_RADIUS_KM = 10`), `alerts.json` (`industrial_landuse: false`) | — | **Gap:** an offline Geofabrik OSM land-use extract (industrial / works / kiln footprints) is the planned context layer for the alert tier; the hook exists (`industrial_landuse`) but is not populated |

---

## C. How the classes are produced (for the "5 classes?" question)

```
model (binary, temporal features only)  →  persistent_industrial | seasonal_combustion
external label overlays                 →  flare (EOG 2024) · kiln (SentinelKilnDB) · heavy_industry (GIHS, Climate TRACE)
display                                 →  Gas flare · Heavy industry · Brick kiln · Agricultural / seasonal · Unclassified
```

Label sources on the 3,074 sources: distant-supervision 2,159 · GIHS-Zenodo 370 · SentinelKilnDB 260 · ClimateTRACE 57 · EOG-2024 33 · unlabelled 195 (model prediction only). Every explanation payload states whether a label overrode the model.

---

## D. Summary of honest gaps (say them before a judge finds them)

1. **Mining is not a class** — coalfield fires are "heavy industry"; a mining-lease layer is the fix.
2. **LNG / petrochemical are not labelled** — covered only where GIHS/EOG/Climate TRACE happen to list the site.
3. **No forest class** — wildfires are segregated by non-persistence, not by land cover; WorldCover/GHSL context is not joined.
4. **OSM is not in the runtime** — deliberate (Overpass fragility, no names); Geofabrik offline extract is the path.
5. **Binary model + overlays**, not a 5-class model — deliberate and explained in the UI.
6. **Storage is files + sqlite**, not PostGIS; export is KML (no SHP/GPKG).
7. **Chips for 60 sources**, not all 878 industrial sources; "most recent clear view", never live.
8. **No field-verified alert false-positive rate** yet; monsoon boards show severity 0–1.
9. **SentinelKilnDB is CC BY-NC** — prototype-only for the kiln class.
10. **Archive ends 2024-12**; anomalies and GRAP are archive-based, the live path is the only ≤3 h component.
