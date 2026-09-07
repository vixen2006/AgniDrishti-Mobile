"""pipeline.live scoring: severity table, score bounds, key stability, reasons."""
from __future__ import annotations

import math
import random

import pytest

from pipeline.live import (INDUSTRIAL_RADIUS_KM, alert_key, assess_cluster, build_reasons,
                           haversine_km)
from server.security import ALERT_KEY_RE

# (near_km, landuse, n_sat, night, max_frp) -> (tier, severity)
SEVERITY_TABLE = [
    ((5.0, False, 2, True, 3.0), ("industrial", 3)),      # confirmed + night
    ((5.0, False, 3, False, 20.0), ("industrial", 3)),    # confirmed + strong FRP
    ((5.0, False, 2, False, 3.0), ("industrial", 2)),     # confirmed only
    ((5.0, False, 1, True, 3.0), ("industrial", 2)),      # night only
    ((5.0, False, 1, False, 40.0), ("industrial", 2)),    # FRP only
    ((5.0, False, 1, False, 3.0), ("industrial", 0)),     # industrial but weak & unconfirmed
    ((19.0, False, 2, True, 50.0), ("other", 1)),         # far from industry, confirmed
    ((19.0, False, 1, True, 50.0), ("other", 0)),         # far, single satellite
    ((None, False, 2, True, 50.0), ("other", 1)),         # no registry at all
    ((None, True, 2, False, 20.0), ("industrial", 3)),    # land-use context, no proximity
    ((float("nan"), False, 2, True, 5.0), ("other", 1)),  # NaN distance means unknown
    ((INDUSTRIAL_RADIUS_KM, False, 2, True, 1.0), ("industrial", 3)),    # boundary in
    ((INDUSTRIAL_RADIUS_KM + 0.1, False, 2, True, 1.0), ("other", 1)),   # boundary out
    ((5.0, False, 2, False, 15.0), ("industrial", 2)),    # FRP must exceed 15, not equal
]


@pytest.mark.parametrize("args,expected", SEVERITY_TABLE)
def test_severity_table(args, expected):
    near_km, landuse, n_sat, night, frp = args
    v = assess_cluster(3, frp, night, n_sat, near_km, landuse)
    assert (v["tier"], v["severity"]) == expected
    assert set(v) == {"tier", "score", "severity"}


def test_score_bounds_random_sweep():
    rng = random.Random(7)
    for _ in range(2000):
        near = rng.choice([None, float("nan"), rng.uniform(0, 60)])
        v = assess_cluster(rng.randint(1, 60), rng.uniform(0, 400), rng.random() < 0.5,
                           rng.randint(0, 4), near, rng.random() < 0.2)
        assert 0.0 <= v["score"] <= 1.0
        assert v["severity"] in (0, 1, 2, 3)
        assert v["tier"] in ("industrial", "other")
        assert v["score"] == round(v["score"], 3)


def test_score_components_are_monotonic():
    base = assess_cluster(1, 1.0, False, 1, 20.0)["score"]
    assert assess_cluster(1, 1.0, True, 1, 20.0)["score"] == pytest.approx(base + 0.15, abs=1e-3)
    assert assess_cluster(1, 1.0, False, 2, 20.0)["score"] > base
    two = assess_cluster(1, 1.0, False, 2, 20.0)["score"]
    assert assess_cluster(1, 1.0, False, 3, 20.0)["score"] >= two
    assert assess_cluster(1, 90.0, False, 1, 20.0)["score"] > base
    assert assess_cluster(10, 1.0, False, 1, 20.0)["score"] > base
    assert assess_cluster(1, 1.0, False, 1, 2.0)["score"] > base
    # saturation: everything maxed out still sums to <= 1
    top = assess_cluster(100, 1000.0, True, 4, 0.0, True)["score"]
    assert top == pytest.approx(1.0, abs=1e-3)
    # proximity beyond 25 km contributes nothing more than unknown proximity
    far = assess_cluster(1, 1.0, False, 1, 30.0)["score"]
    assert far == assess_cluster(1, 1.0, False, 1, None)["score"]


def test_alert_key_format_and_stability():
    assert alert_key(21.3377, 78.9692) == "a_21.338_78.969"
    assert alert_key(21.3401, 78.9692) == alert_key(21.3404, 78.9692)   # same 3-dp cell
    assert alert_key(-1.5, -70.25) == "a_-1.500_-70.250"
    assert alert_key(0.0, 0.0) == "a_0.000_0.000"
    for lat, lon in ((8.0, 68.0), (37.5, 97.5), (28.6139, 77.209), (-0.0004, 100.0)):
        assert ALERT_KEY_RE.match(alert_key(lat, lon)), alert_key(lat, lon)
    # the pipeline collision breaker (trailing x) stays a valid key; junk does not
    assert ALERT_KEY_RE.match("a_21.338_78.969x")
    for bad in ("a_21.33_78.969", "a_21.338_78.9690", "b_21.338_78.969", "a_21.338_78.969;",
                "a_21.338_78.969xxxxx", "archive", "", "a__", "a_21.338_78.969/../x"):
        assert not ALERT_KEY_RE.match(bad), bad


def test_haversine_sanity():
    assert haversine_km(0, 0, 0, 0) == 0.0
    assert haversine_km(28.6139, 77.2090, 19.0760, 72.8777) == pytest.approx(1150, rel=0.02)
    assert haversine_km(21.0, 78.0, 21.0, 78.01) == pytest.approx(1.04, rel=0.05)


def test_build_reasons_content():
    r = build_reasons(3, 20.0, True, ["N20", "SNPP"], 4.2, 366, None, "heavy_industry", False)
    assert r[0].startswith("4.2 km from heavy industry source source #366")
    assert "within 10 km industrial radius" in r[0]
    assert "confirmed by 2 satellites (N20, SNPP)" in r
    assert any("night-time detection" in x for x in r)
    assert "max FRP 20.0 MW (high radiative power)" in r
    assert r[-1] == "3 detections in a historically quiet 0.01-deg cell cluster"
    assert not any("land-use" in x for x in r)

    r2 = build_reasons(1, 1.0, False, ["N21"], 19.0, 12, "Tata Steel", "heavy_industry", True)
    assert r2[0] == "nearest industrial source Tata Steel is 19.0 km away"
    assert "inside an industrial land-use context" in r2
    assert "seen by one satellite (N21) - unconfirmed" in r2
    assert "max FRP 1.0 MW" in r2
    assert r2[-1] == "1 detection in a historically quiet 0.01-deg cell cluster"

    r3 = build_reasons(2, 0.0, False, [], None, None, None, None, False)
    assert "seen by one satellite (unknown) - unconfirmed" in r3
    assert not any("km" in x and "source" in x for x in r3)
    assert all(isinstance(x, str) and x for x in r3)


def test_reasons_never_mention_violation():
    words = ("violation", "illegal", "culprit", "guilty")
    for args in [(3, 20.0, True, ["N20", "SNPP"], 4.2, 1, "X", "kiln", True),
                 (1, 0.5, False, ["MODIS"], None, None, None, None, False)]:
        txt = " ".join(build_reasons(*args)).lower()
        assert not any(w in txt for w in words)
    assert math.isfinite(assess_cluster(1, 0.0, False, 0, None)["score"])
