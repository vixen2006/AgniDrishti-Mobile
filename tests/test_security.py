"""server.security unit tests (no data, no server)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from server import security
from server.security import PerClientLimiter, TokenBucket


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_token_bucket_refill():
    clk = Clock()
    b = TokenBucket(capacity=1, rate=1 / 60, clock=clk)
    assert b.acquire() == 0.0
    wait = b.acquire()
    assert 59 < wait <= 60
    clk.t += 30
    assert 29 < b.acquire() <= 30
    clk.t += 30.5
    assert b.acquire() == 0.0
    # capacity caps the refill: a long idle period never banks more than one token
    clk.t += 3600
    assert b.acquire() == 0.0
    assert b.acquire() > 0


def test_per_client_limiter_isolates_clients_and_prunes():
    clk = Clock()
    lim = PerClientLimiter(capacity=2, per_seconds=60, max_clients=4, clock=clk)
    assert lim.acquire("a") == 0.0
    assert lim.acquire("a") == 0.0
    assert lim.acquire("a") > 0
    assert lim.acquire("b") == 0.0          # exhaustion of a does not touch b
    for c in ("c", "d"):
        lim.acquire(c)
    clk.t += 120                              # everyone idle for > per_seconds
    lim.acquire("e")                          # triggers prune at max_clients
    assert len(lim._buckets) <= 4
    assert lim.acquire("a") == 0.0            # a was pruned -> fresh bucket


def test_enforce_raises_429_with_retry_after():
    with pytest.raises(HTTPException) as ei:
        security._enforce(12.3, "x")
    assert ei.value.status_code == 429
    assert ei.value.headers["Retry-After"] == "13"
    security._enforce(0.0, "x")  # no raise


def test_alert_key_validation():
    assert security.valid_alert_key("a_21.338_78.969") == "a_21.338_78.969"
    for bad in ("archive", "a_1_2", "a_21.338_78.969%0a", "a_21.338_78.969'", "", None):
        with pytest.raises(HTTPException) as ei:
            security.valid_alert_key(bad)
        assert ei.value.status_code == 404


def test_state_validation():
    for ok in ("Delhi", "Tamil Nadu", "Jammu and Kashmir", "Andaman & Nicobar Islands",
               "Dadra and Nagar Haveli and Daman and Diu", "Cox's Bazar", "St. X"):
        assert security.valid_state(ok) == ok
    for bad in ("x", "", "<script>alert(1)</script>", "Delhi;drop", "a" * 61, "Punjab/..",
                "Delhi%00", "Jh\u0101rkhand"):
        with pytest.raises(HTTPException) as ei:
            security.valid_state(bad)
        assert ei.value.status_code == 404


def test_write_token_modes(monkeypatch):
    class Req:
        def __init__(self, headers):
            self.headers = headers
            self.client = None

    monkeypatch.setattr(security, "_configured", True)
    monkeypatch.setattr(security, "_TOKEN", None)
    security.require_write_token(Req({}))            # demo mode: open
    monkeypatch.setattr(security, "_TOKEN", "s3cret-token")
    with pytest.raises(HTTPException) as ei:
        security.require_write_token(Req({}))
    assert ei.value.status_code == 401
    with pytest.raises(HTTPException):
        security.require_write_token(Req({"x-agni-token": "wrong"}))
    security.require_write_token(Req({"x-agni-token": "s3cret-token"}))
    assert security.client_ip(Req({})) == "unknown"


def test_configure_reads_environment_first(monkeypatch, capsys):
    monkeypatch.setenv("AGNI_WRITE_TOKEN", "  from-env  ")
    monkeypatch.setattr(security, "load_env", lambda: {"AGNI_WRITE_TOKEN": "from-dotenv"})
    security.configure()
    assert security._TOKEN == "from-env"
    out = capsys.readouterr().out
    assert "from-env" not in out and "X-Agni-Token" in out
    monkeypatch.delenv("AGNI_WRITE_TOKEN")
    monkeypatch.setattr(security, "load_env", lambda: {})
    security.configure()
    assert security._TOKEN is None and "demo mode" in capsys.readouterr().out


def test_redact_blanks_env_values(monkeypatch):
    monkeypatch.setattr(security, "load_env", lambda: {"FIRMS_MAP_KEY": "abcdefgh12345",
                                                       "SHORT": "ab"})
    monkeypatch.setattr(security, "_TOKEN", "tok-9876543210")
    msg = "GET https://x/abcdefgh12345/area failed; token tok-9876543210; ab"
    out = security.redact(msg)
    assert "abcdefgh12345" not in out and "tok-9876543210" not in out
    assert out.count("<redacted>") == 2 and out.endswith("; ab")


def test_headers_and_caps_constants():
    assert security.SECURITY_HEADERS["X-Content-Type-Options"] == "nosniff"
    assert security.SECURITY_HEADERS["X-Frame-Options"] == "SAMEORIGIN"
    assert security.SECURITY_HEADERS["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert security.SECURITY_HEADERS["Permissions-Policy"] == "geolocation=()"
    assert security.MAX_ARCHIVE_DAYS == 3650
    assert security.MAX_ANOMALY_MONTHS == 120
    assert security.MAX_REPORT_WEEKS == 52
