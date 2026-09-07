"""node --check on the dashboard bundle and every feature module."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "server" / "static"
FILES = [STATIC / "app.js"] + sorted((STATIC / "features").glob("*.js"))
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node not on PATH")


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(STATIC).as_posix())
def test_js_parses(path):
    proc = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr[-800:]


def test_feature_modules_present():
    names = {p.name for p in FILES}
    assert {"app.js", "alerts2.js", "demo.js", "jurisdiction.js"} <= names
