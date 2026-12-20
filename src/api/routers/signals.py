"""Signal scores: the latest persisted ranking (read-only).

The what-if weight tuner is gone with the human-in-the-loop console — weights
are tuned in config.yaml, which the conductor picks up on its next cycle."""
from __future__ import annotations

import json

from fastapi import APIRouter

from ..deps import get_store

router = APIRouter(prefix="/api", tags=["signals"])


@router.get("/scores")
def latest_scores() -> dict:
    """Top scores from the most recent run (read from the audit DB)."""
    store = get_store()
    run = store.latest_run()
    if not run:
        return {"run": None, "scores": []}
    scores = []
    for r in store.list_scores(run["id"], limit=100):
        scores.append({"ticker": r["ticker"], "composite": r["composite"],
                       "subscores": json.loads(r["subscores"] or "{}")})
    return {"run": run, "scores": scores}
