"""Cross-sensor confirmation of registry sources with MODIS (Terra + Aqua).

The registry is built from VIIRS (375 m).  MODIS (1 km, independent sensor
and orbit) sees the same persistent sources, so per source we compute:

  modis_n             total MODIS detections 2015-2024 landing on the source's
                      registry cells or their 8 neighbours (3x3 cells, ~1 km
                      tolerance - one MODIS pixel)
  modis_confirm_frac  fraction of the source's ACTIVE VIIRS months (from
                      source_monthly.csv) that also carry >=1 MODIS detection
                      in that same calendar month

Detections are assigned to at most one source: an exact registry cell beats a
neighbour cell; a neighbour cell claimed by two sources goes to the lower sid
(deterministic).

Writes data/processed/modis_confirm.csv (sid, modis_n, modis_confirm_frac),
merges both columns into sources_classified.csv (idempotent - existing
columns are replaced), and prints the per-class distribution.
Usage: python -m pipeline.modis_confirm
"""
from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd

from pipeline.config import BBOX, CELL, PROCESSED, RAW_FIRMS, YEARS

KEY_MULT = 20000
NEIGH = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]


def dilated_lookup(cells: pd.DataFrame) -> pd.Series:
    """dilated cell key -> sid, exact cells first, then 8-neighbours."""
    parts = []
    for _prio, (dy, dx) in enumerate(sorted(NEIGH, key=lambda d: d != (0, 0))):
        parts.append(pd.DataFrame({
            "key": cells.key.values + dy * KEY_MULT + dx,
            "sid": cells.sid.values,
            "prio": 0 if (dy, dx) == (0, 0) else 1,
        }))
    lut = pd.concat(parts, ignore_index=True)
    lut = lut.sort_values(["key", "prio", "sid"]).drop_duplicates("key", keep="first")
    return pd.Series(lut.sid.values, index=lut.key.values)


def load_modis(years=YEARS) -> pd.DataFrame:
    frames = []
    w, s, e, n = BBOX
    for y in years:
        f = RAW_FIRMS / f"modis_{y}_India.csv"
        if not f.exists():
            print(f"  missing {f.name} - skipped", flush=True)
            continue
        df = pd.read_csv(f, usecols=["latitude", "longitude", "acq_date"])
        df = df[(df.longitude >= w) & (df.longitude <= e)
                & (df.latitude >= s) & (df.latitude <= n)]
        d = pd.to_datetime(df.acq_date, format="%Y-%m-%d")
        frames.append(pd.DataFrame({
            "key": (np.round(df.latitude / CELL).astype(np.int64) * KEY_MULT
                    + np.round(df.longitude / CELL).astype(np.int64)),
            "ym": (d.dt.year * 100 + d.dt.month).astype(np.int32),
        }))
        print(f"  {f.name}: {len(df):,} rows", flush=True)
    return pd.concat(frames, ignore_index=True)


def compute(cells: pd.DataFrame, monthly: pd.DataFrame, modis: pd.DataFrame,
            sids: pd.Series) -> pd.DataFrame:
    lut = dilated_lookup(cells)
    modis = modis.assign(sid=modis.key.map(lut)).dropna(subset=["sid"])
    modis["sid"] = modis.sid.astype(np.int64)

    modis_n = modis.groupby("sid").size()
    modis_months = modis.drop_duplicates(["sid", "ym"])[["sid", "ym"]]
    modis_months["has_modis"] = True

    viirs_months = monthly.loc[monthly.n > 0, ["sid", "ym"]].drop_duplicates()
    j = viirs_months.merge(modis_months, on=["sid", "ym"], how="left")
    frac = j.groupby("sid").has_modis.apply(lambda s: float(s.notna().mean()))

    out = pd.DataFrame({"sid": sids.astype(int).values})
    out["modis_n"] = out.sid.map(modis_n).fillna(0).astype(int)
    out["modis_confirm_frac"] = out.sid.map(frac).fillna(0.0).round(4)
    return out


def merge_into_registry(out: pd.DataFrame) -> None:
    path = PROCESSED / "sources_classified.csv"
    src = pd.read_csv(path)
    src = src.drop(columns=[c for c in ("modis_n", "modis_confirm_frac")
                            if c in src.columns])
    src = src.merge(out, on="sid", how="left")
    src["modis_n"] = src.modis_n.fillna(0).astype(int)
    src["modis_confirm_frac"] = src.modis_confirm_frac.fillna(0.0)
    src.to_csv(path, index=False)


def summarize(out: pd.DataFrame) -> dict:
    src = pd.read_csv(PROCESSED / "sources_classified.csv",
                      usecols=["sid", "cls", "is_region"])
    d = out.merge(src, on="sid")
    rows = {}
    for cls, g in d.groupby("cls"):
        q = g.modis_confirm_frac.quantile([0.25, 0.5, 0.75])
        rows[cls] = {
            "n_sources": int(len(g)),
            "frac_with_any_modis": round(float((g.modis_n > 0).mean()), 3),
            "confirm_frac_mean": round(float(g.modis_confirm_frac.mean()), 3),
            "confirm_frac_q25": round(float(q[0.25]), 3),
            "confirm_frac_median": round(float(q[0.5]), 3),
            "confirm_frac_q75": round(float(q[0.75]), 3),
            "share_confirm_ge_0.5": round(float((g.modis_confirm_frac >= 0.5).mean()), 3),
            "modis_n_median": int(g.modis_n.median()),
        }
    return rows


def main() -> None:
    t0 = time.time()
    cells = pd.read_csv(PROCESSED / "cells_index.csv")
    monthly = pd.read_csv(PROCESSED / "source_monthly.csv")
    sids = pd.read_csv(PROCESSED / "sources_classified.csv", usecols=["sid"]).sid
    print("loading MODIS archives...", flush=True)
    modis = load_modis()
    print(f"MODIS detections in bbox: {len(modis):,}", flush=True)

    out = compute(cells, monthly, modis, sids)
    out.to_csv(PROCESSED / "modis_confirm.csv", index=False)
    merge_into_registry(out)

    by_class = summarize(out)
    meta = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": ("MODIS C6.1 Terra+Aqua detections 2015-2024 mapped to registry "
                   "sources through cells_index with a 3x3-cell (~1 km) "
                   "neighbourhood; modis_confirm_frac = share of a source's "
                   "active VIIRS months that also have >=1 MODIS detection"),
        "n_modis_detections": int(len(modis)),
        "n_matched_to_sources": int(out.modis_n.sum()),
        "by_class": by_class,
        "elapsed_s": round(time.time() - t0, 1),
    }
    (PROCESSED / "modis_confirm_meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1), flush=True)


if __name__ == "__main__":
    main()
