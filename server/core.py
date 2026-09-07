"""Shared server state for the core app and feature routers.

Feature routers live in server/routes_<name>.py, expose `router` (an
APIRouter) and optionally `on_startup()`; app.py discovers and mounts them.
They read cached data through `_state` and take `_lock` around anything that
re-runs a pipeline step.
"""
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PROCESSED = DATA / "processed"
STATIC = Path(__file__).resolve().parent / "static"

_state: dict = {}
_lock = threading.Lock()


def load_env() -> dict:
    """Read KEY=VALUE pairs from .env (never committed / never shipped)."""
    env = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                env[k] = v
    return env
