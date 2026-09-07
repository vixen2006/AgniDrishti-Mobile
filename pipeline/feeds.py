"""Near-real-time detection feeds with graceful degradation (FEEDS contract).

fetch_detections(bbox, env) -> (DataFrame, status)

Per satellite (noaa20, noaa21, snpp, modis) the first working tier wins:

  1. FIRMS area API with the MAP_KEY from .env (FIRMS_MAP_KEY)   -> "map_key_api"
     https://firms.modaps.eosdis.nasa.gov/api/area/csv/{KEY}/{SOURCE}/{W},{S},{E},{N}/{DAYS}
     The API's DAY_RANGE counts UTC calendar days ending today, so ``/1`` is
     "today so far" (a handful of rows early in the UTC day).  We ask for
     API_DAY_RANGE=2 and trim to the trailing WINDOW_HOURS so the result has
     the same semantics as the keyless "24h" regional CSVs.
  2. keyless 24 h regional CSV (LIVE_SOURCES in pipeline.config)  -> "keyless_csv"
  3. the last snapshot saved in data/raw/live/<sat>.csv            -> "cached (<why>)"
  4. nothing at all                                                -> "unavailable"

Every successful live fetch is saved to data/raw/live/<sat>.csv, which is the
same cache pipeline.live has always used.  The MAP_KEY API returns the same
CSV layout as the regional files plus an ``instrument`` column, so both feeds
concatenate cleanly.  The key is never logged: every exception message passes
through ``_mask`` before it reaches a status string or stdout.

Returned DataFrame = standard FIRMS columns (latitude, longitude, bright_ti4 |
brightness, scan, track, acq_date, acq_time, satellite, confidence, version,
bright_ti5 | bright_t31, frp, daynight[, instrument]) + "sat_src" in
{noaa20, noaa21, snpp, modis} + "feed" (the tier that served that row).
status = {"noaa20": ..., "noaa21": ..., "snpp": ..., "modis": ...,
          "feed_primary": "map_key_api" | "keyless_csv"}

Usage: python -m pipeline.feeds   (prints per-satellite tier + row counts)
"""
from __future__ import annotations

import io
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pandas as pd

from pipeline.config import BBOX, LIVE_SOURCES, RAW_LIVE, ROOT

API_SOURCES = {
    "noaa20": "VIIRS_NOAA20_NRT",
    "noaa21": "VIIRS_NOAA21_NRT",
    "snpp": "VIIRS_SNPP_NRT",
    "modis": "MODIS_NRT",
}
API_URL = ("https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
           "{key}/{source}/{w},{s},{e},{n}/{days}")
API_DAY_RANGE = 2        # UTC calendar days incl. today; trimmed to WINDOW_HOURS
WINDOW_HOURS = 24        # parity with the keyless "*_24h.csv" products
TIMEOUT_S = 60           # per HTTP call; satellites are fetched in parallel
USER_AGENT = "agnidrishti/0.2"
REQUIRED_COLS = {"latitude", "longitude", "acq_date", "acq_time", "satellite",
                 "frp", "daynight"}
STANDARD_COLS = ["latitude", "longitude", "bright_ti4", "brightness", "scan",
                 "track", "acq_date", "acq_time", "satellite", "instrument",
                 "confidence", "version", "bright_ti5", "bright_t31", "frp",
                 "daynight"]


def load_env() -> dict:
    """KEY=VALUE pairs from .env; tolerant of a missing file."""
    env: dict = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                env[k] = v
    return env


def _mask(text, key) -> str:
    text = str(text)
    return text.replace(key, "<MAP_KEY>") if key else text


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return r.read()


def _parse_csv(raw: bytes) -> pd.DataFrame:
    """Parse a FIRMS CSV payload; reject error bodies (FIRMS may answer HTTP 200
    with a one-line message such as an invalid-key or transaction-limit
    notice instead of CSV)."""
    text = raw.decode("utf-8", "replace")
    head = text.lstrip()[:160].splitlines()[0] if text.strip() else ""
    if "latitude" not in head or "longitude" not in head:
        raise ValueError(f"unexpected payload: {head[:80]!r}")
    df = pd.read_csv(io.StringIO(text))
    missing = REQUIRED_COLS - set(df.columns)
    if missing:
        raise ValueError(f"payload missing columns {sorted(missing)}")
    return df


def _in_bbox(df: pd.DataFrame, bbox) -> pd.DataFrame:
    w, s, e, n = bbox
    return df[(df.longitude >= w) & (df.longitude <= e)
              & (df.latitude >= s) & (df.latitude <= n)].copy()


def acq_datetime(df: pd.DataFrame) -> pd.Series:
    """UTC timestamps from acq_date + acq_time (int 657 or str '0657')."""
    t = pd.to_numeric(df.acq_time, errors="coerce").fillna(0).astype(int)
    return (pd.to_datetime(df.acq_date, errors="coerce", utc=True)
            + pd.to_timedelta(t // 100, unit="h")
            + pd.to_timedelta(t % 100, unit="m"))


def _trim_window(df: pd.DataFrame, hours: int = WINDOW_HOURS) -> pd.DataFrame:
    if df.empty:
        return df
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    return df[acq_datetime(df) >= cutoff].copy()


def _fetch_api(name: str, key: str, bbox) -> pd.DataFrame:
    w, s, e, n = bbox
    url = API_URL.format(key=key, source=API_SOURCES[name], w=w, s=s, e=e, n=n,
                         days=API_DAY_RANGE)
    df = _parse_csv(_http_get(url))
    return _trim_window(_in_bbox(df, bbox))


def _fetch_keyless(name: str, bbox) -> pd.DataFrame:
    df = _parse_csv(_http_get(LIVE_SOURCES[name]))
    return _trim_window(_in_bbox(df, bbox))


def fetch_one(name: str, env: dict, bbox=BBOX):
    """Return (frame | None, status) for one satellite, walking the tiers."""
    key = (env or {}).get("FIRMS_MAP_KEY") or None
    dest = RAW_LIVE / f"{name}.csv"
    errors: list[str] = []

    if key:
        try:
            df = _fetch_api(name, key, bbox)
            RAW_LIVE.mkdir(parents=True, exist_ok=True)
            df.to_csv(dest, index=False)
            return df, "map_key_api"
        except Exception as e:  # noqa: BLE001 - fall through to the next tier
            errors.append(f"api:{type(e).__name__}")
    else:
        errors.append("api:no_key")

    try:
        df = _fetch_keyless(name, bbox)
        RAW_LIVE.mkdir(parents=True, exist_ok=True)
        df.to_csv(dest, index=False)
        return df, "keyless_csv"
    except Exception as e:  # noqa: BLE001
        errors.append(f"csv:{type(e).__name__}")

    why = _mask(", ".join(errors), key)
    if dest.exists():
        try:
            df = _in_bbox(pd.read_csv(dest), bbox)
            return df, f"cached ({why})"
        except Exception:  # noqa: BLE001 - corrupt snapshot
            pass
    return None, "unavailable"


def fetch_detections(bbox=BBOX, env: dict | None = None):
    """Trailing-24 h detections for ``bbox`` from all four satellites.

    Satellites are fetched concurrently so the worst case (API timeout, then
    keyless timeout) stays around 2 x TIMEOUT_S rather than 8 x.
    Returns (DataFrame, status) per the FEEDS contract.
    """
    env = load_env() if env is None else env
    names = list(API_SOURCES)
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        results = list(pool.map(lambda n: fetch_one(n, env, bbox), names))

    frames, status = [], {}
    for name, (df, st) in zip(names, results):
        status[name] = st
        if df is None:
            continue
        df = df.copy()
        df["sat_src"] = name
        df["feed"] = st.split(" ")[0]  # map_key_api | keyless_csv | cached
        frames.append(df)

    status["feed_primary"] = ("map_key_api"
                              if any(v == "map_key_api" for v in status.values())
                              else "keyless_csv")
    if frames:
        out = pd.concat(frames, ignore_index=True, sort=False)
    else:
        out = pd.DataFrame(columns=STANDARD_COLS + ["sat_src", "feed"])
    return out, status


def main() -> None:
    t0 = time.time()
    df, status = fetch_detections(BBOX, load_env())
    counts = df.sat_src.value_counts().to_dict() if len(df) else {}
    summary = {
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_hours": WINDOW_HOURS,
        "rows_total": int(len(df)),
        "rows_by_satellite": {k: int(v) for k, v in counts.items()},
        "status": status,
        "elapsed_s": round(time.time() - t0, 1),
    }
    print(json.dumps(summary, indent=1), flush=True)


if __name__ == "__main__":
    main()
