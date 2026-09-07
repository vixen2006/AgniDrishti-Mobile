# AgniDrishti — Judge Q&A cards

Each card: the question as a judge will ask it, a 2–3 sentence answer, **who answers** (roles from `PITCH_KIT.md`), and the **on-screen proof** the Driver clicks while the answer is spoken. Numbers are from `data/processed/*` and the playbook; nothing here is projected.

Rules for the Q&A anchor: one voice per answer; 2–3 sentences, then stop; if we do not know, say "we don't know yet, here is how we would find out"; never say "real-time", "violation", "factory-level", "guaranteed".

---

### 1. "NASA FIRMS already ships a static thermal-anomaly mask. What's new?"

**Answer (Data/ML):** Yes — and we build on it, not around it. FIRMS' mask (March 2025) is a provisional binary layer from 2023 data: source / not-source, no type, no updates, no alerting, no India tuning; the PS itself says FIRMS "does not distinguish between industrial fires, gas flares, agricultural burning, mining activity, and wildfires". We add exactly that: per-source class from a ten-year temporal signature, a living registry that updates hourly, per-source explanations, and the abnormal-event alarm — and we measured the gap: FIRMS' own `type` attribute labels **259 of 260** thermally-active kiln sites as vegetation fires.

**Proof:** `[Header]` **Model** → the callout line "FIRMS' own type attribute labels 259 of 260 …". Then `2` → click Jharia → the source panel's ten-year signature.

---

### 2. "A VIIRS pixel is 375 m. Can you name the factory?"

**Answer (Data/ML):** No, and we say so on every screen: attribution is **source-level**, not factory-level. A source is a cluster of ~1.1 km cells with a shared signature; where a public registry (GEM steel tracker, Climate TRACE) has a plant within 2 km we show its name — **209** sources are named that way — and the Sentinel-2 20 m SWIR chip narrows it further. For enforcement the model mirrors stubble burning: a satellite detection triggers a mandatory field visit; detection is not adjudication, by design.

**Proof:** open **Tata Steel Jamshedpur steel plant** via **Search sources…**; show the sub-line "label: ClimateTRACE"; click **View on satellite**; point at the alerts drawer footer text "Attribution is source-level (nearest registry source), not facility-level."

---

### 3. "Government already runs CREAMS and FAST for free. Why would anyone pay you?"

**Answer (Domain/Policy):** Those two are our strongest evidence, not our competition: government funds IARI, FSI and NRSC to operate them, and the workflow — satellite detection → field verification → action — is legally notified. Nobody operates the industrial pillar. The lawful funding route is a monitoring-services tender from a board's Environmental Compensation corpus, which CPCB's 15.07.2019 methodology (para 1.4.1) allows for "strengthening of existing monitoring network" and "investigations of environmental damages" — the same way boards buy CAAQMS stations today.

**Proof:** `[Toolbar]` **Reports** → open a state's **Industrial Thermal Activity Report** — the deliverable a board would actually be paying for.

---

### 4. "Is this fire burning right now?"

**Answer (Systems):** It was burning at the satellite pass; we measured end-to-end latency over India at **1.2–2.9 hours** (MODIS 1.2 h, NOAA-21 2.2 h, NOAA-20 2.9 h), so we say **near-real-time, ≤3 h** and never "real-time". Sub-minute ultra-real-time exists only over the US and Canada; over India, ≤3 h is the physics of polar orbits — and it is still days faster than a complaint. The header chip **Updated** shows the exact fetch time of what you are looking at.

**Proof:** point at the **Updated** chip; open an alert row and read its **first seen** timestamp against the wall clock.

---

### 5. "What about clouds and the monsoon?"

**Answer (Data/ML):** Active-fire detection is thermal infrared — it works at night and through haze, but heavy cloud can mask a pass and a short fire between overpasses is missed, so coverage is ~4 looks a day, not continuous. That is why the product is surveillance and alerting, not fire-brigade dispatch. Today's monsoon board is honest about it: **776** detections and **2** alerts, both severity 1; the December finale lands in peak season with clear skies, which is why the replay scene exists.

**Proof:** `[Legend]` **Peak-season replay** → the **REPLAY — archive data 2024-11-08 → 2024-11-14, not live** banner and **14,354** detections; then back to **Live 24 h**.

---

### 6. "Where is your ground truth?"

**Answer (Data/ML):** External, downloadable registries — never FIRMS' own labels: EOG/World Bank 2024 flare catalogue (33 flare sources), the peer-reviewed Global Industrial Heat Source dataset on Zenodo (370) and Climate TRACE facilities (57) for heavy industry, SentinelKilnDB for kilns (260, held out of training and applied as an overlay), and distant supervision for seasonal sources (strongly seasonal, low persistence, far from any industrial label). Holdout on 524 of 2,619 labelled sources gives **99.0%** accuracy; the independent 1 km MODIS sensor co-detects **98.5%** of kiln sources and **72.8%** of heavy-industry sources in the same months. And the top clusters, found blind from coordinates, land on Jharia, Bokaro, Tata Steel Jamshedpur, SAIL Bhilai, ArcelorMittal Nippon Steel Hazira, Vizag Steel — verifiable by anyone with **Search sources…**.

**Proof:** **Model** modal (per-class table, confusion matrix, feature chips) → source panel **MODIS confirmation** line.

---

### 7. "What breaks on stage?"

**Answer (Systems):** Nothing that needs the network: the API, registry, model, explanations, chips and replay are all local files served by one process, and the live feed degrades to the last snapshot with a visible **Snapshot — live feed last fetched …** banner. The only network dependencies are basemap tiles and the imagery layer, which we pre-cache by running the demo once on venue wifi; if they still fail, every panel, chart and number keeps working and the page says "Basemap library unavailable (offline?) — panels still work." The single fragile dependency we found in research — the public Overpass API — was removed from the runtime entirely.

**Proof:** if asked, Systems disables wifi and clicks **Refresh** — the toast reports the failure honestly and the snapshot stays.

---

### 8. "Why should NTRO care about pollution boards?"

**Answer (Domain/Policy):** The PS puts "critical infrastructure, public safety" first, and the same engine serves both consumers: the registry that tells an SPCB a kiln is firing during a GRAP closure is the registry that tells NTRO when a refinery's or a strategic plant's thermal signature changes abnormally — new activity, surge, or gone dark. One engine, two consumers; the deck leads with the sponsor's framing. Persistent-thermal-source intelligence is a capability, and it runs on open data at ₹0.

**Proof:** `[Header]` **Insights** (2 newly active 2024, 59 gone dark) → `[Toolbar]` **Anomalies** (surge / gone dark vs each source's own seasonal baseline).

---

### 9. "Has anyone actually paid for this before?" — the honest answer

**Answer (Domain/Policy, delivered before they ask if possible):** Honestly: no Indian agency yet buys satellite fire intelligence for industry — that is precisely the gap. What is verified: government already runs this exact pipeline twice on free NASA data — CREAMS for crop fires, where detections feed legally-notified EC challans, and FSI's FAST for forests with about 4.8 lakh subscribers; CPCB's 2019 EC methodology permits monitoring-network spending via tender; Mumbai's BMC has empanelled private air-quality analytics vendors (Respirer first on the list) in an enforcement loop since 2025; and commercially, Kayrros sells satellite industrial thermal monitoring globally. Every piece of our model is precedented; the assembly for industrial fire in India is new — which is why NTRO wrote this problem statement.

**Proof:** none needed; keep the map on the national view.

---

### 10. "Why a binary model plus label overlays instead of a 5-class model?"

**Answer (Data/ML):** Because the temporal features genuinely separate two things — persistent industrial combustion from seasonal combustion — and we can prove that at F1 0.973 / 0.994; they do **not** reliably separate a kiln from a flare from a steel plant, whose distinction is a matter of what is on the ground. So kiln and flare come from external registries as explicit overlays, and every explanation says what the model thought and whether a label overrode it. A 5-class model on 33 flares would have been hackathon theatre; this is the honest architecture, and the SHAP panel shows it.

**Proof:** open any kiln source → **Explanation — why this class** shows the callout "Class shown (Brick kiln) comes from an external registry label (SentinelKilnDB); the model's own call is …".

---

### 11. "How do you tell a kiln's thermal signature from a field burn next to it?"

**Answer (Data/ML):** Mostly you cannot from a single detection, and we do not try — the registry works on ten years of recurrence per ~1.1 km cell. A kiln cell fires across the winter firing season every year with a night share near 100% and low FRP; a stubble cell fires for a few weeks after harvest, mostly by day. Where the signature alone is ambiguous, the kiln label comes from the SentinelKilnDB imagery-verified site, and the GRAP panel says in its own note that a cell can contain several kilns or unrelated burning — that is why its output is a ranked lead, not a finding.

**Proof:** `5` (NCR brick-kiln belt) → click a gold kiln dot → seasonality bars and night share; compare with a green agri source in Punjab (`3`).

---

### 12. "GRAP — are you accusing brick kilns of breaking closure orders?"

**Answer (Domain/Policy):** No. We overlay 5,318 SentinelKilnDB kiln sites on two winters of VIIRS passes and twelve CAQM Stage-III/IV windows (eight inside our archive, 76 days) and find 510 kiln cells with 800 detections during closures — as **leads for field verification**, ranked, with the order cited per window. GRAP exempts kilns on approved fuels and technology, which a satellite cannot see; a ~1 km cell can hold several kilns and November crop fires; VIIRS sees only the hottest kiln activity. The panel says all of this in its first paragraph.

**Proof:** `[Toolbar]` **GRAP kilns** → read the note at the top; show the **Stage III / IV windows · 12** table with source links.

---

### 13. "Licensing — SentinelKilnDB is CC BY-NC."

**Answer (Domain/Policy):** Correct, and we state it: SentinelKilnDB (IIT Gandhinagar) is CC BY-NC 4.0, so it is used for this prototype only; a commercial product would license it, or swap in a CC-clean kiln inventory, or use our own registry's kiln-signature sources as seeds. Everything else is open: FIRMS (free, attribution), EOG flare catalogue, GIHS on Zenodo, Climate TRACE and GEM (CC BY 4.0), geoBoundaries, Copernicus Sentinel-2. The kiln class is 260 of 3,074 sources; the rest of the system does not depend on it.

**Proof:** `TEAM_SETUP.md` → "Licensing notes"; `docs/ARCHITECTURE.md` → data-sources table.

---

### 14. "Data privacy?"

**Answer (Systems):** There is no personal data anywhere in the system: inputs are 375 m satellite pixels, public facility registries and public administrative boundaries; outputs are source-level coordinates. Triage actions in the alerts workflow record a free-text "by" field and note in a local sqlite file, which a deployment would bind to the agency's own login. Credentials (the FIRMS key, Copernicus login) live in `.env`, are never logged — the feed code masks the key in every error string — and are not in the repository.

**Proof:** open an alert → **Evidence ↗** → the **Triage history** table shows what is stored.

---

### 15. "Can this scale to all of South Asia?"

**Answer (Systems):** The archive build is a bounding-box parameter and a keyless download — the 10-year India registry (5.9 M detections) builds in **12 seconds** on a laptop once downloaded, and the live path already pulls the FIRMS South Asia regional CSVs. What does not scale automatically is labels: EOG flares and GIHS are global, SentinelKilnDB covers South Asia, but Climate TRACE/GEM names and the GRAP windows are country-specific. Storage today is CSV/GeoJSON/sqlite for one process; the next step is PostGIS and vector tiles, which the API boundary already anticipates.

**Proof:** **Model** modal footer — registry span and build metadata; `data/processed/registry_meta.json` shows `elapsed_s: 11.9`.

---

### 16. "How does the anomaly z-score work?"

**Answer (Data/ML):** For each of the **878** industrial sources and each calendar month, the baseline is that source's **own** count in the same month of the other archive years (zero-filled after first activity, at least 3 other years). The z is computed on the square-root scale with a standard-deviation floor of 0.5 — the Poisson floor — so a quiet history cannot turn a handful of extra pixels into an absurd z; a **surge** is z ≥ 2 with at least 5 detections above the mean, and **gone dark** is ≥ 3 consecutive zero months at a source with ≥ 24 months of history whose same-month baseline averages ≥ 3 a month, combined by Stouffer's method. Agricultural sources are excluded on purpose — a changed burning practice is not an industrial anomaly.

**Proof:** `[Toolbar]` **Anomalies** → the method line at the top; click a row → the source's **Anomalies — this source** block with baseline ± sd.

---

### 17. "What is the false-positive rate of your alerts?"

**Answer (Data/ML, honestly):** We do not have a ground-truthed false-positive rate yet — no agency has field-verified our leads, and we will not invent one. What we can show: alerts only fire in historically quiet cells (fewer than 3 detections in ten years); severity 2–3 needs proximity to known industry, at least two satellites, and night-time or FRP above 15 MW; today, in the monsoon, the board shows two severity-1 leads and zero industrial-tier alerts, which is what a conservative detector should show in September. The triage workflow (acknowledge / verified / dismiss, persisted) exists precisely so a pilot produces that rate in its first season.

**Proof:** **Alerts** drawer → status chips; **Archive** tab (30 days) shows how few reach severity 2–3.

---

### 18. "IP and commercialisation under SIH rules?"

**Answer (Q&A anchor):** SIH rules share the IP of a winning idea 50/50 with the problem-statement organisation, and we are comfortable with that: NTRO gets an in-house capability, and the commercial route we describe — state-level monitoring tenders and estate-level compliance dashboards — is built on open data and open-licensed labels, with the one non-commercial dataset already flagged for replacement. The prize is conditional and per-PS; our plan does not depend on it.

**Proof:** none; keep eye contact.

---

### Bonus cards (short)

- **"Why not train on Sentinel-2 imagery?"** — Different project; imagery is 5-day revisit and cloud-limited, the signal here is temporal recurrence at 375 m. Chips are for humans, labelled with acquisition date.
- **"Why 0.01° cells and not DBSCAN?"** — Cells absorb VIIRS pixel jitter across passes and make the live join O(1); adjacent active cells merge by connected components, and regions over 150 cells split into 0.1° blocks so the agricultural belt never percolates into one source.
- **"Why does the demo source read GIHS_20458 and not 'Jharia'?"** — Because we only attach names from public registries with a plant within 2 km; GIHS is an anonymous heat-source catalogue. The Presenter names it Jharia because the coordinates are Dhanbad, Jharkhand — see the jurisdiction line.
- **"Where is OSM?"** — Evaluated and left out of the runtime: 0 of 261 sampled factory footprints carried a name, and the public Overpass API rate-limited us within minutes. Industrial context comes from GIHS/Climate TRACE/EOG/SentinelKilnDB; a Geofabrik extract is the planned offline replacement.
