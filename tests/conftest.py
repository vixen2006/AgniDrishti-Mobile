"""Shared fixtures.

Everything that needs data/processed (gitignored, built by the pipeline) skips
cleanly on a bare checkout so CI stays green; the unit tests always run.
"""
from __future__ import annotations

import gc
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PROCESSED = ROOT / "data" / "processed"
REQUIRED = ("sources_classified.csv", "source_monthly.csv", "metrics.json",
            "registry_meta.json")


def have_processed() -> bool:
    return all((PROCESSED / f).exists() for f in REQUIRED)


requires_processed = pytest.mark.skipif(
    not have_processed(),
    reason="data/processed artifacts absent (gitignored; run the pipeline to enable)")


@pytest.fixture(scope="session")
def api_client():
    """FastAPI TestClient over the REAL processed data with a TEMP COPY of alerts.db.

    The triage store is redirected to a temporary sqlite copy before startup, so
    status POSTs in the tests never touch data/processed/alerts.db.
    """
    if not have_processed():
        pytest.skip("data/processed artifacts absent")
    from fastapi.testclient import TestClient

    import server.app as app_module
    from server import routes_alerts

    tmp = Path(tempfile.mkdtemp(prefix="agni-tests-"))
    tmp_db = tmp / "alerts.db"
    real_db = PROCESSED / "alerts.db"
    if real_db.exists():
        try:  # consistent snapshot even while the production server holds it in WAL mode
            src = sqlite3.connect(f"file:{real_db.as_posix()}?mode=ro", uri=True)
            dst = sqlite3.connect(tmp_db)
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
        except sqlite3.Error:
            tmp_db.unlink(missing_ok=True)  # start empty; on_startup creates the schema
    orig = routes_alerts.DB_PATH
    routes_alerts.DB_PATH = tmp_db
    try:
        with TestClient(app_module.app) as client:
            client.tmp_db = tmp_db
            yield client
    finally:
        routes_alerts.DB_PATH = orig
        gc.collect()  # drop leaked sqlite handles so Windows lets us delete the copy
        shutil.rmtree(tmp, ignore_errors=True)
