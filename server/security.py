"""Security helpers shared by the core app and the feature routers.

* response headers every route sends (nosniff, SAMEORIGIN, referrer, permissions)
* tiny in-memory token buckets for the two write endpoints
* optional write token: when AGNI_WRITE_TOKEN is set (environment first, then
  .env), triage status POSTs must carry a matching X-Agni-Token header; when it
  is unset the endpoint stays open (demo mode) and that is logged once at startup
* strict path-parameter patterns for alert keys and state names

Nothing in this module logs a request body, a header value or a secret.
"""
from __future__ import annotations

import hmac
import math
import os
import re
import threading
import time

from fastapi import HTTPException, Request

from server.core import load_env

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=()",
}

# alert key = a_<lat 3dp>_<lon 3dp> (pipeline.live.alert_key); pipeline.live appends
# an "x" per collision when two clusters quantise to the same cell in one refresh.
ALERT_KEY_RE = re.compile(r"^a_-?\d+\.\d{3}_-?\d+\.\d{3}x{0,4}$")
# state / UT names as served by /api/jurisdictions ("Jammu and Kashmir", "Andaman and
# Nicobar Islands", ...); anything else is a 404 before it reaches a lookup.
STATE_RE = re.compile(r"^[A-Za-z &'.-]{2,60}$")

# server-side caps for the trailing-window query params (the routers also declare
# them with Query(le=...); kept here so the numbers live in one place)
MAX_ARCHIVE_DAYS = 3650
MAX_ANOMALY_MONTHS = 120
MAX_REPORT_WEEKS = 52


# ------------------------------------------------------------ rate limits ---
class TokenBucket:
    """Classic token bucket: `capacity` tokens, refilled at `rate` tokens per second."""

    def __init__(self, capacity: float, rate: float, clock=time.monotonic):
        self.capacity = float(capacity)
        self.rate = float(rate)
        self._clock = clock
        self._tokens = float(capacity)
        self._at = clock()
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Take one token. Returns 0.0 on success, else seconds until one is available."""
        with self._lock:
            now = self._clock()
            self._tokens = min(self.capacity, self._tokens + (now - self._at) * self.rate)
            self._at = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return 0.0
            return (1.0 - self._tokens) / self.rate

    def idle_for(self, now: float) -> float:
        return now - self._at


class PerClientLimiter:
    """One TokenBucket per client key (IP); idle buckets are pruned so memory stays flat."""

    def __init__(self, capacity: int, per_seconds: float, max_clients: int = 10_000,
                 clock=time.monotonic):
        self.capacity = int(capacity)
        self.per_seconds = float(per_seconds)
        self.max_clients = max_clients
        self._clock = clock
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def acquire(self, client: str) -> float:
        with self._lock:
            b = self._buckets.get(client)
            if b is None:
                if len(self._buckets) >= self.max_clients:
                    self._prune()
                b = TokenBucket(self.capacity, self.capacity / self.per_seconds, self._clock)
                self._buckets[client] = b
        return b.acquire()

    def _prune(self) -> None:
        now = self._clock()
        stale = [k for k, b in self._buckets.items() if b.idle_for(now) > self.per_seconds]
        for k in stale:
            del self._buckets[k]
        if len(self._buckets) >= self.max_clients:  # still full: drop the oldest half
            for k in sorted(self._buckets, key=lambda k: self._buckets[k]._at)[
                    : len(self._buckets) // 2]:
                del self._buckets[k]


REFRESH_BUCKET = TokenBucket(capacity=1, rate=1.0 / 60.0)      # POST /api/refresh
STATUS_LIMITER = PerClientLimiter(capacity=30, per_seconds=60)  # POST .../status per IP


def client_ip(request: Request) -> str:
    """Peer address; behind a proxy run uvicorn with --proxy-headers so this is the client."""
    return request.client.host if request.client else "unknown"


def _enforce(wait: float, what: str) -> None:
    if wait > 0:
        raise HTTPException(429, f"rate limit: {what}",
                            headers={"Retry-After": str(max(1, math.ceil(wait)))})


def limit_refresh() -> None:
    _enforce(REFRESH_BUCKET.acquire(), "live refresh runs at most once per 60 s")


def limit_status(request: Request) -> None:
    _enforce(STATUS_LIMITER.acquire(client_ip(request)),
             "status updates are limited to 30 per minute per client")


# ------------------------------------------------------------ write token ---
_TOKEN: str | None = None
_configured = False


def configure() -> None:
    """Resolve AGNI_WRITE_TOKEN once and log which mode applies - never the value."""
    global _TOKEN, _configured
    tok = os.environ.get("AGNI_WRITE_TOKEN")
    if not tok:
        tok = load_env().get("AGNI_WRITE_TOKEN")
    _TOKEN = (tok or "").strip() or None
    _configured = True
    print("[security] AGNI_WRITE_TOKEN set: status writes require X-Agni-Token"
          if _TOKEN else
          "[security] AGNI_WRITE_TOKEN not set: status writes are open (demo mode)",
          flush=True)


def write_protected() -> bool:
    if not _configured:
        configure()
    return _TOKEN is not None


def require_write_token(request: Request) -> None:
    """401 unless the request carries the configured token (no-op in demo mode)."""
    if not write_protected():
        return
    given = request.headers.get("x-agni-token") or ""
    if not hmac.compare_digest(given.encode("utf-8"), _TOKEN.encode("utf-8")):
        raise HTTPException(401, "missing or invalid X-Agni-Token",
                            headers={"WWW-Authenticate": "X-Agni-Token"})


def redact(text: str) -> str:
    """Blank every .env / token value out of a message before it leaves the server."""
    out = str(text)
    secrets = [v for v in load_env().values() if len(v) >= 8]
    if _TOKEN:
        secrets.append(_TOKEN)
    for v in secrets:
        out = out.replace(v, "<redacted>")
    return out


# ---------------------------------------------------------- path params ---
def valid_alert_key(key: str) -> str:
    if not ALERT_KEY_RE.match(key or ""):
        raise HTTPException(404, "unknown alert key")
    return key


def valid_state(name: str) -> str:
    if not STATE_RE.match(name or ""):
        raise HTTPException(404, "unknown state")
    return name
