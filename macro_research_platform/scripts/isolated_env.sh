#!/bin/sh
# Isolated Macro test environment: its own SQLite database and ports, so acceptance runs never touch the live app
# database or the live backend. The frontend proxies BOTH /api and the /ws price stream to the isolated API.
#
#   scripts/isolated_env.sh backend     API on $MACRO_ISOLATED_API_PORT (default 8020), DB in $MACRO_ISOLATED_DIR
#   scripts/isolated_env.sh frontend    Vite on $MACRO_ISOLATED_WEB_PORT (default 5180) proxying to the isolated API
#   scripts/isolated_env.sh seed USER   set USER's password in the isolated DB from $MACRO_ISOLATED_PASSWORD
#
# Optional: MACRO_FAULT_INJECT="gdp" makes that Global Macro source fail (test-only; no provider is contacted).
# MACRO_ISOLATED_DIR defaults to ${TMPDIR:-/tmp}/macro-isolated. No secrets are stored here.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="${MACRO_ISOLATED_DIR:-${TMPDIR:-/tmp}/macro-isolated}"
API_PORT="${MACRO_ISOLATED_API_PORT:-8020}"
WEB_PORT="${MACRO_ISOLATED_WEB_PORT:-5180}"
PY="${MACRO_PYTHON:-$ROOT/../.venv/bin/python}"
[ -x "$PY" ] || PY=python3
mkdir -p "$DIR"
export DATABASE_URL="sqlite:///$DIR/app.db" MACRO_NO_BACKGROUND=1
case "$1" in
  backend)  cd "$ROOT" && exec "$PY" -m uvicorn api.main:socket_app --host 127.0.0.1 --port "$API_PORT" ;;
  frontend) cd "$ROOT/frontend" && VITE_API_PORT="$API_PORT" exec npx vite --port "$WEB_PORT" --strictPort ;;
  seed)
    [ -n "$2" ] && [ -n "$MACRO_ISOLATED_PASSWORD" ] || { echo "usage: MACRO_ISOLATED_PASSWORD=... $0 seed USER" >&2; exit 2; }
    cd "$ROOT" && exec "$PY" -c "import os,sys; from api.core import accounts; accounts.invalidate_cache(); accounts.migrate(); accounts.set_password(sys.argv[1], os.environ['MACRO_ISOLATED_PASSWORD']); print('seeded', sys.argv[1], 'in', os.environ['DATABASE_URL'])" "$2" ;;
  *) echo "usage: $0 backend|frontend|seed USER" >&2; exit 2 ;;
esac
