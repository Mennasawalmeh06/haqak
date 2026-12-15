#!/usr/bin/env bash
# HAQAK launcher for macOS / Linux:  ./start.sh   (or: bash start.sh --port 8080)
set -e
cd "$(dirname "$0")"

echo
echo "  HAQAK - Financial Rights Agent"
echo

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "  [X] Python 3.12 or newer was not found."
  echo "      Download it from: https://www.python.org/downloads/  then run ./start.sh again."
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "  [1/3] Creating the virtual environment .venv ..."
  "$PY" -m venv .venv
fi

if [ ! -f ".venv/.haqak_installed" ]; then
  echo "  [2/3] Installing requirements (first run only, a few minutes) ..."
  .venv/bin/python -m pip install --upgrade pip >/dev/null
  .venv/bin/python -m pip install -r requirements-lock.txt
  echo ok > .venv/.haqak_installed
fi

echo "  [3/3] Starting HAQAK at http://127.0.0.1:8000  (Ctrl+C to stop)"
exec .venv/bin/python run.py "$@"
