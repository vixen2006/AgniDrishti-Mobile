"""Fetch Sentinel-2 chips per source from the free Copernicus Data Space.

Uses the account password-grant token (verified to work with the Sentinel Hub
Process API on CDSE) from .env: CDSE_USERNAME / CDSE_PASSWORD. For each target
source, requests a 512x512 true-color and a SWIR composite chip of the most
recent clear acquisition (90-day window, <=30% cloud; retried once at 180 days
if empty). Acquisition dates are captured through the userdata output so the
UI can honestly label chips "most recent clear view, acquired YYYY-MM-DD".

Writes data/processed/chips/{sid}_tc.png / {sid}_swir.png + chips_meta.json.
Idempotent: existing non-empty chips are skipped. ~2 requests/source; the
free tier allows 10,000 requests + 10,000 processing units per month.

Usage: python -m pipeline.chips [max_sources]
"""
import io
import json
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd
from pipeline.config import PROCESSED, ROOT

CHIPS = PROCESSED / "chips"
TOKEN_URL = ("https://identity.dataspace.copernicus.eu/auth/realms/CDSE/"
             "protocol/openid-connect/token")
PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"
BOX_DEG = 0.022          # half-width; ~4.8 km chip at 512 px = ~9 m/px
MIN_PNG_BYTES = 3000     # smaller = blank/nodata mosaic

EVALSCRIPTS = {
    "tc": """//VERSION=3
function setup(){return{input:["B04","B03","B02","dataMask"],output:{bands:4}}}
function evaluatePixel(s){return[2.5*s.B04,2.5*s.B03,2.5*s.B02,s.dataMask]}
function updateOutputMetadata(sc,im,om){om.userData={dates:(sc.tiles||[]).map(t=>t.date)}}""",
    "swir": """//VERSION=3
function setup(){return{input:["B12","B11","B04","dataMask"],output:{bands:4}}}
function evaluatePixel(s){return[2.2*s.B12,2.2*s.B11,2.2*s.B04,s.dataMask]}
function updateOutputMetadata(sc,im,om){om.userData={dates:(sc.tiles||[]).map(t=>t.date)}}""",
}


def load_env() -> dict:
    env = {}
    with open(ROOT / ".env", encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                env[k] = v
    return env


_token: dict = {}


def get_token(env: dict) -> str:
    if _token and _token["exp"] > time.time() + 60:
        return _token["val"]
    data = urllib.parse.urlencode({
        "grant_type": "password", "client_id": "cdse-public",
        "username": env["CDSE_USERNAME"], "password": env["CDSE_PASSWORD"],
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=data, headers={
        "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=60) as r:
        tok = json.load(r)
    _token.update(val=tok["access_token"],
                  exp=time.time() + int(tok.get("expires_in", 600)))
    return _token["val"]


def request_chip(env: dict, lat: float, lon: float, kind: str,
                 days: int) -> tuple[bytes | None, str | None]:
    """Returns (png_bytes, most_recent_scene_date) or (None, None) if empty."""
    now = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime())
    frm = time.strftime("%Y-%m-%dT00:00:00Z",
                        time.gmtime(time.time() - days * 86400))
    body = json.dumps({
        "input": {
            "bounds": {"bbox": [lon - BOX_DEG, lat - BOX_DEG,
                                lon + BOX_DEG, lat + BOX_DEG]},
            "data": [{"type": "sentinel-2-l2a",
                      "dataFilter": {"timeRange": {"from": frm, "to": now},
                                     "maxCloudCoverage": 30,
                                     "mosaickingOrder": "mostRecent"}}],
        },
        "output": {"width": 512, "height": 512, "responses": [
            {"identifier": "default", "format": {"type": "image/png"}},
            {"identifier": "userdata", "format": {"type": "application/json"}},
        ]},
        "evalscript": EVALSCRIPTS[kind],
    }).encode()
    req = urllib.request.Request(PROCESS_URL, data=body, headers={
        "Content-Type": "application/json",
        "Accept": "application/tar",
        "Authorization": "Bearer " + get_token(env)})
    with urllib.request.urlopen(req, timeout=180) as r:
        raw = r.read()
    png, date = None, None
    with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
        for m in tf.getmembers():
            data = tf.extractfile(m).read()
            if m.name.endswith(".png"):
                png = data
            elif m.name.endswith(".json"):
                dates = json.loads(data).get("dates") or []
                if dates:
                    date = max(dates)[:10]
    if png is None or len(png) < MIN_PNG_BYTES:
        return None, None
    return png, date


def pick_targets(max_sources: int) -> pd.DataFrame:
    src = pd.read_csv(PROCESSED / "sources_classified.csv")
    ind = src[src.cls.isin(["flare", "heavy_industry", "kiln"])].copy()
    named = ind[ind.name.notna() & (ind.name.astype(str).str.len() > 3)
                & ~ind.name.astype(str).str.match(r"^(GIHS_|\d)")]
    rest = ind.drop(named.index)
    picked = pd.concat([named.nlargest(max_sources * 2 // 3, "n"),
                        rest.nlargest(max_sources, "n")]).drop_duplicates("sid")
    return picked.head(max_sources)


def main() -> None:
    max_sources = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    env = load_env()
    CHIPS.mkdir(parents=True, exist_ok=True)
    meta_path = CHIPS / "chips_meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}

    targets = pick_targets(max_sources)
    print(f"fetching chips for {len(targets)} sources", flush=True)
    ok = fail = skip = 0
    for r in targets.itertuples():
        sid = str(int(r.sid))
        entry = meta.get(sid, {})
        for kind in ("tc", "swir"):
            dest = CHIPS / f"{sid}_{kind}.png"
            if dest.exists() and dest.stat().st_size >= MIN_PNG_BYTES:
                skip += 1
                continue
            got = None
            for days in (90, 180):
                try:
                    png, date = request_chip(env, r.lat, r.lon, kind, days)
                except (urllib.error.HTTPError, urllib.error.URLError,
                        tarfile.TarError) as e:
                    print(f"  sid {sid} {kind}: error {e}", flush=True)
                    break
                if png:
                    dest.write_bytes(png)
                    entry[kind] = dest.name
                    if date:
                        entry["acquired"] = date
                    got = True
                    ok += 1
                    break
            if not got and not dest.exists():
                fail += 1
            time.sleep(0.4)
        if entry:
            meta[sid] = entry
        meta_path.write_text(json.dumps(meta, indent=0))
    print(f"done: {ok} fetched, {skip} cached, {fail} empty/failed "
          f"-> {meta_path}", flush=True)


if __name__ == "__main__":
    main()
