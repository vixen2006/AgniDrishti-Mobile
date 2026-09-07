#!/usr/bin/env bash
# One-shot setup for AgniDrishti on Linux/macOS: venv, dependencies, optional pipeline, server.
#
#   scripts/bootstrap.sh                         # install + start dashboard on :8000
#   scripts/bootstrap.sh --pipeline --skip-download
#   scripts/bootstrap.sh --dev --no-server       # install test/lint extras, do not start
#   scripts/bootstrap.sh --port 8101 --host 0.0.0.0
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PIPELINE=0; SKIP_DOWNLOAD=0; DEV=0; NO_SERVER=0; PORT=8000; HOST=127.0.0.1; PY="${PYTHON:-python3}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --pipeline) PIPELINE=1 ;;
    --skip-download) SKIP_DOWNLOAD=1 ;;
    --dev) DEV=1 ;;
    --no-server) NO_SERVER=1 ;;
    --port) PORT="$2"; shift ;;
    --host) HOST="$2"; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

if [[ ! -x .venv/bin/python ]]; then
  echo "[bootstrap] creating .venv"
  "$PY" -m venv .venv
fi
VENV_PY=".venv/bin/python"
"$VENV_PY" -m pip install --upgrade pip --quiet
"$VENV_PY" -m pip install -r requirements.txt
if [[ $DEV -eq 1 ]]; then
  "$VENV_PY" -m pip install -r requirements-dev.txt
fi

if [[ ! -f .env ]]; then
  echo "[bootstrap] no .env - live feed uses the keyless FIRMS CSVs; see TEAM_SETUP.md"
fi

if [[ $PIPELINE -eq 1 ]]; then
  ARGS=()
  [[ $SKIP_DOWNLOAD -eq 1 ]] && ARGS+=(--skip-download)
  "$VENV_PY" scripts/run_pipeline.py "${ARGS[@]}"
fi

if [[ $NO_SERVER -eq 1 ]]; then
  echo "[bootstrap] done. Start later with: .venv/bin/python -m uvicorn server.app:app --port $PORT"
  exit 0
fi

echo "[bootstrap] starting http://$HOST:$PORT  (Ctrl+C to stop)"
exec "$VENV_PY" -m uvicorn server.app:app --host "$HOST" --port "$PORT"
