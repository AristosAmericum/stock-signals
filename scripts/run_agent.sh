#!/usr/bin/env bash
# MANUAL one-shot cycle (no longer scheduled: the conductor daemon,
# src/conductor/, owns the schedule and runs the cycle autonomously when live
# + armed). This wrapper stays PROPOSE-ONLY on purpose — a human running it by
# hand wants proposals in the dashboard's Decisions queue, not executions.
# DRY_RUN comes from .env / config.yaml unless exported here.
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m src.agent.run --propose-only
