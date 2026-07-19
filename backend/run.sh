#!/usr/bin/env bash
# Starts the FastAPI backend using the virtual environment created by setup.sh.
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "No .venv found. Run ./setup.sh first." >&2
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate

echo ""
echo "======================================================================"
echo "  Inbox Cleaner backend (API) is starting on http://localhost:8000"
echo ""
echo "  >>> Open the APP in your browser at:  http://localhost:5173  <<<"
echo ""
echo "  (Port 8000 is the API only and will show 404 in a browser — that's"
echo "   expected. Make sure the frontend is running: cd frontend && npm run dev)"
echo "======================================================================"
echo ""

exec uvicorn app.main:app --reload --port 8000
