"""Fetch and normalize point labels for known thermal/fire source types in India.

Produces data/raw/labels/labels_points.csv with columns:
    lat, lon, category, subtype, name, source_dataset
and data/raw/labels/SUMMARY.json with per-dataset acquisition status.

Datasets:
  1. EOG/World Bank VIIRS global flare catalog 2024 (xlsx, pre-downloaded)
       -> category=flare, subtype=upstream|oil_downstream|gas_downstream
  2. GIHS: Global (remote) Industrial Heat Sources v3.0, Zenodo 8308133
     (Ma et al. 2024, CC BY 4.0; shapefile inside a .rar with Chinese filenames)
       -> category=heavy_industry, subtype=None
     NOTE: the bundled data-description doc defines attribute "Type" as a
     validation flag: 0 = verified IHS, 1 = NOT an IHS, 2 = uncertain.
     Only Type == 0 records are kept. There is no industry-branch attribute.
  3. Climate TRACE v6 asset API, Indian facilities for iron-and-steel, cement,
     electricity-generation (coal-burning only) and oil-and-gas-refining
       -> category=heavy_industry, subtype=steel|cement|power|refinery
  4. SentinelKilnDB (HuggingFace, SustainabilityLabIITGN) brick kilns.
     Image tiles are named "<lat>_<lon>.png" (tile center, 128 px @ 10 m) and
     each positive tile carries YOLO-OBB kiln annotations. Only the small
     image_name / yolo_obb_label parquet columns are fetched via HTTP range
     requests -- the 3.7 GB of image bytes are never downloaded.
       -> category=kiln, subtype=None

Re-runnable: downloads and derived intermediates are cached in RAW_LABELS and
skipped when present. Run from the project root:

    python -m pipeline.fetch_labels
"""
from __future__ import annotations

import glob
import json
import math
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd

from pipeline.config import BBOX, RAW_LABELS

W, S, E, N = BBOX

OUT_CSV = RAW_LABELS / "labels_points.csv"
OUT_SUMMARY = RAW_LABELS / "SUMMARY.json"

EOG_XLSX = RAW_LABELS / "eog_flares_2024.xlsx"

ZENODO_RECORD = "https://zenodo.org/api/records/8308133"
GIHS_RAR = RAW_LABELS / "gihs_v3.rar"
GIHS_DIR = RAW_LABELS / "gihs_v3"

CLIMATETRACE_ASSETS = "https://api.climatetrace.org/v6/assets"
# Climate TRACE subsector -> our subtype
CT_SUBSECTORS = {
    "iron-and-steel": "steel",
    "cement": "cement",
    "electricity-generation": "power",  # filtered to coal-burning plants
    "oil-and-gas-refining": "refinery",
}
CT_CACHE = RAW_LABELS / "climatetrace_{sub}.json"

HF_PARQUETS = {
    "train": "https://huggingface.co/datasets/SustainabilityLabIITGN/SentinelKilnDB/resolve/main/train/train.parquet",
    "val": "https://huggingface.co/datasets/SustainabilityLabIITGN/SentinelKilnDB/resolve/main/val/val.parquet",
    "test": "https://huggingface.co/datasets/SustainabilityLabIITGN/SentinelKilnDB/resolve/main/test/test.parquet",
}
KILN_CACHE = RAW_LABELS / "sentinelkilndb_points.csv"
TILE_M = 128 * 10.0  # tile edge in metres (128 px at 10 m/px)
M_PER_DEG = 111_320.0

UA = {"User-Agent": "agnidrishti-pipeline/1.0 (research; contact via project repo)"}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def http_get(url: str, retries: int = 5, timeout: int = 120, headers: dict | None = None) -> bytes:
    """GET with retries (Zenodo in particular throws intermittent 504s)."""
    hdrs = dict(UA)
    if headers:
        hdrs.update(headers)
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as exc:  # noqa: BLE001 - deliberate catch-all for network layer
            last = exc
            print(f"    [retry {attempt}/{retries}] {url.split('?')[0]} -> {exc}")
            time.sleep(min(5 * attempt, 20))
    raise RuntimeError(f"GET failed after {retries} attempts: {url}") from last


def http_get_json(url: str, **kw):
    return json.loads(http_get(url, **kw).decode("utf-8"))


def in_bbox(df: pd.DataFrame) -> pd.DataFrame:
    return df[(df.lon >= W) & (df.lon <= E) & (df.lat >= S) & (df.lat <= N)].copy()


def dedupe(df: pd.DataFrame) -> pd.DataFrame:
    """Drop near-identical points within a dataset (4-decimal ~ 11 m grid)."""
    key = df.lat.round(4).astype(str) + "," + df.lon.round(4).astype(str)
    return df[~key.duplicated()].copy()


def finalize(df: pd.DataFrame) -> pd.DataFrame:
    df = in_bbox(df)
    df = dedupe(df)
    df["lat"] = df.lat.round(5)
    df["lon"] = df.lon.round(5)
    return df[["lat", "lon", "category", "subtype", "name", "source_dataset"]]


# --------------------------------------------------------------------------- #
# 1. EOG flares
# --------------------------------------------------------------------------- #
EOG_SHEETS = {
    "flare upstream": "upstream",
    "flare oil downstream": "oil_downstream",
    "flare gas downstream": "gas_downstream",
}


def fetch_eog() -> tuple[pd.DataFrame, str]:
    if not EOG_XLSX.exists():
        raise FileNotFoundError(f"missing {EOG_XLSX} (pre-downloaded EOG catalog)")
    frames = []
    sheet_counts = {}
    for sheet, subtype in EOG_SHEETS.items():
        raw = pd.read_excel(EOG_XLSX, sheet_name=sheet)
        raw = raw.rename(columns={"Latitude": "lat", "Longitude": "lon"})
        d = pd.DataFrame(
            {
                "lat": pd.to_numeric(raw["lat"], errors="coerce"),
                "lon": pd.to_numeric(raw["lon"], errors="coerce"),
                "category": "flare",
                "subtype": subtype,
                "name": "EOG2024_" + raw["ID 2024"].astype(str),
                "source_dataset": "EOG-2024",
                "_country": raw.get("ISO Code"),
            }
        ).dropna(subset=["lat", "lon"])
        d = in_bbox(d)
        sheet_counts[subtype] = len(d)
        frames.append(d)
    df = pd.concat(frames, ignore_index=True)
    n_ind = int((df["_country"] == "IND").sum())
    notes = (
        f"bbox counts by subtype {sheet_counts}; {n_ind}/{len(df)} bbox rows are "
        f"ISO=IND (bbox also clips PAK/BGD/MMR flares); columns used: Latitude/"
        f"Longitude/'ID 2024', subtype from sheet name"
    )
    return finalize(df.drop(columns="_country")), notes


# --------------------------------------------------------------------------- #
# 2. GIHS (Zenodo 8308133)
# --------------------------------------------------------------------------- #
def _extract_rar(rar: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    candidates = [
        [shutil.which("7z") or r"C:\Program Files\7-Zip\7z.exe", "x", "-y", f"-o{dest}", str(rar)],
        [r"C:\Program Files\WinRAR\UnRAR.exe", "x", "-y", str(rar), str(dest) + "\\"],
        ["tar", "-xf", str(rar), "-C", str(dest)],  # bsdtar on newer Windows reads rar
    ]
    errs = []
    for cmd in candidates:
        exe = cmd[0]
        if not exe or not (Path(exe).exists() or shutil.which(exe)):
            continue
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=300)
            if proc.returncode == 0:
                return
            errs.append(f"{Path(exe).name}: rc={proc.returncode}")
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{Path(exe).name}: {exc}")
    raise RuntimeError("no working RAR extractor (tried 7z, UnRAR, tar): " + "; ".join(errs))


def fetch_gihs() -> tuple[pd.DataFrame, str]:
    import shapefile  # pyshp

    # 1) download the archive (Zenodo API lists exactly one .rar file)
    if not GIHS_RAR.exists():
        rec = http_get_json(ZENODO_RECORD, retries=8)
        rar_files = [f for f in rec.get("files", []) if f["key"].lower().endswith(".rar")]
        if not rar_files:
            raise RuntimeError("Zenodo record 8308133 lists no .rar file")
        url = rar_files[0]["links"]["self"]
        print(f"  downloading {rar_files[0]['key']!r} ({rar_files[0]['size']} B)")
        GIHS_RAR.write_bytes(http_get(url, retries=8, timeout=300))
    # 2) extract
    shps = glob.glob(str(GIHS_DIR / "**" / "*.shp"), recursive=True)
    if not shps:
        _extract_rar(GIHS_RAR, GIHS_DIR)
        shps = glob.glob(str(GIHS_DIR / "**" / "*.shp"), recursive=True)
    if not shps:
        raise RuntimeError("no .shp found after extracting GIHS rar")
    # 3) prefer the POINT shapefile; fall back to polygon bbox-centres
    readers = [shapefile.Reader(s) for s in shps]
    pts = [r for r in readers if r.shapeType == shapefile.POINT]
    reader = pts[0] if pts else readers[0]
    fields = [f[0] for f in reader.fields[1:]]
    idx = {name: i for i, name in enumerate(fields)}
    rows, nations, dropped_flag = [], {}, {1: 0, 2: 0}
    for sr in reader.iterShapeRecords():
        if reader.shapeType == shapefile.POINT:
            lon, lat = sr.shape.points[0]
        else:
            xs = [p[0] for p in sr.shape.points]
            ys = [p[1] for p in sr.shape.points]
            lon, lat = sum(xs) / len(xs), sum(ys) / len(ys)
        if not (W <= lon <= E and S <= lat <= N):
            continue
        flag = sr.record[idx["Type"]] if "Type" in idx else 0
        if flag != 0:  # 0=verified IHS, 1=not an IHS, 2=uncertain (per bundled doc)
            dropped_flag[flag] = dropped_flag.get(flag, 0) + 1
            continue
        nation = sr.record[idx["Nation"]] if "Nation" in idx else ""
        nations[nation] = nations.get(nation, 0) + 1
        fid = sr.record[idx["ORIG_FID"]] if "ORIG_FID" in idx else len(rows)
        rows.append((lat, lon, "heavy_industry", None, f"GIHS_{fid}", "GIHS-Zenodo"))
    df = pd.DataFrame(rows, columns=["lat", "lon", "category", "subtype", "name", "source_dataset"])
    notes = (
        f"v3.0 point shapefile ({len(reader)} global features); kept Type==0 "
        f"(verified IHS) only, dropped in-bbox Type==1 (not IHS): {dropped_flag.get(1, 0)}, "
        f"Type==2 (uncertain): {dropped_flag.get(2, 0)}; no industry-branch attribute "
        f"so subtype is null; bbox rows by Nation: {nations}"
    )
    return finalize(df), notes


# --------------------------------------------------------------------------- #
# 3. Climate TRACE
# --------------------------------------------------------------------------- #
def fetch_climatetrace() -> tuple[pd.DataFrame, str]:
    rows = []
    per_sub = {}
    for sub, subtype in CT_SUBSECTORS.items():
        cache = Path(str(CT_CACHE).format(sub=sub))
        if cache.exists():
            assets = json.loads(cache.read_text(encoding="utf-8"))
        else:
            assets = []
            offset = 0
            while True:  # one page suffices today (<1000 each) but page defensively
                url = (f"{CLIMATETRACE_ASSETS}?countries=IND&subsectors={sub}"
                       f"&limit=1000&offset={offset}")
                page = http_get_json(url).get("assets", [])
                assets.extend(page)
                if len(page) < 1000:
                    break
                offset += 1000
            cache.write_text(json.dumps(assets), encoding="utf-8")
        kept = 0
        for a in assets:
            if sub == "electricity-generation":
                # keep coal-burning plants only (AssetType e.g. "coal", "coal, oil", "gas")
                if "coal" not in str(a.get("AssetType", "")).lower():
                    continue
            geom = (a.get("Centroid") or {}).get("Geometry")
            if not geom:
                continue
            lon, lat = float(geom[0]), float(geom[1])
            rows.append((lat, lon, "heavy_industry", subtype, a.get("Name"), "ClimateTRACE"))
            kept += 1
        per_sub[subtype] = f"{kept}/{len(assets)}"
        print(f"  climatetrace {sub}: kept {kept} of {len(assets)}")
    df = pd.DataFrame(rows, columns=["lat", "lon", "category", "subtype", "name", "source_dataset"])
    notes = (f"v6 /assets, countries=IND; kept/fetched per subtype: {per_sub}; "
             "power = coal-burning AssetType only")
    return finalize(df), notes


# --------------------------------------------------------------------------- #
# 4. SentinelKilnDB brick kilns (metadata columns only, via HTTP range reads)
# --------------------------------------------------------------------------- #
class _HTTPFile:
    """Minimal seekable read-only file over HTTP range requests (for pyarrow)."""

    closed = False

    def __init__(self, url: str):
        self.url = url
        self.pos = 0
        self.n_reqs = 0
        self.bytes_read = 0
        req = urllib.request.Request(url, method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r:
            self.length = int(r.headers["Content-Length"])

    def size(self):
        return self.length

    def tell(self):
        return self.pos

    def seek(self, pos, whence=0):
        self.pos = {0: pos, 1: self.pos + pos, 2: self.length + pos}[whence]
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.length - self.pos
        if n == 0:
            return b""
        end = min(self.pos + n, self.length) - 1
        hdrs = dict(UA, Range=f"bytes={self.pos}-{end}")
        last = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(self.url, headers=hdrs)
                with urllib.request.urlopen(req, timeout=180) as r:
                    data = r.read()
                break
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(3 * (attempt + 1))
        else:
            raise RuntimeError(f"range read failed: {self.url}") from last
        self.pos += len(data)
        self.n_reqs += 1
        self.bytes_read += len(data)
        return data

    def readable(self):
        return True

    def seekable(self):
        return True

    def writable(self):
        return False

    def flush(self):
        pass

    def close(self):
        pass


_NAME_RE = re.compile(r"^(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?)")


def _kiln_points_from_tile(image_name: str, labels: list[str]):
    """YOLO-OBB kiln centres -> lat/lon, assuming the tile name is its centre."""
    m = _NAME_RE.match(image_name)
    if not m:
        return
    tlat, tlon = float(m.group(1)), float(m.group(2))
    stem = image_name.rsplit(".", 1)[0]
    for i, lab in enumerate(labels):
        parts = lab.split()
        if len(parts) < 9:
            continue
        try:
            coords = [float(v) for v in parts[1:9]]
        except ValueError:
            continue
        cx = sum(coords[0::2]) / 4.0  # 0..1, x right
        cy = sum(coords[1::2]) / 4.0  # 0..1, y down
        de = (cx - 0.5) * TILE_M  # metres east
        dn = (0.5 - cy) * TILE_M  # metres north
        lat = tlat + dn / M_PER_DEG
        lon = tlon + de / (M_PER_DEG * math.cos(math.radians(tlat)))
        yield lat, lon, f"{stem}#k{i}"


def fetch_kilns() -> tuple[pd.DataFrame, str]:
    import pyarrow.parquet as pq

    if KILN_CACHE.exists():
        df = pd.read_csv(KILN_CACHE)
        notes = f"loaded cached {KILN_CACHE.name}"
    else:
        rows = []
        fetched_mb = 0.0
        tiles_pos = 0
        for split, url in HF_PARQUETS.items():
            f = _HTTPFile(url)
            pf = pq.ParquetFile(f)
            for rg in range(pf.num_row_groups):
                t = pf.read_row_group(rg, columns=["image_name", "yolo_obb_label"]).to_pydict()
                for name, labs in zip(t["image_name"], t["yolo_obb_label"]):
                    if not labs:
                        continue
                    tiles_pos += 1
                    rows.extend(_kiln_points_from_tile(name, labs))
            fetched_mb += f.bytes_read / 1e6
            print(
                f"  kilns {split}: {pf.metadata.num_rows} tiles scanned "
                f"({f.bytes_read / 1e6:.1f} MB in {f.n_reqs} range requests)"
            )
        df = pd.DataFrame(rows, columns=["lat", "lon", "name"])
        df.to_csv(KILN_CACHE, index=False)
        notes = (
            f"parsed {len(df)} kiln OBB centres from {tiles_pos} positive tiles "
            f"across train/val/test parquet metadata columns "
            f"({fetched_mb:.1f} MB fetched via range reads; no image tiles downloaded); "
            f"tile name '<lat>_<lon>' assumed to be the tile centre (128 px @ 10 m), "
            f"kiln position = tile centre + OBB-centre offset; overlapping tiles may "
            f"leave residual duplicates beyond the 4-decimal dedupe"
        )
    df = df.assign(category="kiln", subtype=None, source_dataset="SentinelKilnDB")
    return finalize(df), notes


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> int:
    RAW_LABELS.mkdir(parents=True, exist_ok=True)
    summary: dict[str, dict] = {}
    frames: list[pd.DataFrame] = []

    jobs = [
        ("EOG-2024", fetch_eog),
        ("GIHS-Zenodo", fetch_gihs),
        ("ClimateTRACE", fetch_climatetrace),
        ("SentinelKilnDB", fetch_kilns),
    ]
    for dataset, fn in jobs:
        print(f"[{dataset}]")
        try:
            df, notes = fn()
            frames.append(df)
            summary[dataset] = {"status": "ok", "rows": int(len(df)), "notes": notes}
            print(f"  ok: {len(df)} rows")
        except Exception as exc:  # noqa: BLE001 - a dataset failing must not kill the run
            status = "failed"
            summary[dataset] = {"status": status, "rows": 0,
                                "notes": f"{type(exc).__name__}: {exc}"}
            print(f"  FAILED: {exc}")

    if not frames:
        OUT_SUMMARY.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print("no dataset succeeded; nothing written")
        return 1

    out = pd.concat(frames, ignore_index=True)
    out.to_csv(OUT_CSV, index=False, encoding="utf-8")
    OUT_SUMMARY.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"\nwrote {OUT_CSV} ({len(out)} rows) and {OUT_SUMMARY.name}")
    table = (
        out.groupby(["source_dataset", "category", out.subtype.fillna("-")])
        .size()
        .rename("rows")
        .reset_index()
    )
    print("\nrows per (source_dataset, category, subtype):")
    print(table.to_string(index=False))
    print("\nrows per category:")
    print(out.groupby("category").size().to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
