#!/usr/bin/env python
"""Smoke-test a running AgniDrishti server: hit every endpoint, print a pass/fail table.

    python scripts/smoke.py                              # http://127.0.0.1:8000
    python scripts/smoke.py --base http://127.0.0.1:8101
    python scripts/smoke.py --rate-limit-test            # 31 status POSTs on a synthetic key -> 429
    python scripts/smoke.py --refresh                    # also POST /api/refresh (hits NASA FIRMS)
    python scripts/smoke.py --write-test [--token T]     # re-posts an alert's current status

Read-only by default: the standard run never changes triage state and never
triggers a live refresh.  --rate-limit-test posts to a well-formed key that does
not exist (404s), so it consumes the per-IP budget for 60 s but writes nothing;
it runs after --write-test for that reason.
Exit code 0 when every row passes; stdlib only.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SYNTH_KEY = "a_0.000_0.000"
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "geolocation=()",
}


class Resp:
    def __init__(self, status, headers, body, ms):
        self.status, self.headers, self.body, self.ms = status, headers, body, ms

    def json(self):
        return json.loads(self.body.decode("utf-8"))

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")


def call(base, method, path, body=None, headers=None, timeout=60) -> Resp:
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Accept": "*/*", "User-Agent": "agnidrishti-smoke/1.0"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    req = urllib.request.Request(base + path, data=data, method=method, headers=hdrs)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return Resp(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(),
                        (time.time() - t0) * 1000)
    except urllib.error.HTTPError as e:
        return Resp(e.code, {k.lower(): v for k, v in e.headers.items()}, e.read(),
                    (time.time() - t0) * 1000)


# ------------------------------------------------------------- validators ---
def keys(*ks):
    def v(r):
        d = r.json()
        missing = [k for k in ks if k not in d]
        return f"missing keys {missing}" if missing else None
    return v


def geojson(r):
    d = r.json()
    return None if d.get("type") == "FeatureCollection" and isinstance(d.get("features"), list) \
        else "not a FeatureCollection"


def is_list(r):
    return None if isinstance(r.json(), list) else "not a JSON list"


def html_no_script(r):
    if not r.headers.get("content-type", "").startswith("text/html"):
        return "not text/html"
    return "<script found" if "<script" in r.text.lower() else None


def kml(r):
    root = ET.fromstring(r.body)
    if not root.tag.endswith("kml"):
        return "root is not <kml>"
    n = len(root.findall(".//{http://www.opengis.net/kml/2.2}Placemark"))
    return None if n > 0 else "no placemarks"


def security_headers(r):
    bad = [k for k, v in SECURITY_HEADERS.items() if r.headers.get(k) != v]
    return f"missing/incorrect headers {bad}" if bad else None


def any_ok(_r):
    return None


# ------------------------------------------------------------------ main ---
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--rate-limit-test", action="store_true")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--write-test", action="store_true")
    ap.add_argument("--token", default=None, help="X-Agni-Token for write tests")
    args = ap.parse_args(argv)
    base = args.base.rstrip("/")
    tok = {"X-Agni-Token": args.token} if args.token else {}

    # discovery (best effort)
    alert_key = state = None
    try:
        al = call(base, "GET", "/api/alerts2", timeout=args.timeout).json().get("alerts") or []
        alert_key = al[0]["key"] if al else None
    except Exception:  # noqa: BLE001
        pass
    try:
        st = call(base, "GET", "/api/report/index", timeout=args.timeout).json()["states"]
        state = st[0]["state"] if st else None
    except Exception:  # noqa: BLE001
        pass
    q = urllib.parse.quote

    checks = [
        ("GET", "/", {200}, any_ok),
        ("GET", "/api/stats", {200}, keys("n_sources", "by_class", "live")),
        ("GET", "/api/stats", {200}, security_headers),
        ("GET", "/api/sources", {200}, geojson),
        ("GET", "/api/sources/80", {200}, keys("properties", "monthly")),
        ("GET", "/api/sources/999999999", {404}, any_ok),
        ("GET", "/api/timeline", {200}, keys("months", "sources", "totals")),
        ("GET", "/api/insights", {200}, keys("new_2024", "gone_dark", "counts")),
        ("GET", "/api/live", {200}, geojson),
        ("GET", "/api/alerts", {200}, is_list),
        ("GET", "/api/alerts2", {200}, keys("summary", "alerts", "note")),
        ("GET", "/api/alerts2?tier=industrial&status=open", {200}, keys("summary", "alerts")),
        ("GET", "/api/alerts2/archive?days=30", {200}, keys("n_total", "alerts")),
        ("GET", "/api/alerts2/archive?days=99999", {422}, any_ok),
        ("GET", "/api/alerts2/not-a-key", {404}, any_ok),
        ("GET", "/api/alerts2/a_1.000_2.000", {404}, any_ok),
        ("GET", "/api/evidence/alert/not-a-key", {404}, any_ok),
        ("GET", "/api/anomalies?months=12", {200}, keys("method", "window", "items")),
        ("GET", "/api/anomalies?months=100000", {422}, any_ok),
        ("GET", "/api/sources/80/anomalies", {200}, keys("sid", "items")),
        ("GET", "/api/sources/80/explain", {200}, keys("predicted", "proba", "contributions",
                                                        "top_reasons")),
        ("GET", "/api/explain/meta", {200}, keys("method", "features")),
        ("GET", "/api/evidence/source/80", {200}, html_no_script),
        ("GET", "/api/jurisdictions", {200}, keys("states", "unassigned")),
        ("GET", "/api/jurisdictions/%3Cscript%3E", {404}, any_ok),
        ("GET", "/api/boundaries/states", {200, 503}, any_ok),
        ("GET", "/api/report/index", {200}, keys("states", "default_weeks")),
        ("GET", "/api/report/Nowhereland.json", {404}, any_ok),
        ("GET", "/api/grap", {200}, keys("note", "stages")),
        ("GET", "/api/replay", {200, 404}, any_ok),
        ("GET", "/api/metrics", {200}, keys("holdout_report", "registry")),
        ("GET", "/api/chips/80", {200}, keys("tc", "swir", "acquired")),
        ("GET", "/api/export/sources.kml", {200}, kml),
        ("GET", "/openapi.json", {200}, keys("paths")),
    ]
    if alert_key:
        checks += [
            ("GET", f"/api/alerts2/{q(alert_key)}", {200}, keys("key", "status", "reasons")),
            ("GET", f"/api/alerts2/{q(alert_key)}/history", {200}, is_list),
            ("GET", f"/api/evidence/alert/{q(alert_key)}", {200}, html_no_script),
        ]
    if state:
        checks += [
            ("GET", f"/api/jurisdictions/{q(state)}", {200}, keys("state", "districts")),
            ("GET", f"/api/boundaries/districts/{q(state)}", {200, 404, 503}, any_ok),
            ("GET", f"/api/report/{q(state)}.json?weeks=1", {200}, keys("period")),
            ("GET", f"/api/report/{q(state)}.json?weeks=999", {422}, any_ok),
            ("GET", f"/api/report/{q(state)}?weeks=1", {200}, html_no_script),
        ]

    rows = []  # (ok, code, ms, label, note)
    for method, path, expect, validator in checks:
        try:
            r = call(base, method, path, timeout=args.timeout)
            note = None if r.status in expect else f"expected {sorted(expect)}"
            if note is None:
                try:
                    note = validator(r)
                except Exception as e:  # noqa: BLE001
                    note = f"validator error: {type(e).__name__}: {e}"
            rows.append((note is None, r.status, r.ms, f"{method} {path}", note or ""))
        except Exception as e:  # noqa: BLE001
            rows.append((False, "-", 0.0, f"{method} {path}", f"{type(e).__name__}: {e}"))

    # ---- optional exercises ------------------------------------------------
    if args.write_test and alert_key:
        cur = call(base, "GET", f"/api/alerts2/{q(alert_key)}", timeout=args.timeout).json()
        r = call(base, "POST", f"/api/alerts2/{q(alert_key)}/status",
                 {"status": cur["status"], "note": "smoke.py round-trip", "by": "smoke"},
                 headers=tok, timeout=args.timeout)
        ok = r.status == 200 and r.json().get("status") == cur["status"]
        rows.append((ok, r.status, r.ms, f"POST status round-trip ({alert_key})",
                     "" if ok else r.text[:120]))

    if args.rate_limit_test:
        codes, retry = [], None
        t0 = time.time()
        for _ in range(31):
            r = call(base, "POST", f"/api/alerts2/{SYNTH_KEY}/status",
                     {"status": "new"}, headers=tok, timeout=args.timeout)
            codes.append(r.status)
            if r.status == 429:
                retry = r.headers.get("retry-after")
                break
        ms = (time.time() - t0) * 1000
        ok = 429 in codes and retry is not None and set(codes[:-1]) <= {404, 401}
        rows.append((ok, codes[-1], ms, f"POST status x{len(codes)} (rate limiter)",
                     f"codes {sorted(set(codes))}, Retry-After={retry}"))
        r = call(base, "POST", "/api/alerts2/bad-key/status", {"status": "new"},
                 headers=tok, timeout=args.timeout)
        rows.append((r.status == 404, r.status, r.ms, "POST status on malformed key", ""))

    if args.refresh:
        r1 = call(base, "POST", "/api/refresh", timeout=max(args.timeout, 330))
        rows.append((r1.status in (200, 429, 502), r1.status, r1.ms, "POST /api/refresh",
                     "" if r1.status == 200 else r1.text[:120]))
        if r1.status == 200:
            r2 = call(base, "POST", "/api/refresh", timeout=args.timeout)
            rows.append((r2.status == 429 and "retry-after" in r2.headers, r2.status, r2.ms,
                         "POST /api/refresh again (limiter)",
                         f"Retry-After={r2.headers.get('retry-after')}"))

    # ---- table -------------------------------------------------------------
    width = max(len(r[3]) for r in rows)
    print(f"smoke {base}")
    print(f"{'RESULT':6s} {'CODE':>4s} {'ms':>7s}  {'ENDPOINT':{width}s}  NOTE")
    for ok, code, ms, label, note in rows:
        print(f"{'PASS' if ok else 'FAIL':6s} {str(code):>4s} {ms:7.0f}  {label:{width}s}  {note}")
    n_ok = sum(1 for r in rows if r[0])
    print(f"\n{n_ok}/{len(rows)} passed" + ("" if n_ok == len(rows) else
                                            f", {len(rows) - n_ok} FAILED"))
    return 0 if n_ok == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
