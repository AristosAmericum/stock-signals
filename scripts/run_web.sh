#!/usr/bin/env bash
# Wrapper for the dashboard service (launchd, KeepAlive). Serves API + built
# SPA. Binds the Tailscale address by default so the console (which carries
# propose/arm/execute endpoints) never faces the family LAN; override with
# WEB_HOST/WEB_PORT in ~/.config/stockmarket/env. If the tailnet IP is not
# up yet (fresh boot), the bind fails fast and launchd retries.
set -euo pipefail
cd "$(dirname "$0")/.."

HOST="${WEB_HOST:-}"
if [ -z "$HOST" ]; then
  HOST="$(/Applications/Tailscale.app/Contents/MacOS/Tailscale ip -4 2>/dev/null | head -1 || true)"
fi
HOST="${HOST:-127.0.0.1}"

exec .venv/bin/python -m uvicorn src.api.app:app --host "$HOST" --port "${WEB_PORT:-8000}"
