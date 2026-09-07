"""GRAP / kiln compliance leads for the NCR (Delhi + 24 constituent districts).

Question answered: which brick-kiln locations inside the National Capital
Region showed satellite thermal activity while a GRAP Stage-III / Stage-IV
('Severe' / 'Severe+') order was in force during winters 2023-24 and 2024-25?

Two layers are evaluated, both from the raw VIIRS-SNPP 2023/2024 archives:

  kilns       registry kiln-class *sources* (>=15 detections over 2015-24,
              SentinelKilnDB-labelled) mapped through cells_index.csv with an
              8-neighbour lookup - the contract layer.  Kilns are small and
              VIIRS rarely fires on them repeatedly, so very few reach the
              registry threshold inside the NCR.
  kiln_sites  every SentinelKilnDB kiln *site* inside the NCR, grouped into
              0.01-deg cells; detections in the cell or its 8 neighbours are
              counted.  Broader coverage, weaker attribution.

Honesty: a detection overlapping a Stage-III/IV window is a *lead for field
verification*, not a violation finding.  GRAP Stage-III orders close brick
kilns, hot mix plants and stone crushers in the NCR but exempt units on
approved fuels / technology, which satellites cannot see; a ~1 km cell can hold
several kilns; and in November the same cells carry crop-residue fires.

Method
------
* Stage windows: researched from CAQM orders as reported by PIB / All India
  Radio (newsonair) / CAQM PDFs; each window carries its source URL(s).  A
  window runs from the day the stage took effect through the day it was revoked
  (inclusive).  Stage-IV periods are nested inside Stage-III periods, so the
  "Stage-III+" union used for counting equals the union of Stage-III windows.
* NCR: NCRPB constituent-area list (ncrpb.nic.in/ncrconstituent.html) matched
  to geoBoundaries ADM2 names; name mismatches are documented in NCR_ALIASES.
* Archive coverage ends 2024-12-31, so windows in Jan 2025 are listed but carry
  no detections ("in_archive": false).

Writes data/processed/grap_kilns.json.   Usage: python -m pipeline.grap
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from pipeline.config import RAW_FIRMS, RAW_LABELS, PROCESSED, CELL

KEY_MULT = 20000
OUT_PATH = PROCESSED / "grap_kilns.json"
ARCHIVE_YEARS = [2023, 2024]
NCR_BBOX = (75.0, 26.0, 79.0, 30.8)  # W, S, E, N pre-filter around the NCR

# ---------------------------------------------------------------- windows ----
# from/to are inclusive calendar dates on which the stage was in force.
CAQM_ORDERS_INDEX = "https://caqm.nic.in/index1.aspx?lsid=4168&lev=2&lid=4171&langid=1"
GRAP_SCHEDULE_URL = "https://caqm.nic.in/WriteReadData/LINKS/GRAP%20Schedule7e3bd726-7308-484f-995f-7cb3fa705b8d.pdf"
STAGE_WINDOWS: list[dict] = [
    # ---- winter 2023-24 -------------------------------------------------
    {"season": "2023-24", "stage": 3, "from": "2023-11-02", "to": "2023-11-28",
     "note": "Stage-III invoked by order dated 02.11.2023; revoked by order dated 28.11.2023 (Stage-IV nested 05-18 Nov).",
     "source_url": "https://www.tribuneindia.com/news/delhi/delhi-air-quality-slips-to-severe-grap-stage-3-curbs-invoked-in-ncr",
     "source_url_2": "https://lexplosion.in/actions-under-grap-stage-iv-stands-revoked-in-delhi-ncr-stages-i-to-iii-actions-remain-invoked-concerned-agencies-expected-to-monitor-aqi-levels-to-ensure-it-does-not-slip-further-to-severe/"},
    {"season": "2023-24", "stage": 4, "from": "2023-11-05", "to": "2023-11-18",
     "note": "Stage-IV invoked by order dated 05.11.2023; revoked by order dated 18.11.2023 (Delhi AQI ~322).",
     "source_url": "https://lexplosion.in/actions-under-grap-stage-iv-stands-revoked-in-delhi-ncr-stages-i-to-iii-actions-remain-invoked-concerned-agencies-expected-to-monitor-aqi-levels-to-ensure-it-does-not-slip-further-to-severe/",
     "source_url_2": "https://www.india.com/news/india/breaking-news-stage-iv-of-grap-pollution-control-measures-revoked-in-new-delhi-6512169/"},
    {"season": "2023-24", "stage": 3, "from": "2023-12-22", "to": "2024-01-01",
     "note": "Stage-III re-invoked by order dated 22.12.2023; revoked by order dated 01.01.2024.",
     "source_url": "https://www.eqmagpro.com/witnessing-a-steady-improvement-in-aqi-caqm-revokes-all-actions-under-stage-iii-of-the-extant-schedule-of-grap-in-the-entire-ncr-with-immediate-effect-eq/",
     "source_url_2": CAQM_ORDERS_INDEX},
    {"season": "2023-24", "stage": 3, "from": "2024-01-14", "to": "2024-01-18",
     "note": "Stage-III invoked 14.01.2024 (Delhi AQI 447); revoked 18.01.2024 (AQI 316 at 2 pm).",
     "source_url": "https://www.indiatvnews.com/delhi/delhi-aqi-air-quality-index-national-capital-pollution-caqm-sub-committee-revokes-grap-stage-iii-essential-government-projects-mining-stone-crushing-2024-01-18-912518",
     "source_url_2": CAQM_ORDERS_INDEX},
    # ---- winter 2024-25 -------------------------------------------------
    {"season": "2024-25", "stage": 3, "from": "2024-11-15", "to": "2024-12-05",
     "note": "Stage-III w.e.f. 08:00 on 15.11.2024 (order 14.11.2024); Stage-IV and III revoked 05.12.2024 after the Supreme Court allowed relaxation to Stage-II.",
     "source_url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2073414",
     "source_url_2": "https://pib.gov.in/PressReleasePage.aspx?PRID=2081357"},
    {"season": "2024-25", "stage": 4, "from": "2024-11-18", "to": "2024-12-05",
     "note": "Stage-IV w.e.f. 08:00 on 18.11.2024 (order 17.11.2024, Delhi AQI 457 at 7 pm); revoked 05.12.2024.",
     "source_url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2074114",
     "source_url_2": "https://pib.gov.in/PressReleasePage.aspx?PRID=2081357"},
    {"season": "2024-25", "stage": 3, "from": "2024-12-16", "to": "2024-12-27",
     "note": "Stage-III re-imposed 16.12.2024 (Delhi AQI 394, rising); revoked 27.12.2024 after rain.",
     "source_url": "https://www.newsonair.gov.in/delhi-ncr-air-quality-worsens-grap-stage-iii-measures-reimposed-amid-very-poor-aqi-levels",
     "source_url_2": "https://newsonair.gov.in/pollution-curbs-under-grap-3-revoked-in-delhi-ncr-after-air-quality-improves-following-rain"},
    {"season": "2024-25", "stage": 4, "from": "2024-12-16", "to": "2024-12-24",
     "note": "Stage-IV imposed 16.12.2024 (AQI breached 400 in the evening); revoked 24.12.2024.",
     "source_url": "https://pib.gov.in/PressReleaseIframePage.aspx?PRID=2085070",
     "source_url_2": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2087699"},
    {"season": "2024-25", "stage": 3, "from": "2025-01-03", "to": "2025-01-05",
     "note": "Stage-III invoked evening of 03.01.2025 (AQI 371 at 4 pm); revoked 05.01.2025 (AQI 339 at 4 pm).",
     "source_url": "https://www.newsonair.gov.in/caqm-revokes-stage-iii-of-grap-in-ncr-stages-i-and-ii-remain-in-effect",
     "source_url_2": "https://caqm.nic.in/WriteReadData/LINKS/GRAP%20Order%20dt%20050120253dce9732-7202-4746-973c-e3591a0a8de2.pdf"},
    {"season": "2024-25", "stage": 3, "from": "2025-01-09", "to": "2025-01-12",
     "note": "Stage-III invoked 09.01.2025; revoked by CAQM order dated 12.01.2025.",
     "source_url": "https://caqm.nic.in/WriteReadData/LINKS/GRAP%20ORDER%20Revocation%20of%20Stage-III59eedf61-2738-4505-87ce-4e4e1cd514e0.pdf",
     "source_url_2": CAQM_ORDERS_INDEX},
    {"season": "2024-25", "stage": 3, "from": "2025-01-15", "to": "2025-01-17",
     "note": "Stage-III and IV invoked 15.01.2025 (AQI >350, sharp rise); Stage-IV revoked 16.01.2025 (AQI 302), Stage-III revoked by order dated 17.01.2025.",
     "source_url": "https://www.newsonair.gov.in/stage-iv-of-grap-revoked-in-ncr-as-air-quality-improves",
     "source_url_2": "https://caqm.nic.in/WriteReadData/LINKS/9f159936-e790-454a-9767-c6bb893fcd52.pdf"},
    {"season": "2024-25", "stage": 4, "from": "2025-01-15", "to": "2025-01-16",
     "note": "Stage-IV invoked 15.01.2025; revoked 16.01.2025 on AQI improving to 302.",
     "source_url": "https://www.newsonair.gov.in/grape-4-revoked-in-delhi-in-view-of-improved-air-quality",
     "source_url_2": "https://x.com/CAQM_Official/status/1879899286537928962"},
]
WINDOWS_CAVEAT = (
    "Windows compiled from CAQM orders as reported by PIB / All India Radio / CAQM "
    "PDFs (URLs per window); a short Stage-III spell sometimes reported for 9-12 Dec "
    "2024 could not be confirmed against a primary source and is NOT included."
)

# ---------------------------------------------------------------- NCR -------
NCR_SOURCE_URL = "https://ncrpb.nic.in/ncrconstituent.html"
NCR_DEFINITION = (
    "National Capital Region as notified by the NCR Planning Board: the whole of "
    "NCT Delhi plus 24 districts - Haryana (14): Faridabad, Gurugram, Nuh, Rohtak, "
    "Sonepat, Rewari, Jhajjhar, Panipat, Palwal, Bhiwani, Charkhi Dadri, "
    "Mahendragarh, Jind, Karnal; Uttar Pradesh (8): Meerut, Ghaziabad, Gautam Budh "
    "Nagar, Bulandshahr, Baghpat, Hapur, Shamli, Muzaffarnagar; Rajasthan (2): "
    "Alwar, Bharatpur (source: " + NCR_SOURCE_URL + ")."
)
NCR_DISTRICTS: dict[str, list[str]] = {
    "Delhi": ["*"],  # whole NCT (all 11 ADM2 units)
    "Haryana": ["Faridabad", "Gurugram", "Nuh", "Rohtak", "Sonepat", "Rewari",
                "Jhajjhar", "Panipat", "Palwal", "Bhiwani", "Charkhi Dadri",
                "Mahendragarh", "Jind", "Karnal"],
    "Uttar Pradesh": ["Meerut", "Ghaziabad", "Gautam Budh Nagar", "Bulandshahr",
                      "Baghpat", "Hapur", "Shamli", "Muzaffarnagar"],
    "Rajasthan": ["Alwar", "Bharatpur"],
}
# NCRPB name -> geoBoundaries ADM2 shapeName (documented mismatches)
NCR_ALIASES: dict[str, str] = {
    "Gurugram": "Gurgaon",                 # renamed 2016
    "Nuh": "Mewat",                        # renamed 2016
    "Sonepat": "Sonipat",                  # spelling
    "Jhajjhar": "Jhajjar",                 # spelling
    "Gautam Budh Nagar": "Gautam Buddha Nagar",
    "Shamli": "Samli",                     # spelling in geoBoundaries
    "Charkhi Dadri": "Bhiwani",            # carved out of Bhiwani in 2016; ADM2 layer predates the split
}

KILN_NOTE = (
    "Method: brick-kiln locations inside the NCR are matched to raw VIIRS-SNPP "
    "detections (2023-2024 archives) through 0.01-deg cells with an 8-neighbour "
    "lookup; detections whose acquisition date falls inside a CAQM GRAP Stage-III or "
    "Stage-IV window are counted. 'kilns' = registry kiln-class sources (>=15 "
    "detections 2015-24); 'kiln_sites' = every SentinelKilnDB kiln site in the NCR, "
    "grouped by cell. Honesty: kiln thermal activity overlapping a Stage-III/IV window "
    "is a lead for field verification, not a violation finding - GRAP Stage-III orders "
    "close brick kilns, hot mix plants and stone crushers in the NCR but exempt units on "
    "approved fuels/technology, which satellites cannot see; a ~1 km cell can contain "
    "several kilns or unrelated burning (crop-residue fires peak in the same November "
    "weeks); VIIRS 375 m detects only the hottest/largest kiln activity. Windows are "
    "inclusive of the invocation and revocation dates; the detection archive ends "
    "2024-12-31, so January-2025 windows are listed but not evaluated."
)


def _d(s: str) -> date:
    return date.fromisoformat(s)


def stage3plus_windows(windows: list[dict] | None = None) -> list[tuple[date, date, list[dict]]]:
    """Merge every Stage-III/IV window into disjoint (start, end, members) runs."""
    ws = sorted((w for w in (windows or STAGE_WINDOWS) if w["stage"] >= 3),
                key=lambda w: (_d(w["from"]), _d(w["to"])))
    merged: list[tuple[date, date, list[dict]]] = []
    for w in ws:
        s, e = _d(w["from"]), _d(w["to"])
        if merged and s <= merged[-1][1]:
            ps, pe, mem = merged[-1]
            merged[-1] = (ps, max(pe, e), mem + [w])
        else:
            merged.append((s, e, [w]))
    return merged


def ncr_district_set() -> tuple[set[tuple[str, str]], list[dict]]:
    """{(state, adm2_name)} for the NCR plus the alias/mismatch log."""
    from pipeline import geo
    c = geo._load()
    by_state: dict[str, set[str]] = {}
    for st, name in zip(c["district_state"], c["district_names"]):
        by_state.setdefault(st, set()).add(name)
    keys: set[tuple[str, str]] = set()
    log: list[dict] = []
    for st, names in NCR_DISTRICTS.items():
        have = by_state.get(st, set())
        if names == ["*"]:
            keys.update((st, n) for n in have)
            log.append({"state": st, "ncrpb_name": "whole NCT", "adm2_name": sorted(have),
                        "status": "matched"})
            continue
        for n in names:
            adm2 = NCR_ALIASES.get(n, n)
            if adm2 in have:
                keys.add((st, adm2))
                log.append({"state": st, "ncrpb_name": n, "adm2_name": adm2,
                            "status": "matched" if adm2 == n else "alias"})
            else:
                log.append({"state": st, "ncrpb_name": n, "adm2_name": None,
                            "status": "missing in ADM2 layer"})
    return keys, log


def _cell_key(lat, lon) -> np.ndarray:
    cy = np.round(np.asarray(lat, dtype=float) / CELL).astype(np.int64)
    cx = np.round(np.asarray(lon, dtype=float) / CELL).astype(np.int64)
    return cy * KEY_MULT + cx


def _map_to_cells(df: pd.DataFrame, key_to_id: dict[int, int]) -> pd.Series:
    """Id of the target cell hit by each detection (exact cell first, then 8 neighbours)."""
    key = pd.Series(_cell_key(df.latitude.values, df.longitude.values), index=df.index)
    out = pd.Series(np.nan, index=df.index)
    offsets = [0] + [dy * KEY_MULT + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                     if not (dy == 0 and dx == 0)]
    for off in offsets:
        hit = (key + off).map(key_to_id)
        out = out.where(out.notna(), hit)
    return out


def _load_archive(years: list[int]) -> pd.DataFrame:
    w, s, e, n = NCR_BBOX
    frames = []
    for y in years:
        p = RAW_FIRMS / f"viirs-snpp_{y}_India.csv"
        if not p.exists():
            print(f"[grap] missing archive {p.name}; skipping", flush=True)
            continue
        df = pd.read_csv(p, usecols=["latitude", "longitude", "acq_date", "frp", "daynight"])
        df = df[(df.latitude > s) & (df.latitude < n) & (df.longitude > w) & (df.longitude < e)]
        frames.append(df)
        print(f"[grap] {p.name}: {len(df)} detections in the NCR bbox", flush=True)
    if not frames:
        return pd.DataFrame(columns=["latitude", "longitude", "acq_date", "frp", "daynight"])
    det = pd.concat(frames, ignore_index=True)
    det["acq_date"] = pd.to_datetime(det.acq_date).dt.date
    return det


def _window_stats(d: pd.DataFrame, runs, archive_end: date) -> list[dict]:
    wins = []
    for s, e, members in runs:
        if s > archive_end:
            continue
        sub = d[(d.acq_date >= s) & (d.acq_date <= e)]
        wins.append({"from": s.isoformat(), "to": e.isoformat(), "n": int(len(sub)),
                     "days": int(sub.acq_date.nunique()),
                     "stages": sorted({m["stage"] for m in members}),
                     "season": members[0]["season"]})
    return wins


def build(years: list[int] | None = None) -> dict:
    from pipeline import geo

    t0 = time.time()
    years = years or ARCHIVE_YEARS
    archive_end = date(max(years), 12, 31)
    archive_start = date(min(years), 1, 1)
    runs = stage3plus_windows()

    def in_any_run(d: date) -> bool:
        return any(s <= d <= e for s, e, _ in runs)

    ncr_keys, match_log = ncr_district_set()
    det = _load_archive(years)
    if len(det):
        det["in_stage3plus"] = det.acq_date.map(in_any_run)
        det["winter"] = det.acq_date.map(lambda d: d.month in (10, 11, 12, 1, 2))
    else:
        det["in_stage3plus"] = False
        det["winter"] = False

    # ---- layer 1: registry kiln-class sources --------------------------------
    src = pd.read_csv(PROCESSED / "sources_classified.csv",
                      usecols=["sid", "cls", "lat", "lon", "n", "name"])
    jur = pd.read_csv(PROCESSED / "source_jurisdiction.csv")
    src = src.merge(jur, on="sid", how="left")
    in_ncr = pd.Series([(st, di) in ncr_keys for st, di in zip(src.state, src.district)],
                       index=src.index)
    kilns = src[(src.cls == "kiln") & in_ncr].copy()
    kiln_sids = set(kilns.sid.astype(int))
    cells = pd.read_csv(PROCESSED / "cells_index.csv")
    cells = cells[cells.sid.isin(kiln_sids)]
    key_to_sid = dict(zip(cells.key.astype(np.int64), cells.sid.astype(int)))
    det["sid"] = _map_to_cells(det, key_to_sid) if len(det) else np.nan
    print(f"[grap] {len(kilns)} registry kiln sources inside the NCR "
          f"(of {int((src.cls == 'kiln').sum())} nationally); "
          f"{int(det.sid.notna().sum())} detections on them", flush=True)

    out_kilns = []
    for r in kilns.itertuples():
        d = det[det.sid == int(r.sid)]
        ds = d[d.in_stage3plus]
        out_kilns.append({
            "sid": int(r.sid), "name": r.name if isinstance(r.name, str) else None,
            "lat": round(float(r.lat), 4), "lon": round(float(r.lon), 4),
            "state": r.state, "district": r.district,
            "n_registry": int(r.n), "n_total": int(len(d)),
            "n_winter": int(d.winter.sum()) if len(d) else 0,
            "n_in_stage3plus": int(len(ds)),
            "days_in_stage3plus": int(ds.acq_date.nunique()) if len(ds) else 0,
            "night_in_stage3plus": int((ds.daynight == "N").sum()) if len(ds) else 0,
            "max_frp_in_stage3plus": round(float(ds.frp.max()), 1) if len(ds) else None,
            "windows": _window_stats(d, runs, archive_end),
        })
    out_kilns.sort(key=lambda k: (-k["n_in_stage3plus"], -k["days_in_stage3plus"], -k["n_total"]))

    # ---- layer 2: SentinelKilnDB kiln sites grouped by 0.01-deg cell ---------
    sites_out: dict = {"n_sites_ncr": 0, "n_cells": 0, "by_district": [], "top_cells": [],
                       "totals": {}}
    lp_path = RAW_LABELS / "labels_points.csv"
    if lp_path.exists():
        lp = pd.read_csv(lp_path)
        lp = lp[lp.category == "kiln"]
        w, s_, e_, n_ = NCR_BBOX
        lp = lp[(lp.lat > s_) & (lp.lat < n_) & (lp.lon > w) & (lp.lon < e_)].copy()
        st, di = geo.assign_admin(lp.lat.values, lp.lon.values)
        lp["state"], lp["district"] = st, di
        lp = lp[[(a, b) in ncr_keys for a, b in zip(lp.state, lp.district)]].copy()
        lp["key"] = _cell_key(lp.lat.values, lp.lon.values)
        cell_tbl = (lp.groupby("key")
                    .agg(n_sites=("name", "size"), lat=("lat", "mean"), lon=("lon", "mean"),
                         state=("state", "first"), district=("district", "first"))
                    .reset_index())
        key_to_cell = dict(zip(cell_tbl.key.astype(np.int64), range(len(cell_tbl))))
        det["cell"] = _map_to_cells(det, key_to_cell) if len(det) else np.nan
        dc = det[det.cell.notna()].copy()
        dc["cell"] = dc.cell.astype(int)
        per_cell = dc.groupby("cell").agg(
            n_total=("frp", "size"), n_winter=("winter", "sum"),
            n_in=("in_stage3plus", "sum")).reindex(range(len(cell_tbl))).fillna(0).astype(int)
        days_in = dc[dc.in_stage3plus].groupby("cell").acq_date.nunique()
        night_in = dc[dc.in_stage3plus & (dc.daynight == "N")].groupby("cell").size()
        cell_tbl["n_total"] = per_cell.n_total.values
        cell_tbl["n_winter"] = per_cell.n_winter.values
        cell_tbl["n_in_stage3plus"] = per_cell.n_in.values
        cell_tbl["days_in_stage3plus"] = cell_tbl.index.map(days_in).fillna(0).astype(int)
        cell_tbl["night_in_stage3plus"] = cell_tbl.index.map(night_in).fillna(0).astype(int)

        by_d = []
        for (stt, dist), g in cell_tbl.groupby(["state", "district"]):
            by_d.append({"state": stt, "district": dist, "n_sites": int(g.n_sites.sum()),
                         "n_cells": int(len(g)),
                         "cells_with_any_detection": int((g.n_total > 0).sum()),
                         "cells_active_in_stage3plus": int((g.n_in_stage3plus > 0).sum()),
                         "detections_in_stage3plus": int(g.n_in_stage3plus.sum()),
                         "detections_winter": int(g.n_winter.sum()),
                         "detections_total": int(g.n_total.sum())})
        by_d.sort(key=lambda r: (-r["detections_in_stage3plus"], -r["n_sites"]))
        top = cell_tbl[cell_tbl.n_in_stage3plus > 0].sort_values(
            ["n_in_stage3plus", "days_in_stage3plus"], ascending=False).head(40)
        top_cells = []
        for idx, r in top.iterrows():
            d = dc[dc.cell == idx]
            top_cells.append({"lat": round(float(r.lat), 4), "lon": round(float(r.lon), 4),
                              "state": r.state, "district": r.district,
                              "n_sites": int(r.n_sites), "n_total": int(r.n_total),
                              "n_winter": int(r.n_winter),
                              "n_in_stage3plus": int(r.n_in_stage3plus),
                              "days_in_stage3plus": int(r.days_in_stage3plus),
                              "night_in_stage3plus": int(r.night_in_stage3plus),
                              "windows": _window_stats(d, runs, archive_end)})
        sites_out = {
            "note": ("SentinelKilnDB kiln sites (CC BY-NC 4.0) inside NCR districts, grouped by "
                     "0.01-deg cell; a detection in the cell or its 8 neighbours is attributed to "
                     "the cell. Weaker attribution than registry sources: neighbouring fields, "
                     "roads and other kilns share the ~1 km cell."),
            "n_sites_ncr": int(len(lp)), "n_cells": int(len(cell_tbl)),
            "by_district": by_d, "top_cells": top_cells,
            "totals": {
                "cells_with_any_detection": int((cell_tbl.n_total > 0).sum()),
                "cells_active_in_stage3plus": int((cell_tbl.n_in_stage3plus > 0).sum()),
                "sites_in_active_cells": int(cell_tbl.loc[cell_tbl.n_in_stage3plus > 0, "n_sites"].sum()),
                "detections_in_stage3plus": int(cell_tbl.n_in_stage3plus.sum()),
                "detections_winter": int(cell_tbl.n_winter.sum()),
                "detections_total": int(cell_tbl.n_total.sum()),
                "night_in_stage3plus": int(cell_tbl.night_in_stage3plus.sum()),
                "by_state": {s2: int(g.n_sites.sum()) for s2, g in cell_tbl.groupby("state")},
                "active_cells_by_state": {s2: int((g.n_in_stage3plus > 0).sum())
                                          for s2, g in cell_tbl.groupby("state")},
            },
        }
        print(f"[grap] kiln sites: {sites_out['n_sites_ncr']} in {sites_out['n_cells']} cells; "
              f"{sites_out['totals']['cells_active_in_stage3plus']} cells active in Stage-III+ "
              f"windows ({sites_out['totals']['detections_in_stage3plus']} detections)", flush=True)

    windows = []
    for w_ in STAGE_WINDOWS:
        ww = dict(w_)
        ww["in_archive"] = _d(w_["from"]) <= archive_end and _d(w_["to"]) >= archive_start
        ww["days"] = (_d(w_["to"]) - _d(w_["from"])).days + 1
        windows.append(ww)
    total_days = sum((min(e, archive_end) - s).days + 1 for s, e, _ in runs if s <= archive_end)
    states_present = sorted({k["state"] for k in out_kilns if k["state"]})
    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": KILN_NOTE,
        "windows_caveat": WINDOWS_CAVEAT,
        "grap_schedule_url": GRAP_SCHEDULE_URL,
        "stages": windows,
        "stage3plus_runs": [{"from": s.isoformat(), "to": e.isoformat(),
                             "days": (e - s).days + 1,
                             "stages": sorted({m["stage"] for m in members}),
                             "season": members[0]["season"]} for s, e, members in runs],
        "ncr_definition": NCR_DEFINITION,
        "ncr_source_url": NCR_SOURCE_URL,
        "ncr_matching": match_log,
        "archive_years": years,
        "archive_end": archive_end.isoformat(),
        "kilns": out_kilns,
        "kiln_sites": sites_out,
        "totals": {
            "kilns_ncr": len(out_kilns),
            "kilns_active_in_stage3plus": sum(1 for k in out_kilns if k["n_in_stage3plus"] > 0),
            "detections_in_stage3plus": int(sum(k["n_in_stage3plus"] for k in out_kilns)),
            "detections_total_archive": int(sum(k["n_total"] for k in out_kilns)),
            "detections_winter_archive": int(sum(k["n_winter"] for k in out_kilns)),
            "stage3plus_days_in_archive": int(total_days),
            "by_state": {st: int(sum(1 for k in out_kilns if k["state"] == st)) for st in states_present},
            "active_by_state": {st: int(sum(1 for k in out_kilns if k["state"] == st and k["n_in_stage3plus"] > 0))
                                for st in states_present},
            "kiln_sites_ncr": sites_out.get("n_sites_ncr", 0),
            "kiln_site_cells_active_in_stage3plus": sites_out.get("totals", {}).get("cells_active_in_stage3plus", 0),
            "kiln_site_detections_in_stage3plus": sites_out.get("totals", {}).get("detections_in_stage3plus", 0),
        },
        "elapsed_s": round(time.time() - t0, 1),
    }
    return payload


def main() -> None:
    payload = build()
    OUT_PATH.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    t = payload["totals"]
    print(f"[grap] registry kilns in NCR {t['kilns_ncr']} (active in Stage-III+ {t['kilns_active_in_stage3plus']}, "
          f"detections {t['detections_in_stage3plus']} of {t['detections_total_archive']}); "
          f"kiln sites {t['kiln_sites_ncr']} -> {t['kiln_site_cells_active_in_stage3plus']} active cells, "
          f"{t['kiln_site_detections_in_stage3plus']} detections in {t['stage3plus_days_in_archive']} Stage-III+ days "
          f"-> {OUT_PATH.name} in {payload['elapsed_s']}s", flush=True)
    for m in payload["ncr_matching"]:
        if m["status"] != "matched":
            print(f"[grap] NCR name map: {m['state']} / {m['ncrpb_name']} -> {m['adm2_name']} ({m['status']})",
                  flush=True)


if __name__ == "__main__":
    main()
