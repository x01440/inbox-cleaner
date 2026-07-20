#!/usr/bin/env bash
# Stops the backend and frontend started by ./start_app.sh.
# Strategy: kill by recorded PID first, then anything still bound to the app
# ports as a fallback, then force-kill any stragglers.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
RUN_DIR="$ROOT/.run"
BACKEND_PORT=8000
FRONTEND_PORT=5173

stopped=0

kill_pidfile() {
  local f="$1" name="$2" pid
  [ -f "$f" ] || return 0
  pid="$(cat "$f" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    echo "Stopping $name (pid $pid)"
    kill "$pid" 2>/dev/null || true
    stopped=1
  fi
  rm -f "$f"
}

kill_port() {
  local port="$1" name="$2" pids
  pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN -n -P 2>/dev/null || true)"
  if [ -n "$pids" ]; then
    echo "Stopping $name on port $port (pid(s): $(echo "$pids" | tr '\n' ' '))"
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
    stopped=1
  fi
}

# 1) Recorded PIDs.
kill_pidfile "$RUN_DIR/backend.pid" "backend"
kill_pidfile "$RUN_DIR/frontend.pid" "frontend"

# 2) Fallback: whatever is still listening on the ports.
sleep 1
kill_port "$BACKEND_PORT" "backend"
kill_port "$FRONTEND_PORT" "frontend"

# 3) Force-kill any stragglers.
sleep 1
for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN -n -P 2>/dev/null || true)"
  if [ -n "$pids" ]; then
    echo "Force-killing stragglers on port $port: $(echo "$pids" | tr '\n' ' ')"
    # shellcheck disable=SC2086
    kill -9 $pids 2>/dev/null || true
  fi
done

# 4) Stop the Docker database if it's running (data is kept in its volume).
if command -v docker >/dev/null 2>&1; then
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "inbox_cleaner_db"; then
    echo "Stopping PostgreSQL (Docker) — data is preserved in the volume"
    ( cd "$ROOT" && docker compose stop db >/dev/null 2>&1 ) || true
    stopped=1
  fi
fi

if [ "$stopped" -eq 1 ]; then
  echo "Inbox Cleaner stopped."
else
  echo "Nothing was running."
fi
