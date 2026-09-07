"""Vercel serverless function: the live NASA FIRMS path.

Vercel hosts static files and short-lived functions; it cannot run the FastAPI
server. Everything on the dashboard that never changes (the 3,074-source
registry, timeline, replay, insights, metrics) is served as static JSON from
server/static/mock/. Only the last-24h feed is dynamic, and that is this file.

FIRMS sends no CORS headers, so the browser cannot fetch it directly - this
function is the proxy that makes a live refresh possible from a static host.

vercel.json rewrites these onto one function:

    GET  /api/live     -> ?what=live      the detection FeatureCollection
    GET  /api/alerts   -> ?what=alerts    clustered alerts
    GET  /api/stats    -> ?what=stats     registry counts + live block
    POST /api/refresh  -> ?what=refresh   forces a fetch, returns the meta

A fetch takes a few seconds, so responses carry s-maxage: repeat visitors hit
Vercel's edge cache instead of re-running the pipeline. Refresh bypasses it.

If FIRMS is unreachable the bundled snapshot is returned with
"degraded": true rather than an error, so the dashboard always renders.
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

PROCESSED = os.path.join(ROOT, "data", "processed")
SNAPSHOT = os.path.join(ROOT, "server", "static", "mock")

# a live fetch is a few seconds; let the edge absorb repeat traffic
CACHE_LIVE = "public, s-maxage=300, stale-while-revalidate=900"
CACHE_NONE = "no-store"


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _snapshot(what):
    """Bundled fallback so the page still renders when FIRMS is down."""
    if what == "alerts":
        return _read_json(os.path.join(SNAPSHOT, "alerts.json"), [])
    if what == "stats":
        return _read_json(os.path.join(SNAPSHOT, "stats.json"), {})
    return _read_json(os.path.join(SNAPSHOT, "live.json"),
                      {"type": "FeatureCollection", "features": []})


def _registry_stats():
    """Static half of /api/stats - counts that only change when the pipeline reruns."""
    stats = _read_json(os.path.join(SNAPSHOT, "stats.json"), {}) or {}
    meta = _read_json(os.path.join(PROCESSED, "registry_meta.json"))
    if meta:
        stats["generated_at"] = meta.get("built_at", stats.get("generated_at"))
        stats["n_sources"] = meta.get("n_sources", stats.get("n_sources"))
        stats["n_detections_total"] = meta.get("total_detections",
                                               stats.get("n_detections_total"))
    return stats


def compute(what):
    """Run the live pipeline and return (payload, cache_header)."""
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
        query = parse_qs(urlparse(self.path).query)
        what = (query.get("what") or ["live"])[0]

        try:
            payload, cache = compute(what)
            status = 200
        except Exception:
            # never 500 the dashboard: fall back to the bundled snapshot
            traceback.print_exc()
            payload = _snapshot(what)
            if isinstance(payload, dict):
                payload["degraded"] = True
            cache, status = CACHE_NONE, 200

        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("[firms] " + (fmt % args) + "\n")
