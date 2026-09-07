"""pipeline.geo.assign_admin against the geoBoundaries data (skips when absent)."""
from __future__ import annotations

import pytest

geo = pytest.importorskip("pipeline.geo", reason="shapely not installed")

HAVE_BOUNDARIES = geo.CACHE_PATH.exists() or (geo.ADM1_PATH.exists() and geo.ADM2_PATH.exists())
pytestmark = pytest.mark.skipif(not HAVE_BOUNDARIES,
                                reason="geoBoundaries IND_ADM1/ADM2 (or the adm cache) absent")


def test_new_delhi_is_delhi():
    states, districts = geo.assign_admin([28.6139], [77.2090])
    assert states == ["Delhi"]
    assert districts[0] is None or isinstance(districts[0], str)


def test_mumbai_is_maharashtra():
    states, districts = geo.assign_admin([19.0760], [72.8777])
    assert states == ["Maharashtra"]
    assert districts[0] and "Mumbai" in districts[0]


def test_batch_matches_singletons_and_offshore_is_none():
    pts = [(28.6139, 77.2090), (19.0760, 72.8777), (12.0, 60.0), (float("nan"), 77.0)]
    states, districts = geo.assign_admin([p[0] for p in pts], [p[1] for p in pts])
    assert states[:2] == ["Delhi", "Maharashtra"]
    assert states[2] is None and districts[2] is None      # Arabian Sea, far offshore
    assert states[3] is None and districts[3] is None      # non-finite input
    assert len(states) == len(districts) == 4


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        geo.assign_admin([1.0, 2.0], [3.0])


def test_norm_name_strips_diacritics():
    assert geo.norm_name("Jhārkhand") == "Jharkhand"
    assert geo.norm_name("  Tamil   Nadu ") == "Tamil Nadu"
    assert geo.norm_name(None) is None


def test_state_names_look_like_india():
    names = set(geo.state_names())
    assert {"Delhi", "Maharashtra", "Punjab", "Tamil Nadu"} <= names
    assert 30 <= len(names) <= 40
