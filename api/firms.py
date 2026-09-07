"""Vercel serverless function: the live NASA FIRMS path.

Vercel hosts static files and short-lived functions; it cannot run the FastAPI
server. Everything on the dashboard that only changes when the pipeline reruns
(the 3,074-source registry, timeline, replay, insights, metrics) is served as
static JSON from server/static/mock/. Only the last-24h feed is dynamic, and
that is this file.

FIRMS sends no CORS headers, so the browser cannot fetch it directly - this
function is the proxy that makes a live refresh possible from a static host.

vercel.json rewrites these onto one function:

    GET  /api/live     -> ?what=live      the detection FeatureCollection
    GET  /api/alerts   -> ?what=alerts    clustered alerts
    GET  /api/stats    -> ?what=stats     registry counts + live block
    POST /api/refresh  -> ?what=refresh   forces a fetch, returns the meta
    GET  /api/chips/<sid> -> ?what=chips  Sentinel-2 chip URLs for a source
    GET  /api/firms?what=diag             environment report, for debugging

A fetch takes a few seconds, so responses carry s-maxage: repeat visitors hit
Vercel's edge cache instead of re-running the pipeline. Refresh bypasses it.

If anything fails, the bundled snapshot is returned with "degraded": true and
an "error" string rather than a 500, so the dashboard always renders.
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# The deployment is mounted read-only; only /tmp is writable. pipeline.feeds
# caches each satellite CSV under RAW_LIVE, so send that to /tmp before any
# pipeline import reads the config.
os.environ.setdefault("AGNI_RAW_DIR", "/tmp/agni-raw")

PROCESSED = os.path.join(ROOT, "data", "processed")
SNAPSHOT = os.path.join(ROOT, "server", "static", "mock")

CACHE_LIVE = "public, s-maxage=300, stale-while-revalidate=900"
CACHE_NONE = "no-store"

# files pipeline.live reads; the diag endpoint reports on exactly these
NEEDED = ["cells_index.csv", "background_cells.csv", "sources_classified.csv",
          "alerts.json", "registry_meta.json"]


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _snapshot(what):
    """Bundled fallback so the page still renders when the live path fails."""
    if what == "alerts":
        return _read_json(os.path.join(SNAPSHOT, "alerts.json"), [])
    if what == "stats":
        return _read_json(os.path.join(SNAPSHOT, "stats.json"), {})
    if what == "chips":
        return {"tc": None, "swir": None, "acquired": None}
    if what == "refresh":
        # must keep the shape the dashboard reads: {"live": {...}}
        stats = _read_json(os.path.join(SNAPSHOT, "stats.json"), {}) or {}
        live = stats.get("live") or {}
        return {"live": {"fetched_at": live.get("fetched_at"),
                         "n_detections": live.get("n_detections", 0),
                         "n_alerts": live.get("n_alerts", 0)}}
    return _read_json(os.path.join(SNAPSHOT, "live.json"),
                      {"type": "FeatureCollection", "features": []})


def _registry_stats():
    stats = _read_json(os.path.join(SNAPSHOT, "stats.json"), {}) or {}
    meta = _read_json(os.path.join(PROCESSED, "registry_meta.json"))
    if meta:
        stats["generated_at"] = meta.get("built_at", stats.get("generated_at"))
        stats["n_sources"] = meta.get("n_sources", stats.get("n_sources"))
        stats["n_detections_total"] = meta.get("total_detections",
                                               stats.get("n_detections_total"))
    return stats


def diagnose():
    """Report what the Lambda can actually see. Answers the two things that
    break a bundled function: missing files and unimportable modules."""
    report = {
        "python": sys.version.split()[0],
        "cwd": os.getcwd(),
        "root": ROOT,
        "root_entries": sorted(os.listdir(ROOT))[:40] if os.path.isdir(ROOT) else None,
        "processed_dir_exists": os.path.isdir(PROCESSED),
        "snapshot_dir_exists": os.path.isdir(SNAPSHOT),
        "data_files": {}, "imports": {},
    }
    for name in NEEDED:
        p = os.path.join(PROCESSED, name)
        report["data_files"][name] = os.path.getsize(p) if os.path.exists(p) else None
    for mod in ("numpy", "pandas", "sklearn", "pipeline", "pipeline.config",
                "pipeline.feeds", "pipeline.live"):
        try:
            __import__(mod)
            report["imports"][mod] = "ok"
        except Exception as e:
            report["imports"][mod] = f"{type(e).__name__}: {e}"
    try:
        from pipeline.config import DATA, PROCESSED as P
        report["pipeline_paths"] = {"DATA": str(DATA), "PROCESSED": str(P),
                                    "processed_exists": os.path.isdir(str(P))}
    except Exception as e:
        report["pipeline_paths"] = f"{type(e).__name__}: {e}"
    return report


_STATE_READY = False


def _ensure_state(with_live=True):
    """Populate the FastAPI server's _state well enough for routes_evidence.

    The evidence pack is built from the same in-memory state the server holds.
    sources.json in the snapshot is byte-for-byte what _load_sources builds, so
    the registry half costs nothing; the monthly series comes from CSV, and the
    live half is the pipeline run this function already does elsewhere.
    """
    global _STATE_READY
    from server.core import _state

    if not _STATE_READY:
        fc = _read_json(os.path.join(SNAPSHOT, "sources.json"), {}) or {}
        feats = fc.get("features", [])
        if not feats:
            raise RuntimeError("sources snapshot missing; cannot build evidence")
        _state["sources_props"] = {f["properties"]["id"]: f["properties"] for f in feats}
        _state["coords"] = {f["properties"]["id"]: f["geometry"]["coordinates"]
                            for f in feats}
        import pandas as pd
        m = pd.read_csv(os.path.join(PROCESSED, "source_monthly.csv"))
        _state["monthly"] = {
            int(sid): [{"ym": f"{ym // 100}-{ym % 100:02d}", "n": int(n)}
                       for ym, n in zip(g.ym, g.n)]
            for sid, g in m.groupby("sid")
        }
        _STATE_READY = True

    if with_live and _state.get("live_geojson") is None:
        from pipeline import live as live_mod
        r = live_mod.run(write=False)
        _state["live_geojson"] = r["geojson"]
        _state["live_meta"] = r["meta"]
    return _state


def evidence(kind, ident):
    """Render the print-ready evidence pack. Returns HTML, not JSON."""
    _ensure_state()
    from server import routes_evidence as rev
    out = rev.evidence_source(int(ident)) if kind == "source" else rev.evidence_alert(ident)
    return out if isinstance(out, str) else getattr(out, "body", b"").decode("utf-8")


CHIPS_META = os.path.join(ROOT, "server", "static", "chips", "chips_meta.json")


def chips(sid):
    """Sentinel-2 chip URLs for one source. The PNGs are static under /chips;
    this only resolves which ones exist, so it never touches FIRMS."""
    entry = (_read_json(CHIPS_META, {}) or {}).get(str(sid)) or {}
    return {
        "tc": f"/chips/{entry['tc']}" if entry.get("tc") else None,
        "swir": f"/chips/{entry['swir']}" if entry.get("swir") else None,
        "acquired": entry.get("acquired"),
    }


def compute(what, sid=None, kind=None):
    """Run the live pipeline and return (payload, cache_header)."""
    if what == "diag":
        return diagnose(), CACHE_NONE
    if what == "chips":
        return chips(sid), "public, s-maxage=86400"
    if what == "evidence":
        return evidence(kind, sid), CACHE_LIVE

    from pipeline import live as live_mod

    result = live_mod.run(write=False)
    meta = result["meta"]

    if what == "alerts":
        return result["alerts"], CACHE_LIVE
    if what == "refresh":
        return {"live": {"fetched_at": meta["fetched_at"],
                         "n_detections": meta["n_detections"],
                         "n_alerts": meta["n_alerts"]}}, CACHE_NONE
    if what == "stats":
        stats = _registry_stats()
        stats["live"] = {"fetched_at": meta["fetched_at"],
                         "n_detections": meta["n_detections"],
                         "n_alerts": meta["n_alerts"]}
        return stats, CACHE_LIVE
    return result["geojson"], CACHE_LIVE


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._serve()

    def do_POST(self):
        self._serve()

    def _serve(self):
        q = parse_qs(urlparse(self.path).query)
        what = (q.get("what") or ["live"])[0]
        sid = (q.get("sid") or [None])[0]
        kind = (q.get("kind") or ["source"])[0]
        try:
            payload, cache = compute(what, sid, kind)
        except Exception as e:
            # never 500 the dashboard: serve the snapshot and say what broke
            traceback.print_exc()
            if what == "evidence":
                payload = ("<h1>Evidence pack unavailable</h1><p>"
                           + f"{type(e).__name__}: {e}"[:300] + "</p>")
                cache = CACHE_NONE
                body = payload.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", cache)
                self.end_headers()
                self.wfile.write(body)
                return
            payload = _snapshot(what)
            if isinstance(payload, dict):
                payload["degraded"] = True
                payload["error"] = f"{type(e).__name__}: {e}"[:300]
            cache = CACHE_NONE

        if isinstance(payload, str):        # evidence pack is HTML
            body = payload.encode("utf-8")
            ctype = "text/html; charset=utf-8"
        else:
            body = json.dumps(payload).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("[firms] " + (fmt % args) + "\n")
