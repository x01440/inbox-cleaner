#!/usr/bin/env bash
# Starts both the backend (API, port 8000) and the frontend (UI, port 5173)
# as background processes, records their PIDs, and streams their output to logs
# under .run/. Use ./stop_app.sh to shut everything down.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
RUN_DIR="$ROOT/.run"
mkdir -p "$RUN_DIR"

BACKEND_PORT=8000
FRONTEND_PORT=5173

port_in_use() { lsof -iTCP:"$1" -sTCP:LISTEN -n -P >/dev/null 2>&1; }

# --- one-time setup if needed ------------------------------------------------
if [ ! -d "$ROOT/backend/.venv" ]; then
  echo "==> Backend virtualenv missing; running backend/setup.sh ..."
  (cd "$ROOT/backend" && ./setup.sh)
fi
if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "==> Frontend deps missing; running npm install ..."
  (cd "$ROOT/frontend" && npm install)
fi
if [ ! -f "$ROOT/backend/credentials.json" ]; then
  echo "WARNING: backend/credentials.json not found."
  echo "         The app will start, but 'Connect Gmail' won't work until you"
  echo "         add your OAuth client JSON there (see README)."
fi

# --- refuse to start if ports are busy ---------------------------------------
if port_in_use "$BACKEND_PORT"; then
  echo "Port $BACKEND_PORT (backend) is already in use. Run ./stop_app.sh first." >&2
  exit 1
fi
if port_in_use "$FRONTEND_PORT"; then
  echo "Port $FRONTEND_PORT (frontend) is already in use. Run ./stop_app.sh first." >&2
  exit 1
fi

# --- start backend -----------------------------------------------------------
echo "==> Starting backend (API) on http://localhost:$BACKEND_PORT"
( cd "$ROOT/backend" && exec .venv/bin/uvicorn app.main:app --port "$BACKEND_PORT" ) \
  >"$RUN_DIR/backend.log" 2>&1 &
echo $! >"$RUN_DIR/backend.pid"

# --- start frontend ----------------------------------------------------------
echo "==> Starting frontend (UI) on http://localhost:$FRONTEND_PORT"
( cd "$ROOT/frontend" && exec node_modules/.bin/vite --port "$FRONTEND_PORT" --strictPort ) \
  >"$RUN_DIR/frontend.log" 2>&1 &
echo $! >"$RUN_DIR/frontend.pid"

# --- wait until the UI answers ----------------------------------------------
printf "==> Waiting for the app to be ready"
ready=0
for _ in $(seq 1 40); do
  if curl -s -o /dev/null "http://localhost:$FRONTEND_PORT/"; then ready=1; break; fi
  printf "."
  sleep 0.5
done
printf "\n"

if [ "$ready" -ne 1 ]; then
  echo "Frontend did not become ready. Check $RUN_DIR/frontend.log" >&2
fi

echo ""
echo "======================================================================"
echo "  Inbox Cleaner is running."
echo ""
echo "  >>> Open the app:  http://localhost:$FRONTEND_PORT  <<<"
echo ""
echo "  Backend API:  http://localhost:$BACKEND_PORT  (a 404 in a browser is normal)"
echo "  Logs:         .run/backend.log   .run/frontend.log"
echo "  Stop:         ./stop_app.sh"
echo "======================================================================"
