"""API contracts against the REAL processed data (skips on a bare checkout).

The `api_client` fixture (conftest.py) redirects the triage store to a temporary
copy of alerts.db, so the POST tests below never mutate data/processed/alerts.db.
"""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET

import pytest

from tests.conftest import ROOT, requires_processed

pytestmark = requires_processed

CLASSES = {"flare", "heavy_industry", "kiln", "agri_seasonal", "unclassified"}
STATUSES = {"new", "acknowledged", "verified", "dismissed"}
KEY_RE = re.compile(r"^a_-?\d+\.\d{3}_-?\d+\.\d{3}x{0,4}$")
SYNTH_KEY = "a_0.000_0.000"   # well-formed, never produced over India


# ------------------------------------------------------------ helpers ---
def _first_state(client) -> str:
    return client.get("/api/report/index").json()["states"][0]["state"]


def _insert_synthetic_alert(client) -> str:
    from server import routes_alerts
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with routes_alerts._db_lock, routes_alerts._conn() as c:
        c.execute("DELETE FROM alerts WHERE key = ?", (SYNTH_KEY,))
        c.execute("DELETE FROM history WHERE key = ?", (SYNTH_KEY,))
        c.execute("""INSERT INTO alerts (key, lat, lon, first_seen, last_seen, n_detections,
                     max_frp, satellites, n_satellites, night, tier, score, severity, reasons,
                     status, note, detections, current, created_at, updated_at)
                     VALUES (?, 0.0, 0.0, ?, ?, 1, 1.0, '["N20"]', 1, 0, 'other', 0.1, 0,
                     '["synthetic test row"]', 'new', 'pytest', '[]', 0, ?, ?)""",
                  (SYNTH_KEY, now, now, now, now))
        c.commit()
    return SYNTH_KEY


# -------------------------------------------------------------- core ---
def test_stats_shape(api_client):
    r = api_client.get("/api/stats")
    assert r.status_code == 200
    d = r.json()
    assert {"generated_at", "n_sources", "n_detections_total", "by_class", "live"} <= set(d)
    assert d["n_sources"] > 0 and d["n_detections_total"] > d["n_sources"]
    assert set(d["by_class"]) <= CLASSES and sum(d["by_class"].values()) == d["n_sources"]
    assert {"fetched_at", "n_detections", "n_alerts"} <= set(d["live"])


def test_sources_geojson_shape_with_state_and_modis(api_client):
    d = api_client.get("/api/sources").json()
    assert d["type"] == "FeatureCollection"
    feats = d["features"]
    assert len(feats) == api_client.get("/api/stats").json()["n_sources"]
    props = feats[0]["properties"]
    required = {"id", "cls", "confidence", "n", "years_active", "months_per_year", "night_frac",
                "frp_mean", "frp_max", "seasonality", "first_seen", "last_seen", "area_cells",
                "state", "district", "modis_n", "modis_confirm_frac"}
    assert required <= set(props), required - set(props)
    assert len(props["seasonality"]) == 12
    assert all(f["properties"]["cls"] in CLASSES for f in feats)
    assert all(len(f["geometry"]["coordinates"]) == 2 for f in feats)
    tagged = sum(1 for f in feats if f["properties"]["state"])
    assert tagged > 0.9 * len(feats)
    with_modis = sum(1 for f in feats if f["properties"]["modis_confirm_frac"] is not None)
    assert with_modis > 0
    assert re.match(r"^\d{4}-\d{2}-\d{2}$", props["first_seen"])


def test_source_detail_80(api_client):
    r = api_client.get("/api/sources/80")
    assert r.status_code == 200
    d = r.json()
    assert d["properties"]["id"] == 80
    assert d["properties"]["cls"] in CLASSES
    assert isinstance(d["monthly"], list) and d["monthly"]
    assert {"ym", "n"} == set(d["monthly"][0])
    assert api_client.get("/api/sources/999999999").status_code == 404
    assert api_client.get("/api/sources/not-an-int").status_code == 422


def test_timeline_insights_metrics_live(api_client):
    t = api_client.get("/api/timeline").json()
    assert len(t["months"]) == 120 and t["months"][0] == "2015-01" and len(t["totals"]) == 120
    ins = api_client.get("/api/insights").json()
    assert {"new_2024", "gone_dark", "counts", "note"} <= set(ins)
    m = api_client.get("/api/metrics").json()
    assert {"holdout_report", "classes", "n_train", "registry"} <= set(m)
    live = api_client.get("/api/live").json()
    assert live["type"] == "FeatureCollection"
    assert isinstance(api_client.get("/api/alerts").json(), list)
    assert api_client.get("/api/replay").status_code in (200, 404)
    chips = api_client.get("/api/chips/80").json()
    assert {"tc", "swir", "acquired"} == set(chips)


# ------------------------------------------------------------ alerts2 ---
def test_alerts2_summary_and_rows(api_client):
    d = api_client.get("/api/alerts2").json()
    assert {"generated_at", "summary", "alerts", "note"} <= set(d)
    s = d["summary"]
    assert {"by_tier", "by_status", "by_severity", "last_refresh"} == set(s)
    assert set(s["by_tier"]) >= {"industrial", "other"}
    assert set(s["by_status"]) == STATUSES
    assert set(s["by_severity"]) == {"0", "1", "2", "3"}
    assert sum(s["by_tier"].values()) == sum(s["by_status"].values()) == len(d["alerts"])
    for i, a in enumerate(d["alerts"]):
        assert a["id"] == i and KEY_RE.match(a["key"]), a["key"]
        assert a["tier"] in ("industrial", "other") and a["severity"] in (0, 1, 2, 3)
        assert a["status"] in STATUSES and 0.0 <= a["score"] <= 1.0
        assert isinstance(a["reasons"], list) and isinstance(a["satellites"], list)
    assert "lead" in d["note"] and "<=3 h" in d["note"]
    assert api_client.get("/api/alerts2?tier=bogus").status_code == 422
    assert api_client.get("/api/alerts2?status=bogus").status_code == 422
    arch = api_client.get("/api/alerts2/archive?days=7").json()
    assert {"days", "summary", "n_total", "alerts"} <= set(arch) and arch["days"] == 7
    assert api_client.get("/api/alerts2/archive?days=99999").status_code == 422
    assert api_client.get("/api/alerts2/archive?days=0").status_code == 422


def test_alerts2_geojson_shape(api_client):
    r = api_client.get("/api/alerts2.geojson")
    assert r.status_code == 200
    d = r.json()
    assert d["type"] == "FeatureCollection"
    for feature in d["features"]:
        assert feature["type"] == "Feature"
        assert feature["geometry"]["type"] == "Point"
        lon, lat = feature["geometry"]["coordinates"]
        assert isinstance(lon, (int, float)) and isinstance(lat, (int, float))
        assert {"key", "severity", "status"} <= set(feature["properties"])
    assert api_client.get("/api/alerts2.geojson?status=bogus").status_code == 422


def test_alert_key_path_validation(api_client):
    for bad in ("not-a-key", "a_1_2", "a_21.338_78.969;drop", "%3Cscript%3E"):
        assert api_client.get(f"/api/alerts2/{bad}").status_code == 404, bad
        assert api_client.get(f"/api/alerts2/{bad}/history").status_code == 404, bad
        assert api_client.post(f"/api/alerts2/{bad}/status",
                               json={"status": "acknowledged"}).status_code == 404, bad
        assert api_client.get(f"/api/evidence/alert/{bad}").status_code == 404, bad
    assert api_client.get("/api/alerts2/a_1.000_2.000").status_code == 404   # well-formed, unknown
    assert api_client.get("/api/evidence/alert/a_1.000_2.000").status_code == 404


def test_status_round_trip_on_temp_db(api_client):
    from server import routes_alerts
    assert routes_alerts.DB_PATH == api_client.tmp_db, "tests must run on the temp copy"
    assert routes_alerts.DB_PATH != ROOT / "data" / "processed" / "alerts.db"
    key = _insert_synthetic_alert(api_client)
    one = api_client.get(f"/api/alerts2/{key}")
    assert one.status_code == 200 and one.json()["status"] == "new"
    r = api_client.post(f"/api/alerts2/{key}/status",
                        json={"status": "Acknowledged ", "note": "pytest", "by": "pytest"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["key"] == key and d["status"] == "acknowledged" and d["status_note"] == "pytest"
    assert d["id"] is None   # synthetic row is not current -> no position in the live list
    hist = api_client.get(f"/api/alerts2/{key}/history").json()
    assert hist[-1]["status"] == "acknowledged" and hist[-1]["by"] == "pytest"
    r2 = api_client.post(f"/api/alerts2/{key}/status", json={"status": "dismissed"})
    assert r2.json()["status"] == "dismissed"
    assert api_client.get(f"/api/alerts2/{key}").json()["status"] == "dismissed"
    assert api_client.post(f"/api/alerts2/{key}/status", json={"status": "bogus"}).status_code == 422
    assert api_client.post(f"/api/alerts2/{key}/status", json=[1, 2]).status_code == 422
    assert api_client.post("/api/alerts2/a_1.000_2.000/status",
                           json={"status": "verified"}).status_code == 404
    page = api_client.get(f"/api/evidence/alert/{key}")
    assert page.status_code == 200 and "<script" not in page.text.lower()
    assert "dismissed" in page.text


def test_status_write_token_gate(api_client, monkeypatch):
    from server import security
    key = _insert_synthetic_alert(api_client)
    monkeypatch.setattr(security, "_configured", True)
    monkeypatch.setattr(security, "_TOKEN", "pytest-token")
    r = api_client.post(f"/api/alerts2/{key}/status", json={"status": "verified"})
    assert r.status_code == 401
    r = api_client.post(f"/api/alerts2/{key}/status", json={"status": "verified"},
                        headers={"X-Agni-Token": "nope"})
    assert r.status_code == 401
    r = api_client.post(f"/api/alerts2/{key}/status", json={"status": "verified"},
                        headers={"X-Agni-Token": "pytest-token"})
    assert r.status_code == 200 and r.json()["status"] == "verified"
    # reads stay open in token mode
    assert api_client.get(f"/api/alerts2/{key}").status_code == 200


def test_status_rate_limit_per_client(api_client, monkeypatch):
    from server import security
    key = _insert_synthetic_alert(api_client)
    monkeypatch.setattr(security, "STATUS_LIMITER", security.PerClientLimiter(2, 60))
    codes = [api_client.post(f"/api/alerts2/{key}/status", json={"status": "new"}).status_code
             for _ in range(3)]
    assert codes[:2] == [200, 200] and codes[2] == 429
    r = api_client.post(f"/api/alerts2/{key}/status", json={"status": "new"})
    assert r.status_code == 429 and 1 <= int(r.headers["Retry-After"]) <= 60


def test_refresh_rate_limit_without_running_pipeline(api_client, monkeypatch):
    import server.app as app_module
    from server import security
    from server.core import _state
    calls = []
    monkeypatch.setattr(app_module, "_run_live_refresh", lambda: calls.append(1))
    monkeypatch.setattr(security, "REFRESH_BUCKET", security.TokenBucket(1, 1 / 60))
    assert _state.get("live_meta"), "live_meta.json expected in processed data"
    r1 = api_client.post("/api/refresh")
    assert r1.status_code == 200 and set(r1.json()["live"]) == {"fetched_at", "n_detections",
                                                                 "n_alerts"}
    r2 = api_client.post("/api/refresh")
    assert r2.status_code == 429 and 1 <= int(r2.headers["Retry-After"]) <= 60
    assert calls == [1]


# ---------------------------------------------------------- anomalies ---
def test_anomalies(api_client):
    d = api_client.get("/api/anomalies?months=12").json()
    assert {"generated_at", "method", "window", "min_z", "n_total", "items"} <= set(d)
    assert d["window"]["months"] == 12 and d["window"]["from"] <= d["window"]["to"]
    for it in d["items"][:20]:
        assert {"sid", "month", "n", "z", "kind", "cls"} <= set(it)
        assert it["kind"] in ("surge", "dark") and abs(it["z"]) >= 2.5
    assert len(d["items"]) <= 200
    assert api_client.get("/api/anomalies?months=121").status_code == 422
    assert api_client.get("/api/anomalies?min_z=-1").status_code == 422
    surges = api_client.get("/api/anomalies?kind=surge").json()["items"]
    assert all(it["kind"] == "surge" for it in surges)
    s = api_client.get("/api/sources/80/anomalies").json()
    assert s["sid"] == 80 and isinstance(s["items"], list)


# ------------------------------------------------------- jurisdictions ---
def test_jurisdictions_sum_to_registry(api_client):
    d = api_client.get("/api/jurisdictions").json()
    assert {"generated_at", "states", "unassigned", "method"} <= set(d)
    n_sources = api_client.get("/api/stats").json()["n_sources"]
    assert sum(s["n_sources"] for s in d["states"]) + d["unassigned"] == n_sources
    for s in d["states"]:
        assert {"state", "n_sources", "by_class", "n_industrial", "n_live", "n_alerts"} <= set(s)
        assert sum(s["by_class"].values()) == s["n_sources"]
        assert s["n_industrial"] <= s["n_sources"]
    st = _first_state(api_client)
    one = api_client.get(f"/api/jurisdictions/{st}").json()
    assert one["state"] == st and one["districts"] and one["sids"]
    assert sum(x["n_sources"] for x in one["districts"]) == one["n_sources"]
    for bad in ("x", "%3Cscript%3E", "Delhi;drop", "a" * 61, "Nowhereland"):
        assert api_client.get(f"/api/jurisdictions/{bad}").status_code == 404, bad
        assert api_client.get(f"/api/report/{bad}.json").status_code == 404, bad
        assert api_client.get(f"/api/boundaries/districts/{bad}").status_code in (404, 503), bad


def test_reports(api_client):
    idx = api_client.get("/api/report/index").json()
    assert {"states", "default_weeks", "generated_at"} <= set(idx) and idx["states"]
    assert {"state", "n_sources", "n_industrial"} <= set(idx["states"][0])
    st = idx["states"][0]["state"]
    js = api_client.get(f"/api/report/{st}.json?weeks=2")
    assert js.status_code == 200
    d = js.json()
    assert d["period"]["weeks"] == 2
    assert api_client.get(f"/api/report/{st}.json?weeks=53").status_code == 422
    assert api_client.get(f"/api/report/{st}.json?weeks=0").status_code == 422
    html = api_client.get(f"/api/report/{st}?weeks=1")
    assert html.status_code == 200 and html.headers["content-type"].startswith("text/html")
    assert st in html.text
    b = api_client.get("/api/boundaries/states")
    assert b.status_code in (200, 503)
    if b.status_code == 200:
        assert b.json()["type"] == "FeatureCollection"
    g = api_client.get("/api/grap")
    assert g.status_code == 200 and {"note", "stages"} <= set(g.json())


# ---------------------------------------------------------- explain ---
def test_explain_schema(api_client):
    d = api_client.get("/api/sources/80/explain").json()
    required = {"sid", "method", "model_classes", "predicted", "proba", "display_cls",
                "contributions", "top_reasons"}
    assert required <= set(d), required - set(d)
    assert d["sid"] == 80 and d["display_cls"] in CLASSES
    assert set(d["model_classes"]) == {"persistent_industrial", "seasonal_combustion"}
    assert abs(sum(d["proba"].values()) - 1.0) < 1e-3
    for c in d["contributions"]:
        assert {"feature", "value", "contribution", "direction"} <= set(c)
        assert c["direction"] in ("industrial", "seasonal")
    assert d["top_reasons"] and all(isinstance(x, str) for x in d["top_reasons"])
    assert "modis_confirm_frac" in d
    assert api_client.get("/api/sources/999999999/explain").status_code == 404
    meta = api_client.get("/api/explain/meta").json()
    assert {"method", "model_classes", "features", "medians"} <= set(meta)
    assert "sources" not in meta


# --------------------------------------------------------- evidence ---
def test_evidence_pack_source_80_has_no_script(api_client):
    r = api_client.get("/api/evidence/source/80")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    body = r.text
    assert "<script" not in body.lower()
    assert "Satellite-derived lead" in body and "field verification" in body
    assert "Registry id" in body and "#80" in body
    assert api_client.get("/api/evidence/source/999999999").status_code == 404


# ------------------------------------------------------------- export ---
def test_kml_export_is_xml(api_client):
    r = api_client.get("/api/export/sources.kml")
    assert r.status_code == 200
    assert "kml" in r.headers["content-type"]
    assert "attachment" in r.headers.get("content-disposition", "")
    root = ET.fromstring(r.content)
    assert root.tag.endswith("kml")
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    placemarks = root.findall(".//k:Placemark", ns)
    assert len(placemarks) >= api_client.get("/api/stats").json()["n_sources"]


# ----------------------------------------------------------- security ---
def test_security_headers_on_api_and_static(api_client):
    for path in ("/api/stats", "/", "/api/sources/80", "/api/evidence/source/80",
                 "/api/alerts2/not-a-key"):
        h = api_client.get(path).headers
        assert h.get("x-content-type-options") == "nosniff", path
        assert h.get("x-frame-options") == "SAMEORIGIN", path
        assert h.get("referrer-policy") == "strict-origin-when-cross-origin", path
        assert h.get("permissions-policy") == "geolocation=()", path


def test_no_endpoint_echoes_env_secrets(api_client):
    env_path = ROOT / ".env"
    if not env_path.exists():
        pytest.skip(".env absent")
    secrets = []
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            v = line.split("=", 1)[1].strip()
            if len(v) >= 8:
                secrets.append(v)
    if not secrets:
        pytest.skip("no secret-like values in .env")
    st = _first_state(api_client)
    paths = ["/api/stats", "/api/metrics", "/api/insights", "/api/live", "/api/alerts",
             "/api/alerts2", "/api/alerts2/archive", "/api/anomalies", "/api/explain/meta",
             "/api/grap", "/api/jurisdictions", "/api/report/index", f"/api/report/{st}.json",
             f"/api/report/{st}", "/api/evidence/source/80", "/api/export/sources.kml",
             "/api/sources/80/explain", "/api/chips/80", "/api/alerts2/not-a-key",
             "/api/report/Nowhereland.json"]
    leaked = []
    for p in paths:
        body = api_client.get(p).text
        for s in secrets:
            if s in body:
                leaked.append(p)  # never record the value itself
    assert not leaked, f"secret value echoed by {sorted(set(leaked))}"


def test_openapi_lists_expected_routes(api_client):
    spec = api_client.get("/openapi.json").json()
    paths = set(spec["paths"])
    for p in ("/api/stats", "/api/sources", "/api/sources/{sid}", "/api/alerts2",
              "/api/alerts2/{key}/status", "/api/anomalies", "/api/jurisdictions",
              "/api/report/index", "/api/sources/{sid}/explain", "/api/evidence/source/{sid}",
              "/api/export/sources.kml", "/api/refresh", "/api/grap"):
        assert p in paths, p
    assert json.dumps(spec)  # serialisable
