#!/usr/bin/env bash
# Wrapper for the conductor daemon (launchd, KeepAlive). Plans + runs every
# scheduled job: pre-market collection at open-T, the AUTONOMOUS trading
# cycle (live + ARM-LIVE on; propose-only when un-armed), intraday risk
# checks, the post-close snapshot, weekend heavy loaders + the eval pass.
# DRY_RUN comes from ~/.config/stockmarket/env (symlinked as .env); ARM-LIVE
# from ~/.config/stockmarket/arm_live. Emergency stop: touch KILL in the repo.
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m src.conductor.daemon
