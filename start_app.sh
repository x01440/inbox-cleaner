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

# --- start the database (Docker) ---------------------------------------------
# Persistence is ON by default (matching the backend default). It's disabled
# only when INBOX_DB_ENABLED is explicitly false/0/no/off in the environment or
# in backend/.env — the same flag the backend reads.
db_enabled() {
  local v="${INBOX_DB_ENABLED:-}"
  if [ -z "$v" ] && [ -f "$ROOT/backend/.env" ]; then
    v="$(grep -E '^INBOX_DB_ENABLED=' "$ROOT/backend/.env" | tail -n1 | cut -d= -f2- | tr -d '"'\'' ')"
  fi
  # Unset => default ON.
  [ -z "$v" ] && return 0
  case "$(printf '%s' "$v" | tr '[:upper:]' '[:lower:]')" in
    0|false|no|off) return 1 ;;
    *) return 0 ;;
  esac
}

if db_enabled; then
  echo "==> Persistence enabled; starting PostgreSQL (Docker) ..."
  if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: INBOX_DB_ENABLED is set but 'docker' is not installed." >&2
    exit 1
  fi
  # Ensure the DB client libs are present in an already-created venv.
  if ! "$ROOT/backend/.venv/bin/python" -c "import sqlalchemy, psycopg" >/dev/null 2>&1; then
    echo "==> Installing database dependencies (SQLAlchemy, psycopg) ..."
    (cd "$ROOT/backend" && ./setup.sh)
  fi
  ( cd "$ROOT" && docker compose up -d db )
  printf "==> Waiting for PostgreSQL to be healthy"
  healthy=0
  for _ in $(seq 1 60); do
    status="$(docker inspect -f '{{.State.Health.Status}}' inbox_cleaner_db 2>/dev/null || true)"
    if [ "$status" = "healthy" ]; then healthy=1; break; fi
    printf "."
    sleep 1
  done
  printf "\n"
  if [ "$healthy" -ne 1 ]; then
    echo "PostgreSQL did not become healthy. Check: docker compose logs db" >&2
    exit 1
  fi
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

if db_enabled; then STORAGE="PostgreSQL (Docker: inbox_cleaner_db)"; else STORAGE="in-memory (persistence off)"; fi

echo ""
echo "======================================================================"
echo "  Inbox Cleaner is running."
echo ""
echo "  >>> Open the app:  http://localhost:$FRONTEND_PORT  <<<"
echo ""
echo "  Backend API:  http://localhost:$BACKEND_PORT  (a 404 in a browser is normal)"
echo "  Storage:      $STORAGE"
echo "  Logs:         .run/backend.log   .run/frontend.log"
echo "  Stop:         ./stop_app.sh"
echo "======================================================================"
