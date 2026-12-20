#!/usr/bin/env bash
# Intraday exit/risk check — schedule every 15 min during market hours, e.g.:
#   */15 9-16 * * 1-5  /path/to/repo/scripts/run_risk_check.sh
# The entrypoint itself skips non-trading days + out-of-hours minutes, so an
# over-broad cron window is safe. DRY_RUN comes from .env / config.yaml unless
# exported here.
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m src.agent.risk_check
