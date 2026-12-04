#!/usr/bin/env bash
# Run the PostgreSQL concurrency tests against a throwaway local Postgres 16 (Homebrew postgresql@16).
# Usage: scripts/pgtest.sh [extra pytest args]
set -euo pipefail
export LC_ALL="${LC_ALL:-en_US.UTF-8}" LANG="${LANG:-en_US.UTF-8}"
cd "$(dirname "$0")/.."
PGBIN="${PGBIN:-/opt/homebrew/opt/postgresql@16/bin}"
PGDATA=".pgtest/data"
PORT="${PGTEST_PORT:-54329}"
if [ ! -d "$PGDATA" ]; then
  mkdir -p .pgtest
  "$PGBIN/initdb" -D "$PGDATA" -U postgres --auth=trust >/dev/null
fi
"$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $PORT -k /tmp" -l .pgtest/server.log -w start >/dev/null
trap '"$PGBIN/pg_ctl" -D "$PGDATA" -m fast -w stop >/dev/null' EXIT
"$PGBIN/createdb" -h localhost -p "$PORT" -U postgres hrms_test 2>/dev/null || true
DATABASE_URL="postgres://postgres@localhost:$PORT/hrms_test" .venv/bin/pytest "$@"
