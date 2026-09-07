# AgniDrishti — Document Index

SIH 2026 · PS SIH26162 (NTRO) · *National Thermal Source Intelligence*

## Start here

| Document | For whom | What it is |
|---|---|---|
| [`../README.md`](../README.md) | Everyone | Pipeline commands, measured results, key design decisions |
| [`../TEAM_SETUP.md`](../TEAM_SETUP.md) | Team | Run the dashboard in 2 minutes; rebuild from scratch; feature map; licensing notes |
| [`../../AgniDrishti-Playbook.html`](../../AgniDrishti-Playbook.html) | Team lead, mentors | The full strategy document (verified research, honesty ledger, financial model, demo script, judge Q&A, 36-hour build plan). Lives one level above the repo: `C:\Users\Venugopal\AgniDrishti-Playbook.html` |

## Pitch kit (this folder)

| Document | Purpose |
|---|---|
| [`ONE_PAGER.md`](ONE_PAGER.md) | One-page summary for mentors / SPOC — problem, solution, measured results, revenue model, team ask |
| [`PITCH_KIT.md`](PITCH_KIT.md) | 20-second elevator pitch · 90-second live demo scene by scene (click paths, spoken lines, roles, timing, fallbacks) · 3-minute extended demo · number sheet with sources |
| [`JUDGE_QA.md`](JUDGE_QA.md) | 18 question cards + bonus cards: 2–3 sentence answers, who answers, on-screen proof to click |
| [`DEMO_DAY_RUNBOOK.md`](DEMO_DAY_RUNBOOK.md) | Setup checklist, morning-of steps, ports and restart commands, failure playbook, keyboard sheet, 36-hour rehearsal schedule |
| [`PS_COVERAGE.md`](PS_COVERAGE.md) | PS deliverables (i) and (ii) and every named source type mapped to features, evidence, metrics — with honest gaps |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Mermaid system diagram, data flow, module map, API list, data sources and licences, extension-bus / plugin-router pattern |

## Deck

| File | Notes |
|---|---|
| [`../decks/SIH2026-IDEA-Presentation-Format.pptx`](../decks/SIH2026-IDEA-Presentation-Format.pptx) | Idea-stage deck in the mandated SIH template (max 6 slides incl. title; upload as PDF). Sections: Title/PS-ID · Proposed Solution · Technical Approach · Feasibility & Viability · Impact & Benefits · Research & References |

## Screenshots (`docs/*.png`, taken from the running system)

| File | Shows | Used in |
|---|---|---|
| `agni-light.png` / `agni-dark.png` | National view, both themes, live detections and legend | Deck title/solution slide; runbook slideshow |
| `agni-satellite.png` | Satellite basemap under a source | Scene 3 |
| `agni-chips.png` | Sentinel-2 true-colour + SWIR chips in the source panel | Scene 3 |
| `agni-replay.png` | Peak-season replay 8–14 Nov 2024 over Punjab | Scene 4 |
| `agni-3d-flyover.png` | 3D terrain + extruded thermal skyline | Scene 5 |
| `agni-3d-jun2019.png`, `agni-3d-nov2019.png` | Skyline in June vs November 2019 | Scene 5 |
| `agni-timeline.png` | 120-month timeline bar and animation | Scene 5 |
| `agni-alerts-explain.png` | Alerts drawer + SHAP explanation block | Extended E1; Q&A cards 1, 10, 17 |
| `agni-grap.png` | GRAP kiln compliance panel, NCR | Extended E2; Q&A card 12 |
| `agni-model.png` | Classification model modal (holdout, confusion matrix, FIRMS gap, features) | Scene 7; Q&A cards 1, 6 |
| `agni-demo.png` | Guided demo caption bar | Runbook fallback |

## Data artefacts every number traces to (`data/processed/`)

`metrics.json` (holdout, confusion matrix, class counts, FIRMS `type` sanity check) · `registry_meta.json` (cells, in-registry detections, build time) · `live_meta.json` (today's fetch, feeds, counts) · `replay_meta.json` · `anomalies.json` · `grap_kilns.json` · `modis_confirm_meta.json` · `explanations.json` · `chips/chips_meta.json` · `source_jurisdiction.csv` · `sources_classified.csv` · `alerts.json` / `alerts.db`

## Code

`pipeline/*.py` (offline build + live path) · `server/app.py`, `server/core.py`, `server/routes_*.py` (API) · `server/static/index.html`, `app.js`, `style.css`, `features/*.js` (dashboard) — see [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Wording discipline (applies to every document above)

Leads, not violations · source-level, not factory-level · near-real-time ≤3 h, never "real-time" · agri "gone dark" = changed burning practice · SentinelKilnDB CC BY-NC (prototype) · no Indian agency yet buys satellite industrial-fire intelligence; precedents are CREAMS, FSI FAST, BMC-empanelled AQ vendors, Kayrros; the legal funding route is CPCB's 15.07.2019 EC methodology para 1.4.1 (monitoring-network strengthening via tender), never a fine share.
