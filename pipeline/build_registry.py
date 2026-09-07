"""Build the persistent-source registry from FIRMS annual India archives.

Reads every ``*_India.csv`` in data/raw/firms, aggregates detections onto
0.01-degree cells, merges adjacent active cells into *sources* via connected
components, and writes:

  data/processed/sources.csv           one row per source, with temporal features
  data/processed/source_monthly.csv    per-source detections per calendar month
  data/processed/cells_index.csv       cell -> source_id lookup for the live path
  data/processed/background_cells.csv  historical activity map (for alerting)
  data/processed/registry_meta.json    row counts, thresholds, input files

Usage: python -m pipeline.build_registry
"""
import json
import sys
import time
import numpy as np
import pandas as pd
from pipeline.config import (
    RAW_FIRMS, PROCESSED, BBOX, CELL, MIN_CELL_DETECTIONS, BACKGROUND_MIN,
    CORE_CELL_DETECTIONS, MAX_COMPONENT_CELLS, SPLIT_BLOCK,
)

WANTED = ["latitude", "longitude", "acq_date", "acq_time", "satellite",
          "frp", "daynight", "type", "confidence"]
# cell key packing: cy in [600, 3750], cx in [6800, 9750] at CELL=0.01
KEY_MULT = 20000


def cell_key(cy: np.ndarray, cx: np.ndarray) -> np.ndarray:
    return cy.astype(np.int64) * KEY_MULT + cx.astype(np.int64)


def load_archives() -> pd.DataFrame:
    frames = []
    files = sorted(RAW_FIRMS.glob("*_India.csv"))
    if not files:
        sys.exit("no archive files in data/raw/firms - run pipeline.download_firms first")
    for f in files:
        head = pd.read_csv(f, nrows=0)
        usecols = [c for c in WANTED if c in head.columns]
        df = pd.read_csv(f, usecols=usecols, dtype={
            "latitude": np.float64, "longitude": np.float64, "frp": np.float32,
            "acq_time": np.int16, "satellite": "category", "daynight": "category",
            "confidence": "category",
        })
        if "type" not in df.columns:
            df["type"] = np.int8(-1)
        else:
            df["type"] = df["type"].fillna(-1).astype(np.int8)
        frames.append(df)
        print(f"  {f.name}: {len(df):,} rows", flush=True)
    df = pd.concat(frames, ignore_index=True)
    del frames
    return df


def main() -> None:
    t0 = time.time()
    PROCESSED.mkdir(parents=True, exist_ok=True)
    print("loading archives...", flush=True)
    df = load_archives()
    print(f"total detections: {len(df):,}", flush=True)

    w, s, e, n = BBOX
    df = df[(df.longitude >= w) & (df.longitude <= e) &
            (df.latitude >= s) & (df.latitude <= n)].copy()

    df["cy"] = np.round(df.latitude / CELL).astype(np.int32)
    df["cx"] = np.round(df.longitude / CELL).astype(np.int32)
    df["key"] = cell_key(df.cy.values, df.cx.values)
    d = pd.to_datetime(df.acq_date, format="%Y-%m-%d")
    df["year"] = d.dt.year.astype(np.int16)
    df["moy"] = d.dt.month.astype(np.int8)
    df["ym"] = (df.year.astype(np.int32) * 100 + df.moy).astype(np.int32)
    df["date_i"] = (df.year.astype(np.int32) * 10000 + df.moy.astype(np.int32) * 100
                    + d.dt.day.astype(np.int32))
    df["night"] = (df.daynight == "N")
    del d

    # ---- background activity map (all cells) -------------------------------
    bg = df.groupby("key", sort=False).size().rename("n").reset_index()
    bg[bg.n >= BACKGROUND_MIN].to_csv(PROCESSED / "background_cells.csv", index=False)
    print(f"background cells (n>={BACKGROUND_MIN}): {(bg.n >= BACKGROUND_MIN).sum():,} "
          f"of {len(bg):,} active cells", flush=True)

    # ---- registry cells and two-tier connected components ------------------
    # Cores (dense cells) merge through adjacency; border cells attach to an
    # adjacent core component but never bridge two components. Oversized
    # components are regions (agricultural belts) and get split into blocks.
    counts = dict(zip(bg.key, bg.n))
    reg_keys = set(bg.loc[bg.n >= MIN_CELL_DETECTIONS, "key"].tolist())
    core_keys = set(bg.loc[bg.n >= CORE_CELL_DETECTIONS, "key"].tolist())
    print(f"registry cells (n>={MIN_CELL_DETECTIONS}): {len(reg_keys):,} "
          f"(cores n>={CORE_CELL_DETECTIONS}: {len(core_keys):,})", flush=True)

    parent: dict[int, int] = {}

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for k in core_keys:
        parent[k] = k
    neigh = [dy * KEY_MULT + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)
             if (dy, dx) != (0, 0)]
    for k in core_keys:
        for off in neigh:
            if (k + off) in core_keys:
                union(k, k + off)

    # border cells: attach to the strongest adjacent core's component; a border
    # cell with no adjacent core stays background (recurring field burns are
    # not sources - they already suppress false alerts via background_cells)
    key_to_root: dict[int, int] = {k: find(k) for k in core_keys}
    for k in reg_keys - core_keys:
        best = None
        for off in neigh:
            nb = k + off
            if nb in core_keys and (best is None or counts[nb] > counts[best]):
                best = nb
        if best is not None:
            key_to_root[k] = find(best)

    # split oversized components into SPLIT_BLOCK x SPLIT_BLOCK cell blocks
    comp_sizes: dict[int, int] = {}
    for r in key_to_root.values():
        comp_sizes[r] = comp_sizes.get(r, 0) + 1
    key_to_sid: dict[int, int] = {}
    group_to_sid: dict[tuple, int] = {}
    n_split = 0
    for k, r in key_to_root.items():
        if comp_sizes[r] > MAX_COMPONENT_CELLS:
            cy, cx = divmod(k, KEY_MULT)
            group = (r, cy // SPLIT_BLOCK, cx // SPLIT_BLOCK)
            n_split += 1
        else:
            group = (r,)
        if group not in group_to_sid:
            group_to_sid[group] = len(group_to_sid)
        key_to_sid[k] = group_to_sid[group]
    n_sources = len(group_to_sid)
    n_regions = len({g for g in group_to_sid if len(g) == 3})
    print(f"sources: {n_sources:,} ({n_regions:,} are block-split regional cells "
          f"from {sum(1 for s in comp_sizes.values() if s > MAX_COMPONENT_CELLS)} "
          f"oversized components)", flush=True)

    pd.DataFrame({"key": list(key_to_sid), "sid": list(key_to_sid.values())}) \
        .to_csv(PROCESSED / "cells_index.csv", index=False)

    # ---- source-level features from the detections in registry cells -------
    df["sid"] = df.key.map(key_to_sid).astype("float64")
    dd = df[df.sid.notna()].copy()
    dd["sid"] = dd.sid.astype(np.int32)
    del df
    print(f"detections inside registry sources: {len(dd):,}", flush=True)

    g = dd.groupby("sid", sort=True)
    src = pd.DataFrame({
        "n": g.size(),
        "lat": g.latitude.mean(),
        "lon": g.longitude.mean(),
        "night_n": g.night.sum(),
        "frp_mean": g.frp.mean(),
        "frp_max": g.frp.max(),
        "first_seen": g.date_i.min(),
        "last_seen": g.date_i.max(),
        "ym_active": g.ym.nunique(),
        "years_active": g.year.nunique(),
        "area_cells": g.key.nunique(),
        "type2_n": g["type"].apply(lambda x: int((x == 2).sum())),
        "type0_n": g["type"].apply(lambda x: int((x == 0).sum())),
        "typed_n": g["type"].apply(lambda x: int((x >= 0).sum())),
    })
    src["night_frac"] = src.night_n / src.n
    src["months_per_year"] = src.ym_active / src.years_active
    src["type2_frac"] = np.where(src.typed_n > 0, src.type2_n / src.typed_n, np.nan)
    src["type0_frac"] = np.where(src.typed_n > 0, src.type0_n / src.typed_n, np.nan)
    src["dets_per_ym"] = src.n / src.ym_active

    moy = dd.groupby(["sid", "moy"], sort=True).size().unstack(fill_value=0)
    moy = moy.reindex(columns=range(1, 13), fill_value=0)
    season = moy.div(moy.sum(axis=1), axis=0)
    src[[f"m{i:02d}" for i in range(1, 13)]] = season
    top2 = np.sort(season.values, axis=1)[:, -2:].sum(axis=1)
    src["season_top2"] = top2
    p = season.values + 1e-12
    src["season_entropy"] = -(p * np.log(p)).sum(axis=1)

    sid_is_region = {sid: len(g) == 3 for g, sid in group_to_sid.items()}
    src["is_region"] = src.index.map(sid_is_region).fillna(False)

    src.index.name = "sid"
    src.reset_index().to_csv(PROCESSED / "sources.csv", index=False)

    monthly = dd.groupby(["sid", "ym"], sort=True).size().rename("n").reset_index()
    monthly.to_csv(PROCESSED / "source_monthly.csv", index=False)

    meta = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "total_detections": int(len(dd)),
        "n_sources": int(n_sources),
        "registry_cells": int(len(reg_keys)),
        "min_cell_detections": MIN_CELL_DETECTIONS,
        "cell_deg": CELL,
        "input_files": [f.name for f in sorted(RAW_FIRMS.glob("*_India.csv"))],
        "elapsed_s": round(time.time() - t0, 1),
    }
    (PROCESSED / "registry_meta.json").write_text(json.dumps(meta, indent=1))
    print(f"done in {meta['elapsed_s']}s -> {n_sources:,} sources, "
          f"{len(monthly):,} monthly rows", flush=True)


if __name__ == "__main__":
    main()
