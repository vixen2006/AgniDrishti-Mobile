"""Seasonality-aware activity anomalies for industrial sources.

For every registry source of class flare / heavy_industry / kiln and every
archive month (2015-01 .. 2024-12) the *baseline* is that source's OWN
detection count in the same calendar month of the other archive years
(zero-filled from the source's first active month; at least 3 other years
required).  baseline_mean / baseline_std are reported in detection counts.
The z-score itself is computed on the square-root (variance-stabilised) scale,
sd floored at 0.5 (the Poisson floor for sqrt-counts), so a quiet history
cannot turn a handful of extra pixels into an absurd z.

  surge  z >= 2.0 and at least 5 detections above the baseline mean
         (one item per source-month)
  dark   >= 3 consecutive zero months at a source with >= 24 months of history
         whose same-month baseline averages >= 3 detections/month; one item per
         run, month = last zero month, z = Stouffer combination of the monthly
         deficits (sum z_i / sqrt(k))

Agricultural sources are excluded on purpose: a change in burning practice is
not an "anomaly" in the industrial sense.  Satellite counts are leads, not
findings; every item is meant to be checked against the source's monthly
history before anyone acts on it.

Writes data/processed/anomalies.json
Usage:  python -m pipeline.anomalies
"""
import json
import time

import numpy as np
import pandas as pd

from pipeline.config import PROCESSED

INDUSTRIAL = ("flare", "heavy_industry", "kiln")
START_YEAR, N_YEARS = 2015, 10                     # archive span 2015-2024
N_MONTHS = N_YEARS * 12
SURGE_Z = 2.0                                      # stored floor; API filters at min_z
SURGE_MIN_EXCESS = 5                               # detections above baseline mean
SQRT_SD_FLOOR = 0.5                                # Poisson floor on the sqrt scale
DARK_MIN_RUN = 3
DARK_MIN_BASELINE = 3.0
DARK_MIN_HISTORY = 24
MIN_BASELINE_YEARS = 3

METHOD = ("Per-source seasonal z-score: for each flare/heavy_industry/kiln source and "
          "calendar month, baseline = that source's own same-month detection counts in the "
          "other archive years (2015-2024, zero-filled after first activity, >=3 other years); "
          "z is computed on the square-root scale (sd floor 0.5) while baseline_mean/std are "
          "reported in counts; surge = z >= 2 with >=5 detections above the mean; dark = >=3 "
          "consecutive zero months at a source with >=24 months of history whose same-month "
          "baseline averages >=3/month (z = Stouffer sum of monthly deficits / sqrt(k)). "
          "Agricultural sources excluded. Leads for verification, not findings.")


def _ym(idx: int) -> str:
    return f"{START_YEAR + idx // 12}-{idx % 12 + 1:02d}"


def compute() -> dict:
    src = pd.read_csv(PROCESSED / "sources_classified.csv",
                      usecols=["sid", "cls", "name", "lat", "lon"])
    src = src[src.cls.isin(INDUSTRIAL)].reset_index(drop=True)
    sid_pos = {int(s): i for i, s in enumerate(src.sid)}
    # state / district (optional; written by python -m pipeline.geo)
    jur_path = PROCESSED / "source_jurisdiction.csv"
    jur: dict[int, tuple] = {}
    if jur_path.exists():
        try:
            j = pd.read_csv(jur_path)
            jur = {int(r.sid): (r.state if isinstance(r.state, str) else None,
                                r.district if isinstance(r.district, str) else None)
                   for r in j.itertuples()}
        except Exception:  # noqa: BLE001 - jurisdiction is a nicety here
            jur = {}

    monthly = pd.read_csv(PROCESSED / "source_monthly.csv")
    monthly = monthly[monthly.sid.isin(sid_pos)]
    mat = np.zeros((len(src), N_MONTHS), dtype=np.int32)
    idx = (monthly.ym // 100 - START_YEAR) * 12 + monthly.ym % 100 - 1
    ok = (idx >= 0) & (idx < N_MONTHS)
    np.add.at(mat, (monthly.sid[ok].map(sid_pos).values, idx[ok].values), monthly.n[ok].values)

    items = []
    for i, r in enumerate(src.itertuples()):
        row = mat[i]
        nz = np.flatnonzero(row)
        if not len(nz):
            continue
        f0 = int(nz[0])                                  # first active month index
        grid = row.reshape(N_YEARS, 12).astype(float)    # [year, calendar month]
        sgrid = np.sqrt(grid)
        # month indices before first activity are not part of the history
        valid = np.zeros((N_YEARS, 12), dtype=bool)
        valid.reshape(-1)[f0:] = True
        # leave-one-year-out same-calendar-month baseline
        mean = np.full((N_YEARS, 12), np.nan)            # count scale (reported)
        std = np.full((N_YEARS, 12), np.nan)
        z = np.full((N_YEARS, 12), np.nan)               # sqrt scale (ranked)
        yrs = np.arange(N_YEARS)
        for m in range(12):
            col, scol, vcol = grid[:, m], sgrid[:, m], valid[:, m]
            for y in range(N_YEARS):
                if not vcol[y]:
                    continue
                sel = vcol & (yrs != y)
                if sel.sum() < MIN_BASELINE_YEARS:
                    continue
                others = col[sel]
                mean[y, m] = float(others.mean())
                std[y, m] = float(others.std())
                sothers = scol[sel]
                z[y, m] = (scol[y] - float(sothers.mean())) \
                    / max(float(sothers.std()), SQRT_SD_FLOOR)
        name = r.name if isinstance(r.name, str) else None
        st, di = jur.get(int(r.sid), (None, None))
        base = {"sid": int(r.sid), "name": name, "cls": r.cls,
                "lat": round(float(r.lat), 4), "lon": round(float(r.lon), 4),
                "state": st, "district": di}

        # --- surges ---------------------------------------------------------
        zz = np.nan_to_num(z, nan=-np.inf)
        ys, ms = np.where((zz >= SURGE_Z) & (grid - np.nan_to_num(mean, nan=np.inf)
                                             >= SURGE_MIN_EXCESS))
        for y, m in zip(ys, ms):
            items.append({**base, "month": _ym(y * 12 + m), "n": int(grid[y, m]),
                          "baseline_mean": round(float(mean[y, m]), 2),
                          "baseline_std": round(float(std[y, m]), 2),
                          "z": round(float(z[y, m]), 2), "kind": "surge",
                          "months_dark": None})

        # --- dark runs ------------------------------------------------------
        if N_MONTHS - f0 < DARK_MIN_HISTORY:
            continue
        flat_mean = mean.reshape(-1)
        flat_std = std.reshape(-1)
        flat_z = z.reshape(-1)
        j = f0
        while j < N_MONTHS:
            if row[j] != 0:
                j += 1
                continue
            k = j
            while k < N_MONTHS and row[k] == 0:
                k += 1
            run = np.arange(j, k)
            if len(run) >= DARK_MIN_RUN:
                mus = flat_mean[run]
                sds = flat_std[run]
                zs = flat_z[run]
                okm = ~np.isnan(mus)
                if okm.sum() >= DARK_MIN_RUN and float(mus[okm].mean()) >= DARK_MIN_BASELINE:
                    z_run = float(zs[okm].sum()) / np.sqrt(float(okm.sum()))
                    items.append({**base, "month": _ym(int(run[-1])), "n": 0,
                                  "baseline_mean": round(float(mus[okm].mean()), 2),
                                  "baseline_std": round(float(sds[okm].mean()), 2),
                                  "z": round(z_run, 2), "kind": "dark",
                                  "months_dark": int(len(run))})
            j = k

    items.sort(key=lambda d: -abs(d["z"]))
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": METHOD,
        "archive_start": _ym(0), "archive_end": _ym(N_MONTHS - 1),
        "n_sources_scanned": int(len(src)),
        "items": items,
    }


def main() -> None:
    out = compute()
    (PROCESSED / "anomalies.json").write_text(json.dumps(out, indent=0))
    surges = sum(1 for d in out["items"] if d["kind"] == "surge")
    darks = len(out["items"]) - surges
    print(f"[anomalies] {out['n_sources_scanned']} industrial sources scanned: "
          f"{surges} surge months, {darks} dark runs -> {PROCESSED / 'anomalies.json'}")
    for d in out["items"][:5]:
        print(f"  {d['kind']:5s} sid={d['sid']:<5d} {d['month']} n={d['n']:<4d} "
              f"base={d['baseline_mean']:<7.1f} z={d['z']:<7.1f} {d['name'] or ''}")


if __name__ == "__main__":
    main()
