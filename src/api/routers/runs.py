"""Audit reads: runs, scores, and orders (the agent's own trade history)."""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from ..deps import get_store

router = APIRouter(prefix="/api", tags=["runs"])


@router.get("/runs")
def runs(limit: int = 50) -> dict:
    out = []
    for r in get_store().list_runs(limit):
        r = dict(r)
        if r.get("summary"):
            try:
                r["summary"] = json.loads(r["summary"])
            except Exception:
                pass
        out.append(r)
    return {"runs": out}


@router.get("/runs/{run_id}")
def run_detail(run_id: int) -> dict:
    store = get_store()
    run = store.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    if run.get("summary"):
        try:
            run["summary"] = json.loads(run["summary"])
        except Exception:
            pass
    scores = [{"ticker": s["ticker"], "composite": s["composite"],
               "subscores": json.loads(s["subscores"] or "{}")}
              for s in store.list_scores(run_id, limit=100)]
    return {"run": run, "scores": scores,
            "proposals": store.list_proposals(run_id),
            "orders": store.list_orders(run_id)}


@router.get("/orders")
def orders(ticker: str | None = None, limit: int = 200) -> dict:
    """Agent's executed/rejected orders — used as chart markers (filter by ticker)."""
    return {"orders": get_store().list_orders(ticker=ticker, limit=limit)}
