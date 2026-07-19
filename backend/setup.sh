#!/usr/bin/env bash
# Creates an isolated Python virtual environment in backend/.venv and installs
# the backend requirements into it. Nothing is installed on the system Python.
#
# Usage:
#   ./setup.sh            # create .venv (if missing) and install/upgrade deps
#
# After running, start the API with:
#   ./run.sh              # or: source .venv/bin/activate && uvicorn app.main:app --reload
set -euo pipefail

cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
VENV_DIR=".venv"

if [ ! -d "$VENV_DIR" ]; then
  echo "==> Creating virtual environment in $(pwd)/$VENV_DIR"
  "$PYTHON" -m venv "$VENV_DIR"
else
  echo "==> Reusing existing virtual environment in $(pwd)/$VENV_DIR"
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

echo "==> Upgrading pip"
python -m pip install --upgrade pip >/dev/null

echo "==> Installing requirements"
python -m pip install -r requirements.txt

echo ""
echo "Done. Activate with:  source backend/.venv/bin/activate"
echo "Run the API with:     ./run.sh   (from the backend/ directory)"
