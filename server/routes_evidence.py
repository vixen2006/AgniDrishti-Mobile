"""EVIDENCE PACK: print-ready HTML dossiers for a source or an alert.

  GET /api/evidence/source/{id}
  GET /api/evidence/alert/{key}

Self-contained pages (inline CSS, no JavaScript): identity block, a static 3x3
Esri World Imagery tile grid at zoom 13 with a CSS crosshair on the exact
coordinate, Sentinel-2 chips when present, the temporal signature (12
seasonality bars + 120-month sparkline as inline SVG), key numbers, the
classifier's plain-English reasons (read from data/processed/explanations.json
via shared state, not over HTTP), activity anomalies, and for alerts the
detection table and nearest registry sources.  Every page carries the honesty
banner: a satellite-derived lead that requires field verification.
"""
import html
import json
import math
import time

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

from server.core import _state, PROCESSED
from server.security import valid_alert_key

router = APIRouter()

ESRI_TILE = ("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/"
             "MapServer/tile/{z}/{y}/{x}")
ESRI_ATTRIB = "Imagery © Esri, Maxar, Earthstar Geographics"
IMAGERY_ZOOM = 13
CLASS_LABELS = {"flare": "Gas flare", "heavy_industry": "Heavy industry", "kiln": "Brick kiln",
                "agri_seasonal": "Agricultural / seasonal", "unclassified": "Unclassified",
                "new": "Unregistered"}
CLASS_COLORS = {"flare": "#E8703A", "heavy_industry": "#C74634", "kiln": "#B8860B",
                "agri_seasonal": "#5B8C3E", "unclassified": "#8A8F98"}
MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"]
TIMELINE_START = 2015
TIMELINE_N = 120
DISCLAIMER = ("Satellite thermal detections are leads for field verification, not findings "
              "of violation. Attribution is at source level (a ~1 km cell cluster), not at "
              "facility or operator level. Live data is near-real-time (<= 3 h latency).")

CSS = """
@page { size: A4 portrait; margin: 14mm; }
* { box-sizing: border-box; }
body { margin: 0; background: #fff; color: #20242C; font-family: "IBM Plex Sans", "Segoe UI", Arial, sans-serif; font-size: 12.5px; line-height: 1.45; }
.page { max-width: 186mm; margin: 0 auto; padding: 8mm 4mm 10mm; }
header { border-bottom: 2px solid #20242C; padding-bottom: 4mm; margin-bottom: 5mm; }
.brand { font-family: Archivo, "Segoe UI", Arial, sans-serif; font-weight: 700; letter-spacing: .02em; font-size: 13px; text-transform: uppercase; color: #C2501B; }
h1 { font-family: Archivo, "Segoe UI", Arial, sans-serif; font-size: 24px; margin: 2mm 0 1mm; line-height: 1.15; }
h2 { font-family: Archivo, "Segoe UI", Arial, sans-serif; font-size: 14px; margin: 0 0 2.5mm; padding-bottom: 1mm; border-bottom: 1px solid #ddd; letter-spacing: .01em; }
.meta { color: #5c6068; font-size: 11.5px; font-family: "IBM Plex Mono", Consolas, monospace; }
.banner { margin-top: 3mm; padding: 2.5mm 3.5mm; border: 1px solid #C2501B; background: #FDF1EA; color: #7a2f0c; font-size: 11.5px; }
.section { break-inside: avoid; page-break-inside: avoid; margin: 0 0 6mm; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5mm; }
.kv { display: grid; grid-template-columns: 34% 66%; row-gap: 2px; column-gap: 8px; font-size: 12px; }
.kv dt { color: #5c6068; margin: 0; }
.kv dd { margin: 0; font-variant-numeric: tabular-nums; }
.pill { display: inline-block; padding: 1px 8px; border-radius: 10px; color: #fff; font-size: 11px; font-weight: 600; letter-spacing: .02em; }
.kpi { display: grid; grid-template-columns: repeat(4, 1fr); gap: 3mm; }
.kpi div { border: 1px solid #ddd; padding: 2mm 3mm; background: #FAF7F2; }
.kpi b { display: block; font-family: Archivo, "Segoe UI", Arial, sans-serif; font-size: 18px; font-variant-numeric: tabular-nums; }
.kpi span { font-size: 11px; color: #5c6068; }
.tiles { position: relative; width: 100%; max-width: 150mm; margin: 0 auto; display: grid; grid-template-columns: repeat(3, 1fr); gap: 0; border: 1px solid #20242C; background: #e9e6df; }
.tiles img { display: block; width: 100%; height: auto; }
.cross { position: absolute; width: 30px; height: 30px; margin: -15px 0 0 -15px; border: 2px solid #E8703A; border-radius: 50%; box-shadow: 0 0 0 2px rgba(255,255,255,.85), inset 0 0 0 2px rgba(255,255,255,.85); }
.cross::before, .cross::after { content: ""; position: absolute; background: #E8703A; box-shadow: 0 0 0 1px rgba(255,255,255,.8); }
.cross::before { left: 50%; top: -12px; width: 2px; height: 54px; margin-left: -1px; }
.cross::after { top: 50%; left: -12px; height: 2px; width: 54px; margin-top: -1px; }
.attrib { font-size: 10px; color: #6b7078; margin-top: 1.5mm; display: flex; justify-content: space-between; font-family: "IBM Plex Mono", Consolas, monospace; }
.chips { display: grid; grid-template-columns: 1fr 1fr; gap: 4mm; }
.chips figure { margin: 0; border: 1px solid #ddd; padding: 2mm; background: #FAF7F2; }
.chips img { width: 100%; height: auto; display: block; }
.chips figcaption { font-size: 11px; color: #5c6068; margin-top: 1mm; }
table { border-collapse: collapse; width: 100%; font-size: 11.5px; font-variant-numeric: tabular-nums; }
th, td { border-bottom: 1px solid #e2e2e2; padding: 3px 6px; text-align: left; vertical-align: top; }
th { font-weight: 600; color: #5c6068; font-size: 11px; text-transform: uppercase; letter-spacing: .03em; }
td.num, th.num { text-align: right; }
ul.reasons { margin: 0; padding-left: 18px; }
ul.reasons li { margin-bottom: 1mm; }
.note { font-size: 11px; color: #5c6068; }
svg text { font-family: "IBM Plex Mono", Consolas, monospace; }
footer { margin-top: 8mm; padding-top: 3mm; border-top: 1px solid #20242C; font-size: 10.5px; color: #4b4f57; }
footer p { margin: 0 0 1.5mm; }
@media print { .page { padding: 0; } a { color: inherit; text-decoration: none; } }
"""


# ------------------------------------------------------------------ utils ---
def e(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _fmt(v, nd=1, dash="—"):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return dash
    if isinstance(v, (int, np.integer)) or nd == 0:
        return f"{int(round(v)):,}"
    return f"{float(v):,.{nd}f}"


def _pct(v):
    return "—" if v is None else f"{100 * float(v):.0f}%"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _pill(cls: str) -> str:
    return (f'<span class="pill" style="background:{CLASS_COLORS.get(cls, "#8A8F98")}">'
            f'{e(CLASS_LABELS.get(cls, cls))}</span>')


def _tile_xy(lat: float, lon: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    x = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    y = (1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n
    return x, y


def tile_grid(lat: float, lon: float, zoom: int = IMAGERY_ZOOM) -> str:
    xf, yf = _tile_xy(lat, lon, zoom)
    xc, yc = int(xf), int(yf)
    imgs = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            url = ESRI_TILE.format(z=zoom, x=xc + dx, y=yc + dy)
            imgs.append(f'<img src="{url}" width="256" height="256" alt="" loading="eager">')
    px = (xf - (xc - 1)) / 3.0 * 100.0
    py = (yf - (yc - 1)) / 3.0 * 100.0
    span_km = 3 * 40075.0 * math.cos(math.radians(lat)) / (2 ** zoom)
    return (f'<div class="tiles">{"".join(imgs)}'
            f'<div class="cross" style="left:{px:.2f}%;top:{py:.2f}%"></div></div>'
            f'<div class="attrib"><span>{e(ESRI_ATTRIB)} · zoom {zoom}</span>'
            f'<span>grid ≈ {span_km:.1f} km across · centre {lat:.4f}, {lon:.4f}</span></div>')


def seasonality_svg(vals: list | None) -> str:
    if not vals or len(vals) != 12:
        return '<p class="note">No seasonality profile.</p>'
    w, h, pad = 300, 90, 16
    bw = (w - 2 * pad) / 12
    mx = max(max(vals), 1e-9)
    bars = []
    for i, v in enumerate(vals):
        bh = (h - 2 * pad) * (float(v) / mx)
        x = pad + i * bw + 2
        y = h - pad - bh
        bars.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw - 4:.1f}" height="{bh:.1f}" '
                    f'fill="#C2501B" opacity="0.85"/>'
                    f'<text x="{x + (bw - 4) / 2:.1f}" y="{h - 3}" font-size="9" '
                    f'text-anchor="middle" fill="#5c6068">{MONTHS[i]}</text>')
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" style="max-width:{w}px;display:block" '
            f'role="img" aria-label="share of detections by calendar month">'
            f'<line x1="{pad}" y1="{h - pad}" x2="{w - pad}" y2="{h - pad}" stroke="#20242C" '
            f'stroke-width="1"/>{"".join(bars)}'
            f'<text x="{pad}" y="10" font-size="9" fill="#5c6068">peak month {_pct(mx)} of detections</text></svg>')


def sparkline_svg(monthly: list | None) -> str:
    series = [0] * TIMELINE_N
    for m in monthly or []:
        ym = m["ym"]
        idx = (int(ym[:4]) - TIMELINE_START) * 12 + int(ym[5:7]) - 1
        if 0 <= idx < TIMELINE_N:
            series[idx] += int(m["n"])
    w, h, pad = 560, 90, 18
    mx = max(max(series), 1)
    step = (w - 2 * pad) / (TIMELINE_N - 1)
    pts = " ".join(f"{pad + i * step:.1f},{h - pad - (h - 2 * pad) * v / mx:.1f}"
                   for i, v in enumerate(series))
    ticks = "".join(
        f'<line x1="{pad + i * step:.1f}" y1="{h - pad}" x2="{pad + i * step:.1f}" y2="{h - pad + 4}" stroke="#5c6068"/>'
        f'<text x="{pad + i * step:.1f}" y="{h - 4}" font-size="9" text-anchor="middle" fill="#5c6068">{TIMELINE_START + i // 12}</text>'
        for i in range(0, TIMELINE_N, 12))
    area = f"{pad},{h - pad} {pts} {pad + (TIMELINE_N - 1) * step:.1f},{h - pad}"
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block" role="img" '
            f'aria-label="monthly detections 2015-2024">'
            f'<polygon points="{area}" fill="#C2501B" opacity="0.12"/>'
            f'<polyline points="{pts}" fill="none" stroke="#C2501B" stroke-width="1.4"/>'
            f'<line x1="{pad}" y1="{h - pad}" x2="{w - pad}" y2="{h - pad}" stroke="#20242C"/>'
            f'{ticks}<text x="{pad}" y="11" font-size="9" fill="#5c6068">monthly detections · peak {mx:,}/month</text></svg>')


def _chips(sid: int) -> tuple[dict | None, str]:
    meta_path = PROCESSED / "chips" / "chips_meta.json"
    if not meta_path.exists():
        return None, ""
    try:
        entry = json.loads(meta_path.read_text()).get(str(sid))
    except ValueError:
        entry = None
    if not entry:
        return None, ""
    figs = []
    for k, label in (("tc", "Sentinel-2 true colour (B4/B3/B2)"),
                     ("swir", "Sentinel-2 SWIR composite (B12/B11/B8A) — hot surfaces glow")):
        if entry.get(k):
            figs.append(f'<figure><img src="/chips/{e(entry[k])}" alt="{e(label)}">'
                        f'<figcaption>{e(label)} · acquired {e(entry.get("acquired") or "n/a")}'
                        f'</figcaption></figure>')
    return entry, f'<div class="chips">{"".join(figs)}</div>'


def _explanation(sid: int) -> dict | None:
    ex = _state.get("explanations")
    if ex is None:
        p = PROCESSED / "explanations.json"
        if p.exists():
            try:
                ex = json.loads(p.read_text())
            except ValueError:
                ex = None
    if not ex:
        return None
    srcs = ex.get("sources") if isinstance(ex, dict) else None
    if isinstance(srcs, dict):
        return srcs.get(str(sid)) or srcs.get(sid)
    if isinstance(ex, dict):
        return ex.get(str(sid))
    return None


def _anomaly_rows(sid: int, limit: int = 8) -> str:
    items = (_state.get("anomalies_by_sid") or {}).get(sid) or []
    items = sorted([i for i in items if abs(i["z"]) >= 2.5], key=lambda i: -abs(i["z"]))[:limit]
    if not items:
        return '<p class="note">No month deviates from this source\'s own seasonal baseline by |z| ≥ 2.5 (2015-2024).</p>'
    rows = "".join(
        f'<tr><td>{e(i["month"])}</td><td>{e(i["kind"])}'
        f'{" · " + str(i["months_dark"]) + " months" if i.get("months_dark") else ""}</td>'
        f'<td class="num">{i["n"]:,}</td><td class="num">{_fmt(i["baseline_mean"])} ± {_fmt(i["baseline_std"])}</td>'
        f'<td class="num">{i["z"]:+.1f}</td></tr>' for i in items)
    method = (_state.get("anomalies") or {}).get("method", "")
    return (f'<table><thead><tr><th>Month</th><th>Kind</th><th class="num">Detections</th>'
            f'<th class="num">Own same-month baseline</th><th class="num">z</th></tr></thead>'
            f'<tbody>{rows}</tbody></table><p class="note">Method: {e(method)}</p>')


def _live_rows_for_source(sid: int) -> list[dict]:
    live = _state.get("live_geojson") or {}
    out = []
    for f in live.get("features", []):
        p = f.get("properties") or {}
        if p.get("source_id") == sid:
            out.append({**p, "lat": f["geometry"]["coordinates"][1],
                        "lon": f["geometry"]["coordinates"][0]})
    out.sort(key=lambda d: d.get("acq_datetime") or "", reverse=True)
    return out


def _detection_table(dets: list[dict], cap: int = 40) -> str:
    if not dets:
        return '<p class="note">No detections in the current window.</p>'
    rows = "".join(
        f'<tr><td>{e(d.get("acq_datetime"))}</td><td>{e(d.get("platform") or d.get("satellite"))}</td>'
        f'<td class="num">{_fmt(d.get("frp"))}</td><td>{"night" if d.get("daynight") == "N" else "day"}</td>'
        f'<td class="num">{float(d["lat"]):.4f}, {float(d["lon"]):.4f}</td></tr>'
        for d in dets[:cap])
    more = f'<p class="note">{len(dets) - cap} more detections not listed.</p>' if len(dets) > cap else ""
    return (f'<table><thead><tr><th>Acquired (UTC)</th><th>Satellite</th><th class="num">FRP MW</th>'
            f'<th>Day/night</th><th class="num">Lat, lon</th></tr></thead><tbody>{rows}</tbody></table>{more}')


def _nearest_sources(lat: float, lon: float, k: int = 5) -> list[tuple[float, dict]]:
    coords = _state.get("coords") or {}
    props = _state.get("sources_props") or {}
    if not coords:
        return []
    ids = np.fromiter(coords.keys(), dtype=np.int64)
    arr = np.array([coords[i] for i in ids], dtype=float)  # lon, lat
    lat1, lon1 = math.radians(lat), math.radians(lon)
    lat2, lon2 = np.radians(arr[:, 1]), np.radians(arr[:, 0])
    a = np.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    km = 2 * 6371.0 * np.arcsin(np.sqrt(a))
    order = np.argsort(km)[:k]
    return [(float(km[i]), props[int(ids[i])]) for i in order]


def _page(title: str, subtitle: str, body: str, kind: str) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} — AgniDrishti evidence pack</title><style>{CSS}</style></head>
<body><div class="page">
<header><div class="brand">AgniDrishti · Evidence pack · {e(kind)}</div>
<h1>{e(title)}</h1>
<div class="meta">{e(subtitle)} · generated {e(_now())}</div>
<div class="banner"><b>Satellite-derived lead — requires field verification.</b> {e(DISCLAIMER)}</div>
</header>
{body}
<footer>
<p><b>Data sources.</b> NASA FIRMS VIIRS 375 m active-fire archive (Suomi-NPP 2015-2024) and NRT feeds (NOAA-20, NOAA-21, Suomi-NPP, MODIS C6.1); labels from EOG VIIRS Nightfire flares, Global Energy Monitor, Climate TRACE, GIHS v3, SentinelKilnDB; boundaries geoBoundaries (ODbL); imagery {e(ESRI_ATTRIB)}; Sentinel-2 L2A chips via Copernicus Data Space.</p>
<p><b>Method.</b> Detections are aggregated on a 0.01° grid; cells with ≥ 15 detections over 10 years form registry sources, classified by a gradient-boosting model on temporal signature (months/yr, night fraction, FRP, seasonality) with registry labels overriding where available. Live detections are matched to sources by cell adjacency; detections in historically quiet cells inside India are clustered into alerts, tiered by proximity (≤ 10 km) to flare / heavy-industry / kiln sources and scored on multi-satellite confirmation, night activity, FRP and cluster size. Anomalies compare each source with its own same-calendar-month history.</p>
<p>{e(DISCLAIMER)}</p>
</footer></div></body></html>"""


# --------------------------------------------------------------- source ---
@router.get("/api/evidence/source/{sid}", response_class=HTMLResponse)
def evidence_source(sid: int):
    props = (_state.get("sources_props") or {}).get(sid)
    if props is None:
        raise HTTPException(404, "unknown source")
    lon, lat = _state["coords"][sid]
    monthly = (_state.get("monthly") or {}).get(sid, [])
    name = props.get("name") or f"Source #{sid}"
    chips_entry, chips_html = _chips(sid)
    ex = _explanation(sid)
    live = _live_rows_for_source(sid)
    where = ", ".join(x for x in (props.get("district"), props.get("state")) if x) or "India"

    identity = f"""
<div class="section grid2">
 <div><h2>Identity</h2><dl class="kv">
  <dt>Name</dt><dd>{e(name)}</dd>
  <dt>Registry id</dt><dd>#{sid}</dd>
  <dt>Class</dt><dd>{_pill(props["cls"])} <span class="note">confidence {props["confidence"]:.2f}</span></dd>
  <dt>Label source</dt><dd>{e(props.get("label_source") or "model prediction (no registry label)")}</dd>
  <dt>Subtype</dt><dd>{e(props.get("subtype") or "—")}</dd>
  <dt>State / district</dt><dd>{e(props.get("state") or "—")} / {e(props.get("district") or "—")}</dd>
  <dt>Coordinates</dt><dd>{lat:.5f}, {lon:.5f} (WGS84)</dd>
  <dt>Footprint</dt><dd>{props.get("area_cells", 1)} × 0.01° cells{" · region block" if props.get("area_cells", 1) > 60 else ""}</dd>
 </dl></div>
 <div><h2>Key numbers (2015-2024 archive)</h2><div class="kpi">
  <div><b>{props["n"]:,}</b><span>VIIRS detections</span></div>
  <div><b>{props["years_active"]}</b><span>years active</span></div>
  <div><b>{props["months_per_year"]:.1f}</b><span>months / year</span></div>
  <div><b>{_pct(props["night_frac"])}</b><span>night share</span></div>
  <div><b>{_fmt(props["frp_mean"])}</b><span>mean FRP MW</span></div>
  <div><b>{_fmt(props["frp_max"])}</b><span>max FRP MW</span></div>
  <div><b>{e(props["first_seen"])}</b><span>first seen</span></div>
  <div><b>{e(props["last_seen"])}</b><span>last seen</span></div>
 </div>
 {"<p class='note'>MODIS 1 km confirmation: " + str(props.get("modis_n")) + " detections; " + _pct(props.get("modis_confirm_frac")) + " of active months also seen by MODIS.</p>" if props.get("modis_confirm_frac") is not None else ""}
 </div>
</div>"""

    imagery = f'<div class="section"><h2>Location — satellite imagery</h2>{tile_grid(lat, lon)}</div>'
    chips_sec = (f'<div class="section"><h2>Sentinel-2 chips</h2>{chips_html}</div>'
                 if chips_html else
                 '<div class="section"><h2>Sentinel-2 chips</h2><p class="note">No Sentinel-2 chip cached for this source (chips are fetched on demand by pipeline.chips).</p></div>')

    temporal = f"""
<div class="section"><h2>Temporal signature</h2>
 <div class="grid2">
  <div><p class="note" style="margin:0 0 1mm">Share of detections by calendar month</p>{seasonality_svg(props.get("seasonality"))}</div>
  <div><p class="note" style="margin:0 0 1mm">Type-2 (static land source) flag share: {_pct(props.get("type2_frac")) if props.get("type2_frac") is not None else "n/a"} · seasonality top-2 months share: {_pct(sum(sorted(props.get("seasonality") or [0], reverse=True)[:2]))}</p>
  <p class="note">A year-round, night-heavy signature is characteristic of industrial combustion; a 1-3 month daytime peak is characteristic of crop-residue burning.</p></div>
 </div>
 <div style="margin-top:3mm">{sparkline_svg(monthly)}</div>
</div>"""

    if ex and ex.get("top_reasons"):
        reasons = "".join(f"<li>{e(r)}</li>" for r in ex["top_reasons"])
        proba = ex.get("proba") or {}
        why = f"""
<div class="section"><h2>Why the model calls this {e(CLASS_LABELS.get(props["cls"], props["cls"]).lower())}</h2>
 <ul class="reasons">{reasons}</ul>
 <p class="note">Model: {e(ex.get("method") or "")} · predicted {e(ex.get("predicted") or "")}
 (P industrial {_pct(proba.get("persistent_industrial")) if proba else "n/a"}, P seasonal {_pct(proba.get("seasonal_combustion")) if proba else "n/a"})
 {"· served class comes from an external registry label, not the model" if ex.get("label_override") else ""}</p>
</div>"""
    else:
        why = ('<div class="section"><h2>Why the model calls this what it does</h2>'
               '<p class="note">Per-source explanation not available (run python -m pipeline.explain).</p></div>')

    anomalies = f'<div class="section"><h2>Activity anomalies vs own seasonal baseline</h2>{_anomaly_rows(sid)}</div>'

    live_sec = f"""
<div class="section"><h2>Live detections matched to this source (last 24 h)</h2>
 <p class="note">{len(live)} detection{"s" if len(live) != 1 else ""} within one cell of the source footprint · feed fetched {e((_state.get("live_meta") or {}).get("fetched_at") or "n/a")}</p>
 {_detection_table(live, cap=15) if live else ""}
</div>"""

    body = identity + imagery + chips_sec + temporal + why + anomalies + live_sec
    subtitle = f"{CLASS_LABELS.get(props['cls'], props['cls'])} · {where}"
    return HTMLResponse(_page(name, subtitle, body, "source"))


# ---------------------------------------------------------------- alert ---
def _load_alert(key: str) -> dict | None:
    try:
        from server import routes_alerts
        a = routes_alerts.get_alert(key, with_detections=True)
        if a:
            return a
    except Exception as ex:  # noqa: BLE001 - fall through to the flat file
        print(f"[evidence] alerts db unavailable: {type(ex).__name__}", flush=True)
    p = PROCESSED / "alerts.json"
    if p.exists():
        for a in json.loads(p.read_text()):
            if a.get("key") == key:
                a = dict(a)
                a.setdefault("status", "new")
                live = _state.get("live_geojson") or {}
                a["detections"] = [
                    {**f["properties"], "lat": f["geometry"]["coordinates"][1],
                     "lon": f["geometry"]["coordinates"][0]}
                    for f in live.get("features", [])
                    if (f["properties"].get("alert_key") == key)]
                a["history"] = []
                return a
    return None


@router.get("/api/evidence/alert/{key}", response_class=HTMLResponse)
def evidence_alert(key: str):
    valid_alert_key(key)
    a = _load_alert(key)
    if a is None:
        raise HTTPException(404, "unknown alert key")
    lat, lon = float(a["lat"]), float(a["lon"])
    sev_lbl = {3: "SEV 3 · critical", 2: "SEV 2 · high", 1: "SEV 1 · watch", 0: "SEV 0 · info"}
    sev_col = {3: "#A81E32", 2: "#C2501B", 1: "#B8860B", 0: "#6b7078"}
    where = ", ".join(x for x in (a.get("district"), a.get("state")) if x) or "India"
    dets = sorted(a.get("detections") or [], key=lambda d: d.get("acq_datetime") or "")
    hist = a.get("history") or []

    identity = f"""
<div class="section grid2">
 <div><h2>Alert</h2><dl class="kv">
  <dt>Key</dt><dd><code>{e(a["key"])}</code></dd>
  <dt>Tier</dt><dd><span class="pill" style="background:{'#C74634' if a['tier'] == 'industrial' else '#6b7078'}">{e(a["tier"])}</span></dd>
  <dt>Severity</dt><dd><span class="pill" style="background:{sev_col.get(int(a['severity']), '#6b7078')}">{e(sev_lbl.get(int(a['severity']), a['severity']))}</span> <span class="note">score {float(a.get("score") or 0):.2f} / 1</span></dd>
  <dt>Triage status</dt><dd>{e(a.get("status") or "new")}{" · " + e(a["status_note"]) if a.get("status_note") else ""}{" (" + e(a["status_updated_at"]) + ")" if a.get("status_updated_at") else ""}</dd>
  <dt>State / district</dt><dd>{e(a.get("state") or "—")} / {e(a.get("district") or "—")}</dd>
  <dt>Coordinates</dt><dd>{lat:.4f}, {lon:.4f} (cluster centroid, WGS84)</dd>
  <dt>First / last seen</dt><dd>{e(a.get("first_seen"))} → {e(a.get("last_seen"))}</dd>
  <dt>Note</dt><dd>{e(a.get("note"))}</dd>
 </dl></div>
 <div><h2>Key numbers</h2><div class="kpi">
  <div><b>{a.get("n_detections", 0)}</b><span>detections (24 h)</span></div>
  <div><b>{_fmt(a.get("max_frp"))}</b><span>max FRP MW</span></div>
  <div><b>{a.get("n_satellites", 0)}</b><span>satellites · {e(", ".join(a.get("satellites") or []) or "n/a")}</span></div>
  <div><b>{"yes" if a.get("night") else "no"}</b><span>night detection</span></div>
 </div>
 <h2 style="margin-top:4mm">Why it scores this way</h2>
 <ul class="reasons">{"".join(f"<li>{e(r)}</li>" for r in (a.get("reasons") or [])) or "<li>no scoring detail recorded</li>"}</ul>
 </div>
</div>"""

    imagery = f'<div class="section"><h2>Location — satellite imagery</h2>{tile_grid(lat, lon)}</div>'

    det_sec = f'<div class="section"><h2>Detections in this cluster</h2>{_detection_table(dets)}</div>'

    near_rows = []
    for km, p in _nearest_sources(lat, lon, 5):
        near_rows.append(
            f'<tr><td>{e(p.get("name") or "source #" + str(p["id"]))} <span class="note">#{p["id"]}</span></td>'
            f'<td>{_pill(p["cls"])}</td><td class="num">{km:.1f}</td><td class="num">{p["n"]:,}</td>'
            f'<td>{e(p.get("last_seen"))}</td></tr>')
    near_sec = f"""
<div class="section"><h2>Nearest registry sources</h2>
 <table><thead><tr><th>Source</th><th>Class</th><th class="num">km</th><th class="num">Detections 2015-24</th><th>Last seen</th></tr></thead>
 <tbody>{"".join(near_rows) or '<tr><td colspan="5">registry not loaded</td></tr>'}</tbody></table>
 <p class="note">Industrial tier = within {INDUSTRIAL_RADIUS_KM:.0f} km of a flare / heavy-industry / kiln source. Proximity is context, not attribution.</p>
</div>"""

    if hist:
        hist_rows = "".join(f'<tr><td>{e(h["at"])}</td><td>{e(h["status"])}</td><td>{e(h.get("by") or "—")}</td><td>{e(h.get("note") or "")}</td></tr>' for h in hist)
        hist_sec = f'<div class="section"><h2>Triage history</h2><table><thead><tr><th>When (UTC)</th><th>Status</th><th>By</th><th>Note</th></tr></thead><tbody>{hist_rows}</tbody></table></div>'
    else:
        hist_sec = ""

    body = identity + imagery + det_sec + near_sec + hist_sec
    title = f"Alert {a['key']}"
    subtitle = f"{a['tier']} tier · severity {a['severity']} · {where}"
    return HTMLResponse(_page(title, subtitle, body, "alert"))


# ---------------------------------------------------------------- hooks ---
INDUSTRIAL_RADIUS_KM = 10.0
try:
    from pipeline.live import INDUSTRIAL_RADIUS_KM  # noqa: F811 - keep the two in sync
except Exception:  # pragma: no cover
    pass
