# AgniDrishti — One-Pager for Mentors and SPOC

**अग्निदृष्टि · National Thermal Source Intelligence** · SIH 2026 · PS **SIH26162** (NTRO) · theme Disaster Management · idea deadline 20 Sep 2026 · finale Dec 2026

---

### The problem

India's fire-detecting satellites (NASA FIRMS, VIIRS 375 m) see every fire in the country several times a day — but only as dots. The PS says it plainly: FIRMS "does not distinguish between industrial fires, gas flares, agricultural burning, mining activity, and wildfires." Government already runs satellite fire surveillance for forests (FSI FAST, ~4.8 lakh alert subscriptions) and for crop residue (the ISRO-protocol pipeline operationalised by ICAR-IARI CREAMS, which feeds EC challans). For industry — refineries, steel, power, kilns, coalfield fires, the 2 a.m. accident nobody has reported — there is nothing. We measured the gap: FIRMS' own `type` attribute labels **259 of 260** thermally-active brick-kiln sites in India as vegetation fires.

### The solution (built, measured, running)

AgniDrishti turns ten years of FIRMS detections into a **living registry of thermal sources**, classifies each one from its **temporal signature** (months active per year, night share, fire radiative power, seasonality) rather than from imagery or FIRMS' labels, watches the live feed **near-real-time (≤3 h, measured 1.2–2.9 h)**, and raises **tiered, explainable alerts** for abnormal industrial thermal events — all on free, open data.

- **Registry**: 5,945,275 VIIRS detections (2015–2024) → **3,074 sources** (2,918 point + 156 regional agricultural blocks); 878 industrial (585 heavy industry, 260 brick kilns, 33 gas flares), 2,196 seasonal.
- **Classifier**: **99.0% holdout accuracy** (2,619 labelled sources; persistent-industrial F1 0.973, seasonal F1 0.994); labels from EOG flares, the peer-reviewed GIHS dataset, Climate TRACE and SentinelKilnDB — never FIRMS' own `type`. SHAP explanations for every source; independent MODIS sensor co-detects 98.5% of kiln and 72.8% of heavy-industry sources.
- **Live**: FIRMS MAP_KEY area API with keyless CSV and cached-snapshot fallbacks; hourly poll; alerts with multi-satellite confirmation, severity 0–3, plain-language reasons, sqlite triage lifecycle (acknowledge / verified / dismiss).
- **Intelligence**: newly active (2 in 2024) and gone-dark (59) sources; 3,110 seasonality-aware anomalies across 878 industrial sources; GRAP kiln compliance for the NCR (5,318 kiln sites, 510 cells active during CAQM Stage-III/IV closures, 800 detections, 12 researched windows) as ranked leads for inspectors.
- **GIS deliverable**: MapLibre dashboard (3D terrain + thermal skyline, 120-month timeline, peak-season replay 8–14 Nov 2024, satellite basemap, state/district overlays), print-ready weekly state reports and evidence packs, KML export, 209 named facilities, 120 Sentinel-2 chips.

### Honesty built into the copy

Detections are **leads for field verification, not violations**; attribution is **source-level, not factory-level**; **≤3 h near-real-time**, never "real-time"; an agricultural source going dark means a **changed burning practice**; SentinelKilnDB is **CC BY-NC** (prototype use); mining and LNG are not separate classes yet.

### Revenue model (precedented, no fine-share)

- **Primary — state surveillance licence to pollution regulators**, procured by tender and fundable from the Environmental Compensation corpus that CPCB's 15.07.2019 methodology (para 1.4.1) allows for "strengthening of existing monitoring network" and "investigations of environmental damages". Illustrative ₹25–40 lakh per state per year — a quarter of one CAAQMS station (₹1–1.5 crore capex) that watches one point, versus every 375 m pixel of the state several times a day.
- **Secondary — polluter-pays compliance**: industrial estates, red-category clusters and kiln associations subscribe to their own thermal-compliance dashboard (₹1–3 lakh per estate per year), the model BMC already uses with 13 empanelled AQ vendors.
- **Tertiary — the sponsor's own use**: persistent-thermal-source intelligence for critical infrastructure; IP shared 50/50 with the PS organisation under SIH rules.
- The honest line: **no Indian agency yet buys satellite industrial-fire intelligence**; every component of the model is precedented (CREAMS, FAST, BMC empanelment, Kayrros commercially) — the assembly for industry is new, which is why NTRO wrote the PS.

### What we ask of mentors / SPOC

1. SPOC nomination on the portal well before 19 Sep, and the internal-hackathon slot for both decks (SIH26162 primary; second slot per playbook).
2. Two 15-minute mock-jury sessions before submission using `docs/JUDGE_QA.md` — we want the hardest versions of "FIRMS already does this" and "who pays".
3. One introduction to a state pollution board or CAQM officer for a letter of interest / pilot conversation (the tender route needs a named cheque-writer).
4. A domain reviewer (remote sensing or environmental law) to read `docs/PS_COVERAGE.md` and tell us which stated gap to close first.

### Team (6)

Presenter · Driver · Data/ML · Systems · Domain/Policy · Q&A anchor (role sheet in `docs/PITCH_KIT.md`).

*Numbers above are read from `data/processed/` (`metrics.json`, `registry_meta.json`, `live_meta.json`, `anomalies.json`, `grap_kilns.json`, `modis_confirm_meta.json`) and the verified research in `AgniDrishti-Playbook.html`; nothing is projected.*
