"""Build a peak-season replay snapshot from the 2024 VIIRS archive.

Demos in off-season months can replay what December judging week looks like:
a 3-day stubble-season window is classified exactly like the live path (cell
key + 8-neighbor registry lookup), but no alerting — replay is a showcase of
classification coverage, not of anomaly detection.

Writes: data/processed/replay.geojson, replay_meta.json
Usage: python -m pipeline.replay
"""
import json
import time
import numpy as np
import pandas as pd
from pipeline.config import RAW_FIRMS, PROCESSED, CELL

KEY_MULT = 20000
WINDOW = ("2024-11-10", "2024-11-12")           # 3 peak stubble-season days
NARROW = ("2024-11-11", "2024-11-11")           # if the window overwhelms (>60k)
WIDE = ("2024-11-08", "2024-11-14")             # if the window is thin (<5k)
MAX_DETECTIONS = 60_000
MIN_DETECTIONS = 5_000


def main() -> None:
    df = pd.read_csv(RAW_FIRMS / "viirs-snpp_2024_India.csv",
                     usecols=["latitude", "longitude", "acq_date", "acq_time",
                              "satellite", "daynight", "frp"])

    def in_window(w: tuple[str, str]) -> pd.DataFrame:
        return df[(df.acq_date >= w[0]) & (df.acq_date <= w[1])]

    window, chosen = WINDOW, "3-day peak window"
    sel = in_window(window)
    if len(sel) > MAX_DETECTIONS:
        window, chosen = NARROW, f"narrowed to 1 day ({len(sel)} > {MAX_DETECTIONS})"
        sel = in_window(window)
    elif len(sel) < MIN_DETECTIONS:
        window, chosen = WIDE, f"widened to 7 days ({len(sel)} < {MIN_DETECTIONS})"
        sel = in_window(window)
    print(f"window {window[0]}..{window[1]}: {len(sel)} detections ({chosen})")

    df = sel.drop_duplicates(subset=["latitude", "longitude", "acq_date",
                                     "acq_time", "satellite"]).copy()
    df["acq_dt"] = (df.acq_date.astype(str) + "T"
                    + df.acq_time.astype(int).astype(str).str.zfill(4)
                    .str.replace(r"(\d\d)(\d\d)", r"\1:\2", regex=True) + ":00Z")
    df["cy"] = np.round(df.latitude / CELL).astype(np.int64)
    df["cx"] = np.round(df.longitude / CELL).astype(np.int64)
    df["key"] = df.cy * KEY_MULT + df.cx

    cells = pd.read_csv(PROCESSED / "cells_index.csv")
    key_to_sid = dict(zip(cells.key, cells.sid))

    neigh = [dy * KEY_MULT + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)]

    def lookup_sid(k: int):
        for off in neigh:
            sid = key_to_sid.get(k + off)
            if sid is not None:
                return sid
        return None

    df["source_id"] = df.key.map(lookup_sid)

    src = pd.read_csv(PROCESSED / "sources_classified.csv", usecols=["sid", "cls"])
    sid_cls = dict(zip(src.sid, src.cls))
    df["cls"] = df.source_id.map(sid_cls).fillna("new")

    feats = [{
        "type": "Feature",
        "geometry": {"type": "Point",
                     "coordinates": [round(float(r.longitude), 3),
                                     round(float(r.latitude), 3)]},
        "properties": {
            "acq_datetime": r.acq_dt, "frp": round(float(r.frp), 1),
            "satellite": str(r.satellite), "daynight": str(r.daynight),
            "cls": r.cls,
            "source_id": int(r.source_id) if pd.notna(r.source_id) else None,
            "is_alert": False, "alert_id": None,
        },
    } for r in df.itertuples()]

    out = PROCESSED / "replay.geojson"
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                              separators=(",", ":")))
    meta = {
        "window_start": window[0], "window_end": window[1],
        "n_detections": int(len(df)),
        "by_class": df.cls.value_counts().to_dict(),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (PROCESSED / "replay_meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta, indent=1), flush=True)
    print(f"replay.geojson: {out.stat().st_size / 1e6:.1f} MB", flush=True)


if __name__ == "__main__":
    main()
