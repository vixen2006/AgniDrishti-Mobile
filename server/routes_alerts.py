"""ALERTS v2 (sqlite-persisted triage) + ANOMALIES API.

Auto-discovered by server/app.py.  Rows are derived from
data/processed/alerts.json + live.geojson (written by pipeline.live) on
on_startup() and on every on_live_refresh(), and upserted into
data/processed/alerts.db by their stable `key`.  Triage status
(new / acknowledged / verified / dismissed) and its history live only in
sqlite, so they survive refreshes and server restarts.

Endpoints
  GET  /api/alerts2?tier=all|industrial|other&status=all|open|new|acknowledged|verified|dismissed
  GET  /api/alerts2/archive?days=30              (aged rows too, newest first, cap 500)
  GET  /api/alerts2/{key}                        (single row + detections + history)
  POST /api/alerts2/{key}/status  {"status","note","by"}
  GET  /api/alerts2/{key}/history
  GET  /api/anomalies?months=12&min_z=2.5
  GET  /api/sources/{id}/anomalies

Honesty: every alert is a satellite-derived *lead* in a historically quiet
cell; the tier says how close it sits to known industry, never what caused it.
"""
import json
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query, Request

from server.core import _state, PROCESSED
from server.security import limit_status, require_write_token, valid_alert_key

try:  # scoring shared with the pipeline so legacy alerts.json rows get identical tiers
    from pipeline.live import (SAT_CODE, INDUSTRIAL_RADIUS_KM, alert_key, assess_cluster,
                               build_reasons, haversine_km)
except Exception:  # pragma: no cover - defensive; the pipeline module ships with the repo
    SAT_CODE = {"N20": "N20", "N21": "N21", "N": "SNPP", "A": "MODIS", "T": "MODIS"}
    INDUSTRIAL_RADIUS_KM = 10.0

    def alert_key(lat, lon):
        return f"a_{lat:.3f}_{lon:.3f}"

    def haversine_km(lat1, lon1, lat2, lon2):
        p1, p2 = math.radians(lat1), math.radians(lat2)
        a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) \
            * math.sin(math.radians(lon2 - lon1) / 2) ** 2
        return 2 * 6371.0 * math.asin(math.sqrt(a))

    def assess_cluster(n_det, max_frp, night, n_sat, near_km, industrial_landuse=False):
        ind = bool((near_km is not None and near_km <= 10) or industrial_landuse)
        conf, strong = n_sat >= 2, bool(night or max_frp > 15)
        sev = 3 if ind and conf and strong else 2 if ind and (conf or strong) \
            else 1 if conf else 0
        return {"tier": "industrial" if ind else "other", "score": 0.0, "severity": sev}

    def build_reasons(*a, **k):
        return []

router = APIRouter()

# AGNI_ALERTS_DB points the triage store elsewhere (tests / a second instance)
DB_PATH = Path(os.environ.get("AGNI_ALERTS_DB") or (PROCESSED / "alerts.db"))
STATUSES = ("new", "acknowledged", "verified", "dismissed")
OPEN_STATUSES = ("new", "acknowledged")
KEY_REUSE_KM = 1.5          # a fresh key within this distance of a recent row adopts it
KEY_REUSE_HOURS = 72
ARCHIVE_CAP = 500
ANOMALY_CAP = 200

_db_lock = threading.Lock()
_aliases: dict[str, str] = {}   # alerts.json key -> sqlite key when proximity-merged

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
  key TEXT PRIMARY KEY,
  lat REAL, lon REAL,
  first_seen TEXT, last_seen TEXT,
  n_detections INTEGER, max_frp REAL,
  satellites TEXT, n_satellites INTEGER, night INTEGER,
  tier TEXT, score REAL, severity INTEGER, reasons TEXT,
  nearest_source_id INTEGER, nearest_source_name TEXT, nearest_source_km REAL,
  industrial_landuse INTEGER,
  state TEXT, district TEXT,
  status TEXT NOT NULL DEFAULT 'new', status_note TEXT, status_updated_at TEXT,
  note TEXT, detections TEXT,
  current INTEGER NOT NULL DEFAULT 1,
  created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL, at TEXT NOT NULL, status TEXT NOT NULL,
  note TEXT, actor TEXT
);
CREATE INDEX IF NOT EXISTS ix_alerts_last_seen ON alerts(last_seen);
CREATE INDEX IF NOT EXISTS ix_alerts_current ON alerts(current);
CREATE INDEX IF NOT EXISTS ix_history_key ON history(key);
"""


# ------------------------------------------------------------------ utils ---
def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _iso_ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def _init_db() -> None:
    with _db_lock, _conn() as c:
        c.executescript(SCHEMA)
        try:
            c.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass


def _jload(s, default):
    if s is None:
        return default
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default


def _row_to_alert(r: sqlite3.Row, with_detections: bool = False) -> dict:
    a = {
        "key": r["key"], "id": None,
        "lat": r["lat"], "lon": r["lon"],
        "first_seen": r["first_seen"], "last_seen": r["last_seen"],
        "n_detections": r["n_detections"], "max_frp": r["max_frp"],
        "satellites": _jload(r["satellites"], []), "n_satellites": r["n_satellites"],
        "night": bool(r["night"]),
        "tier": r["tier"], "score": r["score"], "severity": r["severity"],
        "reasons": _jload(r["reasons"], []),
        "nearest_source_id": r["nearest_source_id"],
        "nearest_source_name": r["nearest_source_name"],
        "nearest_source_km": r["nearest_source_km"],
        "industrial_landuse": bool(r["industrial_landuse"]),
        "state": r["state"], "district": r["district"],
        "status": r["status"], "status_note": r["status_note"],
        "status_updated_at": r["status_updated_at"],
        "note": r["note"] or "",
        "current": bool(r["current"]),
    }
    if with_detections:
        a["detections"] = _jload(r["detections"], [])
    return a


def _summary(alerts: list[dict]) -> dict:
    by_tier = {"industrial": 0, "other": 0}
    by_status = {s: 0 for s in STATUSES}
    by_sev = {"0": 0, "1": 0, "2": 0, "3": 0}
    for a in alerts:
        by_tier[a["tier"]] = by_tier.get(a["tier"], 0) + 1
        by_status[a["status"]] = by_status.get(a["status"], 0) + 1
        by_sev[str(a["severity"])] = by_sev.get(str(a["severity"]), 0) + 1
    live_meta = _state.get("live_meta") or {}
    return {"by_tier": by_tier, "by_status": by_status, "by_severity": by_sev,
            "last_refresh": live_meta.get("fetched_at")}


def _sort_key(a: dict):
    return (-int(a["severity"] or 0), -float(a["score"] or 0), a["last_seen"] or "")


def _number(alerts: list[dict]) -> list[dict]:
    for i, a in enumerate(alerts):
        a["id"] = i
    return alerts


# -------------------------------------------------- derive rows from files ---
def _detections_by_alert(live: dict | None) -> tuple[dict, dict]:
    by_key: dict[str, list] = {}
    by_id: dict[int, list] = {}
    for f in (live or {}).get("features", []):
        p = f.get("properties") or {}
        if p.get("alert_id") is None and not p.get("alert_key"):
            continue
        lon, lat = f["geometry"]["coordinates"]
        d = {"acq_datetime": p.get("acq_datetime"),
             "satellite": p.get("satellite"),
             "platform": p.get("platform") or SAT_CODE.get(str(p.get("satellite")),
                                                          str(p.get("satellite"))),
             "frp": p.get("frp"), "daynight": p.get("daynight"),
             "lat": lat, "lon": lon}
        if p.get("alert_key"):
            by_key.setdefault(p["alert_key"], []).append(d)
        if p.get("alert_id") is not None:
            by_id.setdefault(int(p["alert_id"]), []).append(d)
    return by_key, by_id


def _ensure_v2(a: dict, dets: list[dict]) -> dict:
    """Fill the v2 fields for a legacy (pre-v2) alerts.json row."""
    a = dict(a)
    a.setdefault("key", alert_key(float(a["lat"]), float(a["lon"])))
    if "tier" in a and "score" in a and "satellites" in a:
        a.setdefault("last_seen", a.get("first_seen"))
        return a
    sats = sorted({d["platform"] for d in dets if d.get("platform")})
    night = bool(a.get("night")) or any(d.get("daynight") == "N" for d in dets)
    near_km = a.get("nearest_source_km")
    near_sid = a.get("nearest_source_id")
    props = (_state.get("sources_props") or {}).get(near_sid) if near_sid is not None else None
    near_name = a.get("nearest_source_name") or (props or {}).get("name")
    near_cls = (props or {}).get("cls")
    v = assess_cluster(int(a.get("n_detections", len(dets)) or 0), float(a.get("max_frp", 0) or 0),
                       night, len(sats), near_km, bool(a.get("industrial_landuse")))
    a.update({
        "satellites": sats, "n_satellites": len(sats), "night": night,
        "tier": v["tier"], "score": v["score"], "severity": v["severity"],
        "reasons": a.get("reasons") or build_reasons(
            int(a.get("n_detections", 0) or 0), float(a.get("max_frp", 0) or 0), night, sats,
            near_km, near_sid, near_name, near_cls, bool(a.get("industrial_landuse"))),
        "nearest_source_name": near_name,
        "industrial_landuse": bool(a.get("industrial_landuse")),
        "state": a.get("state"), "district": a.get("district"),
        "last_seen": a.get("last_seen") or max([d["acq_datetime"] for d in dets
                                                if d.get("acq_datetime")] + [a.get("first_seen")]),
    })
    return a


def sync_from_files() -> dict:
    """Upsert the current alerts.json rows into sqlite; mark everything else aged."""
    global _aliases
    alerts_path, live_path = PROCESSED / "alerts.json", PROCESSED / "live.geojson"
    try:
        alerts = json.loads(alerts_path.read_text()) if alerts_path.exists() else []
    except ValueError:
        alerts = []
    live = _state.get("live_geojson")
    if live is None and live_path.exists():
        try:
            live = json.loads(live_path.read_text())
        except ValueError:
            live = None
    by_key, by_id = _detections_by_alert(live)

    now = _now()
    recent_cut = _iso_ago(KEY_REUSE_HOURS)
    aliases: dict[str, str] = {}
    n_new = n_upd = 0
    with _db_lock, _conn() as c:
        existing = {r["key"]: dict(r) for r in c.execute(
            "SELECT key, lat, lon, first_seen, last_seen FROM alerts")}
        recent = [(k, v) for k, v in existing.items() if (v["last_seen"] or "") >= recent_cut]
        file_keys = {x.get("key") for x in alerts if x.get("key")}
        c.execute("UPDATE alerts SET current = 0")
        claimed: set[str] = set()
        for raw in alerts:
            dets = by_key.get(raw.get("key")) or by_id.get(raw.get("id")) or []
            a = _ensure_v2(raw, dets)
            key = a["key"]
            if key not in existing:
                # continuity: a re-detection of a recent row within ~1.5 km keeps its key
                best, best_km = None, KEY_REUSE_KM
                for k, v in recent:
                    if k in claimed or k in file_keys:
                        continue
                    km = haversine_km(a["lat"], a["lon"], v["lat"], v["lon"])
                    if km <= best_km:
                        best, best_km = k, km
                if best is not None:
                    aliases[key] = best
                    key = best
            claimed.add(key)
            row = {
                "key": key, "lat": a["lat"], "lon": a["lon"],
                "first_seen": a.get("first_seen"), "last_seen": a.get("last_seen"),
                "n_detections": int(a.get("n_detections") or 0),
                "max_frp": float(a.get("max_frp") or 0.0),
                "satellites": json.dumps(a.get("satellites") or []),
                "n_satellites": int(a.get("n_satellites") or 0),
                "night": 1 if a.get("night") else 0,
                "tier": a.get("tier") or "other", "score": float(a.get("score") or 0.0),
                "severity": int(a.get("severity") or 0),
                "reasons": json.dumps(a.get("reasons") or []),
                "nearest_source_id": a.get("nearest_source_id"),
                "nearest_source_name": a.get("nearest_source_name"),
                "nearest_source_km": a.get("nearest_source_km"),
                "industrial_landuse": 1 if a.get("industrial_landuse") else 0,
                "state": a.get("state"), "district": a.get("district"),
                "note": a.get("note") or "",
                "detections": json.dumps(dets[:200]),
                "now": now,
            }
            if key in existing:
                n_upd += 1
                c.execute("""UPDATE alerts SET lat=:lat, lon=:lon,
                    first_seen = CASE WHEN first_seen IS NULL OR :first_seen < first_seen
                                      THEN :first_seen ELSE first_seen END,
                    last_seen = CASE WHEN last_seen IS NULL OR :last_seen > last_seen
                                     THEN :last_seen ELSE last_seen END,
                    n_detections=:n_detections, max_frp=:max_frp, satellites=:satellites,
                    n_satellites=:n_satellites, night=:night, tier=:tier, score=:score,
                    severity=:severity, reasons=:reasons, nearest_source_id=:nearest_source_id,
                    nearest_source_name=:nearest_source_name, nearest_source_km=:nearest_source_km,
                    industrial_landuse=:industrial_landuse,
                    state=COALESCE(:state, state), district=COALESCE(:district, district),
                    note=:note, detections=:detections, current=1, updated_at=:now
                    WHERE key=:key""", row)
            else:
                n_new += 1
                c.execute("""INSERT INTO alerts (key, lat, lon, first_seen, last_seen,
                    n_detections, max_frp, satellites, n_satellites, night, tier, score,
                    severity, reasons, nearest_source_id, nearest_source_name,
                    nearest_source_km, industrial_landuse, state, district, status,
                    status_note, status_updated_at, note, detections, current, created_at,
                    updated_at) VALUES (:key, :lat, :lon, :first_seen, :last_seen,
                    :n_detections, :max_frp, :satellites, :n_satellites, :night, :tier, :score,
                    :severity, :reasons, :nearest_source_id, :nearest_source_name,
                    :nearest_source_km, :industrial_landuse, :state, :district, 'new',
                    NULL, NULL, :note, :detections, 1, :now, :now)""", row)
                c.execute("INSERT INTO history (key, at, status, note, actor) "
                          "VALUES (?, ?, 'new', ?, 'system')",
                          (key, now, "first detected by pipeline.live"))
                existing[key] = {"key": key, "lat": a["lat"], "lon": a["lon"],
                                 "first_seen": a.get("first_seen"), "last_seen": a.get("last_seen")}
        c.commit()
    _aliases = aliases
    summary = {"synced_at": now, "rows_in_file": len(alerts), "inserted": n_new,
               "updated": n_upd, "aliases": len(aliases)}
    _state["alerts2_sync"] = summary
    print(f"[alerts2] {summary}", flush=True)
    return summary


def _resolve(key: str) -> str:
    return _aliases.get(key, key)


def _fetch(where: str, params: tuple = (), with_detections: bool = False) -> list[dict]:
    with _db_lock, _conn() as c:
        rows = c.execute(f"SELECT * FROM alerts WHERE {where}", params).fetchall()
    return [_row_to_alert(r, with_detections) for r in rows]


def get_alert(key: str, with_detections: bool = True) -> dict | None:
    """Single alert by key (used by the evidence-pack router)."""
    rows = _fetch("key = ?", (_resolve(key),), with_detections)
    if not rows:
        return None
    a = rows[0]
    a["history"] = get_history(key)
    return a


def get_history(key: str) -> list[dict]:
    with _db_lock, _conn() as c:
        rows = c.execute("SELECT at, status, note, actor FROM history WHERE key = ? "
                         "ORDER BY id ASC", (_resolve(key),)).fetchall()
    return [{"at": r["at"], "status": r["status"], "note": r["note"], "by": r["actor"]}
            for r in rows]


def _apply_filters(alerts: list[dict], tier: str, status: str) -> list[dict]:
    if tier in ("industrial", "other"):
        alerts = [a for a in alerts if a["tier"] == tier]
    if status == "open":
        alerts = [a for a in alerts if a["status"] in OPEN_STATUSES]
    elif status in STATUSES:
        alerts = [a for a in alerts if a["status"] == status]
    return alerts


def _validate(tier: str, status: str) -> None:
    if tier not in ("all", "industrial", "other"):
        raise HTTPException(422, "tier must be all|industrial|other")
    if status not in ("all", "open", *STATUSES):
        raise HTTPException(422, "status must be all|open|new|acknowledged|verified|dismissed")


# ------------------------------------------------------------ endpoints ---
@router.get("/api/alerts2")
def alerts2(tier: str = Query("all"), status: str = Query("all")):
    _validate(tier, status)
    current = sorted(_fetch("current = 1"), key=_sort_key)
    out = _number(_apply_filters(current, tier, status))
    for a in out:
        a.pop("current", None)
    return {"generated_at": _now(), "summary": _summary(current), "alerts": out,
            "note": ("satellite-derived leads in historically quiet cells; tier reflects "
                     "proximity to known industry, not attribution; near-real-time (<=3 h)")}


@router.get("/api/alerts2.geojson")
def alerts2_geojson(tier: str = Query("all"), status: str = Query("all")):
    """Small GeoJSON projection for mobile maps; avoids the KML export payload."""
    _validate(tier, status)
    current = sorted(_fetch("current = 1"), key=_sort_key)
    rows = _apply_filters(current, tier, status)
    features = []
    for alert in rows:
        properties = dict(alert)
        properties.pop("lat", None)
        properties.pop("lon", None)
        properties.pop("current", None)
        features.append({
                     "type": "Feature",
                     "geometry": {
                         "type": "Point",
                         "coordinates": [alert["lon"], alert["lat"]],
                     },
                     "properties": properties,
        })
    return {"type": "FeatureCollection", "features": features}


@router.get("/api/alerts2/archive")
def alerts2_archive(days: int = Query(30, ge=1, le=3650), tier: str = Query("all"),
                             status: str = Query("all")):
    _validate(tier, status)
    cutoff = _iso_ago(days * 24)
    rows = _fetch("last_seen >= ? OR current = 1", (cutoff,))
    rows.sort(key=lambda a: (a["last_seen"] or "", -int(a["severity"] or 0)), reverse=True)
    rows = _apply_filters(rows, tier, status)
    out = _number(rows[:ARCHIVE_CAP])
    return {"generated_at": _now(), "days": days, "summary": _summary(rows),
            "n_total": len(rows), "alerts": out}


@router.get("/api/alerts2/{key}")
def alerts2_one(key: str):
    valid_alert_key(key)
    a = get_alert(key, with_detections=True)
    if a is None:
        raise HTTPException(404, "unknown alert key")
    return a


@router.post("/api/alerts2/{key}/status")
def alerts2_set_status(key: str, request: Request, payload: dict = Body(default={})):
    valid_alert_key(key)            # 404 before anything touches the store
    require_write_token(request)    # 401 when AGNI_WRITE_TOKEN is set and absent/wrong
    limit_status(request)           # 429 beyond 30/min per client IP
    if not isinstance(payload, dict):
        raise HTTPException(422, "body must be a JSON object")
    status = str(payload.get("status") or "").strip().lower()
    if status not in STATUSES:
        raise HTTPException(422, f"status must be one of {', '.join(STATUSES)}")
    note = payload.get("note")
    note = str(note).strip()[:2000] if note not in (None, "") else None
    by = payload.get("by")
    by = str(by).strip()[:120] if by not in (None, "") else None
    k = _resolve(key)
    now = _now()
    with _db_lock, _conn() as c:
        cur = c.execute("UPDATE alerts SET status=?, status_note=?, status_updated_at=?, "
                        "updated_at=? WHERE key=?", (status, note, now, now, k))
        if cur.rowcount == 0:
            raise HTTPException(404, "unknown alert key")
        c.execute("INSERT INTO history (key, at, status, note, actor) VALUES (?,?,?,?,?)",
                  (k, now, status, note, by))
        c.commit()
    a = get_alert(k, with_detections=False)
    # id = position in the current /api/alerts2 ordering (null once the alert has aged out)
    current = sorted(_fetch("current = 1"), key=_sort_key)
    for i, row in enumerate(current):
        if row["key"] == k:
            a["id"] = i
            break
    return a


@router.get("/api/alerts2/{key}/history")
def alerts2_history(key: str):
    valid_alert_key(key)
    if not _fetch("key = ?", (_resolve(key),)):
        raise HTTPException(404, "unknown alert key")
    return get_history(key)


# ------------------------------------------------------------ anomalies ---
def _load_anomalies() -> None:
    path = PROCESSED / "anomalies.json"
    data = None
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except ValueError as e:
            print(f"[anomalies] unreadable anomalies.json: {e}", flush=True)
    if data is None:
        try:
            from pipeline.anomalies import compute
            data = compute()
            path.write_text(json.dumps(data, indent=0))
            print("[anomalies] computed on demand", flush=True)
        except Exception as e:  # noqa: BLE001 - serve an empty, honest payload instead
            data = {"generated_at": _now(),
                    "method": f"unavailable ({type(e).__name__}); run python -m pipeline.anomalies",
                    "archive_start": "2015-01", "archive_end": "2024-12", "items": []}
    by_sid: dict[int, list] = {}
    for it in data.get("items", []):
        by_sid.setdefault(int(it["sid"]), []).append(it)
    _state["anomalies"] = data
    _state["anomalies_by_sid"] = by_sid
    print(f"[anomalies] {len(data.get('items', []))} items across {len(by_sid)} sources",
          flush=True)


def _window(end_ym: str, months: int) -> tuple[str, str]:
    y, m = int(end_ym[:4]), int(end_ym[5:7])
    idx = y * 12 + (m - 1) - (months - 1)
    return f"{idx // 12}-{idx % 12 + 1:02d}", end_ym


@router.get("/api/anomalies")
def anomalies(months: int = Query(12, ge=1, le=120), min_z: float = Query(2.5, ge=0.0),
              kind: str = Query("all")):
    data = _state.get("anomalies") or {"items": [], "method": "not loaded"}
    end = data.get("archive_end") or "2024-12"
    lo, hi = _window(end, months)
    items = [it for it in data.get("items", [])
             if lo <= it["month"] <= hi and abs(it["z"]) >= min_z]
    if kind in ("surge", "dark"):
        items = [it for it in items if it["kind"] == kind]
    items.sort(key=lambda it: -abs(it["z"]))
    return {"generated_at": data.get("generated_at"), "method": data.get("method"),
            "window": {"from": lo, "to": hi, "months": months,
                       "note": "trailing months of the 2015-2024 archive, not of today's date"},
            "min_z": min_z, "n_total": len(items), "items": items[:ANOMALY_CAP]}


@router.get("/api/sources/{sid}/anomalies")
def source_anomalies(sid: int, min_z: float = Query(2.5, ge=0.0)):
    items = [it for it in (_state.get("anomalies_by_sid") or {}).get(sid, [])
             if abs(it["z"]) >= min_z]
    items.sort(key=lambda it: -abs(it["z"]))
    data = _state.get("anomalies") or {}
    return {"sid": sid, "method": data.get("method"), "items": items}


# ---------------------------------------------------------------- hooks ---
def on_startup() -> None:
    _init_db()
    try:
        sync_from_files()
    except Exception as e:  # noqa: BLE001 - never block the app on a triage-db hiccup
        print(f"[alerts2] sync failed at startup: {type(e).__name__}: {e}", flush=True)
    _load_anomalies()


def on_live_refresh() -> None:
    try:
        sync_from_files()
    except Exception as e:  # noqa: BLE001
        print(f"[alerts2] sync failed after refresh: {type(e).__name__}: {e}", flush=True)
