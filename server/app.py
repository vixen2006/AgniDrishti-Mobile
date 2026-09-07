"""AgniDrishti API + dashboard server.

Run from the project root:  uvicorn server.app:app --reload
Serves the JSON API under /api/* and the static dashboard at /.
"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

LIVE_REFRESH_SECONDS = 3600  # hourly, matching the FIRMS regional CSV cadence

from server.core import ROOT, PROCESSED, STATIC, _state, _lock  # noqa: E402
from server import security  # noqa: E402

app = FastAPI(title="AgniDrishti", version="0.3")
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """nosniff / SAMEORIGIN / referrer / permissions on every response, static too."""
    response = await call_next(request)
    for name, value in security.SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


def _load_sources() -> None:
    src = pd.read_csv(PROCESSED / "sources_classified.csv")
    season_cols = [f"m{i:02d}" for i in range(1, 13)]
    feats = []
    for r in src.itertuples():
        feats.append({
            "type": "Feature",
            "geometry": {"type": "Point",
                         "coordinates": [round(r.lon, 4), round(r.lat, 4)]},
            "properties": {
                "id": int(r.sid), "cls": r.cls,
                "subtype": r.subtype if isinstance(r.subtype, str) else None,
                "confidence": float(r.confidence),
                "label_source": r.label_source if isinstance(r.label_source, str) else None,
                "name": r.name if isinstance(r.name, str) else None,
                "n": int(r.n), "years_active": int(r.years_active),
                "months_per_year": round(float(r.months_per_year), 2),
                "night_frac": round(float(r.night_frac), 3),
                "frp_mean": round(float(r.frp_mean), 1),
                "frp_max": round(float(r.frp_max), 1),
                "type2_frac": round(float(r.type2_frac), 3)
                              if pd.notna(r.type2_frac) else None,
                "seasonality": [round(float(getattr(r, c)), 4) for c in season_cols],
                "first_seen": _fmt_ymd(int(r.first_seen)),
                "last_seen": _fmt_ymd(int(r.last_seen)),
                "area_cells": int(r.area_cells),
            },
        })
    _state["sources_geojson"] = {"type": "FeatureCollection", "features": feats}
    _state["sources_props"] = {f["properties"]["id"]: f["properties"] for f in feats}
    _state["coords"] = {f["properties"]["id"]: f["geometry"]["coordinates"]
                        for f in feats}
    _state["by_class"] = src.cls.value_counts().to_dict()
    _state["n_detections_total"] = int(src.n.sum())

    monthly = pd.read_csv(PROCESSED / "source_monthly.csv")
    _state["monthly"] = {
        int(sid): [{"ym": f"{ym // 100}-{ym % 100:02d}", "n": int(n)}
                   for ym, n in zip(grp.ym, grp.n)]
        for sid, grp in monthly.groupby("sid")
    }


TIMELINE_START_YEAR = 2015
TIMELINE_N_MONTHS = 120  # 2015-01 .. 2024-12


def _load_timeline() -> None:
    """Zero-filled 120-month detection counts per source, for map animation."""
    months = [f"{TIMELINE_START_YEAR + i // 12}-{i % 12 + 1:02d}"
              for i in range(TIMELINE_N_MONTHS)]
    src = pd.read_csv(PROCESSED / "sources_classified.csv", usecols=["sid"])
    series = {int(sid): [0] * TIMELINE_N_MONTHS for sid in src.sid}
    monthly = pd.read_csv(PROCESSED / "source_monthly.csv")
    totals = [0] * TIMELINE_N_MONTHS
    for sid, ym, n in zip(monthly.sid, monthly.ym, monthly.n):
        idx = (int(ym) // 100 - TIMELINE_START_YEAR) * 12 + int(ym) % 100 - 1
        if 0 <= idx < TIMELINE_N_MONTHS:
            series[int(sid)][idx] += int(n)
            totals[idx] += int(n)
    payload = {"months": months, "sources": series, "totals": totals}
    size = len(json.dumps(payload, separators=(",", ":")))
    if size > 8 * 1024 * 1024:  # keep the animation payload lean
        payload["sources"] = {sid: row for sid, row in series.items() if any(row)}
        payload["note"] = "all-zero sources omitted; treat missing sid as zeros"
        size = len(json.dumps(payload, separators=(",", ":")))
    print(f"[timeline] {len(payload['sources'])} sources, ~{size / 1e6:.1f} MB",
          flush=True)
    _state["timeline"] = payload


def _fmt_ymd(v: int) -> str:
    return f"{v // 10000}-{v // 100 % 100:02d}-{v % 100:02d}"


def _load_insights() -> None:
    """Commissioning/shutdown intelligence from the 2015-2024 registry."""
    src = pd.read_csv(PROCESSED / "sources_classified.csv")
    pts = src[~src.is_region]
    new = pts[pts.first_seen >= 20240101]
    gone = pts[(pts.last_seen <= 20231231) & (pts.n >= 100)
               & (pts.years_active >= 3)]

    def rows(df: pd.DataFrame) -> list[dict]:
        out = []
        for r in df.sort_values("n", ascending=False).head(100).itertuples():
            out.append({
                "sid": int(r.sid),
                "name": r.name if isinstance(r.name, str) else None,
                "cls": r.cls,
                "lat": round(float(r.lat), 4), "lon": round(float(r.lon), 4),
                "n": int(r.n),
                "first_seen": _fmt_ymd(int(r.first_seen)),
                "last_seen": _fmt_ymd(int(r.last_seen)),
                "months_per_year": round(float(r.months_per_year), 2),
            })
        return out

    _state["insights"] = {
        "new_2024": rows(new),
        "gone_dark": rows(gone),
        "counts": {"new_2024": int(len(new)), "gone_dark": int(len(gone))},
        "note": ("new = first detection in 2024 within the 2015-2024 registry; "
                 "gone dark = >=100 detections over >=3 years, none in 2024"),
    }


def _load_live() -> None:
    for key, fname in (("live_geojson", "live.geojson"),
                       ("alerts", "alerts.json"),
                       ("live_meta", "live_meta.json")):
        p = PROCESSED / fname
        _state[key] = json.loads(p.read_text()) if p.exists() else None


def _load_replay() -> None:
    for key, fname in (("replay_geojson", "replay.geojson"),
                       ("replay_meta", "replay_meta.json")):
        p = PROCESSED / fname
        _state[key] = json.loads(p.read_text()) if p.exists() else None


def _load_metrics() -> None:
    metrics = json.loads((PROCESSED / "metrics.json").read_text())
    metrics["registry"] = json.loads((PROCESSED / "registry_meta.json").read_text())
    _state["metrics"] = metrics


def _run_live_refresh() -> None:
    proc = subprocess.run([sys.executable, "-m", "pipeline.live"],
                          cwd=ROOT, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"live fetch failed: {proc.stderr[-400:]}")
    _load_live()
    for mod in _feature_modules:
        hook = getattr(mod, "on_live_refresh", None)
        if callable(hook):
            hook()


def _poll_loop() -> None:
    while True:
        time.sleep(LIVE_REFRESH_SECONDS)
        try:
            with _lock:
                _run_live_refresh()
        except Exception as e:  # noqa: BLE001 - keep polling on transient failures
            print(f"[poll] refresh failed, keeping last snapshot: {e}", flush=True)


@app.on_event("startup")
def startup() -> None:
    security.configure()  # logs whether status writes are token-gated (never the token)
    _load_sources()
    _load_timeline()
    _load_insights()
    _load_live()
    _load_replay()
    _load_metrics()
    for mod in _feature_modules:
        hook = getattr(mod, "on_startup", None)
        if callable(hook):
            hook()
    threading.Thread(target=_poll_loop, daemon=True, name="live-poll").start()


@app.get("/api/stats")
def stats():
    meta_path = PROCESSED / "registry_meta.json"
    generated = json.loads(meta_path.read_text())["built_at"] if meta_path.exists() else None
    live = _state.get("live_meta") or {"fetched_at": None, "n_detections": 0,
                                       "n_alerts": 0}
    return {
        "generated_at": generated,
        "n_sources": len(_state["sources_props"]),
        "n_detections_total": _state["n_detections_total"],
        "by_class": _state["by_class"],
        "live": {"fetched_at": live.get("fetched_at"),
                 "n_detections": live.get("n_detections", 0),
                 "n_alerts": live.get("n_alerts", 0)},
    }


@app.get("/api/sources")
def sources():
    return _state["sources_geojson"]


@app.get("/api/sources/{sid}")
def source_detail(sid: int):
    props = _state["sources_props"].get(sid)
    if props is None:
        raise HTTPException(404, "unknown source")
    return {"properties": props, "monthly": _state["monthly"].get(sid, [])}


@app.get("/api/timeline")
def timeline():
    return _state["timeline"]


@app.get("/api/insights")
def insights():
    return _state["insights"]


@app.get("/api/live")
def live():
    if _state.get("live_geojson") is None:
        return {"type": "FeatureCollection", "features": []}
    return _state["live_geojson"]


@app.get("/api/alerts")
def alerts():
    return _state.get("alerts") or []


@app.get("/api/replay")
def replay():
    if _state.get("replay_geojson") is None:
        raise HTTPException(404, "replay not built")
    return {"meta": _state["replay_meta"], "geojson": _state["replay_geojson"]}


@app.get("/api/metrics")
def metrics():
    return _state["metrics"]


@app.get("/api/chips/{sid}")
def chips(sid: int):
    """Sentinel-2 chip availability for a source (files served under /chips)."""
    meta_path = PROCESSED / "chips" / "chips_meta.json"
    if not meta_path.exists():
        return {"tc": None, "swir": None, "acquired": None}
    entry = json.loads(meta_path.read_text()).get(str(sid)) or {}
    return {
        "tc": f"/chips/{entry['tc']}" if entry.get("tc") else None,
        "swir": f"/chips/{entry['swir']}" if entry.get("swir") else None,
        "acquired": entry.get("acquired"),
    }


@app.post("/api/refresh")
def refresh():
    security.limit_refresh()  # 429 + Retry-After more than once per 60 s (global)
    try:
        with _lock:
            _run_live_refresh()
    except RuntimeError as e:
        raise HTTPException(502, security.redact(str(e))) from e
    live_meta = _state["live_meta"]
    return {"live": {"fetched_at": live_meta["fetched_at"],
                     "n_detections": live_meta["n_detections"],
                     "n_alerts": live_meta["n_alerts"]}}


KML_STYLES = {
    "flare": "ff3a70e8", "heavy_industry": "ff3446c7", "kiln": "ff0b86b8",
    "agri_seasonal": "ff3e8c5b", "unclassified": "ff988f8a",
}


@app.get("/api/export/sources.kml")
def export_kml():
    """GIS overlay export (PS deliverable ii): sources + current alerts as KML."""
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
             "<name>AgniDrishti thermal sources</name>"]
    for cls, color in KML_STYLES.items():
        parts.append(f'<Style id="{cls}"><IconStyle><color>{color}</color>'
                     "<scale>0.7</scale></IconStyle></Style>")
    parts.append('<Style id="alert"><IconStyle><color>ff1e32a8</color>'
                 "<scale>1.1</scale></IconStyle></Style>")

    by_cls: dict[str, list[str]] = {}
    for p in _state["sources_props"].values():
        name = escape(p["name"] or f"source #{p['id']}")
        desc = escape(
            f"class: {p['cls']} (confidence {p['confidence']:.2f})\n"
            f"detections: {p['n']} over {p['years_active']} years, "
            f"{p['months_per_year']:.1f} months/yr, night {p['night_frac']:.0%}\n"
            f"FRP mean/max: {p['frp_mean']}/{p['frp_max']} MW\n"
            f"label: {p['label_source'] or 'model prediction'}")
        coords = _state["coords"][p["id"]]
        by_cls.setdefault(p["cls"], []).append(
            f"<Placemark><name>{name}</name><styleUrl>#{p['cls']}</styleUrl>"
            f"<description>{desc}</description><Point><coordinates>"
            f"{coords[0]},{coords[1]}</coordinates></Point></Placemark>")
    for cls, pms in by_cls.items():
        parts.append(f"<Folder><name>{escape(cls)} ({len(pms)})</name>")
        parts.extend(pms)
        parts.append("</Folder>")

    alerts = _state.get("alerts") or []
    if alerts:
        parts.append(f"<Folder><name>alerts last 24h ({len(alerts)})</name>")
        for a in alerts:
            parts.append(
                f"<Placemark><name>ALERT sev {a['severity']}</name>"
                f"<styleUrl>#alert</styleUrl><description>{escape(a['note'])} — "
                f"{a['n_detections']} detections, max FRP {a['max_frp']} MW"
                f"</description><Point><coordinates>{a['lon']},{a['lat']}"
                "</coordinates></Point></Placemark>")
        parts.append("</Folder>")
    parts.append("</Document></kml>")
    return Response("\n".join(parts),
                    media_type="application/vnd.google-earth.kml+xml",
                    headers={"Content-Disposition":
                             'attachment; filename="agnidrishti_sources.kml"'})


# ---- feature routers: server/routes_<name>.py exposing `router` -------------
import importlib  # noqa: E402
import pkgutil  # noqa: E402

_feature_modules = []
for _info in sorted(pkgutil.iter_modules([str(Path(__file__).resolve().parent)]),
                    key=lambda i: i.name):
    if _info.name.startswith("routes_"):
        _mod = importlib.import_module(f"server.{_info.name}")
        if hasattr(_mod, "router"):
            app.include_router(_mod.router)
            _feature_modules.append(_mod)

(PROCESSED / "chips").mkdir(parents=True, exist_ok=True)
app.mount("/chips", StaticFiles(directory=PROCESSED / "chips"), name="chips")
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
