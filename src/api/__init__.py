"""FastAPI service over the trading pipeline.

A thin HTTP layer that imports the existing `src/` pipeline directly (config,
scoring, strategy, guardrails, broker, stores) — no logic is reimplemented here.
Reads are live; order writes stay dry-run gated in the broker, with an extra
session-level ARM-LIVE gate on top. Local-only; bind to 127.0.0.1.
"""
