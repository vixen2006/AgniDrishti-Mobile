"""Build decks/SIH26162_AgniDrishti_Idea.pptx from the official SIH 2026 template."""
import os
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from deck_lib import *  # noqa

ROOT = os.path.dirname(HERE)
DOCS = os.path.join(ROOT, "docs")
OUT = os.path.join(HERE, "SIH26162_AgniDrishti_Idea.pptx")

prs = open_template()
delete_slide(prs, 6)  # "Important instructions"
s1, s2, s3, s4, s5, s6 = list(prs.slides)

# ------------------------------------------------------------------ slide 1: title
fill_title_slide(
    s1,
    ps_id="SIH26162",
    ps_title="AI-Based Detection and Classification of Industrial Fires and Persistent Thermal Sources "
             "Using NASA FIRMS, OSM & Satellite Data",
    theme="Disaster Management",
    category="Software",
    team_id="<to be filled after SPOC nomination>",
    team_name="<registered team name>",
)
add_text(s1, 0.36, 5.72, 7.9, 1.55, [
    para("AgniDrishti — National Thermal Source Intelligence", size=19, bold=True, color=ACCENT, bullet=False, after=3),
    para("Working prototype: 10 years of NASA FIRMS (5,945,275 detections) distilled into a living registry of "
         "3,074 persistent thermal sources — each typed as brick kiln, gas flare, heavy industry or seasonal crop "
         "burning, watched live (near-real-time, ≤3 h) for abnormal events.",
         size=11.5, color=MUTED, bullet=False, after=0),
])
add_picture(s1, os.path.join(DOCS, "agni-3d-nov2019.png"), 8.75, 5.66, w=4.1)

# ------------------------------------------------------------ slide 2: idea / solution
set_team_oval(s2)
set_title(s2, "AgniDrishti — a living registry\nthat tells you WHAT is burning", size=24, x=1.95, w=8.6)
body = get_body(s2)
move(body, 0.35, 1.28, 7.85, 5.6)
B = 11.5
fill(body.text_frame, [
    para("Proposed Solution (Describe your Idea/Solution/Prototype)", size=15, bold=True, color=NAVY, bullet=False,
         after=4),
    lead("Detailed explanation of the proposed solution", before=2),
    para("10 years of NASA FIRMS VIIRS 375 m data (5,945,275 detections, 2015–24) → a living registry of "
         "3,074 persistent thermal sources, rebuilt in 12 s and updated with every live pass", size=B),
    para("Each source carries a temporal fingerprint (months active/yr, night share, FRP, seasonality); a "
         "classifier plus external registries type it: brick kiln / gas flare / heavy industry / seasonal burning",
         size=B),
    para("Live feed (near-real-time, ≤3 h) is matched to the registry: alerts tiered industrial vs other, "
         "confirmed across SNPP, NOAA-20/21 and MODIS, with an open → verified → dismissed lifecycle", size=B),
    para("Every source ships an evidence pack: SHAP reasons, 10-yr history, Sentinel-2 chip; plus weekly "
         "state/district reports and KML export", size=B),
    lead("How it addresses the problem"),
    para("PS: FIRMS “does not distinguish industrial fires, gas flares, agricultural burning, mining, wildfires” "
         "→ every recurring hotspot gets a source TYPE (deliverable i: classification / segregation)", size=B),
    para("GIS overlay of typed sources, live detections and state/district jurisdictions on a 3D map; "
         "KML / GeoJSON export into any GIS (deliverable ii)", size=B),
    para("Abnormal-event alarm for known plants: seasonality-aware surge / gone-dark detection on 878 "
         "industrial sources", size=B),
    lead("Innovation and uniqueness of the solution"),
    para("Source typing from temporal signatures, not imagery — a living, self-updating registry vs FIRMS' "
         "provisional, binary, static thermal-anomaly mask", size=B),
    para("Measured gap we close: FIRMS' own type attribute labels 259 of 260 thermally-active kiln sites as "
         "vegetation fires", size=B),
    para("Every call SHAP-explained; ₹0 data cost, no hardware; runs offline from a morning snapshot", size=B),
])
add_picture(s2, os.path.join(DOCS, "agni-alerts-explain.png"), 8.4, 1.3, w=4.6)
add_text(s2, 8.4, 4.2, 4.6, 0.42, [
    para("Prototype: live alert → source card → SHAP reasons → Sentinel-2 true-colour / SWIR chip → evidence pack",
         size=9, color=MUTED, bullet=False, after=0, line_spacing=1.0),
])
kx, ky, kw, kh, kg = 8.4, 4.7, 2.2, 0.98, 0.2
add_kpi(s2, kx, ky, kw, kh, "3,074", "persistent sources in the registry (10-yr FIRMS)")
add_kpi(s2, kx + kw + kg, ky, kw, kh, "99.0 %", "holdout accuracy · F1 0.973 industrial / 0.994 seasonal")
add_kpi(s2, kx, ky + kh + 0.15, kw, kh, "≤ 3 h", "near-real-time latency over India (measured 1.2–2.9 h)")
add_kpi(s2, kx + kw + kg, ky + kh + 0.15, kw, kh, "4 classes", "kiln 260 · flare 33 · heavy industry 585 · seasonal 2,196")

# ------------------------------------------------------------- slide 3: technical
set_team_oval(s3)
body = get_body(s3)
move(body, 0.35, 1.28, 7.75, 2.25)
T = 11
fill(body.text_frame, [
    lead("Technologies to be used (e.g. programming languages, frameworks, hardware)", before=0),
    kv("Core: ", "Python 3.12 · pandas · scikit-learn HistGradientBoosting · SHAP · FastAPI + SQLite (alert store) · "
       "PostGIS-ready schema", size=T),
    kv("Front end: ", "MapLibre GL — 3D terrain, extruded thermal skyline, 120-month timeline, satellite basemap, "
       "NL query; KML / GeoJSON / PDF export", size=T),
    kv("Imagery & boundaries: ", "Sentinel-2 chips via free Copernicus Data Space · geoBoundaries states/districts · "
       "no hardware, one VM", size=T),
    kv("Data: ", "FIRMS NRT MAP_KEY area API + keyless CSV fallback · 2000–24 archives · MODIS · EOG flares · GEM · "
       "Climate TRACE · GIHS (Zenodo, CC BY) · SentinelKilnDB · ESA WorldCover · OSM extracts", size=T),
])
add_picture(s3, os.path.join(DOCS, "agni-3d-nov2019.png"), 8.3, 1.3, w=4.7)
add_text(s3, 8.3, 3.38, 4.7, 0.3, [
    para("3D thermal skyline, Nov 2019 archive frame (column height = detections that month)", size=8.5,
         color=MUTED, bullet=False, after=0, line_spacing=1.0)])

add_text(s3, 0.35, 3.62, 12.6, 0.32, [
    lead("Methodology and process for implementation (Flow Charts/Images/ working prototype)", before=0, after=0)])
add_flow(s3, [
    "Ingest\nFIRMS NRT + 10-yr archive",
    "0.01° cell\naggregation",
    "Two-tier connected components\ncells → sources",
    "Source features\nmonths/yr · night % · FRP · seasonality",
    "Label join\nGIHS · EOG · GEM · kiln DB",
    "Model + overlays\nclass + SHAP reasons",
    "Live matching\n& alert scoring",
    "Dashboard · KML\nstate reports",
], x=0.35, y=3.98, w=12.6, h=0.98, gap=0.22, size=9.5)

add_picture(s3, os.path.join(DOCS, "agni-chips.png"), 0.35, 5.12, w=4.05)
add_text(s3, 4.6, 5.08, 8.4, 0.3, [
    para("Working prototype — all numbers on this deck are measured on it", size=11.5, bold=True, color=ACCENT,
         bullet=False, after=0)])
kx, ky, kw, kh, kg = 4.6, 5.42, 1.58, 1.4, 0.125
tiles = [
    ("5.9 M → 3,074", "detections → sources; registry rebuilt in 12 s"),
    ("99.0 %", "holdout accuracy on 2,619 labelled sources"),
    ("1.2–2.9 h", "measured NRT latency over India"),
    ("6 s", "API cold start; runs offline from a snapshot"),
    ("120 / 209", "Sentinel-2 chips fetched / facilities named"),
]
for i, (v, l) in enumerate(tiles):
    add_kpi(s3, kx + i * (kw + kg), ky, kw, kh, v, l, value_size=15, label_size=8.5)

# ------------------------------------------------------- slide 4: feasibility
set_team_oval(s4)
body = get_body(s4)
move(body, 0.35, 1.28, 6.3, 1.85)
F = 11
fill(body.text_frame, [
    lead("Analysis of the feasibility of the idea", before=0),
    para("Already built and running on free, public data — no hardware, no paid API, one VM per state", size=F),
    para("5.9 M detections → registry in 12 s; API cold start 6 s; 99.0 % holdout accuracy on 2,619 labelled sources",
         size=F),
    para("Runs offline from a morning snapshot; peak-season replay (8–14 Nov 2024) makes off-season demos honest",
         size=F),
])
add_text(s4, 6.75, 1.28, 6.2, 1.85, [
    lead(" ", before=0, size=13),
    para("Only external dependency is ingest: FIRMS MAP_KEY API with keyless CSV fallback (latency measured 1.2–2.9 h)",
         size=F),
    para("Open-standard outputs (KML, GeoJSON, CSV, PDF reports) drop into existing SPCB / NDMA / district GIS", size=F),
    para("Scale path is routine engineering: PostGIS + scheduled ingest; classifier retrains in minutes", size=F),
])
add_table(s4, 0.35, 3.18, [3.55, 9.05],
          ["Potential challenges and risks", "Strategies for overcoming these challenges"], [
    ["375 m VIIRS pixel cannot pin a specific factory",
     "Source-level (not factory-level) attribution; Sentinel-2 20 m chips per source; mandatory field verification — "
     "detections are leads, not violations (mirrors the CREAMS stubble protocol)"],
    ["Overpass gaps, cloud, missed short fires",
     "Framed as ~4 looks/day, never “continuous”; multi-satellite confirmation (SNPP, NOAA-20/21, MODIS) before "
     "an alert is escalated"],
    ["FIRMS archive type-label bug (fixed May 2025)",
     "Post-fix archive files only; kiln and flare labels come from external registries, never from the FIRMS type flag"],
    ["Kiln vs field-burn thermal signatures overlap",
     "Kilns typed by registry overlay (SentinelKilnDB), not by the model; the model decides only persistent-industrial "
     "vs seasonal (F1 0.973 / 0.994)"],
    ["OSM Overpass API fragility",
     "Offline OSM / Geofabrik extracts pre-loaded; no live Overpass call on the demo path"],
    ["API keys, rate limits, feed outages",
     "Keyless CSV fallback + spare MAP_KEY; last snapshot cached locally so the dashboard never goes blank"],
    ["Licensing: SentinelKilnDB is CC BY-NC",
     "Prototype use only; swap for the ICIMOD kiln layer / own labels before any commercial deployment"],
], size=10.5, header_size=11.5, row_h=0.45)

# ------------------------------------------------------------ slide 5: impact
set_team_oval(s5)
# three-pillar strip
px, py, pw, ph, pg = 0.35, 1.28, 4.1, 0.78, 0.15
add_box(s5, px, py, pw, ph, [
    para("FORESTS — operating", size=10.5, bold=True, color=NAVY, bullet=False, after=1, line_spacing=1.0),
    para("FSI FAST fire alerts: 4.8 lakh subscribers", size=10, color=INK, bullet=False, after=0, line_spacing=1.0)],
    anchor=MSO_ANCHOR.MIDDLE)
add_box(s5, px + pw + pg, py, pw, ph, [
    para("FARMS — operating", size=10.5, bold=True, color=NAVY, bullet=False, after=1, line_spacing=1.0),
    para("CREAMS (ISRO protocol) stubble pipeline feeding EC challans", size=10, color=INK, bullet=False, after=0,
         line_spacing=1.0)], anchor=MSO_ANCHOR.MIDDLE)
add_box(s5, px + 2 * (pw + pg), py, pw, ph, [
    para("INDUSTRY — nobody operates this pillar", size=10.5, bold=True, color=ACCENT, bullet=False, after=1,
         line_spacing=1.0),
    para("AgniDrishti: typed sources + abnormal-event alarms, ≤3 h", size=10, color=INK, bullet=False, after=0,
         line_spacing=1.0)], fill_color=PALE, line_color=ACCENT, anchor=MSO_ANCHOR.MIDDLE)

body = get_body(s5)
move(body, 0.35, 2.2, 6.45, 3.6)
I = 11.5
fill(body.text_frame, [
    lead("Potential impact on the target audience", before=0),
    kv("SPCBs / CPCB / CAQM: ", "verification leads for kilns, illegal burning and GRAP compliance, per district", size=I),
    kv("NDMA / SDMAs / district administration: ", "early alarm on abnormal industrial thermal events", size=I),
    kv("NTRO: ", "strategic watch on critical-infrastructure heat — shutdown / commissioning intelligence", size=I),
    para("73,364 static-source detections a year in India currently go unexplained → each is now typed and tied "
         "to a registry source", size=I, before=3),
    para("NCR GRAP: 510 kiln cells active during CAQM Stage-III/IV windows (800 detections, 12 researched "
         "windows) surfaced as verification leads", size=I),
    para("878 industrial sources under seasonality-aware anomaly watch: 59 gone dark, 2 newly active in 2024", size=I),
])
add_text(s5, 6.95, 2.2, 6.0, 3.6, [
    lead("Benefits of the solution (social, economic, environmental, etc.)", before=0),
    kv("Social: ", "earlier alarm on industrial fires near settlements; every detection is a lead for field teams, "
       "not a violation finding", size=I),
    kv("Environmental: ", "enforcement leads for kilns and illegal burning; anomalies double as shutdown / "
       "commissioning intelligence; agri “gone dark” = changed burning practice", size=I),
    kv("Economic: ", "₹25–40 lakh per state per year vs ₹1–1.5 crore capex for one CAAQMS station; "
       "polluter-pays estate dashboards ₹1–3 lakh per estate; EC funds lawfully usable via tender "
       "(CPCB methodology 15.07.2019, para 1.4.1)", size=I),
    kv("Sustainability: ", "₹0 data cost, open standards, KML / GIS export, SHAP-explained decisions; "
       "stack survives a change of team", size=I),
])

kx, ky, kw, kh, kg = 0.35, 5.62, 2.4, 1.0, 0.15
for i, (v, l) in enumerate([
    ("73,364", "static-source detections / yr in India, now typed"),
    ("510 / 5,318", "NCR kiln cells active in GRAP III/IV windows / kiln sites tracked"),
    ("878", "industrial sources under seasonality-aware anomaly watch"),
    ("₹25–40 lakh", "per state per year vs ₹1–1.5 crore for one CAAQMS station"),
    ("₹0", "data licensing cost — FIRMS, Sentinel-2, open registries"),
]):
    add_kpi(s5, kx + i * (kw + kg), ky, kw, kh, v, l, value_size=15, label_size=8.5)

# -------------------------------------------------------- slide 6: references
set_team_oval(s6)
body = get_body(s6)
move(body, 0.35, 1.28, 12.6, 5.6)
R = 11
def ref(n, text, url, url2=None):
    runs = [(f"{n:>2}. ", dict(font="Consolas", color=MUTED)), (text + " — ", {}),
            (url, dict(font="Consolas", color=NAVY, href="https://" + url if not url.startswith("http") else url))]
    if url2:
        runs += ((" · ", {}), (url2, dict(font="Consolas", color=NAVY, href="https://" + url2)))
    return para(runs, size=R, bullet=False, after=4, line_spacing=1.0)

fill(body.text_frame, [
    lead("Details / Links of the reference and research work", before=0, after=4),
    ref(1, "NASA FIRMS area API and FAQ (latency, MAP_KEY quotas)", "firms.modaps.eosdis.nasa.gov/api/area/",
        "earthdata.nasa.gov/data/tools/firms/faq"),
    ref(2, "NASA FIRMS, “FIRMS releases new features to identify active fires by type” (static thermal anomalies)",
        "earthdata.nasa.gov/news/blog/firms-releases-new-features-identify-active-fires-type"),
    ref(3, "Ma et al. 2024, Global industrial heat sources (GIHS), Scientific Data", "nature.com/articles/s41597-024-03461-3",
        "doi.org/10.5281/zenodo.8308133"),
    ref(4, "Elvidge et al. 2013, VIIRS Nightfire; Elvidge et al. 2016, gas-flaring estimates", "mdpi.com/2072-4292/5/9/4423",
        "mdpi.com/1996-1073/9/1/14"),
    ref(5, "EOG (Colorado School of Mines) global gas-flare catalogue", "eogdata.mines.edu/products/vnf/global_gas_flare.html"),
    ref(6, "Climate TRACE facility-level emissions data", "climatetrace.org/data"),
    ref(7, "Global Energy Monitor steel / coal / cement plant trackers", "globalenergymonitor.org/projects/"),
    ref(8, "SentinelKilnDB (NeurIPS 2025; CC BY-NC — prototype use only)", "huggingface.co/datasets/SustainabilityLabIITGN/SentinelKilnDB"),
    ref(9, "CPCB, Methodology for assessing environmental compensation, 15.07.2019 (para 1.4.1)", "cpcb.gov.in/uploads/report-15.07.2019.pdf"),
    ref(10, "MoEFCC / CAQM stubble-burning EC amendment, Nov 2024 (PIB)", "pib.gov.in/PressReleaseIframePage.aspx?PRID=2071574"),
    ref(11, "Forest Survey of India, Forest Fire Alert System (FAST)", "fsiforestfire.gov.in"),
    ref(12, "Copernicus Data Space Ecosystem — quotas (free Sentinel-2 access)", "documentation.dataspace.copernicus.eu/Quotas.html"),
    ref(13, "geoBoundaries (state / district polygons); ESA WorldCover 10 m", "geoboundaries.org", "esa-worldcover.org"),
    ref(14, "Smart India Hackathon 2026, problem statement SIH26162 (NTRO)", "sih.gov.in"),
    para("Prototype: open-source stack (Python, FastAPI, scikit-learn, MapLibre); repository shared on request. "
         "All figures on this deck are measured on the running prototype (2015–2024 archive, Sept 2026 live feed).",
         size=9.5, color=ACCENT, bold=True, bullet=False, before=6, after=0),
])

prs.save(OUT)
print("saved", OUT, "slides:", len(prs.slides))
