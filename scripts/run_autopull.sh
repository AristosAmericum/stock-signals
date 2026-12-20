#!/usr/bin/env bash
# Wrapper for the scheduled nightly data pull (launchd/cron). Runs the
# cadence-based autopull (due loaders -> merge -> score rebuild) using the
# project venv. See scripts/com.stockmarket.autopull.plist.example.
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m src.dataset.autopull
