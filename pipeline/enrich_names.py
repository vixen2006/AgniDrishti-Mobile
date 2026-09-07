"""Fill in real facility names for sources that lack them.

Named points come from the GEM Global Iron & Steel Tracker (plant-level xlsx,
form-gated download placed in data/raw/labels/gem/) and Climate TRACE entries
already in labels_points.csv. A source gets a name when a named point sits
within NAME_JOIN_KM of its centroid and its current name is missing or a
generated identifier (GIHS_*, coordinate-style kiln ids).

Rewrites data/processed/sources_classified.csv in place (adds name_src).
Usage: python -m pipeline.enrich_names
"""
import re
import numpy as np
import pandas as pd
from sklearn.neighbors import BallTree
from pipeline.config import PROCESSED, RAW_LABELS

NAME_JOIN_KM = 2.0
EARTH_KM = 6371.0
GENERATED = re.compile(r"^(GIHS_|\d+\.\d+_\d+\.\d+)")


def load_named_points() -> pd.DataFrame:
    frames = []

    gem_dir = RAW_LABELS / "gem"
    for f in gem_dir.glob("Plant-level_data_*.xlsx"):
        df = pd.read_excel(f, sheet_name="Plant data")
        df = df[df["Country/area"] == "India"]
        coords = df["Coordinates"].astype(str).str.split(",", expand=True)
        frames.append(pd.DataFrame({
            "lat": pd.to_numeric(coords[0], errors="coerce"),
            "lon": pd.to_numeric(coords[1], errors="coerce"),
            "name": df["Plant name (English)"].astype(str).str.strip(),
            "src": "GEM-steel",
        }))
        print(f"GEM: {len(frames[-1])} India steel plants from {f.name}", flush=True)

    lp = pd.read_csv(RAW_LABELS / "labels_points.csv")
    ct = lp[(lp.source_dataset == "ClimateTRACE") & lp.name.notna()]
    frames.append(pd.DataFrame({
        "lat": ct.lat, "lon": ct.lon,
        "name": ct.name.astype(str).str.strip(), "src": "ClimateTRACE",
    }))
    print(f"ClimateTRACE named points: {len(ct)}", flush=True)

    pts = pd.concat(frames, ignore_index=True).dropna(subset=["lat", "lon"])
    pts = pts[pts.name.str.len() > 3]
    return pts.reset_index(drop=True)


def main() -> None:
    src = pd.read_csv(PROCESSED / "sources_classified.csv")
    pts = load_named_points()

    tree = BallTree(np.radians(pts[["lat", "lon"]].values), metric="haversine")
    dist, idx = tree.query(np.radians(src[["lat", "lon"]].values), k=1)
    dist_km = dist[:, 0] * EARTH_KM

    def needs_name(v) -> bool:
        return (not isinstance(v, str)) or (v.strip() == "") or bool(GENERATED.match(v))

    if "name_src" not in src.columns:
        src["name_src"] = None
    replace = src.name.map(needs_name) & (dist_km <= NAME_JOIN_KM)
    src.loc[replace, "name"] = pts.name.values[idx[replace.values, 0]]
    src.loc[replace, "name_src"] = pts.src.values[idx[replace.values, 0]]

    named = src.name.map(lambda v: isinstance(v, str) and not needs_name(v)).sum()
    print(f"named {int(replace.sum())} additional sources; "
          f"total with real names: {int(named)} / {len(src)}", flush=True)
    src.to_csv(PROCESSED / "sources_classified.csv", index=False)


if __name__ == "__main__":
    main()
