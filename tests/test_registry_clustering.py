"""pipeline.build_registry on a tiny synthetic archive: two-tier merging, region split, features."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from pipeline import build_registry as br
from pipeline.config import CELL, CORE_CELL_DETECTIONS, MAX_COMPONENT_CELLS, MIN_CELL_DETECTIONS

assert MIN_CELL_DETECTIONS == 15 and CORE_CELL_DETECTIONS == 30 and MAX_COMPONENT_CELLS == 150, \
    "synthetic scenario is sized for the documented thresholds"

WEAK = 20          # >= MIN_CELL_DETECTIONS, < CORE_CELL_DETECTIONS
CORE = 40


def key(cy: int, cx: int) -> int:
    return cy * br.KEY_MULT + cx


def dets(cy, cx, n, *, night, months, years, type_=0, frp=5.0):
    combos = [(y, m) for y in years for m in months]
    rows = []
    for i in range(n):
        y, m = combos[i % len(combos)]
        rows.append({"latitude": round(cy * CELL, 2), "longitude": round(cx * CELL, 2),
                     "acq_date": f"{y}-{m:02d}-15", "acq_time": 2030 if night else 730,
                     "satellite": "N", "instrument": "VIIRS", "confidence": "n",
                     "frp": frp, "daynight": "N" if night else "D", "type": type_})
    return rows


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("registry")
    raw, out = root / "raw", root / "processed"
    raw.mkdir()
    rows = []
    ind = dict(night=True, months=range(1, 13), years=(2019, 2020), type_=2)
    # A. industrial: 3 cores (one diagonal) + 1 weak border cell -> ONE source of 4 cells
    rows += dets(2000, 7800, CORE, **ind) + dets(2000, 7801, CORE, **ind)
    rows += dets(2001, 7802, CORE, **ind) + dets(2001, 7800, WEAK, **ind)
    # B. no bridging: core | weak | core -> TWO sources, the weak cell joins the stronger core
    spring = dict(night=False, months=(3, 4), years=(2020,))
    rows += dets(2100, 7800, CORE, **spring) + dets(2100, 7801, WEAK, **spring)
    rows += dets(2100, 7802, CORE + 10, **spring)
    # C. lone weak cell: registry threshold met but no adjacent core -> background only
    rows += dets(2300, 7800, WEAK, **spring)
    # D. below registry threshold -> background map only / nowhere
    rows += dets(2400, 7800, 10, **spring) + dets(2400, 7805, 2, **spring)
    # E. 13x13 block of cores (169 > MAX_COMPONENT_CELLS) -> split into 0.1-deg blocks
    agri = dict(night=False, months=(10, 11), years=(2020,), type_=0, frp=12.0)
    for cy in range(2200, 2213):
        for cx in range(7900, 7913):
            rows += dets(cy, cx, CORE_CELL_DETECTIONS, **agri)
    pd.DataFrame(rows).to_csv(raw / "viirs-synth_2020_India.csv", index=False)

    mp = pytest.MonkeyPatch()
    mp.setattr(br, "RAW_FIRMS", raw)
    mp.setattr(br, "PROCESSED", out)
    try:
        br.main()
    finally:
        mp.undo()
    return {
        "src": pd.read_csv(out / "sources.csv"),
        "monthly": pd.read_csv(out / "source_monthly.csv"),
        "cells": pd.read_csv(out / "cells_index.csv"),
        "bg": pd.read_csv(out / "background_cells.csv"),
        "meta": json.loads((out / "registry_meta.json").read_text()),
    }


def sid_of(built, cy, cx):
    hit = built["cells"].loc[built["cells"].key == key(cy, cx), "sid"]
    assert len(hit) == 1, f"cell ({cy},{cx}) should belong to exactly one source"
    return int(hit.iloc[0])


def test_outputs_and_feature_columns(built):
    src = built["src"]
    expected = {"sid", "n", "lat", "lon", "night_n", "frp_mean", "frp_max", "first_seen",
                "last_seen", "ym_active", "years_active", "area_cells", "type2_frac",
                "night_frac", "months_per_year", "dets_per_ym", "season_top2",
                "season_entropy", "is_region"} | {f"m{i:02d}" for i in range(1, 13)}
    assert expected <= set(src.columns)
    assert len(src) == 7                       # A(1) + B(2) + E(4)
    assert src.sid.is_unique
    season = src[[f"m{i:02d}" for i in range(1, 13)]].sum(axis=1)
    assert season.round(6).eq(1.0).all()
    assert built["meta"]["n_sources"] == 7
    assert built["meta"]["registry_cells"] == 4 + 3 + 1 + 169
    assert built["meta"]["input_files"] == ["viirs-synth_2020_India.csv"]
    assert built["meta"]["min_cell_detections"] == MIN_CELL_DETECTIONS


def test_two_tier_merge_cores_and_border(built):
    a = sid_of(built, 2000, 7800)
    assert sid_of(built, 2000, 7801) == a               # orthogonal core neighbour
    assert sid_of(built, 2001, 7802) == a               # diagonal core neighbour
    assert sid_of(built, 2001, 7800) == a               # weak border cell attaches
    row = built["src"].set_index("sid").loc[a]
    assert row.area_cells == 4 and row.n == 3 * CORE + WEAK
    assert row.night_frac == 1.0 and row.months_per_year == 12.0
    assert row.years_active == 2 and row.type2_frac == 1.0
    assert row.first_seen == 20190115 and row.last_seen == 20201215
    assert row.season_top2 < 0.3 and not row.is_region
    assert row.frp_mean == pytest.approx(5.0) and row.lat == pytest.approx(20.005, abs=1e-3)


def test_border_cell_never_bridges_two_cores(built):
    left, right = sid_of(built, 2100, 7800), sid_of(built, 2100, 7802)
    assert left != right
    assert sid_of(built, 2100, 7801) == right           # joins the stronger (50 > 40) core
    src = built["src"].set_index("sid")
    assert src.loc[left].area_cells == 1 and src.loc[left].n == CORE
    assert src.loc[right].area_cells == 2 and src.loc[right].n == CORE + 10 + WEAK
    assert src.loc[left].night_frac == 0.0 and src.loc[left].months_per_year == 2.0


def test_weak_and_subthreshold_cells_stay_background(built):
    cells, bg = built["cells"], built["bg"].set_index("key")
    assert key(2300, 7800) not in set(cells.key)        # lone weak cell: not a source
    assert bg.loc[key(2300, 7800), "n"] == WEAK         # ...but still suppresses alerts
    assert key(2400, 7800) not in set(cells.key)
    assert bg.loc[key(2400, 7800), "n"] == 10
    assert key(2400, 7805) not in bg.index              # 2 detections: below BACKGROUND_MIN


def test_oversized_component_is_split_into_regions(built):
    src = built["src"]
    regions = src[src.is_region]
    assert len(regions) == 4
    assert sorted(regions.area_cells.tolist()) == [9, 30, 30, 100]
    assert regions.area_cells.sum() == 169
    assert (regions.night_frac == 0.0).all()
    assert (regions.months_per_year == 2.0).all()
    assert (regions.season_top2.round(6) == 1.0).all()
    assert set(regions.sid) == {sid_of(built, cy, cx) for cy, cx in
                                ((2200, 7900), (2200, 7912), (2212, 7900), (2212, 7912))}
    assert len({sid_of(built, 2200, 7900), sid_of(built, 2209, 7909)}) == 1   # same block
    assert sid_of(built, 2209, 7909) != sid_of(built, 2210, 7909)              # block edge


def test_monthly_rows_reconcile_with_sources(built):
    src, monthly = built["src"], built["monthly"]
    assert set(monthly.columns) == {"sid", "ym", "n"}
    assert monthly.groupby("sid").n.sum().sort_index().tolist() == \
        src.sort_values("sid").n.tolist()
    assert monthly.ym.between(201901, 202012).all()
    assert monthly.groupby("sid").ym.nunique().sort_index().tolist() == \
        src.sort_values("sid").ym_active.tolist()
