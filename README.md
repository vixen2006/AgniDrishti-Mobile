# AgniDrishti — National Thermal Source Intelligence

SIH 2026 prototype for **SIH26162 (NTRO)**: classify what India's fire-detecting
satellites actually see — brick kilns, gas flares, steel plants, coalfield fires,
seasonal crop burning — and raise alerts for abnormal industrial thermal events,
all from free public data (NASA FIRMS + open facility registries).

## Pipeline

```
python -m pipeline.download_firms    # 1. FIRMS annual India archives (keyless)
python -m pipeline.fetch_labels      # 2. label datasets (EOG flares, GIHS, ...)
python -m pipeline.build_registry    # 3. cluster 10y of detections -> source registry
python -m pipeline.train             # 4. train classifier, classify all sources
python -m pipeline.live              # 5. fetch last-24h detections, classify, alert
uvicorn server.app:app --reload      # 6. dashboard at http://127.0.0.1:8000
```

All raw data lands in `data/raw/` (gitignored), processed artifacts in
`data/processed/`. Every data source is free; the live path needs no API key at
all (keyless FIRMS regional CSVs), so the demo degrades gracefully offline to
the last snapshot.

## Flutter mobile field client

The Android client lives in [`agnidrishti_app/`](agnidrishti_app/) and gives field
analysts a secure-token login, severity/state-filtered alert feed, OpenStreetMap
alert map, alert detail view, and review/escalate triage actions. It uses the
existing API contract: `GET /api/alerts2?tier=all&status=all`, `GET
/api/alerts2/{key}`, `POST /api/alerts2/{key}/status` with `{status,note,by}`,
and the lightweight `GET /api/alerts2.geojson` map projection. When a token is
provided, the app sends it as `X-Agni-Token` on every request; status writes
require the matching `AGNI_WRITE_TOKEN` only when that backend setting is
configured.

From the repository root, start the backend and then run the app:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn server.app:app --host 0.0.0.0 --port 8000
```

In a second terminal:

```powershell
cd agnidrishti_app
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

Use `http://10.0.2.2:8000` for an Android emulator, `http://127.0.0.1:8000`
for an iOS simulator, or a reachable HTTPS/LAN URL on a physical device. Before
enabling push notifications, create the Firebase project, run
`flutterfire configure`, add the generated Android/iOS configuration files, and
enable the Firebase build plugins; the repository currently ships notification
scaffolding only. The backend must have its prepared `data/processed/` artifacts.
The first debug-emulator render can take approximately 16 seconds. For a
reproducible debug build, use `flutter build apk --debug`; the verified v0.1.0
APK is available from the [AgniDrishti v0.1.0 release](https://github.com/vixen2006/AgniDrishti/releases/tag/agnidrishti-v0.1.0).
See [`agnidrishti_app/README.md`](agnidrishti_app/README.md) for Firebase,
environment, and API details.

## Current prototype results (built & measured 2 Sep 2026)

- 5,945,275 VIIRS detections ingested (2015–2024) → **3,074 thermal sources**
  (2,918 point sources + 156 regional agricultural blocks)
- Classifier holdout: **99% accuracy** — persistent-industrial F1 0.97,
  seasonal-combustion F1 0.99 (binary model; kiln/flare/subtype come from
  external label overlays: 33 flares, 260 kilns, 427 registry-verified plants)
- Measured gap vs NASA's own product: **259 of 260 thermally-active kiln sites
  are typed as vegetation fires by FIRMS' `type` attribute**
- Live path: 1,086 detections classified from today's keyless feeds,
  113 severity-ranked alerts; hourly auto-poll; KML export
  (`/api/export/sources.kml`, 3,187 placemarks)
- Dashboard screenshots: `docs/agni-light.png`, `docs/agni-dark.png`

## Key design decisions

- **0.01° aggregation cells** (~1.1 km) absorb VIIRS 375 m pixel jitter; adjacent
  active cells merge into one *source* via connected components.
- **Temporal signature over imagery**: classification uses detection recurrence
  (months-active/year), night fraction, FRP statistics, and a 12-month
  seasonality fingerprint — the features measured to separate industrial from
  agricultural sources (median 10 vs 3 months active/year).
- **External labels, not circular ones**: flares from the EOG/World Bank 2024
  catalog, heavy industry from the peer-reviewed Global Industrial Heat Source
  dataset (Zenodo, CC BY 4.0), kilns where a compatible dataset is available.
- **Honest wording**: near-real-time means ≤3 h over India (measured 1.2–2.9 h);
  attribution is source-level, not factory-level.

## Quality & operations

| What | How |
|---|---|
| **Tests** | `pip install -r requirements-dev.txt && pytest -q` — 65 tests: registry clustering on a synthetic archive (two-tier merge, no bridging, region split, feature columns), alert scoring (severity table, score bounds, key stability, reasons), geo (New Delhi → Delhi, Mumbai → Maharashtra), API contracts against the real processed data (shapes, caps, 404/422/401/429 paths, evidence packs without `<script>`, KML is XML, no `.env` value in any response), security helpers, `node --check` of the dashboard JS. Data-dependent tests **skip** on a bare checkout (`data/processed` is gitignored); the status-POST tests run on a **temporary copy** of `alerts.db`. |
| **Lint** | `ruff check .` (line length 100; `pyproject.toml`) |
| **CI** | `.github/workflows/ci.yml`: Python 3.12 → `ruff check .` → `pytest -q` → `node --check` of static JS → Docker image build |
| **Docker** | `docker compose up --build` (`Dockerfile`, `docker-compose.yml`): python:3.12-slim, code only, `./data` mounted at `/app/data`, `.env` optional, healthcheck on `/api/stats`, non-root user. *Not yet exercised on a host with Docker — validated by review and a syntax dry-check.* |
| **Security** | `SECURITY.md`: read-only public data; security headers on every response; `POST /api/refresh` limited to 1/60 s; `POST /api/alerts2/{key}/status` limited to 30/min per IP and token-gated when `AGNI_WRITE_TOKEN` is set (`X-Agni-Token` header, `401` otherwise; open in demo mode); strict alert-key / state-name path validation (`404`); trailing-window params capped; no endpoint echoes `.env` values. |
| **Scripts** | `scripts/run_pipeline.py` (all stages in order with timings; `--skip-download`, `--from STAGE`, `--only STAGE`, `--list`), `scripts/bootstrap.ps1` / `scripts/bootstrap.sh` (venv → install → optional pipeline → server), `scripts/smoke.py --base http://127.0.0.1:8000` (hits every endpoint, pass/fail table, read-only by default; `--rate-limit-test`, `--refresh`, `--write-test` opt-in) |

Environment knobs (all optional): `FIRMS_MAP_KEY` (live area API; keyless CSV fallback
without it), `CDSE_USERNAME` / `CDSE_PASSWORD` (Sentinel-2 chips), `AGNI_WRITE_TOKEN`
(protect triage writes), `AGNI_ALERTS_DB` (path of the triage sqlite store; default
`data/processed/alerts.db`). Read from the environment first, then `.env`.
