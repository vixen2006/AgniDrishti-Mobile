"""Administrative geography for AgniDrishti: which state / district is a point in?

Boundaries: geoBoundaries IND_ADM1 (36 states/UTs) and IND_ADM2 (735 districts),
data/raw/boundaries/*.geojson (ODbL).  ADM2 carries no parent-state attribute,
so each district is attached to the state containing its representative point.

Public API
----------
assign_admin(lats, lons) -> (states, districts)   lists of str|None, one per point
norm_name(s)              -> ASCII, diacritic-free admin name ("Bihar" from "Bihār")
state_geoms() / district_geoms()                  cached shapely geometries
simplified_states_fc() / simplified_districts_fc() light GeoJSON for the map

Point-in-polygon uses shapely 2 STRtree with a vectorised `within` predicate;
points that fall just outside every polygon (coastline jitter, 0.01-deg cell
centroids) are snapped to the nearest polygon within SNAP_DEG (~2 km).  Offshore
flares further out than that stay unassigned (state=None).

CLI:  python -m pipeline.geo
  writes data/processed/source_jurisdiction.csv   (sid,state,district)
         data/processed/boundaries/states_simplified.geojson
         data/processed/boundaries/districts_simplified.geojson
         data/processed/boundaries/adm_cache.pkl   (WKB cache -> fast startup)
"""
from __future__ import annotations

import json
import pickle
import threading
import time
import unicodedata
from pathlib import Path

import numpy as np

try:
    import shapely
    from shapely import STRtree
    from shapely.geometry import shape, mapping
except ImportError as e:  # pragma: no cover - shapely is a hard dependency here
    raise ImportError("pipeline.geo needs shapely:  pip install shapely") from e

from pipeline.config import DATA, PROCESSED

BOUNDARIES_RAW = DATA / "raw" / "boundaries"
BOUNDARIES_OUT = PROCESSED / "boundaries"
ADM1_PATH = BOUNDARIES_RAW / "IND_ADM1.geojson"
ADM2_PATH = BOUNDARIES_RAW / "IND_ADM2.geojson"
CACHE_PATH = BOUNDARIES_OUT / "adm_cache.pkl"
STATES_SIMPLE = BOUNDARIES_OUT / "states_simplified.geojson"
DISTRICTS_SIMPLE = BOUNDARIES_OUT / "districts_simplified.geojson"
JURISDICTION_CSV = PROCESSED / "source_jurisdiction.csv"

SNAP_DEG = 0.02          # snap tolerance for points just outside every polygon
SIMPLIFY_DEG = 0.01      # Douglas-Peucker tolerance for the map boundaries
MIN_PART_AREA_DEG2 = 2e-4  # drop islets smaller than this after simplification
CACHE_VERSION = 2

_lock = threading.Lock()
_cache: dict = {}


def norm_name(s: str | None) -> str | None:
    """Strip diacritics ('Jhārkhand' -> 'Jharkhand') and collapse whitespace."""
    if s is None:
        return None
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.split())


# ---------------------------------------------------------------- loading ----
def _read_geojson(path: Path) -> list[tuple[str, object]]:
    with open(path, encoding="utf-8") as f:
        fc = json.load(f)
    out = []
    for feat in fc["features"]:
        geom = shape(feat["geometry"])
        if geom.is_empty:
            continue
        if not geom.is_valid:
            geom = shapely.make_valid(geom)
        out.append((norm_name(feat["properties"]["shapeName"]), geom))
    return out


def _build_cache() -> dict:
    t0 = time.time()
    states = _read_geojson(ADM1_PATH)
    districts = _read_geojson(ADM2_PATH)
    s_names = [n for n, _ in states]
    s_geoms = [g for _, g in states]
    tree = STRtree(s_geoms)
    # attach each district to the state containing its representative point
    reps = [g.representative_point() for _, g in districts]
    idx_pts, idx_polys = tree.query(reps, predicate="within")
    d_state = [None] * len(districts)
    for pi, si in zip(idx_pts, idx_polys):
        d_state[pi] = s_names[si]
    missing = [i for i, s in enumerate(d_state) if s is None]
    if missing:
        near = tree.nearest([reps[i] for i in missing])
        for i, si in zip(missing, near):
            d_state[i] = s_names[si]
    cache = {
        "version": CACHE_VERSION,
        "state_names": s_names,
        "state_wkb": [shapely.to_wkb(g) for g in s_geoms],
        "district_names": [n for n, _ in districts],
        "district_state": d_state,
        "district_wkb": [shapely.to_wkb(g) for _, g in districts],
    }
    BOUNDARIES_OUT.mkdir(parents=True, exist_ok=True)
    with open(CACHE_PATH, "wb") as f:
        pickle.dump(cache, f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"[geo] built boundary cache: {len(s_names)} states, "
          f"{len(districts)} districts in {time.time() - t0:.1f}s", flush=True)
    return cache


def _load() -> dict:
    """Load (once per process) the boundary geometries + STRtrees."""
    if _cache:
        return _cache
    with _lock:
        if _cache:
            return _cache
        raw = None
        if CACHE_PATH.exists():
            try:
                with open(CACHE_PATH, "rb") as f:
                    raw = pickle.load(f)
                if raw.get("version") != CACHE_VERSION:
                    raw = None
            except Exception:  # noqa: BLE001 - corrupt cache -> rebuild
                raw = None
        if raw is None:
            raw = _build_cache()
        s_geoms = list(shapely.from_wkb(raw["state_wkb"]))
        d_geoms = list(shapely.from_wkb(raw["district_wkb"]))
        _cache.update({
            "state_names": raw["state_names"],
            "state_geoms": s_geoms,
            "state_tree": STRtree(s_geoms),
            "district_names": raw["district_names"],
            "district_state": raw["district_state"],
            "district_geoms": d_geoms,
            "district_tree": STRtree(d_geoms),
        })
    return _cache


def state_names() -> list[str]:
    return list(_load()["state_names"])


def state_geoms() -> dict[str, object]:
    c = _load()
    return dict(zip(c["state_names"], c["state_geoms"]))


def district_geoms(state: str | None = None) -> list[tuple[str, str, object]]:
    """[(state, district, geom)] optionally filtered to one state."""
    c = _load()
    out = []
    for st, name, g in zip(c["district_state"], c["district_names"], c["district_geoms"]):
        if state is None or st == state:
            out.append((st, name, g))
    return out


# ------------------------------------------------------------- assignment ----
def _assign(points, tree, snap: float) -> np.ndarray:
    """Index of the containing polygon per point, else nearest within snap, else -1."""
    n = len(points)
    out = np.full(n, -1, dtype=np.int64)
    if n == 0:
        return out
    idx_pts, idx_polys = tree.query(points, predicate="within")
    out[idx_pts] = idx_polys  # last write wins on (rare) overlapping polygons
    miss = np.flatnonzero(out < 0)
    if len(miss) and snap > 0:
        sub = [points[i] for i in miss]
        near_pts, near_polys = tree.query_nearest(sub, max_distance=snap,
                                                  return_distance=False,
                                                  all_matches=False)
        out[miss[near_pts]] = near_polys
    return out


def assign_admin(lats, lons, snap_deg: float = SNAP_DEG) -> tuple[list, list]:
    """Return (states, districts) for parallel lat/lon sequences; None when outside."""
    lats = np.asarray(lats, dtype=float)
    lons = np.asarray(lons, dtype=float)
    if lats.shape != lons.shape:
        raise ValueError("lats and lons must have the same length")
    c = _load()
    ok = np.isfinite(lats) & np.isfinite(lons)
    pts = shapely.points(np.where(ok, lons, 0.0), np.where(ok, lats, 0.0))
    s_idx = _assign(pts, c["state_tree"], snap_deg)
    d_idx = _assign(pts, c["district_tree"], snap_deg)
    states, districts = [], []
    for i in range(len(pts)):
        if not ok[i]:
            states.append(None)
            districts.append(None)
            continue
        st = c["state_names"][s_idx[i]] if s_idx[i] >= 0 else None
        di = None
        if d_idx[i] >= 0:
            # trust the district only when it agrees with the state assignment
            d_state = c["district_state"][d_idx[i]]
            if st is None:
                st = d_state
            if d_state == st:
                di = c["district_names"][d_idx[i]]
        states.append(st)
        districts.append(di)
    return states, districts


def assign_state(lats, lons) -> list:
    return assign_admin(lats, lons)[0]


# ------------------------------------------------------- simplified output ----
def _simplify(geom, tol: float = SIMPLIFY_DEG, min_area: float = MIN_PART_AREA_DEG2):
    g = geom.simplify(tol, preserve_topology=True)
    if g.geom_type == "MultiPolygon":
        parts = [p for p in g.geoms if p.area >= min_area]
        if parts:
            g = shapely.MultiPolygon(parts) if len(parts) > 1 else parts[0]
    if g.is_empty:  # never ship an empty geometry - fall back to the convex hull
        g = geom.convex_hull
    if not g.is_valid:
        g = shapely.make_valid(g)
    return shapely.set_precision(g, 1e-4)


def _round_coords(obj, nd=4):
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(v), nd) for v in obj]
        return [_round_coords(o, nd) for o in obj]
    return obj


def _polygonal(g):
    """Keep only polygonal parts (make_valid can emit GeometryCollections)."""
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    parts = [p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon")]
    if not parts:
        return g.convex_hull
    return shapely.union_all(parts)


def simplified_states_fc() -> dict:
    """GeoJSON FC of simplified state polygons; properties {"state": name}."""
    feats = []
    for name, g in state_geoms().items():
        gs = _polygonal(_simplify(g))
        geom = mapping(gs)
        geom["coordinates"] = _round_coords(geom["coordinates"])
        feats.append({"type": "Feature", "properties": {"state": name},
                      "geometry": geom})
    return {"type": "FeatureCollection", "features": feats}


def simplified_districts_fc() -> dict:
    """GeoJSON FC of simplified districts; properties {"state", "district"}."""
    feats = []
    for st, name, g in district_geoms():
        gs = _polygonal(_simplify(g, min_area=MIN_PART_AREA_DEG2 / 4))
        geom = mapping(gs)
        geom["coordinates"] = _round_coords(geom["coordinates"])
        feats.append({"type": "Feature",
                      "properties": {"state": st, "district": name},
                      "geometry": geom})
    return {"type": "FeatureCollection", "features": feats}


def write_simplified() -> None:
    BOUNDARIES_OUT.mkdir(parents=True, exist_ok=True)
    for path, fc in ((STATES_SIMPLE, simplified_states_fc()),
                     (DISTRICTS_SIMPLE, simplified_districts_fc())):
        txt = json.dumps(fc, separators=(",", ":"))
        path.write_text(txt, encoding="utf-8")
        empties = sum(1 for f in fc["features"] if not f["geometry"]["coordinates"])
        print(f"[geo] {path.name}: {len(fc['features'])} features, "
              f"{len(txt) / 1e6:.2f} MB, {empties} empty", flush=True)


# ---------------------------------------------------------------------- CLI ----
def main() -> None:
    import pandas as pd

    t0 = time.time()
    if CACHE_PATH.exists():  # CLI always rebuilds from the raw boundaries
        CACHE_PATH.unlink()
    _load()
    src = pd.read_csv(PROCESSED / "sources_classified.csv",
                      usecols=["sid", "lat", "lon"])
    states, districts = assign_admin(src.lat.values, src.lon.values)
    out = pd.DataFrame({"sid": src.sid.astype(int), "state": states,
                        "district": districts})
    out.to_csv(JURISDICTION_CSV, index=False)
    n_un = int(out.state.isna().sum())
    print(f"[geo] {len(out)} sources -> {JURISDICTION_CSV.name}; "
          f"unassigned {n_un}; districts missing "
          f"{int(out.district.isna().sum()) - n_un} (assigned state only)",
          flush=True)
    print(out.state.value_counts().head(12).to_string(), flush=True)
    write_simplified()
    print(f"[geo] done in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
