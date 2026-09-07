# AgniDrishti â€” Team Setup

This package ships with **pre-built artifacts** (`data/processed/` + `data/raw/labels/labels_points.csv`),
so the dashboard runs immediately. Raw satellite archives (~450 MB) are NOT included â€”
they are free, keyless downloads you only need if you want to rebuild from scratch.

## Run the dashboard right now (2 minutes)

```
pip install -r requirements.txt
python -m pipeline.live                       # fetch the latest 24h satellite pass (optional but nice)
python -m uvicorn server.app:app --port 8000
```

Open http://127.0.0.1:8000 â€” 3,074 classified thermal sources, live detections, alerts.
No API keys needed anywhere. If offline, the dashboard serves the bundled snapshot.

Shortcut: `scriptsootstrap.ps1` (Windows) or `scripts/bootstrap.sh` (Linux/macOS) creates the venv,
installs and starts the server; `python scripts/smoke.py` checks every endpoint of a running server.
Tests / CI / Docker / security notes: see README.md "Quality & operations" and SECURITY.md.

## Rebuild everything from scratch (~20 min, mostly download time)

```
python -m pipeline.download_firms    # ~450 MB, 10 years of FIRMS India archives, keyless
python -m pipeline.fetch_labels      # EOG flares, GIHS (Zenodo), Climate TRACE, SentinelKilnDB
python -m pipeline.build_registry    # 5.9M detections -> 3,074 sources (~15 s)
python -m pipeline.train             # classifier: 99% holdout acc (F1 0.97/0.99)
python -m pipeline.live              # latest 24h, classified + alerts
```

## Optional pipeline stages (already run; artifacts bundled)

```
python -m pipeline.geo             # state/district per source; needs data/raw/boundaries/IND_ADM1.geojson + IND_ADM2.geojson
                                   #   (free: https://www.geoboundaries.org/api/current/gbOpen/IND/ADM1/ and .../ADM2/ -> gjDownloadURL; ~95 MB, not bundled)
python -m pipeline.modis_confirm   # MODIS cross-sensor confirmation per source
python -m pipeline.explain         # SHAP explanations for all 3,074 sources
python -m pipeline.anomalies       # seasonality-aware surge/dark anomalies (industrial sources)
python -m pipeline.grap            # NCR kiln activity vs GRAP Stage-III/IV windows (2023-24, 2024-25)
```


```
python -m pipeline.enrich_names   # facility names from GEM steel tracker + Climate TRACE
python -m pipeline.chips 60       # Sentinel-2 chips (needs .env with CDSE_USERNAME/CDSE_PASSWORD - ask team lead, NOT in this zip)
python -m pipeline.replay         # peak-season replay snapshot (Nov 2024)
```

## Feature map (dashboard)

| Where | What |
|---|---|
| Alerts drawer | Tiered alerts (Industrial / Other / Archive), multi-satellite confirmation, status workflow (acknowledge / verified / dismiss, persisted in sqlite), Evidence pack link |
| Toolbar: Anomalies | Industrial sources behaving abnormally vs their own seasonal baseline (surge / gone dark) |
| Toolbar: States / Reports / GRAP kilns | State boundaries + focus filter + district table; print-ready weekly state report; NCR kiln activity during GRAP Stage-III/IV windows |
| Toolbar: Demo / Ask / ? | 90-second guided demo (Esc aborts, state restored); natural-language filters; onboarding tour + shortcuts (1-6 camera bookmarks) |
| Source panel | Explanation (SHAP top reasons + contribution bars), MODIS confirmation, Sentinel-2 chips, anomalies, Evidence pack |
| Header | Timeline (10-year animation), Insights, 3D (terrain + thermal skyline), Model metrics, Refresh |

Honesty rules baked into copy: detections are leads not violations; near-real-time means <=3 h; attribution is source-level.

## What's what

| Path | Purpose |
|---|---|
| `pipeline/` | the five pipeline stages (see README.md for design decisions) |
| `server/app.py` | FastAPI: /api/stats, /api/sources[/id], /api/live, /api/alerts, POST /api/refresh, /api/export/sources.kml |
| `server/static/` | MapLibre dashboard (works standalone with mock data via `index.html?mock=1`) |
| `data/processed/` | registry, classified sources, model, metrics.json, live snapshot |
| `data/raw/labels/labels_points.csv` | 87,185 label points (flares/industry/kilns) â€” regenerate with fetch_labels |
| `docs/` | dashboard screenshots (light/dark) â€” usable in the PPT |
| `AgniDrishti-Playbook.html` | full SIH 2026 strategy document (verified research, demo script, build plan) |

## Numbers for the deck (measured, not projected)

- 5,945,275 VIIRS detections (2015â€“2024) â†’ 3,074 sources
- 99% holdout accuracy; persistent-industrial F1 0.97, seasonal F1 0.99
- 259 of 260 thermally-active kiln sites are mistyped as vegetation fires by FIRMS' own `type` attribute
- Live latency over India: 1.2â€“2.9 h measured (say "near-real-time â‰¤3 h", never "real-time")

## Licensing notes (matters if we pitch commercialization)

- FIRMS/NASA data: free, attribution appreciated
- EOG flare catalog, GIHS (Zenodo), Climate TRACE, ESA WorldCover: CC BY 4.0
- **SentinelKilnDB: CC BY-NC 4.0 (non-commercial)** â€” fine for the prototype, must be
  swapped or licensed for a commercial product; say so if asked

