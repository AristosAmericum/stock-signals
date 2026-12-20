#!/usr/bin/env bash
# Full-stack rebuild + restart: stop servers, refresh .venv, refresh client,
# bring both back up. Call from anywhere; it operates on the repo root.
#
#   ./scripts/rebuild.sh              # incremental deps, build client, restart
#   ./scripts/rebuild.sh --clean      # nuke .venv + node_modules + dist first
#   ./scripts/rebuild.sh --no-restart # rebuild only, leave servers down
#   ./scripts/rebuild.sh --backend    # backend (.venv) only
#   ./scripts/rebuild.sh --frontend   # client only
#   ./scripts/rebuild.sh --test       # run pytest after rebuild
#   ./scripts/rebuild.sh --stop       # stop servers, do nothing else
#
# Backend: uvicorn on 127.0.0.1:8000. Frontend: vite dev on 5173 (proxies /api).
# Logs + pidfiles land in logs/ (gitignored).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV="$ROOT/.venv"
LOGDIR="$ROOT/logs"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-5173}"
# Project pins 3.13; the system python3 may be newer. Override with PYTHON_BIN.
PYTHON_BIN="${PYTHON_BIN:-}"

CLEAN=0 RESTART=1 DO_BACKEND=1 DO_FRONTEND=1 RUN_TESTS=0 STOP_ONLY=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --clean)      CLEAN=1 ;;
    --no-restart) RESTART=0 ;;
    --backend)    DO_FRONTEND=0 ;;
    --frontend)   DO_BACKEND=0 ;;
    --test)       RUN_TESTS=1 ;;
    --stop)       STOP_ONLY=1 ;;
    -h|--help)    sed -n '2,14p' "${BASH_SOURCE[0]}" | sed 's/^# \?//'; exit 0 ;;
    *) echo "unknown flag: $1 (try --help)" >&2; exit 2 ;;
  esac
  shift
done

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[warn] %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }

mkdir -p "$LOGDIR"

# --- stop -------------------------------------------------------------------
stop_pidfile() {  # $1=name
  local pf="$LOGDIR/$1.pid"
  [[ -f "$pf" ]] || return 0
  local pid; pid="$(cat "$pf")"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.3
    done
    kill -9 "$pid" 2>/dev/null || true
    echo "  stopped $1 (pid $pid)"
  fi
  rm -f "$pf"
}

stop_port() {  # $1=port $2=label — catches servers started outside this script
  local pids
  pids="$(lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null || true)"
  [[ -n "$pids" ]] || return 0
  echo "  killing $2 on :$1 (pid $pids)"
  # shellcheck disable=SC2086
  kill $pids 2>/dev/null || true
  sleep 0.5
  # shellcheck disable=SC2086
  kill -9 $pids 2>/dev/null || true
}

say "Stopping servers"
if (( DO_BACKEND ));  then stop_pidfile api; stop_port "$API_PORT" backend;  fi
if (( DO_FRONTEND )); then stop_pidfile web; stop_port "$WEB_PORT" frontend; fi
echo "  done"

if (( STOP_ONLY )); then exit 0; fi

# --- clean ------------------------------------------------------------------
if (( CLEAN )); then
  say "Clean: removing build artifacts"
  if (( DO_BACKEND ));  then rm -rf "$VENV"; fi
  if (( DO_FRONTEND )); then rm -rf client/node_modules client/dist; fi
  find "$ROOT/src" "$ROOT/tests" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
  echo "  done"
fi

# --- backend ----------------------------------------------------------------
if (( DO_BACKEND )); then
  if [[ ! -x "$VENV/bin/python" ]]; then
    if [[ -z "$PYTHON_BIN" ]]; then
      PYTHON_BIN="$(command -v python3.13 || command -v python3 || true)"
    fi
    [[ -n "$PYTHON_BIN" ]] || die "no python interpreter found; set PYTHON_BIN"
    say "Creating .venv ($("$PYTHON_BIN" --version))"
    "$PYTHON_BIN" -m venv "$VENV"
  fi

  say "Installing python deps"
  "$VENV/bin/python" -m pip install --quiet --upgrade pip
  "$VENV/bin/python" -m pip install --quiet -r requirements.txt
  echo "  $("$VENV/bin/python" --version) ready"
fi

# --- frontend ---------------------------------------------------------------
if (( DO_FRONTEND )); then
  command -v npm >/dev/null || die "npm not on PATH"
  say "Installing node deps"
  if [[ -f client/package-lock.json ]]; then
    ( cd client && npm ci --silent )   # lockfile-exact; wipes node_modules itself
  else
    ( cd client && npm install --silent )
  fi

  say "Building client (tsc -b && vite build)"
  ( cd client && npm run build )
fi

# --- tests ------------------------------------------------------------------
if (( RUN_TESTS )); then
  say "Running tests"
  "$VENV/bin/python" -m pytest tests/ -q
fi

# --- restart ----------------------------------------------------------------
if (( RESTART )); then
  if (( DO_BACKEND )); then
    say "Starting backend on :$API_PORT"
    # app.py exposes `app` but has no __main__ block, so invoke uvicorn directly.
    nohup "$VENV/bin/uvicorn" src.api.app:app \
      --host 127.0.0.1 --port "$API_PORT" \
      </dev/null >"$LOGDIR/api.log" 2>&1 &
    echo $! >"$LOGDIR/api.pid"

    # Wait for /api/health rather than assume it came up.
    for i in $(seq 1 40); do
      if curl -fsS "http://127.0.0.1:$API_PORT/api/health" >/dev/null 2>&1; then
        echo "  healthy: $(curl -fsS "http://127.0.0.1:$API_PORT/api/health" 2>/dev/null)"
        break
      fi
      kill -0 "$(cat "$LOGDIR/api.pid")" 2>/dev/null \
        || die "backend died on startup — see $LOGDIR/api.log"
      (( i == 40 )) && warn "backend not healthy after 20s — see $LOGDIR/api.log"
      sleep 0.5
    done
  fi

  if (( DO_FRONTEND )); then
    say "Starting vite dev server on :$WEB_PORT"
    # `exec` so the backgrounded subshell BECOMES vite: $! is then vite's own pid
    # (via npm it would be a wrapper, and killing it would orphan the server).
    # Detaching stdio also lets a caller's `| tail` see EOF when this script ends.
    ( cd client && exec node_modules/.bin/vite --port "$WEB_PORT" ) \
      </dev/null >"$LOGDIR/web.log" 2>&1 &
    echo $! >"$LOGDIR/web.pid"

    # vite binds the `localhost` name, which is ::1-only on macOS — don't use 127.0.0.1.
    for i in $(seq 1 20); do
      if curl -fsS -o /dev/null "http://localhost:$WEB_PORT/" 2>/dev/null; then
        echo "  serving"; break
      fi
      kill -0 "$(cat "$LOGDIR/web.pid")" 2>/dev/null \
        || die "vite died on startup — see $LOGDIR/web.log"
      (( i == 20 )) && warn "vite not serving after 10s — see $LOGDIR/web.log"
      sleep 0.5
    done
  fi

  say "Up"
  if (( DO_FRONTEND )); then echo "  frontend  http://localhost:$WEB_PORT   (log: logs/web.log)"; fi
  if (( DO_BACKEND ));  then echo "  backend   http://127.0.0.1:$API_PORT   (log: logs/api.log)"; fi
  echo "  stop both: ./scripts/rebuild.sh --stop"
else
  say "Rebuild complete (servers left down)"
fi
