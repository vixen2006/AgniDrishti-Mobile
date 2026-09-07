# AgniDrishti — Demo-Day Runbook

Owner: **Systems** (S). Backup: **Driver** (D). Everything here was exercised in this repo; commands are PowerShell from the project root (`C:\Users\Venugopal\agnidrishti` on the build laptop; adjust the path on the demo laptop).

> The build laptop runs a **production uvicorn on port 8000 — never use it for rehearsal and never kill it**. The demo laptop runs its own instance (same port is fine on a different machine).

---

## 1. Setup checklist (day before)

**Laptop**
- [ ] Windows 11, ≥16 GB RAM, discrete or recent integrated GPU (3D terrain + skyline measured at 118 fps after the perf fix; check on *this* machine).
- [ ] Python 3.12 with `pip install -r requirements.txt` done (pandas, numpy, scikit-learn, fastapi, uvicorn, openpyxl, pyshp, shap, shapely).
- [ ] Repo + `data/processed/` bundle copied (registry, `sources_classified.csv`, `model.pkl`, `metrics.json`, `explanations.json`, `anomalies.json`, `grap_kilns.json`, `replay.geojson`, `chips/`, `boundaries/`, `alerts.db`). `data/raw/` is not needed for the demo except `data/raw/live/` (last per-satellite CSV cache — keep it).
- [ ] `.env` present with `FIRMS_MAP_KEY=` (primary) and a spare key on a second line commented out, ready to swap. `CDSE_USERNAME` / `CDSE_PASSWORD` are **not** needed live — chips are pre-fetched (60 sources, 120 PNGs).
- [ ] Power plan: High performance; lid-close action: do nothing; sleep: never; screen: never.
- [ ] Windows notifications: **Focus assist / Do not disturb on**. Close Teams/Outlook/WhatsApp Desktop. Disable Windows Update active hours restart.
- [ ] Browser: Chrome or Edge, a **dedicated profile** with no extensions, dark theme off (the app has its own toggle ◐; decide light or dark once and keep it).
- [ ] Bookmarks bar hidden; `http://127.0.0.1:8000/` as the home page. Fullscreen with `F11`.
- [ ] Fonts cached: the page pulls **Archivo**, **IBM Plex Sans**, **IBM Plex Mono** from Google Fonts and **MapLibre GL 4.7.1** from unpkg. Load the page once *with* network so the browser cache holds them; fallbacks are system-ui / monospace, so text never breaks, but the wordmark changes.
- [ ] Projector adapter tested (HDMI + USB-C); a spare cable in the bag.

**Content**
- [ ] `docs/PITCH_KIT.md` printed for P and Q; `docs/JUDGE_QA.md` printed for Q.
- [ ] Screenshots in `docs/*.png` copied to the desktop as a last-resort slideshow (see §7).
- [ ] Phone hotspot charged and tested as network fallback.

---

## 2. Morning-of steps (T-90 min)

```powershell
# 1. start the server (demo laptop)
python -m uvicorn server.app:app --port 8000
# startup prints "[timeline] N sources, ~X MB" — wait for "Application startup complete"

# 2. fetch the latest 24 h pass (needs network; ~10-60 s). Either:
python -m pipeline.live
#    ...or click the header "Refresh" button once the page is up (it runs the same thing)

# 3. verify counts (read-only)
curl.exe http://127.0.0.1:8000/api/stats
curl.exe "http://127.0.0.1:8000/api/alerts2?tier=all"
Get-Content data\processed\live_meta.json
```

Check in `live_meta.json`:
- `fetched_at` is today (UTC) — this is what the **Updated** chip shows.
- `feeds` say `map_key_api` for noaa20/noaa21/snpp/modis. If any say `keyless_csv` the key is rate-limited or wrong → swap to the spare key in `.env` and re-run. If any say `cached (...)` that satellite's feed is down; the others carry the demo.
- `n_detections`, `n_alerts` — write them on the printed script so P says today's numbers.

Then, in the browser:
- [ ] Load `http://127.0.0.1:8000/`; header shows **Sources 3,074**, **Live 24 h** = `n_detections`, **Alerts** = `n_alerts`, **Updated HH:MM IST** = today. Second row reads **Anomalies · ▶ Demo · Ask · ? · States · Reports · GRAP kilns** once data has loaded (the last three appear only after `/api/sources` returns — if they are missing, the API is not up).
- [ ] If the onboarding tour pops up, click through it once (it sets `agni_tour_done` in localStorage and will not return).
- [ ] **Take the snapshot**: copy `data/processed/live.geojson`, `alerts.json`, `live_meta.json` and `data/raw/live/*.csv` to `snapshot_YYYYMMDD/` on the desktop. If a later refresh returns garbage, copy them back and restart the server.
- [ ] **Pre-warm the tile cache** by running the full 90-second click path once *with* network: national view, `2` (Jharia zoom 10), **View on satellite**, `3` (Punjab), 3D + Timeline, `5`, `4`, `6`. This fills the browser cache with the exact zoom levels the script uses (OpenFreeMap positron/dark, Esri World Imagery, AWS Terrarium terrain).
- [ ] **Test offline mode**: turn wifi off, hard-reload (`Ctrl+Shift+R` will *bypass* the cache — use plain `F5`), run the script again. Expected: everything works; the basemap shows cached tiles at rehearsed zooms and grey elsewhere. Turn wifi back on.
- [ ] Press `?` and read the shortcut list once; press `D`, let the guided demo run to the end, confirm it restores the view.
- [ ] Open one **Evidence pack ↗** and one **Weekly report ↗** in new tabs and leave them open behind the main tab (instant proof if asked).

---

## 3. Ports, processes, restart

| What | Where |
|---|---|
| Dashboard + API | `http://127.0.0.1:8000/` (uvicorn, `server.app:app`) |
| Static offline mode | `http://127.0.0.1:8000/index.html?mock=1` (forces bundled mock payloads — a *sample*, smaller than the real registry; use only if the API process itself is dead and cannot be restarted) |
| Live refresh | header **Refresh** → `POST /api/refresh` → runs `python -m pipeline.live` (timeout 300 s) and reloads; hourly auto-poll in the background |
| Alerts triage store | `data/processed/alerts.db` (sqlite; `alerts` + `history` tables) |

**Restart in under 30 s**
```powershell
# in the server terminal: Ctrl+C, then
python -m uvicorn server.app:app --port 8000
# port still busy?
Get-NetTCPConnection -LocalPort 8000 | Select-Object OwningProcess
Stop-Process -Id <pid> -Force        # only on the DEMO laptop
```
Startup loads the registry, timeline, insights, live, replay, metrics, then feature routers (alerts2 sqlite sync, jurisdictions, explanations, evidence); it prints one line per stage. The browser tab just needs `F5` afterwards.

---

## 4. What to do if …

| Situation | Symptom | Action | What P says |
|---|---|---|---|
| **FIRMS down / key rate-limited** | `pipeline.live` logs `keyless_csv` or `cached (...)`; **Refresh** toast says the fetch failed | Nothing to fix live: the server keeps the last snapshot; the **Snapshot — live feed last fetched …** banner appears if it is > 3 h old. If time allows, swap the spare `FIRMS_MAP_KEY` in `.env` and click **Refresh** once. | "NASA's feed is behind this morning, so you are seeing the pass fetched at HH:MM — the banner says so." |
| **Basemap tiles down** | Grey map, dots still drawn | Toggle **Satellite** (Esri tiles are a different host) or back to **Map**; stay on rehearsed zooms (cached). Switch to the phone hotspot at the next pause. | "The street map is a third-party tile; the data layer is ours and local." |
| **MapLibre script fails to load** (offline + cache cold) | Toast "Basemap library unavailable (offline?) — panels still work." | Connect hotspot, `F5`. Meanwhile the panels, Model modal, Insights, Alerts, GRAP all work without the map. | Move to Scene 7 (Model) and E1 (Alerts) while S reconnects. |
| **Projector at 1280×720** | Header/toolbar crowd or wrap; panels overlap | Browser zoom **90%** (`Ctrl+-` once) and `F11`. Check before the round: header chips + six header buttons on one row, toolbar row below it, legend fully visible. | — |
| **Browser crash / tab freeze** | — | `Alt+F4`, reopen the browser (home page is the app), `F11`, press `1`. < 30 s. If mid-script, press `D` for the guided demo and let P talk over it. | "One second — the server never went down, only the window." |
| **Server process dies** | API errors, toast "API offline — snapshot reloaded from mock data" | Restart per §3 (< 30 s), `F5`. If it will not start (e.g. corrupted live files), copy the morning snapshot back into `data/processed/` and start again. | Same line as above. |
| **A judge grabs the mouse** | — | Let them. D stands by with keys: `1`–`6` bookmarks (national, Jharia, Punjab, Jamnagar, NCR kilns, Odisha), `Esc` closes the top-most panel/modal, `T`/`⇧3` toggles, `?` help. When they hand it back, `Esc` twice and `1`. | Q: "Click anything — every dot has its record." |
| **Judge asks for a place we did not rehearse** | — | `[Toolbar]` **Ask** → type the state or region (`show kilns in Punjab`, `jamnagar`, `ncr`, `bombay high`, `jharia`) or use **Search sources…** for a named plant (e.g. `Tata`, `Bokaro`, `NMDC`). | — |
| **3D is slow on the venue GPU** | Choppy flyover | `⇧3` off; run the Timeline flat. | — |
| **No alerts today** | Drawer empty | Open the **Archive** tab (last 30 days) or explain the monsoon honestly; the alerts scene is in the extended demo only. | "In September a conservative detector shows two severity-1 leads; in December this board fills." |
| **Replay missing** | `/api/replay` 404 | `python -m pipeline.replay` (needs `data/raw/firms/viirs-snpp_2024_India.csv`) — else skip Scene 4 and use Timeline at 2024-11. | — |

**Never do live on stage:** query Overpass/OSM, fetch Sentinel-2 chips (CDSE), rebuild the registry, edit `.env` in front of the audience, or run `pipeline.train`.

---

## 5. Keyboard sheet (tape to the laptop)

`?` help · `D` guided demo (`Space` pause, `←`/`→` scenes, `Esc` stop + restore) · `A` Ask · `T` Timeline · `⇧3` 3D · `1` national · `2` Jharia · `3` Punjab · `4` Jamnagar · `5` NCR kilns · `6` Odisha · `Esc` close top panel. Timeline slider indices: `2019-06` = 53, `2019-11` = 58, `2024-11` = 118.

---

## 6. Rehearsal schedule for the 36-hour finale window

Mapped onto the playbook's build plan (§12). The product is built; the 36 hours are for integration on venue hardware, jury-feedback loops and rehearsal — not features.

| Block | Playbook intent | What we actually do |
|---|---|---|
| **H 0–4** | Deploy on venue hardware; morning snapshot; smoke-test the demo path twice; assign a jury scribe | §1 + §2 of this runbook on the demo laptop; projector check at 1280×720; two full 90-s runs with the clock; Q becomes jury scribe |
| **H 4–12** | Harden the live loop (hourly poll, spare key, cache) | Confirm the hourly auto-poll ran (`Updated` chip advances); swap-test the spare key once; snapshot after each successful refresh; first **round-1 pitch** rehearsal with all six roles, then a Q&A drill from `JUDGE_QA.md` cards 1–9 |
| **H 12–20** | Classification showcase + December split view + KML | Rehearse Scenes 2–5 until D's click path is silent; export `/api/export/sources.kml` and open it in a GIS/Google Earth on a second laptop as a spare proof; Q&A cards 10–18 |
| **H 20–28** | Metrics in the UI; anomaly replay scene; script against the clock | 3-minute extended demo (E1–E4) rehearsed; incorporate round-1 jury feedback visibly (a note in the scribe's log becomes a sentence in the next pitch); offline dress rehearsal with wifi off |
| **H 28–36** | Freeze; polish; two dress rehearsals incl. no-network; sleep in shifts | **Feature freeze.** Two full dress rehearsals (one online, one offline). Sleep rota: 2 members awake at all times, laptop never unattended, server never stopped. |

Per-round checklist (5 minutes before): fresh snapshot copied · `1` pressed · legend on **Live 24 h** · all classes ticked · no panels open · phone on silent · timer visible to P.

---

## 7. Last-resort slideshow

If the laptop itself dies, present from the screenshots on any machine, in this order: `docs/agni-light.png` (or `agni-dark.png`) → `agni-satellite.png` → `agni-chips.png` → `agni-replay.png` → `agni-3d-jun2019.png` → `agni-3d-nov2019.png` → `agni-3d-flyover.png` → `agni-timeline.png` → `agni-alerts-explain.png` → `agni-grap.png` → `agni-model.png` → `agni-demo.png`. The 90-s script maps onto them one-to-one; say "this is a screenshot of the running system from <date>".
