#!/usr/bin/env bash
# Wipes the PostgreSQL database so you can start over from a clean slate — use
# this if the stored data gets corrupted or an early schema bug leaves things in
# a bad state.
#
# It stops and removes the Docker Postgres container AND its data volume
# (inbox_cleaner_db). The next ./start_app.sh recreates an empty database and
# the backend re-creates the tables on startup.
#
# Usage:
#   ./clear_db.sh          # asks for confirmation first
#   ./clear_db.sh -y       # skip the confirmation prompt (-y / --yes / --force)
set -uo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"

ASSUME_YES=0
case "${1:-}" in
  -y|--yes|--force) ASSUME_YES=1 ;;
  "") ;;
  *) echo "Unknown argument: $1 (use -y to skip the prompt)" >&2; exit 2 ;;
esac

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: 'docker' is not installed, so there is no database to clear." >&2
  exit 1
fi

echo "This will PERMANENTLY DELETE all persisted mail batches/messages"
echo "(Docker container 'inbox_cleaner_db' and its data volume 'inbox_cleaner_db')."
echo "Your Gmail account itself is not touched."
echo ""

if [ "$ASSUME_YES" -ne 1 ]; then
  printf "Type 'yes' to continue: "
  read -r reply
  if [ "$reply" != "yes" ]; then
    echo "Aborted. Nothing was deleted."
    exit 0
  fi
fi

# `down -v` removes the container and the named volume, discarding all data.
( cd "$ROOT" && docker compose down -v )

echo ""
echo "Database cleared. Run ./start_app.sh to recreate a fresh, empty database."
