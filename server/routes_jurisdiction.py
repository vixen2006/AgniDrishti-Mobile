"""Jurisdictions, state boundaries, print-ready state reports and GRAP kiln leads.

Auto-discovered by server/app.py.  Endpoints:

  GET /api/jurisdictions                  states with source / live / alert counts
  GET /api/jurisdictions/{state}          one state with its districts + sids
  GET /api/boundaries/states              simplified state polygons (GeoJSON)
  GET /api/boundaries/districts/{state}   simplified districts of one state
  GET /api/report/index                   states available for reporting
  GET /api/report/{state}.json            report data as JSON
  GET /api/report/{state}?weeks=1         self-contained print-ready HTML report
  GET /api/grap                           NCR kiln activity vs GRAP Stage-III/IV windows

on_startup() adds "state" / "district" to every feature in _state["sources_geojson"]
(mutating the shared property dicts in place, so the core /api/sources serves them)
and "state" to live detections; on_live_refresh() re-tags the live features.
"""
from __future__ import annotations

import html
import json
import math
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from server.core import _state, _lock, PROCESSED, ROOT  # noqa: F401
from server.security import valid_state

router = APIRouter()

INDUSTRIAL = ("flare", "heavy_industry", "kiln")
CLASS_ORDER = ["flare", "heavy_industry", "kiln", "agri_seasonal", "unclassified"]
CLASS_LABEL = {"flare": "Gas flare", "heavy_industry": "Heavy industry", "kiln": "Brick kiln",
               "agri_seasonal": "Agricultural / seasonal", "unclassified": "Unclassified",
               "new": "Not in registry"}
CLASS_SHORT = {"flare": "Flare", "heavy_industry": "Industry", "kiln": "Kiln",
               "agri_seasonal": "Agri", "unclassified": "Unclass.", "new": "New"}
CLASS_COLOR = {"flare": "#E8703A", "heavy_industry": "#C7462F", "kiln": "#B8860B",
               "agri_seasonal": "#5B8C3E", "unclassified": "#8A8F98", "new": "#3B6FB6"}
JURISDICTION_CSV = PROCESSED / "source_jurisdiction.csv"
BOUNDARIES_DIR = PROCESSED / "boundaries"
GRAP_PATH = PROCESSED / "grap_kilns.json"
ANOMALIES_PATH = PROCESSED / "anomalies.json"
ALERTS_DB = PROCESSED / "alerts.db"

_J: dict = {  # module state
    "sid_state": {}, "sid_district": {}, "state_lookup": {}, "states": [],
    "src_df": None, "states_fc": None, "districts_fc": None, "geo_ok": False,
}


# ------------------------------------------------------------------ utils ----
def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(s: str) -> str:
    try:
        from pipeline.geo import norm_name
        s = norm_name(s) or ""
    except Exception:  # noqa: BLE001
        pass
    return " ".join(str(s).replace("-", " ").replace("_", " ").split()).lower()


def _resolve_state(name: str) -> str:
    valid_state(name)  # [A-Za-z &'.-]{2,60} or 404, before any lookup
    key = _slug(name)
    st = _J["state_lookup"].get(key)
    if st is None:
        # tolerate "&" / "and" and dropped words like "Islands"
        key2 = key.replace("&", "and")
        st = _J["state_lookup"].get(key2)
    if st is None:
        cands = [v for k, v in _J["state_lookup"].items() if k.startswith(key2) or key2 in k]
        if len(set(cands)) == 1:
            st = cands[0]
    if st is None:
        raise HTTPException(404, f"unknown state '{name}'")
    return st


def _geo():
    from pipeline import geo  # imported lazily so a missing shapely only breaks these routes
    return geo


def _tag_live() -> None:
    """Add 'state' (and 'district') to live detection features, in place."""
    fc = _state.get("live_geojson")
    if not fc or not fc.get("features") or not _J["geo_ok"]:
        return
    feats = fc["features"]
    try:
        lats = [f["geometry"]["coordinates"][1] for f in feats]
        lons = [f["geometry"]["coordinates"][0] for f in feats]
        states, districts = _geo().assign_admin(lats, lons)
        for f, st, di in zip(feats, states, districts):
            f["properties"]["state"] = st
            f["properties"]["district"] = di
    except Exception as e:  # noqa: BLE001 - never break the live path
        print(f"[jurisdiction] live tagging skipped: {e}", flush=True)


def _alert_state(a: dict) -> str | None:
    st = a.get("state")
    if st:
        return st
    if not _J["geo_ok"]:
        return None
    try:
        return _geo().assign_admin([a["lat"]], [a["lon"]])[0][0]
    except Exception:  # noqa: BLE001
        return None


def _alerts_with_state() -> list[dict]:
    alerts = _state.get("alerts") or []
    out = []
    for a in alerts:
        if not isinstance(a, dict) or "lat" not in a:
            continue
        b = dict(a)
        b["state"] = _alert_state(a)
        b.setdefault("tier", "industrial" if (a.get("nearest_source_km") is not None
                                              and a["nearest_source_km"] <= 10) else "other")
        out.append(b)
    return out


def _alert_status_map() -> dict[str, dict]:
    """key -> {status, status_updated_at} from the ALERTS v2 sqlite store, if any."""
    if not ALERTS_DB.exists():
        return {}
    try:
        con = sqlite3.connect(f"file:{ALERTS_DB}?mode=ro", uri=True, timeout=2)
        try:
            tables = [r[0] for r in con.execute(
                "select name from sqlite_master where type='table'")]
            for t in tables:
                cols = [r[1] for r in con.execute(f'pragma table_info("{t}")')]
                if "key" in cols and "status" in cols:
                    sel = ["key", "status"] + [c for c in ("status_updated_at", "note", "status_note")
                                               if c in cols]
                    rows = con.execute(f'select {", ".join(sel)} from "{t}"').fetchall()
                    return {r[0]: dict(zip(sel, r)) for r in rows}
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001 - another module owns this DB
        print(f"[jurisdiction] alerts.db not readable: {e}", flush=True)
    return {}


# ---------------------------------------------------------------- startup ----
def _load_jurisdiction_csv() -> pd.DataFrame | None:
    if JURISDICTION_CSV.exists():
        try:
            return pd.read_csv(JURISDICTION_CSV)
        except Exception:  # noqa: BLE001
            return None
    return None


def on_startup() -> None:
    t0 = time.time()
    try:
        geo = _geo()
        geo._load()
        _J["geo_ok"] = True
    except Exception as e:  # noqa: BLE001 - shapely / boundaries missing
        print(f"[jurisdiction] geo unavailable ({e}); serving CSV-only mode", flush=True)

    props = _state.get("sources_props") or {}
    jur = _load_jurisdiction_csv()
    if jur is None and _J["geo_ok"] and props:
        coords = _state.get("coords") or {}
        sids = list(props)
        lats = [coords[s][1] for s in sids]
        lons = [coords[s][0] for s in sids]
        states, districts = _geo().assign_admin(lats, lons)
        jur = pd.DataFrame({"sid": sids, "state": states, "district": districts})
        try:
            jur.to_csv(JURISDICTION_CSV, index=False)
        except Exception:  # noqa: BLE001
            pass
    if jur is not None:
        _J["sid_state"] = {int(s): (st if isinstance(st, str) else None)
                           for s, st in zip(jur.sid, jur.state)}
        _J["sid_district"] = {int(s): (d if isinstance(d, str) else None)
                              for s, d in zip(jur.sid, jur.district)}
    for sid, p in props.items():
        p["state"] = _J["sid_state"].get(sid)
        p["district"] = _J["sid_district"].get(sid)

    names = set()
    if _J["geo_ok"]:
        names.update(_geo().state_names())
    names.update(s for s in _J["sid_state"].values() if s)
    _J["states"] = sorted(names)
    _J["state_lookup"] = {_slug(s): s for s in _J["states"]}

    try:
        _J["src_df"] = pd.read_csv(PROCESSED / "sources_classified.csv",
                                   usecols=["sid", "cls", "lat", "lon", "n", "name",
                                            "first_seen", "last_seen", "years_active",
                                            "months_per_year", "night_frac", "frp_mean",
                                            "frp_max", "is_region", "confidence",
                                            "label_source"])
    except Exception as e:  # noqa: BLE001
        print(f"[jurisdiction] sources_classified.csv not readable: {e}", flush=True)

    # simplified boundaries: prefer the files written by `python -m pipeline.geo`
    for key, fname, builder in (("states_fc", "states_simplified.geojson", "simplified_states_fc"),
                                ("districts_fc", "districts_simplified.geojson",
                                 "simplified_districts_fc")):
        p = BOUNDARIES_DIR / fname
        if p.exists():
            try:
                _J[key] = json.loads(p.read_text(encoding="utf-8"))
                continue
            except Exception:  # noqa: BLE001
                pass
        if _J["geo_ok"]:
            try:
                _J[key] = getattr(_geo(), builder)()
                BOUNDARIES_DIR.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(_J[key], separators=(",", ":")), encoding="utf-8")
            except Exception as e:  # noqa: BLE001
                print(f"[jurisdiction] could not build {fname}: {e}", flush=True)

    _tag_live()
    n_assigned = sum(1 for v in _J["sid_state"].values() if v)
    print(f"[jurisdiction] {n_assigned}/{len(props)} sources tagged with state, "
          f"{len(_J['states'])} states, geo={'ok' if _J['geo_ok'] else 'off'} "
          f"in {time.time() - t0:.1f}s", flush=True)


def on_live_refresh() -> None:
    _tag_live()


# ----------------------------------------------------------- aggregates ----
def _props_by_state() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for sid, p in (_state.get("sources_props") or {}).items():
        st = _J["sid_state"].get(sid)
        out.setdefault(st, []).append(p)
    return out


def _by_class(props: list[dict]) -> dict[str, int]:
    d: dict[str, int] = {}
    for p in props:
        d[p["cls"]] = d.get(p["cls"], 0) + 1
    return {k: d[k] for k in CLASS_ORDER if k in d} | {k: v for k, v in d.items()
                                                       if k not in CLASS_ORDER}


def _live_counts() -> tuple[dict[str, int], dict[tuple, int], dict[str, dict]]:
    """(per-state live n, per-(state,district) live n, per-state by-class)."""
    fc = _state.get("live_geojson") or {}
    per_state: dict[str, int] = {}
    per_dist: dict[tuple, int] = {}
    per_cls: dict[str, dict] = {}
    for f in fc.get("features", []):
        p = f.get("properties", {})
        st = p.get("state")
        if st is None and p.get("source_id") is not None:
            st = _J["sid_state"].get(p["source_id"])
        if not st:
            continue
        per_state[st] = per_state.get(st, 0) + 1
        per_dist[(st, p.get("district"))] = per_dist.get((st, p.get("district")), 0) + 1
        c = per_cls.setdefault(st, {})
        c[p.get("cls", "new")] = c.get(p.get("cls", "new"), 0) + 1
    return per_state, per_dist, per_cls


@router.get("/api/jurisdictions")
def jurisdictions():
    groups = _props_by_state()
    live_state, _, _ = _live_counts()
    alerts_state: dict[str, int] = {}
    for a in _alerts_with_state():
        if a["state"]:
            alerts_state[a["state"]] = alerts_state.get(a["state"], 0) + 1
    states = []
    for st in _J["states"]:
        props = groups.get(st, [])
        states.append({
            "state": st, "n_sources": len(props), "by_class": _by_class(props),
            "n_industrial": sum(1 for p in props if p["cls"] in INDUSTRIAL),
            "n_live": live_state.get(st, 0), "n_alerts": alerts_state.get(st, 0),
        })
    states.sort(key=lambda s: (-s["n_industrial"], -s["n_sources"], s["state"]))
    return {"generated_at": _now_iso(), "states": states,
            "unassigned": len(groups.get(None, [])),
            "method": ("point-in-polygon of each source centroid against geoBoundaries "
                       "ADM1/ADM2 (ODbL); offshore sources >2 km from any polygon stay "
                       "unassigned; live/alert counts use the detection coordinates")}


@router.get("/api/jurisdictions/{state}")
def jurisdiction_state(state: str):
    st = _resolve_state(state)
    props = _props_by_state().get(st, [])
    _, live_dist, _ = _live_counts()
    dist: dict[str, list[dict]] = {}
    for p in props:
        dist.setdefault(_J["sid_district"].get(p["id"]) or "(district unresolved)", []).append(p)
    districts = [{"district": d, "n_sources": len(ps), "by_class": _by_class(ps),
                  "n_industrial": sum(1 for p in ps if p["cls"] in INDUSTRIAL),
                  "n_live": live_dist.get((st, d), 0)} for d, ps in dist.items()]
    # districts with live detections but no registry source still deserve a row
    for (s2, d), n in live_dist.items():
        if s2 == st and d and d not in dist:
            districts.append({"district": d, "n_sources": 0, "by_class": {},
                              "n_industrial": 0, "n_live": n})
    districts.sort(key=lambda d: (-d["n_industrial"], -d["n_sources"], d["district"]))
    return {"state": st, "n_sources": len(props), "by_class": _by_class(props),
            "n_industrial": sum(1 for p in props if p["cls"] in INDUSTRIAL),
            "districts": districts, "sids": sorted(p["id"] for p in props)}


# ------------------------------------------------------------ boundaries ----
@router.get("/api/boundaries/states")
def boundaries_states():
    fc = _J.get("states_fc")
    if not fc:
        raise HTTPException(503, "boundaries not built; run python -m pipeline.geo")
    groups = _props_by_state()
    feats = []
    for f in fc["features"]:
        st = f["properties"]["state"]
        props = groups.get(st, [])
        feats.append({"type": "Feature", "geometry": f["geometry"],
                      "properties": {"state": st, "n_sources": len(props),
                                     "n_industrial": sum(1 for p in props
                                                         if p["cls"] in INDUSTRIAL)}})
    return JSONResponse({"type": "FeatureCollection", "features": feats},
                        headers={"Cache-Control": "public, max-age=3600"})


@router.get("/api/boundaries/districts/{state}")
def boundaries_districts(state: str):
    st = _resolve_state(state)
    fc = _J.get("districts_fc")
    if not fc:
        raise HTTPException(503, "boundaries not built; run python -m pipeline.geo")
    counts: dict[str, int] = {}
    for p in _props_by_state().get(st, []):
        d = _J["sid_district"].get(p["id"])
        if d:
            counts[d] = counts.get(d, 0) + 1
    feats = [{"type": "Feature", "geometry": f["geometry"],
              "properties": {"district": f["properties"]["district"], "state": st,
                             "n_sources": counts.get(f["properties"]["district"], 0)}}
             for f in fc["features"] if f["properties"]["state"] == st]
    if not feats:
        raise HTTPException(404, f"no districts for '{st}'")
    return JSONResponse({"type": "FeatureCollection", "features": feats},
                        headers={"Cache-Control": "public, max-age=3600"})


# ---------------------------------------------------------------- report ----
def _fmt_date(v) -> str:
    if v is None:
        return "-"
    s = str(v)
    return s[:10] if len(s) >= 10 else s


def _load_anomalies() -> dict:
    if not ANOMALIES_PATH.exists():
        return {}
    try:
        return json.loads(ANOMALIES_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _tile_xy(lat: float, lon: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    x = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(max(min(lat, 85.05), -85.05))
    y = (1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n
    return x, y


def _densest_cluster(ind: pd.DataFrame, all_src: pd.DataFrame) -> tuple[float, float, int]:
    """Centre of the 0.5-deg block with most industrial sources (fallback: all sources)."""
    df = ind if len(ind) else all_src
    if not len(df):
        return 22.5, 79.0, 0
    bx = (df.lon // 0.5).astype(int)
    by = (df.lat // 0.5).astype(int)
    key = by * 10000 + bx
    top = key.value_counts().index[0]
    sel = df[key == top]
    return float(sel.lat.mean()), float(sel.lon.mean()), int(len(sel))


def _report_data(st: str, weeks: int) -> dict:
    src = _J["src_df"]
    if src is None:
        raise HTTPException(503, "sources_classified.csv not loaded")
    sids = [sid for sid, s in _J["sid_state"].items() if s == st]
    sid_set = set(sids)
    df = src[src.sid.isin(sid_set)].copy()
    df["district"] = df.sid.map(_J["sid_district"])
    now = datetime.now(timezone.utc)
    period_start = now - timedelta(weeks=weeks)
    ind = df[df.cls.isin(INDUSTRIAL)]
    pts = df[~df.is_region.astype(bool)]

    def fmt_ymd(v) -> str:
        v = int(v)
        return f"{v // 10000}-{v // 100 % 100:02d}-{v % 100:02d}"

    def src_row(r) -> dict:
        return {"sid": int(r.sid), "name": r.name if isinstance(r.name, str) else None,
                "cls": r.cls, "district": r.district if isinstance(r.district, str) else None,
                "lat": round(float(r.lat), 4), "lon": round(float(r.lon), 4), "n": int(r.n),
                "years_active": int(r.years_active),
                "months_per_year": round(float(r.months_per_year), 1),
                "night_frac": round(float(r.night_frac), 2),
                "frp_mean": round(float(r.frp_mean), 1),
                "first_seen": fmt_ymd(r.first_seen), "last_seen": fmt_ymd(r.last_seen),
                "label_source": r.label_source if isinstance(r.label_source, str) else None,
                "confidence": round(float(r.confidence), 2)}

    top_industrial = [src_row(r) for r in ind.sort_values("n", ascending=False).head(25).itertuples()]

    # live snapshot (last 24 h) inside the state
    live_meta = _state.get("live_meta") or {}
    _, _, live_cls = _live_counts()
    live_by_cls = live_cls.get(st, {})
    live_industrial = sum(v for k, v in live_by_cls.items() if k in INDUSTRIAL)

    # open alerts in the state
    status_map = _alert_status_map()
    alerts = []
    for a in _alerts_with_state():
        if a["state"] != st:
            continue
        stt = status_map.get(a.get("key"), {})
        status = stt.get("status") or "new"
        if status not in ("new", "acknowledged"):
            continue
        near_name = a.get("nearest_source_name")
        if not near_name and a.get("nearest_source_id") is not None:
            p = (_state.get("sources_props") or {}).get(a["nearest_source_id"])
            near_name = (p or {}).get("name") or f"source #{a['nearest_source_id']}"
        alerts.append({"key": a.get("key") or f"a_{a['lat']:.3f}_{a['lon']:.3f}",
                       "tier": a.get("tier", "other"), "severity": int(a.get("severity", 0)),
                       "score": a.get("score"), "lat": a["lat"], "lon": a["lon"],
                       "district": a.get("district"),
                       "nearest_source_name": near_name,
                       "nearest_source_km": a.get("nearest_source_km"),
                       "n_detections": a.get("n_detections"), "max_frp": a.get("max_frp"),
                       "n_satellites": a.get("n_satellites"),
                       "first_seen": a.get("first_seen"), "status": status})
    alerts.sort(key=lambda a: (-a["severity"], -(a.get("score") or 0)))
    alerts_by_tier = {"industrial": sum(1 for a in alerts if a["tier"] == "industrial"),
                      "other": sum(1 for a in alerts if a["tier"] != "industrial")}
    alerts_by_sev = {str(s): sum(1 for a in alerts if a["severity"] == s) for s in (3, 2, 1, 0)}

    # anomalies for the state's sources (last 12 archive months)
    an = _load_anomalies()
    an_items = [i for i in an.get("items", []) if i.get("sid") in sid_set]
    archive_end = an.get("archive_end") or "2024-12"
    try:
        ae = datetime.strptime(str(archive_end)[:7], "%Y-%m")
        idx = ae.year * 12 + ae.month - 1 - 11   # trailing 12 archive months incl. archive_end
        cutoff = f"{idx // 12}-{idx % 12 + 1:02d}"
    except Exception:  # noqa: BLE001
        cutoff = "2024-01"
    recent = [i for i in an_items if str(i.get("month", "")) >= cutoff]
    recent.sort(key=lambda i: -abs(i.get("z") or 0))
    anomalies = [{"sid": i["sid"], "name": i.get("name"), "cls": i.get("cls"),
                  "district": _J["sid_district"].get(i["sid"]), "month": i.get("month"),
                  "n": i.get("n"), "baseline_mean": i.get("baseline_mean"),
                  "z": i.get("z"), "kind": i.get("kind"), "months_dark": i.get("months_dark")}
                 for i in recent[:30]]
    an_counts = {"surge": sum(1 for i in recent if i.get("kind") == "surge"),
                 "dark": sum(1 for i in recent if i.get("kind") == "dark")}

    # gone-dark / newly-active (same rules as /api/insights, restricted to the state)
    new = pts[pts.first_seen >= 20240101]
    gone = pts[(pts.last_seen <= 20231231) & (pts.n >= 100) & (pts.years_active >= 3)]
    new_rows = [src_row(r) for r in new.sort_values("n", ascending=False).head(15).itertuples()]
    gone_rows = [src_row(r) for r in gone.sort_values("n", ascending=False).head(15).itertuples()]

    # map: 3x3 OSM tiles at z=9 around the densest industrial block
    z = 9
    clat, clon, n_cluster = _densest_cluster(ind, df)
    tx, ty = _tile_xy(clat, clon, z)
    x0, y0 = int(tx) - 1, int(ty) - 1
    tiles = [[{"z": z, "x": x0 + dx, "y": y0 + dy} for dx in range(3)] for dy in range(3)]
    markers = []
    for r in ind.itertuples():
        px, py = _tile_xy(float(r.lat), float(r.lon), z)
        X, Y = (px - x0) * 256, (py - y0) * 256
        if 0 <= X <= 768 and 0 <= Y <= 768:
            markers.append({"x": round(X, 1), "y": round(Y, 1), "cls": r.cls,
                            "sid": int(r.sid), "n": int(r.n)})
    # extent of the grid for the caption
    def inv(tx_, ty_):
        n = 2 ** z
        lon = tx_ / n * 360.0 - 180.0
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * ty_ / n))))
        return lat, lon
    lat_n, lon_w = inv(x0, y0)
    lat_s, lon_e = inv(x0 + 3, y0 + 3)

    grap = None
    if GRAP_PATH.exists():
        try:
            g = json.loads(GRAP_PATH.read_text(encoding="utf-8"))
            ks = [k for k in g.get("kilns", []) if k.get("state") == st]
            sites = g.get("kiln_sites") or {}
            by_d = [r for r in sites.get("by_district", []) if r.get("state") == st]
            if ks or by_d:
                grap = {"kilns_ncr": len(ks),
                        "kilns_active_in_stage3plus": sum(1 for k in ks if k["n_in_stage3plus"] > 0),
                        "detections_in_stage3plus": sum(k["n_in_stage3plus"] for k in ks),
                        "top": sorted(ks, key=lambda k: -k["n_in_stage3plus"])[:10],
                        "sites": {"n_sites": sum(r["n_sites"] for r in by_d),
                                  "n_cells": sum(r["n_cells"] for r in by_d),
                                  "cells_active_in_stage3plus": sum(r["cells_active_in_stage3plus"] for r in by_d),
                                  "detections_in_stage3plus": sum(r["detections_in_stage3plus"] for r in by_d),
                                  "by_district": by_d},
                        "stage3plus_days_in_archive": (g.get("totals") or {}).get("stage3plus_days_in_archive"),
                        "windows_caveat": g.get("windows_caveat")}
        except Exception:  # noqa: BLE001
            grap = None

    return {
        "state": st, "generated_at": _now_iso(),
        "period": {"weeks": weeks, "start": period_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "end": now.strftime("%Y-%m-%dT%H:%M:%SZ")},
        "registry_window": {"start": "2015-01-01", "end": "2024-12-31"},
        "headline": {
            "n_sources": int(len(df)), "n_industrial": int(len(ind)),
            "by_class": {k: int(v) for k, v in df.cls.value_counts().items()},
            "n_districts_with_sources": int(df.district.nunique()),
            "detections_registry_total": int(df.n.sum()),
            "live": {"fetched_at": live_meta.get("fetched_at"),
                     "n_detections": int(sum(live_by_cls.values())),
                     "n_industrial": int(live_industrial),
                     "by_class": {k: int(v) for k, v in live_by_cls.items()},
                     "feeds": live_meta.get("feeds")},
            "open_alerts": {"n": len(alerts), "by_tier": alerts_by_tier, "by_severity": alerts_by_sev},
            "anomalies_recent": an_counts | {"since": cutoff, "archive_end": str(archive_end)[:7]},
            "new_2024": int(len(new)), "gone_dark": int(len(gone)),
        },
        "top_industrial": top_industrial,
        "open_alerts": alerts[:40],
        "anomalies": anomalies,
        "newly_active": new_rows, "gone_dark": gone_rows,
        "grap": grap,
        "map": {"zoom": z, "center": {"lat": round(clat, 4), "lon": round(clon, 4)},
                "cluster_sources": n_cluster, "tiles": tiles, "markers": markers,
                "extent": {"north": round(lat_n, 3), "south": round(lat_s, 3),
                           "west": round(lon_w, 3), "east": round(lon_e, 3)}},
        "methods": {
            "classification": ("HistGradientBoosting on 10 temporal features (months active per "
                               "year, night fraction, FRP statistics, 12-month seasonality) trained "
                               "on external registry labels; flare / kiln / plant names come from "
                               "EOG, SentinelKilnDB, GIHS, GEM and Climate TRACE overlays"),
            "live": "FIRMS near-real-time feeds (<=3 h latency over India), last 24 h; detections are leads, not violations",
            "alerts": "clusters of detections in historically quiet 0.01-deg cells; industrial tier = within 10 km of a flare / heavy-industry / kiln source; severity 3 needs >=2 satellites and night or FRP>15 MW",
            "anomalies": an.get("method") or "per-source seasonal z-score against the source's own same-month history (industrial classes only)",
            "insights": "newly active = first detection in 2024 within the 2015-2024 registry; gone dark = >=100 detections over >=3 years, none in 2024 (for agricultural sources this means a changed burning practice, not a shutdown)",
            "jurisdiction": "source centroid point-in-polygon against geoBoundaries ADM1/ADM2 (ODbL); attribution is source-level (~1 km cell cluster), not facility-level",
        },
        "data_sources": ["NASA FIRMS VIIRS 375 m (SNPP/NOAA-20/NOAA-21) and MODIS active fire",
                         "EOG / World Bank global gas flaring catalog 2024",
                         "Global Energy Monitor (GEM) steel & power trackers",
                         "Climate TRACE facility inventory",
                         "Global Industrial Heat Source (GIHS) dataset, Zenodo, CC BY 4.0",
                         "SentinelKilnDB (brick kilns, CC BY-NC 4.0)",
                         "geoBoundaries ADM1/ADM2 India (ODbL)",
                         "OpenStreetMap raster tiles (c) OpenStreetMap contributors"],
        "disclaimer": ("Satellite thermal detections are leads for field verification, not "
                       "evidence of a violation. Attribution is to a ~1 km source cluster, not to a "
                       "specific factory. Near-real-time means <=3 h after overpass. Agricultural "
                       "sources that go dark reflect a change in burning practice, not a shutdown."),
    }


def _esc(v) -> str:
    return html.escape("" if v is None else str(v))


def _num(v, nd=0) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "-"
    return f"{v:,.{nd}f}" if nd else f"{int(round(v)):,}"


REPORT_CSS = """
@page { size: A4 portrait; margin: 14mm 14mm 16mm 14mm; }
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; padding: 0; background: #fff; color: #20242C;
  font: 10.5pt/1.45 "IBM Plex Sans", "Segoe UI", Helvetica, Arial, sans-serif;
  font-variant-numeric: tabular-nums; }
.page { max-width: 186mm; margin: 0 auto; padding: 10mm 0 12mm; }
@media screen { body { background: #ECE8E1; } .page { background: #fff; padding: 14mm 14mm 16mm;
  margin: 12px auto; box-shadow: 0 1px 8px rgba(0,0,0,.12); max-width: 210mm; } }
h1 { font: 700 20pt/1.15 Archivo, "Segoe UI", Helvetica, Arial, sans-serif; margin: 0 0 3pt; letter-spacing: -.01em; }
h2 { font: 700 12.5pt/1.2 Archivo, "Segoe UI", Helvetica, Arial, sans-serif; margin: 16pt 0 6pt;
  padding-bottom: 3pt; border-bottom: 1px solid #20242C; page-break-after: avoid; break-after: avoid; }
h3 { font: 600 10.5pt/1.2 Archivo, "Segoe UI", sans-serif; margin: 10pt 0 4pt; page-break-after: avoid; }
.masthead { display: flex; justify-content: space-between; align-items: flex-end; gap: 12pt;
  border-bottom: 2px solid #C2501B; padding-bottom: 6pt; margin-bottom: 8pt; }
.brand { font: 600 9pt/1 "IBM Plex Mono", Consolas, monospace; letter-spacing: .14em; text-transform: uppercase; color: #C2501B; }
.meta { font: 8.5pt/1.4 "IBM Plex Mono", Consolas, monospace; color: #5C6270; text-align: right; }
.lead { color: #5C6270; margin: 0 0 6pt; }
.banner { background: #FBEFD9; color: #6B4A00; border: 1px solid #E8C98A; border-radius: 3px;
  padding: 6pt 8pt; font-size: 9.5pt; margin: 8pt 0; }
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6pt; margin: 8pt 0; }
.stat { border: 1px solid #D9D4CB; border-radius: 3px; padding: 6pt 8pt; page-break-inside: avoid; }
.stat .k { font: 8pt/1.2 "IBM Plex Mono", Consolas, monospace; color: #5C6270; text-transform: uppercase; letter-spacing: .06em; }
.stat .v { font: 700 17pt/1.1 Archivo, "Segoe UI", sans-serif; margin-top: 2pt; }
.stat .s { font-size: 8.5pt; color: #5C6270; margin-top: 2pt; }
table { width: 100%; border-collapse: collapse; font-size: 9pt; margin: 4pt 0 6pt; }
th, td { text-align: left; padding: 3pt 5pt; border-bottom: 1px solid #E3DED5; vertical-align: top; }
th { font: 600 8pt/1.2 "IBM Plex Mono", Consolas, monospace; text-transform: uppercase; letter-spacing: .05em;
  color: #5C6270; border-bottom: 1px solid #20242C; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
td.cls { white-space: nowrap; }
tr { page-break-inside: avoid; break-inside: avoid; }
thead { display: table-header-group; }
.pill { display: inline-block; padding: 0 5pt; border-radius: 9pt; font: 600 8pt/1.5 "IBM Plex Mono", Consolas, monospace; color: #fff; }
.sev3 { background: #A8321E; } .sev2 { background: #C2501B; } .sev1 { background: #B8860B; } .sev0 { background: #8A8F98; }
.tier { font: 8pt "IBM Plex Mono", Consolas, monospace; color: #5C6270; }
.dot { display: inline-block; width: 7pt; height: 7pt; border-radius: 50%; margin-right: 4pt; vertical-align: -1pt; }
.chips { display: flex; flex-wrap: wrap; gap: 4pt 10pt; font-size: 9pt; margin: 4pt 0; }
.method { font-size: 8.5pt; color: #5C6270; margin: 2pt 0 4pt; }
.map { page-break-inside: avoid; break-inside: avoid; margin: 6pt 0; }
.grid { position: relative; width: 768px; height: 768px; max-width: 100%; aspect-ratio: 1 / 1;
  border: 1px solid #20242C; overflow: hidden; background: #E9E5DC; }
.grid img { position: absolute; width: 33.3334%; height: 33.3334%; display: block; }
.grid .m { position: absolute; width: 9px; height: 9px; margin: -4.5px 0 0 -4.5px; border-radius: 50%;
  border: 1.5px solid #fff; box-shadow: 0 0 0 1px rgba(0,0,0,.35); }
.grid .m.big { width: 13px; height: 13px; margin: -6.5px 0 0 -6.5px; }
.caption { font-size: 8.5pt; color: #5C6270; margin-top: 3pt; }
@media print { .grid { width: 150mm; height: 150mm; } table { font-size: 8.5pt; } }
td { overflow-wrap: anywhere; }
.legend { display: flex; flex-wrap: wrap; gap: 4pt 12pt; font-size: 9pt; margin: 4pt 0; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 10pt; }
footer { margin-top: 16pt; padding-top: 6pt; border-top: 1px solid #20242C; font-size: 8.5pt; color: #5C6270; }
footer ul { margin: 3pt 0 6pt 14pt; padding: 0; }
.small { font-size: 8.5pt; color: #5C6270; }
.mono { font-family: "IBM Plex Mono", Consolas, monospace; }
.nowrap { white-space: nowrap; }
.empty { color: #8A8F98; font-style: italic; padding: 4pt 0; }
"""


def _render_report(d: dict) -> str:
    st = d["state"]
    h = d["headline"]
    e = _esc
    parts: list[str] = []
    parts.append(f"<title>Industrial Thermal Activity Report — {e(st)}</title>")
    parts.append('<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">')
    parts.append(f"<style>{REPORT_CSS}</style>")
    parts.append('<div class="page">')
    parts.append(
        '<div class="masthead"><div><div class="brand">AgniDrishti · National Thermal Source Intelligence</div>'
        f"<h1>Industrial Thermal Activity Report — {e(st)}</h1>"
        f'<p class="lead">Period: {e(d["period"]["start"][:10])} to {e(d["period"]["end"][:10])} '
        f'({d["period"]["weeks"]} week{"s" if d["period"]["weeks"] != 1 else ""}) · '
        f'registry window {e(d["registry_window"]["start"])} to {e(d["registry_window"]["end"])}</p></div>'
        f'<div class="meta">generated {e(d["generated_at"])}<br>satellite-derived leads —<br>require field verification</div></div>')
    parts.append(f'<div class="banner">{e(d["disclaimer"])}</div>')

    # ---- headline stats
    live = h["live"]
    oa = h["open_alerts"]
    an = h["anomalies_recent"]
    parts.append("<h2>Headline</h2>")
    parts.append('<div class="stats">')
    parts.append(f'<div class="stat"><div class="k">Registry sources</div><div class="v">{_num(h["n_sources"])}</div>'
                 f'<div class="s">{_num(h["n_industrial"])} industrial · {_num(h["detections_registry_total"])} detections 2015-24</div></div>')
    parts.append(f'<div class="stat"><div class="k">Live detections (24 h)</div><div class="v">{_num(live["n_detections"])}</div>'
                 f'<div class="s">{_num(live["n_industrial"])} on industrial sources · snapshot {e(_fmt_date(live.get("fetched_at")))}</div></div>')
    parts.append(f'<div class="stat"><div class="k">Open alerts</div><div class="v">{_num(oa["n"])}</div>'
                 f'<div class="s">industrial {oa["by_tier"]["industrial"]} · other {oa["by_tier"]["other"]} · '
                 f'sev3 {oa["by_severity"]["3"]} / sev2 {oa["by_severity"]["2"]}</div></div>')
    parts.append(f'<div class="stat"><div class="k">Anomalies since {e(an["since"])}</div><div class="v">{_num(an["surge"] + an["dark"])}</div>'
                 f'<div class="s">{an["surge"]} surges · {an["dark"]} gone-dark runs · archive to {e(an["archive_end"])}</div></div>')
    parts.append("</div>")
    parts.append('<div class="chips">' + " ".join(
        f'<span><span class="dot" style="background:{CLASS_COLOR.get(k, "#888")}"></span>{e(CLASS_LABEL.get(k, k))}: <b>{_num(v)}</b></span>'
        for k, v in sorted(h["by_class"].items(), key=lambda kv: CLASS_ORDER.index(kv[0]) if kv[0] in CLASS_ORDER else 9)) + "</div>")
    if live["by_class"]:
        parts.append('<div class="small">Live 24 h by class: ' + ", ".join(
            f'{e(CLASS_LABEL.get(k, k))} {v}' for k, v in sorted(live["by_class"].items(), key=lambda kv: -kv[1])) + "</div>")
    parts.append(f'<p class="method">Method: {e(d["methods"]["classification"])}. Live: {e(d["methods"]["live"])}.</p>')

    # ---- map
    m = d["map"]
    parts.append("<h2>Densest industrial cluster</h2>")
    parts.append('<div class="map"><div class="grid">')
    for ry, row in enumerate(m["tiles"]):
        for rx, t in enumerate(row):
            parts.append(f'<img src="https://tile.openstreetmap.org/{t["z"]}/{t["x"]}/{t["y"]}.png" '
                         f'style="left:{rx * 33.3334:.4f}%;top:{ry * 33.3334:.4f}%" alt="" loading="eager">')
    for mk in m["markers"]:
        big = " big" if mk["n"] >= 1000 else ""
        parts.append(f'<span class="m{big}" style="left:{mk["x"] / 7.68:.3f}%;top:{mk["y"] / 7.68:.3f}%;'
                     f'background:{CLASS_COLOR.get(mk["cls"], "#888")}" title="#{mk["sid"]} {e(mk["cls"])} n={mk["n"]}"></span>')
    parts.append("</div>")
    parts.append('<div class="legend">' + " ".join(
        f'<span><span class="dot" style="background:{CLASS_COLOR[k]}"></span>{e(CLASS_LABEL[k])}</span>' for k in INDUSTRIAL)
        + '<span><span class="dot" style="background:#C7462F;width:11pt;height:11pt"></span>≥ 1,000 detections</span></div>')
    parts.append(f'<div class="caption">3×3 OpenStreetMap tiles, zoom {m["zoom"]}, centred on {m["center"]["lat"]:.3f}°N {m["center"]["lon"]:.3f}°E '
                 f'({m["cluster_sources"]} industrial sources in the densest 0.5° block); extent {m["extent"]["south"]:.2f}–{m["extent"]["north"]:.2f}°N, '
                 f'{m["extent"]["west"]:.2f}–{m["extent"]["east"]:.2f}°E; {len(m["markers"])} industrial sources shown. '
                 f'Map data © OpenStreetMap contributors (ODbL).</div></div>')

    # ---- top industrial sources
    parts.append("<h2>Top industrial sources by detections</h2>")
    if d["top_industrial"]:
        parts.append("<table><thead><tr><th>#</th><th>Source</th><th>Class</th><th>District</th>"
                     '<th class="n">Detections</th><th class="n">Months/yr</th><th class="n">Night</th>'
                     '<th class="n">FRP mean</th><th>Active</th><th>Label</th></tr></thead><tbody>')
        label_short = {"GIHS-Zenodo": "GIHS", "ClimateTRACE": "Climate TRACE", "EOG-2024": "EOG",
                       "SentinelKilnDB": "KilnDB", "distant-supervision": "model"}
        for i, r in enumerate(d["top_industrial"], 1):
            parts.append(f'<tr><td class="n">{i}</td><td>{e(r["name"] or f"source #{r["sid"]}")} <span class="small mono">#{r["sid"]}</span></td>'
                         f'<td class="cls"><span class="dot" style="background:{CLASS_COLOR.get(r["cls"], "#888")}"></span>{e(CLASS_SHORT.get(r["cls"], r["cls"]))}</td>'
                         f'<td>{e(r["district"] or "-")}</td><td class="n">{_num(r["n"])}</td><td class="n">{r["months_per_year"]:.1f}</td>'
                         f'<td class="n">{r["night_frac"] * 100:.0f}%</td><td class="n">{r["frp_mean"]:.1f} MW</td>'
                         f'<td class="nowrap small">{e(r["first_seen"][:7])} → {e(r["last_seen"])}</td>'
                         f'<td class="small">{e(label_short.get(r["label_source"] or "model", r["label_source"] or "model"))}</td></tr>')
        parts.append("</tbody></table>")
    else:
        parts.append('<p class="empty">No industrial-class sources in this state.</p>')
    parts.append(f'<p class="method">Method: {e(d["methods"]["jurisdiction"])}.</p>')

    # ---- open alerts
    parts.append(f'<h2>Open alerts in {e(st)} <span class="small">(last 24 h snapshot)</span></h2>')
    if d["open_alerts"]:
        parts.append('<table><thead><tr><th>Key</th><th>Tier</th><th>Sev</th><th>District</th><th>Nearest industrial source</th>'
                     '<th class="n">Det.</th><th class="n">Max FRP</th><th class="n">Sats</th><th>First seen</th><th>Status</th></tr></thead><tbody>')
        for a in d["open_alerts"]:
            near = f'{e(a["nearest_source_name"])} ({a["nearest_source_km"]:.1f} km)' if a.get("nearest_source_name") and a.get("nearest_source_km") is not None else "-"
            frp = f'{a["max_frp"]:.1f}' if isinstance(a.get("max_frp"), (int, float)) else "-"
            parts.append(f'<tr><td class="mono small">{e(a["key"])}</td><td class="tier">{e(a["tier"])}</td>'
                         f'<td><span class="pill sev{a["severity"]}">{a["severity"]}</span></td><td>{e(a.get("district") or "-")}</td>'
                         f'<td>{near}</td><td class="n">{_num(a.get("n_detections"))}</td><td class="n">{frp}</td>'
                         f'<td class="n">{_num(a.get("n_satellites"))}</td><td class="nowrap">{e(str(a.get("first_seen") or "")[:16].replace("T", " "))}</td>'
                         f'<td>{e(a["status"])}</td></tr>')
        parts.append("</tbody></table>")
    else:
        parts.append('<p class="empty">No open alerts inside this state in the current 24 h snapshot.</p>')
    parts.append(f'<p class="method">Method: {e(d["methods"]["alerts"])}.</p>')

    # ---- anomalies
    parts.append(f'<h2>Anomalies <span class="small">(industrial sources, months since {e(an["since"])})</span></h2>')
    if d["anomalies"]:
        parts.append('<table><thead><tr><th>Source</th><th>Class</th><th>District</th><th>Month</th>'
                     '<th class="n">Count</th><th class="n">Baseline</th><th class="n">z</th><th>Kind</th></tr></thead><tbody>')
        for a in d["anomalies"]:
            kind = a["kind"] + (f' ({a["months_dark"]} mo)' if a.get("months_dark") else "")
            parts.append(f'<tr><td>{e(a["name"] or f"source #{a["sid"]}")} <span class="small mono">#{a["sid"]}</span></td>'
                         f'<td class="cls">{e(CLASS_SHORT.get(a["cls"], a["cls"]))}</td><td>{e(a.get("district") or "-")}</td><td class="nowrap">{e(a["month"])}</td>'
                         f'<td class="n">{_num(a.get("n"))}</td><td class="n">{(a.get("baseline_mean") or 0):.1f}</td>'
                         f'<td class="n">{(a.get("z") or 0):+.1f}</td><td>{e(kind)}</td></tr>')
        parts.append("</tbody></table>")
    else:
        parts.append('<p class="empty">No anomalies recorded for this state\'s industrial sources in the window.</p>')
    parts.append(f'<p class="method">Method: {e(d["methods"]["anomalies"])}</p>')

    # ---- newly active / gone dark
    parts.append("<h2>Newly active and gone-dark sources</h2>")
    parts.append('<div class="two">')
    for title, rows in (("Newly active (first seen 2024)", d["newly_active"]), ("Gone dark (no detections in 2024)", d["gone_dark"])):
        parts.append(f"<div><h3>{e(title)} · {len(rows)} shown</h3>")
        if rows:
            parts.append('<table><thead><tr><th>Source</th><th>Class</th><th class="n">Det.</th><th>First</th><th>Last</th></tr></thead><tbody>')
            for r in rows:
                parts.append(f'<tr><td>{e(r["name"] or f"source #{r["sid"]}")}</td><td class="cls">{e(CLASS_SHORT.get(r["cls"], r["cls"]))}</td>'
                             f'<td class="n">{_num(r["n"])}</td><td class="nowrap">{e(r["first_seen"])}</td><td class="nowrap">{e(r["last_seen"])}</td></tr>')
            parts.append("</tbody></table>")
        else:
            parts.append('<p class="empty">none</p>')
        parts.append("</div>")
    parts.append("</div>")
    parts.append(f'<p class="method">Method: {e(d["methods"]["insights"])}.</p>')

    # ---- GRAP (NCR states only)
    if d.get("grap"):
        g = d["grap"]
        sites = g.get("sites") or {}
        parts.append("<h2>GRAP Stage-III/IV kiln leads (NCR districts)</h2>")
        parts.append(f'<p>Winters 2023-24 and 2024-25 had {_num(g.get("stage3plus_days_in_archive"))} Stage-III/IV days inside the detection archive. '
                     f'In the NCR part of {e(st)}: {g["kilns_ncr"]} registry kiln source{"s" if g["kilns_ncr"] != 1 else ""} '
                     f'({g["kilns_active_in_stage3plus"]} active inside a window, {_num(g["detections_in_stage3plus"])} detections)')
        if sites:
            parts.append(f'; {_num(sites["n_sites"])} SentinelKilnDB kiln sites in {_num(sites["n_cells"])} cells, of which '
                         f'{_num(sites["cells_active_in_stage3plus"])} cells had detections inside a window '
                         f'({_num(sites["detections_in_stage3plus"])} detections).</p>')
        else:
            parts.append(".</p>")
        if g["top"]:
            parts.append('<h3>Registry kiln sources</h3><table><thead><tr><th>Kiln source</th><th>District</th><th class="n">In Stage-III+</th><th class="n">Days</th><th class="n">Archive 2023-24</th></tr></thead><tbody>')
            for k in g["top"]:
                parts.append(f'<tr><td>#{k["sid"]} <span class="small mono">{k["lat"]:.3f}, {k["lon"]:.3f}</span></td><td>{e(k.get("district") or "-")}</td>'
                             f'<td class="n">{_num(k["n_in_stage3plus"])}</td><td class="n">{_num(k["days_in_stage3plus"])}</td><td class="n">{_num(k["n_total"])}</td></tr>')
            parts.append("</tbody></table>")
        if sites.get("by_district"):
            parts.append('<h3>Kiln sites by district</h3><table><thead><tr><th>District</th><th class="n">Kiln sites</th><th class="n">Cells</th>'
                         '<th class="n">Cells active in Stage-III+</th><th class="n">Detections in Stage-III+</th><th class="n">Winter detections</th></tr></thead><tbody>')
            for r in sites["by_district"]:
                parts.append(f'<tr><td>{e(r["district"])}</td><td class="n">{_num(r["n_sites"])}</td><td class="n">{_num(r["n_cells"])}</td>'
                             f'<td class="n">{_num(r["cells_active_in_stage3plus"])}</td><td class="n">{_num(r["detections_in_stage3plus"])}</td>'
                             f'<td class="n">{_num(r["detections_winter"])}</td></tr>')
            parts.append("</tbody></table>")
        parts.append('<p class="method">Kiln thermal activity overlapping a Stage-III/IV window is a lead for field verification, not a violation finding: '
                     'orders exempt kilns on approved fuels/technology, a ~1 km cell can hold several kilns or crop-residue fires, and VIIRS sees only the hottest activity. '
                     f'{e(g.get("windows_caveat") or "")} Windows and sources: /api/grap.</p>')

    # ---- footer
    parts.append("<footer><b>Methodology.</b> " + " ".join(f"{e(k.capitalize())}: {e(v)}." for k, v in d["methods"].items()))
    parts.append("<br><b>Data sources.</b><ul>" + "".join(f"<li>{e(s)}</li>" for s in d["data_sources"]) + "</ul>")
    parts.append(f"<b>Disclaimer.</b> {e(d['disclaimer'])} Report generated by AgniDrishti (SIH 2026 prototype) at {e(d['generated_at'])}.</footer>")
    parts.append("</div>")
    return "<!doctype html>\n<html lang=\"en\"><head>" + "\n".join(parts[:3]) + "</head><body>" + "\n".join(parts[3:]) + "</body></html>"


@router.get("/api/report/index")
def report_index():
    groups = _props_by_state()
    states = [{"state": st, "n_sources": len(ps),
               "n_industrial": sum(1 for p in ps if p["cls"] in INDUSTRIAL)}
              for st, ps in groups.items() if st]
    states.sort(key=lambda s: (-s["n_industrial"], -s["n_sources"], s["state"]))
    return {"states": states, "default_weeks": 1, "generated_at": _now_iso()}


@router.get("/api/report/{state}.json")
def report_json(state: str, weeks: int = Query(1, ge=1, le=52)):
    return _report_data(_resolve_state(state), weeks)


@router.get("/api/report/{state}", response_class=HTMLResponse)
def report_html(state: str, weeks: int = Query(1, ge=1, le=52)):
    data = _report_data(_resolve_state(state), weeks)
    return HTMLResponse(_render_report(data))


# ------------------------------------------------------------------ GRAP ----
@router.get("/api/grap")
def grap():
    if GRAP_PATH.exists():
        try:
            return json.loads(GRAP_PATH.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"grap_kilns.json unreadable: {e}") from e
    try:
        from pipeline.grap import STAGE_WINDOWS, NCR_DEFINITION, KILN_NOTE
    except Exception:  # noqa: BLE001
        STAGE_WINDOWS, NCR_DEFINITION, KILN_NOTE = [], "", ""
    return {"generated_at": None,
            "note": (KILN_NOTE + " (not built yet: run python -m pipeline.grap)").strip(),
            "stages": STAGE_WINDOWS, "ncr_definition": NCR_DEFINITION, "kilns": [],
            "totals": {"kilns_ncr": 0, "kilns_active_in_stage3plus": 0,
                       "detections_in_stage3plus": 0}}
