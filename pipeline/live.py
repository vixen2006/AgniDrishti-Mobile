"""Fetch last-24h detections, match them to the registry, cluster alerts.

Every detection is matched to the registry (its 0.01-deg cell or any of the
8 neighbours).  Detections in historically quiet cells are clustered into
*alerts*.  Each alert carries (ALERTS v2 contract):

  key            stable id "a_<lat3>_<lon3>" (cluster cell-centroid, 3 dp); a
                 cluster re-detected within ~1.5 km on a later refresh keeps the
                 key of the previous alerts.json row, so downstream sqlite rows
                 update instead of duplicating
  satellites     distinct platforms that saw the cluster (N20/N21/SNPP/MODIS)
  tier           "industrial" (within 10 km of a flare/heavy_industry/kiln
                 source, or inside an industrial land-use context when
                 pipeline.geo provides one) or "other"
  score 0-1      blend of proximity, multi-satellite confirmation, night,
                 max FRP and cluster size
  severity 0-3   3 = industrial & >=2 satellites & (night or FRP>15 MW);
                 2 = industrial & one of those; 1 = other & >=2 satellites;
                 0 = the rest
  reasons        plain-language list explaining the score
  state/district via pipeline.geo.assign_admin when importable, else null

Backward compatibility: every field the v1 dashboard reads (id, lat, lon,
first_seen, n_detections, max_frp, severity, nearest_source_id,
nearest_source_km, note) is still written; "id" stays the int index into the
list and live.geojson keeps alert_id / is_alert.

Feeds: pipeline.feeds.fetch_detections (MAP_KEY area API with keyless
fallback) is used when importable; otherwise the keyless regional CSVs are
fetched directly, degrading to the cached per-satellite snapshot in
data/raw/live on network failure.

Writes: data/processed/live.geojson, alerts.json, live_meta.json
Usage:  python -m pipeline.live
"""
import json
import math
import time
import urllib.request

import numpy as np
import pandas as pd
from sklearn.neighbors import BallTree

from pipeline.config import (
    RAW_LIVE, PROCESSED, BBOX, CELL, BACKGROUND_MIN, LIVE_SOURCES, ROOT,
)

KEY_MULT = 20000
EARTH_KM = 6371.0
ALERT_CLUSTER_CELLS = 2          # chebyshev distance (in cells) to merge alert dets
INDUSTRIAL_CLASSES = ("flare", "heavy_industry", "kiln")
INDUSTRIAL_RADIUS_KM = 10.0      # proximity that puts an alert in the industrial tier
KEY_REUSE_KM = 1.5               # re-detections this close inherit the previous key
PLATFORM = {"noaa20": "N20", "noaa21": "N21", "snpp": "SNPP", "modis": "MODIS"}
SAT_CODE = {"N20": "N20", "N21": "N21", "N": "SNPP", "SNPP": "SNPP",
            "A": "MODIS", "T": "MODIS", "Aqua": "MODIS", "Terra": "MODIS"}


# ---------------------------------------------------------------- helpers ---
def _load_env() -> dict:
    """KEY=VALUE pairs from .env; values are never logged."""
    env = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                env[k] = v
    return env


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def alert_key(lat: float, lon: float) -> str:
    return f"a_{lat:.3f}_{lon:.3f}"


def assess_cluster(n_det: int, max_frp: float, night: bool, n_sat: int,
                   near_km, industrial_landuse: bool = False) -> dict:
    """Tier / score / severity for one alert cluster (shared with the server).

    Score weights: proximity 0.30, satellites 0.25, night 0.15, FRP 0.15,
    detections 0.15.
    """
    near_ok = near_km is not None and not (isinstance(near_km, float) and math.isnan(near_km))
    industrial = bool((near_ok and near_km <= INDUSTRIAL_RADIUS_KM) or industrial_landuse)
    prox = max(0.0, min(1.0, 1.0 - float(near_km) / 25.0)) if near_ok else 0.0
    sats = max(0.0, min(1.0, (n_sat - 1) / 2.0))
    frp = max(0.0, min(1.0, math.log1p(max(max_frp, 0.0)) / math.log1p(100.0)))
    ndet = max(0.0, min(1.0, math.log1p(max(n_det - 1, 0)) / math.log1p(15.0)))
    score = 0.30 * prox + 0.25 * sats + 0.15 * (1.0 if night else 0.0) \
        + 0.15 * frp + 0.15 * ndet
    confirmed = n_sat >= 2
    strong = bool(night or max_frp > 15)
    if industrial and confirmed and strong:
        sev = 3
    elif industrial and (confirmed or strong):
        sev = 2
    elif confirmed:
        sev = 1
    else:
        sev = 0
    return {"tier": "industrial" if industrial else "other",
            "score": round(score, 3), "severity": sev}


def build_reasons(n_det, max_frp, night, sats, near_km, near_sid, near_name,
                  near_cls, industrial_landuse) -> list[str]:
    out = []
    if near_km is not None:
        who = near_name or f"source #{near_sid}"
        cls = (near_cls or "industrial").replace("_", " ")
        if near_km <= INDUSTRIAL_RADIUS_KM:
            out.append(f"{near_km:.1f} km from {cls} source {who} "
                       f"(within {INDUSTRIAL_RADIUS_KM:.0f} km industrial radius)")
        else:
            out.append(f"nearest industrial source {who} is {near_km:.1f} km away")
    if industrial_landuse:
        out.append("inside an industrial land-use context")
    if len(sats) >= 2:
        out.append(f"confirmed by {len(sats)} satellites ({', '.join(sats)})")
    else:
        out.append(f"seen by one satellite ({sats[0] if sats else 'unknown'}) - unconfirmed")
    if night:
        out.append("night-time detection (no solar heating; consistent with combustion)")
    if max_frp > 15:
        out.append(f"max FRP {max_frp:.1f} MW (high radiative power)")
    else:
        out.append(f"max FRP {max_frp:.1f} MW")
    out.append(f"{n_det} detection{'s' if n_det != 1 else ''} "
               "in a historically quiet 0.01-deg cell cluster")
    return out


def _geo_hooks():
    """(assign_admin, landuse_fn) from pipeline.geo if another module provides them."""
    try:
        from pipeline import geo  # noqa: WPS433 - optional dependency
    except Exception:  # noqa: BLE001 - module may not exist yet
        return None, None
    assign = getattr(geo, "assign_admin", None)
    landuse = None
    for name in ("industrial_landuse", "is_industrial_landuse",
                 "in_industrial_context", "industrial_context"):
        fn = getattr(geo, name, None)
        if callable(fn):
            landuse = fn
            break
    return (assign if callable(assign) else None), landuse


def india_mask(lats, lons, assign_admin, bg_keys_all: set) -> np.ndarray:
    """True where a point is inside India.

    The registry and background map are built from FIRMS *India* country files,
    so a cell in Sri Lanka or Bangladesh looks "historically quiet" only
    because it was never observed.  Primary test: pipeline.geo.assign_admin
    (state is not None).  Fallback without geo: the point's 0.1-deg block or one
    of its 8 neighbours holds at least one archive detection (coverage mask).
    """
    lats = np.asarray(lats, dtype=float)
    lons = np.asarray(lons, dtype=float)
    if assign_admin is not None:
        try:
            states, _ = assign_admin(lats.tolist(), lons.tolist())
            return np.array([isinstance(st, str) and bool(st) for st in states])
        except Exception as e:  # noqa: BLE001
            print(f"[live] assign_admin failed ({type(e).__name__}); coverage mask instead",
                  flush=True)
    blocks = {(int(k) // KEY_MULT // 10, (int(k) % KEY_MULT) // 10) for k in bg_keys_all}
    by = np.round(lats / CELL).astype(np.int64) // 10
    bx = np.round(lons / CELL).astype(np.int64) // 10
    return np.array([any((y + dy, x + dx) in blocks for dy in (-1, 0, 1) for dx in (-1, 0, 1))
                     for y, x in zip(by, bx)])


# ------------------------------------------------------------------ feeds ---
def fetch_snapshots() -> tuple[list[pd.DataFrame], dict]:
    """Keyless FIRMS regional 24-h CSVs, falling back to the cached snapshot."""
    RAW_LIVE.mkdir(parents=True, exist_ok=True)
    frames, status = [], {}
    for name, url in LIVE_SOURCES.items():
        dest = RAW_LIVE / f"{name}.csv"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "agnidrishti/0.1"})
            with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
                f.write(r.read())
            status[name] = "keyless_csv"
        except Exception as e:  # noqa: BLE001 - fall back to cached snapshot
            status[name] = f"cached ({type(e).__name__})" if dest.exists() else "unavailable"
        if dest.exists():
            df = pd.read_csv(dest)
            df["sat_src"] = name
            frames.append(df)
    return frames, status


def fetch_all() -> tuple[pd.DataFrame, dict, str]:
    """Detections + per-feed status + feed_primary, via pipeline.feeds when present."""
    try:
        from pipeline.feeds import fetch_detections  # noqa: WPS433
    except ImportError:
        fetch_detections = None
    if fetch_detections is not None:
        try:
            df, status = fetch_detections(BBOX, _load_env())
            status = dict(status or {})
            primary = status.pop("feed_primary", "map_key_api")
            if df is not None and len(df):
                return df, status, primary
            print("[live] feeds returned no rows; using keyless CSVs", flush=True)
        except Exception as e:  # noqa: BLE001 - never let the feed module break the refresh
            print(f"[live] pipeline.feeds failed ({type(e).__name__}); using keyless CSVs",
                  flush=True)
    frames, status = fetch_snapshots()
    if not frames:
        raise SystemExit("no live data and no cached snapshots")
    return pd.concat(frames, ignore_index=True), status, "keyless_csv"


# ------------------------------------------------------------------- main ---
def run(write: bool = True) -> dict:
    """Fetch, classify and cluster. Returns the payload; writes it only when
    `write` is set, so a read-only host (Vercel) can call this too.
    """
    df, status, feed_primary = fetch_all()

    w, s, e, n = BBOX
    df = df[(df.longitude >= w) & (df.longitude <= e)
            & (df.latitude >= s) & (df.latitude <= n)].copy()
    df = df.drop_duplicates(subset=["latitude", "longitude", "acq_date", "acq_time",
                                    "satellite"])
    df["frp"] = pd.to_numeric(df.frp, errors="coerce").fillna(0.0)
    df["acq_dt"] = (df.acq_date.astype(str) + "T"
                    + df.acq_time.astype(int).astype(str).str.zfill(4)
                    .str.replace(r"(\d\d)(\d\d)", r"\1:\2", regex=True) + ":00Z")
    if "sat_src" in df.columns:
        df["platform"] = df.sat_src.map(PLATFORM)
    else:
        df["platform"] = None
    df["platform"] = df.platform.fillna(df.satellite.astype(str).map(SAT_CODE)) \
        .fillna(df.satellite.astype(str))
    df["cy"] = np.round(df.latitude / CELL).astype(np.int64)
    df["cx"] = np.round(df.longitude / CELL).astype(np.int64)
    df["key"] = df.cy * KEY_MULT + df.cx

    cells = pd.read_csv(PROCESSED / "cells_index.csv")
    key_to_sid = dict(zip(cells.key, cells.sid))
    bg = pd.read_csv(PROCESSED / "background_cells.csv")
    bg_keys = set(bg.loc[bg.n >= BACKGROUND_MIN, "key"])
    bg_keys_all = set(bg.key)

    neigh = [dy * KEY_MULT + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)]

    def lookup_sid(k: int):
        for off in neigh:
            sid = key_to_sid.get(k + off)
            if sid is not None:
                return sid
        return None

    # quiet = no meaningful historical activity within a 5x5 cell (~5 km) window
    quiet_offs = [dy * KEY_MULT + dx for dy in range(-2, 3) for dx in range(-2, 3)]

    def is_quiet(k: int) -> bool:
        return not any((k + off) in bg_keys for off in quiet_offs)

    df["source_id"] = df.key.map(lookup_sid)

    src = pd.read_csv(PROCESSED / "sources_classified.csv",
                      usecols=["sid", "cls", "lat", "lon", "name"])
    sid_cls = dict(zip(src.sid, src.cls))
    sid_name = {int(r.sid): (r.name if isinstance(r.name, str) else None)
                for r in src.itertuples()}
    df["cls"] = df.source_id.map(sid_cls).fillna("new")

    # previous alerts: their keys are inherited by nearby re-detections
    prev_path = PROCESSED / "alerts.json"
    prev = []
    if prev_path.exists():
        try:
            prev = [a for a in json.loads(prev_path.read_text()) if a.get("key")]
        except Exception:  # noqa: BLE001 - a corrupt file just loses key continuity
            prev = []
    prev_tree = BallTree(np.radians([[a["lat"], a["lon"]] for a in prev]),
                         metric="haversine") if prev else None

    assign_admin, landuse_fn = _geo_hooks()

    # ---- alerts: cluster detections in historically quiet cells ------------
    new = df[df.source_id.isna()].copy()
    new = new[new.key.map(is_quiet)]
    n_quiet = int(len(new))
    if len(new):
        inside = india_mask(new.latitude.values, new.longitude.values, assign_admin, bg_keys_all)
        new = new[inside]
    n_outside_india = n_quiet - int(len(new))
    alerts: list[dict] = []
    df["alert_id"] = None
    df["alert_key"] = None
    df["is_alert"] = False
    if len(new):
        parent: dict[int, int] = {}

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        keys = new.key.tolist()
        for k in keys:
            parent.setdefault(k, k)
        offs = [dy * KEY_MULT + dx
                for dy in range(-ALERT_CLUSTER_CELLS, ALERT_CLUSTER_CELLS + 1)
                for dx in range(-ALERT_CLUSTER_CELLS, ALERT_CLUSTER_CELLS + 1)]
        keyset = set(keys)
        for k in keyset:
            for off in offs:
                if (k + off) in keyset:
                    union(k, k + off)
        new["cluster"] = [find(k) for k in new.key]

        ind = src[src.cls.isin(INDUSTRIAL_CLASSES)].reset_index(drop=True)
        tree = BallTree(np.radians(ind[["lat", "lon"]].values), metric="haversine") \
            if len(ind) else None

        clusters = []
        for _, grp in new.groupby("cluster"):
            lat, lon = float(grp.latitude.mean()), float(grp.longitude.mean())
            # cell-centroid (quantised to the 0.01-deg grid) gives a steadier key
            clat = float((grp.cy * CELL).mean())
            clon = float((grp.cx * CELL).mean())
            sats = sorted(set(grp.platform.dropna().astype(str)))
            clusters.append({
                "grp": grp, "lat": lat, "lon": lon, "clat": clat, "clon": clon,
                "max_frp": float(grp.frp.max()), "n_det": int(len(grp)),
                "night": bool((grp.daynight == "N").any()), "sats": sats,
                "first_seen": str(grp.acq_dt.min()), "last_seen": str(grp.acq_dt.max()),
            })

        # optional industrial land-use context (only if pipeline.geo offers it)
        landuse_flags = [False] * len(clusters)
        if landuse_fn is not None and clusters:
            try:
                res = landuse_fn([c["lat"] for c in clusters], [c["lon"] for c in clusters])
                landuse_flags = [bool(x) for x in res]
            except Exception as e:  # noqa: BLE001
                print(f"[live] landuse lookup failed ({type(e).__name__}); proximity only",
                      flush=True)

        kept = []
        for c, lu in zip(clusters, landuse_flags):
            near_sid = near_km = near_name = near_cls = None
            if tree is not None:
                d, ix = tree.query(np.radians([[c["lat"], c["lon"]]]), k=1)
                near_km = round(float(d[0][0]) * EARTH_KM, 1)
                row = ind.iloc[int(ix[0][0])]
                near_sid = int(row.sid)
                near_name = sid_name.get(near_sid)
                near_cls = str(row.cls)
            a = assess_cluster(c["n_det"], c["max_frp"], c["night"], len(c["sats"]),
                               near_km, lu)
            industrial = a["tier"] == "industrial"
            # noise floor: a lone faint daytime pixel far from industry is background
            if not (industrial or c["n_det"] >= 2 or c["night"] or len(c["sats"]) >= 2
                    or c["max_frp"] >= 10):
                continue
            if a["severity"] == 3:
                note = "abnormal thermal event near known industrial source"
            elif industrial:
                note = "new thermal activity within 10 km of a known industrial source"
            else:
                note = "new thermal activity in a historically quiet area"
            alert = {
                "id": None,
                "key": alert_key(c["clat"], c["clon"]),
                "lat": round(c["lat"], 4), "lon": round(c["lon"], 4),
                "first_seen": c["first_seen"], "last_seen": c["last_seen"],
                "n_detections": c["n_det"], "max_frp": round(c["max_frp"], 1),
                "satellites": c["sats"], "n_satellites": len(c["sats"]),
                "night": c["night"],
                "tier": a["tier"], "score": a["score"], "severity": a["severity"],
                "reasons": build_reasons(c["n_det"], c["max_frp"], c["night"], c["sats"],
                                         near_km, near_sid, near_name, near_cls, lu),
                "nearest_source_id": near_sid, "nearest_source_name": near_name,
                "nearest_source_km": near_km, "industrial_landuse": bool(lu),
                "state": None, "district": None,
                "note": note,
            }
            kept.append((alert, c["grp"]))

        # ---- key continuity with the previous refresh ----------------------
        if prev_tree is not None and kept:
            pts = np.radians([[a["lat"], a["lon"]] for a, _ in kept])
            d, ix = prev_tree.query(pts, k=1)
            cands = sorted(((float(d[i][0]) * EARTH_KM, i, int(ix[i][0]))
                            for i in range(len(kept))), key=lambda t: t[0])
            taken: set[str] = set()
            for km, i, j in cands:
                pk = prev[j]["key"]
                if km <= KEY_REUSE_KM and pk not in taken:
                    kept[i][0]["key"] = pk
                    taken.add(pk)
        seen: set[str] = set()
        for a, _ in kept:
            k = a["key"]
            while k in seen:
                k += "x"
            a["key"] = k
            seen.add(k)

        # ---- jurisdiction (optional) ---------------------------------------
        if assign_admin is not None and kept:
            try:
                states, districts = assign_admin([a["lat"] for a, _ in kept],
                                                 [a["lon"] for a, _ in kept])
                for (a, _), st, di in zip(kept, states, districts):
                    a["state"] = st if isinstance(st, str) else None
                    a["district"] = di if isinstance(di, str) else None
            except Exception as e:  # noqa: BLE001
                print(f"[live] assign_admin failed ({type(e).__name__}); state/district null",
                      flush=True)

        kept.sort(key=lambda t: (-t[0]["severity"], -t[0]["score"], -t[0]["max_frp"]))
        key_to_alert: dict[int, int] = {}
        key_to_akey: dict[int, str] = {}
        for i, (a, grp) in enumerate(kept):
            a["id"] = i
            alerts.append(a)
            for k in grp.key.tolist():
                key_to_alert[k] = i
                key_to_akey[k] = a["key"]
        df["alert_id"] = df.key.map(key_to_alert)
        df["alert_key"] = df.key.map(key_to_akey)
        df["is_alert"] = df.alert_id.notna() & df.source_id.isna()

    feats = [{
        "type": "Feature",
        "geometry": {"type": "Point",
                     "coordinates": [round(float(r.longitude), 4),
                                     round(float(r.latitude), 4)]},
        "properties": {
            "acq_datetime": r.acq_dt, "frp": round(float(r.frp), 1),
            "satellite": str(r.satellite), "platform": str(r.platform),
            "daynight": str(r.daynight),
            "cls": r.cls,
            "source_id": int(r.source_id) if pd.notna(r.source_id) else None,
            "is_alert": bool(r.is_alert),
            "alert_id": int(r.alert_id) if pd.notna(r.alert_id) else None,
            "alert_key": r.alert_key if isinstance(r.alert_key, str) else None,
        },
    } for r in df.itertuples()]

    geojson = {"type": "FeatureCollection", "features": feats}
    by_tier = {"industrial": sum(a["tier"] == "industrial" for a in alerts),
               "other": sum(a["tier"] == "other" for a in alerts)}
    by_sev = {str(s): sum(a["severity"] == s for a in alerts) for s in (0, 1, 2, 3)}
    meta = {
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "n_detections": int(len(df)), "n_alerts": len(alerts),
        "feeds": status, "feed_primary": feed_primary,
        "by_class": df.cls.value_counts().to_dict(),
        "by_tier": by_tier, "by_severity": by_sev,
        "n_alert_detections": int(df.is_alert.sum()),
        "n_quiet_outside_india": n_outside_india,
        "jurisdiction": assign_admin is not None,
    }

    if write:
        (PROCESSED / "live.geojson").write_text(json.dumps(geojson))
        (PROCESSED / "alerts.json").write_text(json.dumps(alerts, indent=1))
        (PROCESSED / "live_meta.json").write_text(json.dumps(meta, indent=1))

    return {"geojson": geojson, "alerts": alerts, "meta": meta}


def main() -> None:
    print(json.dumps(run(write=True)["meta"], indent=1), flush=True)


if __name__ == "__main__":
    main()
