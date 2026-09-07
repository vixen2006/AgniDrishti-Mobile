# AgniDrishti — Pitch Kit

SIH 2026 · PS **SIH26162** (NTRO) · *AI-Based Detection and Classification of Industrial Fires and Persistent Thermal Sources Using NASA FIRMS, OSM & Satellite Data* · theme Disaster Management.

This kit contains the **20-second elevator pitch**, the **90-second live demo** (scene by scene, with exact click paths), and the **3-minute extended demo** for later jury rounds. Every number below is read from `data/processed/*` or measured in this repo; the source of each is listed at the end.

> Wording discipline (non-negotiable on stage): detections are **leads, not violations** · attribution is **source-level, not factory-level** · latency is **near-real-time (≤3 h, measured)** — never "real-time" · an agricultural source that "goes dark" means a **changed burning practice**, not a shutdown · SentinelKilnDB is **CC BY-NC** (prototype use).

---

## Team roles (6 members)

| Role | Owns on stage | Owns in Q&A |
|---|---|---|
| **Presenter** (P) | Every spoken line of the 90 s script; the KPI close | Opens every answer, hands off in one sentence |
| **Driver** (D) | Mouse/keyboard only. Never speaks unless asked. Knows bookmarks `1`–`6`, `Esc`, `D`, `T`, `⇧3`, `A`, `?` | Clicks the on-screen proof named in `JUDGE_QA.md` |
| **Data/ML** (M) | Nothing in the 90 s | Model, features, holdout, SHAP, labels, FIRMS `type` gap, MODIS confirmation |
| **Systems** (S) | Laptop, network, restart, snapshot (see `DEMO_DAY_RUNBOOK.md`) | Latency, feeds, offline path, API, KML, scaling |
| **Domain/Policy** (Pol) | Nothing in the 90 s | CREAMS / FAST / CPCB EC methodology / GRAP / NTRO framing / licensing |
| **Q&A anchor** (Q) | Jury scribe: writes down every judge comment for the next round | Decides who answers; keeps answers to 2–3 sentences; says "we don't know yet" when true |

Before every round: D presses `1` (national view), confirms header chips read **Sources 3,074**, **Live 24 h** (today's count), **Alerts** (today's count), **Updated** (today's time), legend segment on **Live 24 h**, basemap on **Map**, all five class checkboxes ticked.

---

## 20-second elevator pitch (Presenter)

> "India's satellites see every fire in the country several times a day — but NASA FIRMS only shows dots; it cannot tell you whether a dot is a brick kiln, a gas flare, a steel plant or a crop fire. AgniDrishti reads the ten-year thermal signature of every dot: 5.9 million detections became a living registry of 3,074 sources, classified at 99% holdout accuracy, watched near-real-time within three hours, and every abnormal industrial event becomes a ranked, explainable lead. Forests have FAST, farms have CREAMS — industry has nothing. We are the missing third pillar, on ₹0 of data."

---

## 90-second live demo

Total spoken time ≈ 90 s. The Driver's click path is written exactly as the UI labels it. Timings are cumulative. If a scene fails, use the **Fallback** column and keep talking — the script never depends on a single click succeeding.

Legend for click paths: `[Header]` = top bar (**Search sources… · Timeline · Insights · 3D · Model · Refresh · ◐**) · `[Toolbar]` = second row, left to right as it renders (**Anomalies · ▶ Demo · Ask · ? · States · Reports · GRAP kilns**) · `[Legend]` = bottom-left **Source classes** panel (Gas flare 33 · Heavy industry 585 · Brick kiln 260 · Agri (seasonal) 2,196 · Unclassified; segment **Live 24 h / Peak-season replay**; row **Live detections (24 h)**; key **Alert — abnormal event**) · basemap segment **Map / Satellite** below it · keys in backticks.

### Scene 1 · Cold open — 0:00–0:10 (P speaks, D drives)

| | |
|---|---|
| **Click path** | Already at national view (`1`). `[Legend]` segment **Live 24 h** active; `[Legend]` checkbox **Live detections (24 h)** ticked; basemap **Map**. No panels open. |
| **On screen** | All of India; amber live detections; header chips **Sources 3,074 · Live 24 h N · Alerts N · Updated HH:MM**. |
| **Spoken** | "Every dot is a fire NASA saw in the last 24 hours. FIRMS shows you these dots. It cannot tell you what a single one of them is." |
| **Fallback** | Venue network dead: the server serves the morning snapshot; a banner reads **Snapshot — live feed last fetched …** if it is older than 3 h. P adds one honest clause: "…this is this morning's pass, fetched at HH:MM." |

### Scene 2 · Classification reveal at Jharia — 0:10–0:30

| | |
|---|---|
| **Click path** | D presses `2` (**Bookmark 2 — Jharia coalfield**, zoom 10) → clicks the largest red dot at the centre (source **id 80**, name **GIHS_20458**, Dhanbad, Jharkhand). The **source panel** opens. Alternative: `[Toolbar]` **Ask** → type `jharia` → Enter. |
| **On screen** | Panel header **GIHS_20458**; badge **Heavy industry** with confidence; sub-line **label: GIHS-Zenodo · id 80**; stat grid **Detections 96,327 · Years active 10 · Months / yr 12.0 · Night share 87% · FRP mean 2.5 MW · FRP max …**; **Seasonality — share of detections by month** (flat, every month); **Monthly detections — 2015-01 to 2024-12** sparkline; below it **Explanation — why this class** (model probability + top 3 reasons), **MODIS confirmation 100% of active months**, and the **Evidence pack ↗** link. |
| **Spoken** | "This is the Jharia coalfield. FIRMS has 96,000 detections here and no idea what it is. Our classifier never sees imagery — it reads the ten-year signature: active twelve of twelve months, ten years running, 87% of detections at night. That is industry, not a harvest. And the independent MODIS sensor agrees in every active month." |
| **Fallback** | Panel does not open: D presses `Esc`, clicks again. Still nothing: `[Header]` **Model** shows the same story in numbers (skip to Scene 7 wording, then return). |

### Scene 3 · Satellite proof — 0:30–0:42

| | |
|---|---|
| **Click path** | In the source panel, click **View on satellite** (switches basemap to Esri imagery and zooms in). Point at the panel's **Sentinel-2 — most recent clear view · acquired 2026-06-25** block: **True colour** and **SWIR (heat)** chips. |
| **On screen** | Open-cast pits and seams under the detections; two Sentinel-2 chips fetched from the free Copernicus Data Space. |
| **Spoken** | "The signature said industry; the imagery agrees — open-cast pits, coal seams. Sentinel-2 at 10–20 m narrows a 375 m pixel to a site. We call this a source-level lead, not a factory-level finding — by design." |
| **Fallback** | Imagery tiles do not load (network): the Sentinel-2 chips are served locally from `data/processed/chips/` and still show; P says "the imagery layer is a network tile; the chips on the right are cached locally." |

### Scene 4 · Peak-season replay (December in September) — 0:42–0:55

| | |
|---|---|
| **Click path** | `Esc` (close panel) → basemap **Map** → `[Legend]` segment **Peak-season replay** → press `3` (**Bookmark 3 — Punjab stubble belt**). Banner **REPLAY — archive data 2024-11-08 → 2024-11-14, not live** appears; legend row reads **Replay detections**. |
| **On screen** | Punjab–Haryana carpeted with green seasonal detections; the industrial reds and kiln golds sit underneath, unchanged. **14,354** detections in the replay week. |
| **Spoken** | "The finale is in December, peak stubble season. This is that week, replayed from the 2024 archive and labelled as such. Same satellite, same dots — the classifier separates the season's burning from the industry that burns all year. That is the separation the ISRO-protocol stubble pipeline never had on the industrial side." |
| **Fallback** | Replay fails to load: `[Header]` **Timeline** → drag the slider to **2024-11** and press ▶ — the November spike on the readout tells the same story. |

### Scene 5 · 3D thermal skyline + timeline, June → November — 0:55–1:15

| | |
|---|---|
| **Click path** | `[Legend]` segment back to **Live 24 h** → press `1` → `[Header]` **3D** (or `⇧3`) → `[Header]` **Timeline** (or `T`) → drag **tl-slider** to **2019-06** (index 53) → pause for the line → drag to **2019-11** (index 58). Optional: press ▶ to animate, ✕ to close. |
| **On screen** | Terrain, pitched camera; each source is an extruded column, height = that month's detections; legend note **column height = detections (2015–2024)**; readout shows month + total. |
| **Spoken** | "Ten years as a skyline — every column is a source, its height that month's detections. June 2019: monsoon, the farms are silent, and the industrial belt keeps burning… November 2019: the stubble season lights up the north for a few weeks. The industrial skyline has not moved. That contrast is the whole classifier, made visible." |
| **Fallback** | 3D stutters on the projector GPU: press `⇧3` to drop back to flat and run the same slider — the readout total still jumps. (Measured 118 fps after the perf fix; 1.4 fps was the pre-fix number, so this is precautionary.) |

### Scene 6 · Change intelligence — 1:15–1:27

| | |
|---|---|
| **Click path** | Close Timeline (✕) → `[Header]` **3D** off → `[Header]` **Insights**. Panel **Change intelligence** opens: **Newly active 2024 · 2** and **Gone dark · 59**. |
| **On screen** | Two newly-active heavy-industry sources (first seen 2024-07-09 and 2024-10-16); 59 gone-dark sources listed industrial-first (33 heavy industry, 4 kilns, 22 agricultural), with the note that agri rows more likely reflect changed burning practice. |
| **Spoken** | "A living registry remembers. Two sources switched on in 2024 that nobody registered; fifty-nine that burned for years went dark. Leads for a field visit, not conclusions — and when a farming block goes dark, that is a changed burning practice, not a shutdown." |
| **Fallback** | Panel empty (API down): `[Toolbar]` **Anomalies** shows the same class of finding per source-month (surge / gone dark vs own seasonal baseline). |

### Scene 7 · KPI close — 1:27–1:30 (+ the closing line)

| | |
|---|---|
| **Click path** | Close Insights (✕) → `[Header]` **Model**. Modal **Classification model**: **Holdout accuracy 99.0% · Training sources 2,619 · Sources classified 3,074 · In-registry detections 1,495,600 2015–2024**; per-class table (persistent industrial F1 0.973 / seasonal F1 0.994); confusion matrix; callout **FIRMS' own type attribute labels 259 of 260 thermally-active kiln sites as vegetation fires**; ten feature chips. |
| **Spoken** | "Ninety-nine percent holdout accuracy on 3,074 sources, near-real-time within three hours, zero rupees of data. Forests have FAST. Farms have CREAMS. AgniDrishti gives industry its missing satellite." |
| **Fallback** | Time overrun: skip the click; P delivers the line over whatever is on screen. This card stands alone. |

### If everything breaks: the guided demo

`[Toolbar]` **▶ Demo** (or key `D`) runs the same seven scenes automatically. A caption bar (**AGNIDRISHTI · GUIDED DEMO · Scene n / 7**) shows the scene title and line with buttons **‹ Back · Pause · Next › · Stop Esc**; keys `Space` pause, `←`/`→` previous/next, `Esc` stops and restores the view. Its scene clock is ~45 s, so P speaks the script over it at the natural pace and D presses `Space` whenever P needs more time. It also works with the API offline (falls back to bundled mock payloads and a static KPI card — the captions then say so).

---

## 3-minute extended demo (rounds 2–3)

Run the 90-second script first, then add these four blocks (~25 s each). Same wording discipline.

### E1 · Alerts workflow (Systems drives, Presenter speaks)

- **Click path**: `[Header]` chip **Alerts** → drawer **Active alerts** → tabs **Industrial / Other / Archive**; status chips **open · new · acknowledged · verified · dismissed**. Click a row: **SEV n · WATCH/HIGH/CRITICAL**, tier, first-seen time, satellites (e.g. **N20+N21+SNPP ✓ confirmed**), **near <source> (km)**, district/state, and the plain-language **reasons** line. Buttons **Acknowledge → Verified → Dismiss** (persisted in sqlite, survives restart); **Evidence ↗** opens the alert dossier.
- **Spoken**: "Detections in historically quiet cells become alerts. Tier says how close it sits to known industry; severity needs multi-satellite confirmation plus night-time or high fire power. Today (monsoon) the board shows severity 0–1 leads — say so — in December it fills up. Triage state persists, and every action is logged."
- **Honesty**: the drawer's own footer says it: *leads for field verification, not violation findings; attribution is source-level.*

### E2 · GRAP kiln compliance, NCR (Domain/Policy speaks)

- **Click path**: `[Toolbar]` **GRAP kilns** → panel **GRAP kiln compliance · NCR**: **Kiln sites 5,318 · Cells active III/IV 510 of 2,658 · Detections III/IV 800 · III/IV days 76 in archive**; district table (Muzaffarnagar 134, Baghpat 113, Shamli 106, Meerut 97, Jind 81 detections inside Stage-III/IV windows); **Most active kiln cells** (click a row to fly there); **Stage III / IV windows · 12** with a source link (↗) per CAQM order.
- **Spoken**: "When CAQM invokes GRAP Stage III, brick kilns in the NCR must stop. We overlay 5,318 kiln sites on two winters of satellite passes and twelve researched order windows: 510 kiln cells were thermally active during closures. A ~1 km cell can hold several kilns and November crop fires — so these are leads for an inspector, ranked, with the order cited. Nobody is being accused from orbit."

### E3 · Evidence pack (Data/ML speaks)

- **Click path**: open any source (e.g. `2` → Jharia) → **Evidence pack ↗** (new tab): **Identity · Key numbers (2015-2024 archive) · Location — satellite imagery** (3×3 tile grid, crosshair on the exact coordinate) **· Sentinel-2 chips · Temporal signature** (12 seasonality bars + 120-month sparkline) **· Why the model calls this heavy industry** (SHAP reasons) **· Activity anomalies vs own seasonal baseline · Live detections matched to this source (last 24 h)**. Print with Ctrl+P.
- **Spoken**: "Every source and every alert has a one-page dossier a field officer can print: what, where, the ten-year signature, why the model says so, and what changed. Explanations are exact SHAP attributions on the served model — not a post-hoc story."

### E4 · States & weekly report (Presenter)

- **Click path**: `[Toolbar]` **States** → hover a state for counts → click it → panel **State focus**: **Sources · Industrial · Live 24 h · Open alerts**, **By class**, **Districts** table (click a district to zoom) → **Weekly report ↗**. Or `[Toolbar]` **Reports** → modal **Weekly reports by state** → pick a state. The report opens as **Industrial Thermal Activity Report — <State>** with **Headline · Densest industrial cluster · Top industrial sources by detections · Open alerts · Anomalies · Newly active and gone-dark sources** (and **GRAP Stage-III/IV kiln leads** for NCR states).
- **Spoken**: "An SPCB Member Secretary does not want a map, they want Monday's brief for their state. This is it — generated from the same registry, sized to a district table, printable."
- **Also worth one sentence**: `/api/export/sources.kml` — the whole registry plus today's alerts as a KML overlay for any GIS (PS deliverable ii, verbatim). `[Toolbar]` **Ask** takes plain English: *show only kilns in Punjab*.

---

## Number sheet (say these, nothing else)

| Claim | Value | Source |
|---|---|---|
| Detections ingested | **5,945,275** VIIRS-SNPP, 2015–2024 | `README.md`; `pipeline.build_registry` log |
| In-registry detections / cells / sources | **1,495,600** / **74,384** cells / **3,074** sources (2,918 point + 156 regional agri blocks) | `data/processed/registry_meta.json`, `sources_classified.csv` |
| Class counts | agri-seasonal **2,196** · heavy industry **585** · kiln **260** · flare **33** (industrial total **878**) | `metrics.json` `by_class` |
| Holdout | **99.0%** accuracy (524 held out of 2,619 training sources); persistent-industrial P 0.978 / R 0.967 / **F1 0.973**; seasonal P 0.993 / R 0.995 / **F1 0.994**; confusion [[89,3],[2,430]] | `metrics.json` |
| FIRMS gap | **259 of 260** thermally-active kiln sites typed as vegetation fires by FIRMS `type` | `metrics.json` `sanity_type2` |
| Latency | **1.2–2.9 h** measured over India (MODIS 1.2, NOAA-21 2.2, NOAA-20 2.9); say **≤3 h** | Playbook §4/§7 |
| Live today | fetched **2026-09-06 10:20 UTC**, **776** detections, **2** alerts (both tier *other*, severity 1), all four feeds via MAP_KEY API | `live_meta.json` |
| Replay | **8–14 Nov 2024**, **14,354** detections | `replay_meta.json` |
| Change intelligence | **2** newly active 2024 · **59** gone dark | `/api/insights` logic in `server/app.py` over `sources_classified.csv` |
| Anomalies | **3,110** source-months over **878** industrial sources (2,768 surge / 342 dark); 2024 alone 403 | `anomalies.json` |
| MODIS confirmation | 827,666 MODIS detections; kiln sources 98.5% have MODIS co-detections, heavy industry 72.8% | `modis_confirm_meta.json` |
| GRAP | **5,318** kiln sites · **2,658** cells · **510** active in Stage-III/IV · **800** detections · **12** windows (8 inside archive, 76 days) | `grap_kilns.json` |
| Names / chips | **209** named sources (GEM steel tracker + Climate TRACE) · **120** Sentinel-2 chips (60 sources) | `sources_classified.csv`, `chips/chips_meta.json` |
| Jurisdictions | sources fall in **30** states/UTs and **375** districts (geoBoundaries ADM1/ADM2) | `source_jurisdiction.csv` |
| Jharia source | id 80 · GIHS_20458 · 96,327 det · 10 yrs · 12.0 months/yr · 87% night · MODIS 100% | `sources_classified.csv` |
| 3D performance | 1.4 fps → 118 fps after fix | measured in-session (see project context) |
