#!/bin/bash
# Idempotent deploy install for the stockMarket trading agent (mini-ops).
# Runs on the M1 mini after every git push (post-receive hook), and is safe
# to re-run by hand on the laptop (same arch/OS).
#
# This script never creates or reads secrets and never touches DRY_RUN: the
# effective mode (LIVE or DRY-RUN) comes from ~/.config/stockmarket/env and is
# printed, not enforced. The mini runs LIVE by design (user decision
# 2026-09-06: the risk envelope is the account balance + config.yaml risk caps
# + the KILL file, not a deploy-time gate). The one hard stop kept here: a
# KILL file at the repo root aborts the install so an emergency stop is never
# undone by a deploy.
#
# Usage:
#   scripts/install.sh                # runtime + env link + all scheduled jobs
#                                     # (conductor = the autonomous scheduler,
#                                     #  rhrefresh, web; the old calendar-driven
#                                     #  agent/autopull jobs are retired here)
#   scripts/install.sh --no-schedule  # runtime + env link only, no launchd
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$HOME/.config/stockmarket/env"

# --- flags (bash 3.2 portable: ${1+"$@"} guards set -u with zero args) ---
NO_SCHEDULE=0
for arg in ${1+"$@"}; do
  case "$arg" in
    --no-schedule) NO_SCHEDULE=1 ;;
    --with-agent)  ;;  # obsolete: the conductor daemon owns the schedule now
    *) echo "unknown flag: $arg (expected --no-schedule)" >&2; exit 2 ;;
  esac
done

# --- uv (no Homebrew, no sudo) ---
UV="$HOME/.local/bin/uv"
if [ ! -x "$UV" ]; then
  echo "==> Installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
[ -x "$UV" ] || { echo "FATAL: uv install failed ($UV missing)" >&2; exit 1; }

# --- venv (pinned python) + deps ---
if [ ! -x "$REPO/.venv/bin/python" ]; then
  echo "==> Creating venv (python 3.13)"
  (cd "$REPO" && "$UV" venv .venv --python 3.13)
fi
echo "==> Installing dependencies"
"$UV" pip install --python "$REPO/.venv/bin/python" -r "$REPO/requirements.txt"

# --- runtime env link (secrets live OUTSIDE the repo, in $ENV_FILE) ---
if [ ! -f "$ENV_FILE" ]; then
  {
    echo "FATAL: runtime env file missing: $ENV_FILE"
    echo "Create it by hand on this machine (it is never committed anywhere):"
    echo "  mkdir -p $HOME/.config/stockmarket"
    echo "  \$EDITOR $ENV_FILE   # QUIVER_TOKEN=... RH_USERNAME=... etc."
    echo "  chmod 600 $ENV_FILE"
    echo "Then re-run scripts/install.sh."
  } >&2
  exit 1
fi
# The app loads secrets from $REPO/.env (python-dotenv), so .env becomes a
# symlink to the env file. Refuse to clobber a REAL .env file — overwriting
# it would destroy that machine's local secrets.
if [ -e "$REPO/.env" ] && [ ! -L "$REPO/.env" ]; then
  {
    echo "FATAL: $REPO/.env exists and is a regular file, not a symlink."
    echo "Refusing to overwrite local secrets. Move its contents into"
    echo "$ENV_FILE, delete $REPO/.env, then re-run scripts/install.sh."
  } >&2
  exit 1
fi
ln -sf "$ENV_FILE" "$REPO/.env"

mkdir -p "$REPO/logs"

# --- HARD SAFETY GATE (always runs, before any launchctl call) ---
if [ -e "$REPO/KILL" ]; then
  echo "ABORT: KILL file present at $REPO/KILL — emergency stop is engaged." >&2
  echo "Not installing or (re)loading anything. Remove KILL only on purpose." >&2
  exit 1
fi
echo "==> Effective mode (from $ENV_FILE / config.yaml):"
if ! (cd "$REPO" && .venv/bin/python -c "from src.config import load_config; c=load_config(); print('    mode =', 'DRY-RUN' if c.dry_run else 'LIVE — real orders')"); then
  echo "ABORT: config could not be loaded — fix $ENV_FILE / config.yaml, then re-run." >&2
  exit 1
fi

# --- RH token cache migration (repo-relative -> canonical shared dir) ---
# One grant per machine: worktree-relative caches under $REPO/data/.rh_mcp
# each held their own rotating refresh token (= separate consents). Move any
# legacy cache to the canonical location the code now resolves first.
RH_DIR="$HOME/.config/stockmarket/rh_mcp"
if [ ! -f "$RH_DIR/tokens.json" ] && [ -f "$REPO/data/.rh_mcp/tokens.json" ]; then
  echo "==> Migrating RH token cache to $RH_DIR"
  mkdir -p "$RH_DIR"; chmod 700 "$RH_DIR"
  mv "$REPO/data/.rh_mcp/tokens.json" "$RH_DIR/tokens.json"
  [ -f "$REPO/data/.rh_mcp/client.json" ] && mv "$REPO/data/.rh_mcp/client.json" "$RH_DIR/client.json"
  chmod 600 "$RH_DIR"/*.json
fi

# --- dashboard client build (best-effort: web job serves client/dist) ---
export PATH="/opt/homebrew/bin:$PATH"
if command -v npm >/dev/null 2>&1; then
  echo "==> Building dashboard client (client/dist)"
  (cd "$REPO/client" && npm ci --silent && npm run build --silent) || \
    echo "WARN: client build failed — web job will serve the previous dist (or 404)" >&2
else
  echo "WARN: npm not found — skipping client build" >&2
fi

# --- launchd ---
if [ "$NO_SCHEDULE" = 1 ]; then
  echo "==> --no-schedule: runtime + links installed; skipping launchd."
  exit 0
fi
JOBS="conductor rhrefresh web"
echo "==> Installing launchd jobs: $JOBS"
UID_N="$(id -u)"
mkdir -p "$HOME/Library/LaunchAgents"

# One-time migration: retire the legacy pre-mini-ops label (com.stockmarket.*,
# no ".graham"). Without this, a laptop that ran the old installer would keep
# BOTH the old and new autopull jobs scheduled daily. Idempotent no-op once gone.
launchctl bootout "gui/$UID_N/com.stockmarket.autopull" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/com.stockmarket.autopull.plist"

# Retired calendar jobs (replaced by the conductor daemon, 2026-09): remove
# them so a box that ran the old installer doesn't ALSO fire them.
for legacy in com.graham.stockmarket.agent com.graham.stockmarket.autopull; do
  launchctl bootout "gui/$UID_N/$legacy" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$legacy.plist"
done

for job in $JOBS; do
  label="com.graham.stockmarket.$job"
  plist="$HOME/Library/LaunchAgents/$label.plist"
  sed "s|@REPO@|$REPO|g" "$REPO/launchd/$label.plist" > "$plist"
  launchctl bootout "gui/$UID_N/$label" 2>/dev/null || true
  # bootout is async: WAIT until the label is actually gone, then bootstrap
  # once. (Blind bootstrap retries can interleave with a lagging bootout and
  # leave the job unloaded — seen on the mini 2026-08-20.)
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    launchctl print "gui/$UID_N/$label" >/dev/null 2>&1 || break
    sleep 1
  done
  launchctl bootstrap "gui/$UID_N" "$plist" || {
    echo "bootstrap failed for $label" >&2; exit 1; }
done

echo "==> Done. Logs: $REPO/logs/<job>.{out,err}.log"
