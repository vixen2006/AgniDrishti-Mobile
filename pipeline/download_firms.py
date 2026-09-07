"""Download FIRMS annual India archive CSVs (keyless, anonymous HTTP).

Usage: python -m pipeline.download_firms
Skips files already present with a plausible size. Probes NOAA-20 archive
naming variants once and uses whichever responds.
"""
import sys
import urllib.request
import urllib.error
from pipeline.config import RAW_FIRMS, YEARS, ARCHIVE_URL

NOAA20_CANDIDATES = ["viirs-noaa20", "noaa-20-viirs", "viirs_noaa20", "j1-viirs"]
MIN_PLAUSIBLE = 200_000  # bytes; annual India files are tens of MB


def fetch(url: str, dest) -> str:
    if dest.exists() and dest.stat().st_size > MIN_PLAUSIBLE:
        return "cached"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "agnidrishti/0.1"})
        with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        if dest.stat().st_size < MIN_PLAUSIBLE:
            dest.unlink()
            return "too-small"
        return "ok"
    except urllib.error.HTTPError as e:
        if dest.exists():
            dest.unlink()
        return f"http-{e.code}"
    except Exception as e:  # noqa: BLE001 - report and continue
        if dest.exists():
            dest.unlink()
        return f"err:{type(e).__name__}"


def main() -> int:
    RAW_FIRMS.mkdir(parents=True, exist_ok=True)
    results = {}

    for year in YEARS:
        url = ARCHIVE_URL.format(sensor="viirs-snpp", year=year)
        dest = RAW_FIRMS / f"viirs-snpp_{year}_India.csv"
        results[dest.name] = fetch(url, dest)
        print(f"{dest.name}: {results[dest.name]}", flush=True)

    # NOAA-20 archives exist from ~2020; probe the directory naming once
    noaa20_sensor = None
    for cand in NOAA20_CANDIDATES:
        url = ARCHIVE_URL.format(sensor=cand, year=2022)
        dest = RAW_FIRMS / f"{cand}_2022_India.csv"
        status = fetch(url, dest)
        print(f"probe {cand}: {status}", flush=True)
        if status in ("ok", "cached"):
            noaa20_sensor = cand
            break

    if noaa20_sensor:
        for year in range(2020, 2025):
            url = ARCHIVE_URL.format(sensor=noaa20_sensor, year=year)
            dest = RAW_FIRMS / f"{noaa20_sensor}_{year}_India.csv"
            results[dest.name] = fetch(url, dest)
            print(f"{dest.name}: {results[dest.name]}", flush=True)
    else:
        print("NOAA-20 archive naming not found; proceeding with SNPP only", flush=True)

    ok = sum(1 for v in results.values() if v in ("ok", "cached"))
    print(f"done: {ok}/{len(results)} files available", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
