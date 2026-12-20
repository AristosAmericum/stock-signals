"""Watcher events stream (read-only): what the RSS/GDELT/Bluesky watchers and
loader completions landed in agent.sqlite `events`, with triage levels."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException

from ..deps import get_config, get_store

router = APIRouter(prefix="/api", tags=["events"])

MAX_LIMIT = 500


@router.get("/events")
def list_events(limit: int = 100, level_min: int = 1, status: str | None = None,
                since: str | None = None) -> dict:
    limit = max(1, min(int(limit), MAX_LIMIT))
    level_min = max(1, min(int(level_min), 5))
    return {"events": get_store().list_events(limit=limit, level_min=level_min,
                                              status=status or None, since=since or None)}


@router.get("/events/summary")
def summary() -> dict:
    store = get_store()
    now = datetime.now(timezone.utc)
    with store._conn() as c:
        by_level = {str(r[0]): int(r[1]) for r in
                    c.execute("SELECT level, COUNT(*) FROM events GROUP BY level ORDER BY level")}
        total = int(c.execute("SELECT COUNT(*) FROM events").fetchone()[0])
        latest = c.execute("SELECT MAX(seen_at) FROM events").fetchone()[0]
        last_24h = int(c.execute("SELECT COUNT(*) FROM events WHERE seen_at >= ?",
                                 ((now - timedelta(hours=24)).isoformat(),)).fetchone()[0])
        by_status = {str(r[0]): int(r[1]) for r in
                     c.execute("SELECT status, COUNT(*) FROM events GROUP BY status")}
    return {"by_level": by_level, "by_status": by_status, "total": total,
            "last_24h": last_24h, "latest_seen_at": latest}


# --------------------------------------------------------------------------- #
# action studies + research spend
# --------------------------------------------------------------------------- #
def _study_out(store, row: dict, with_memo: bool, with_event: bool) -> dict:
    out = dict(row)
    if not with_memo:
        out.pop("memo", None)
    out["positions"] = store.list_study_positions(study_id=row["id"])
    if with_event and row.get("event_id"):
        evs = [e for e in store.list_events(limit=1000, level_min=1) if e["id"] == row["event_id"]]
        out["event"] = evs[0] if evs else None
    return out


@router.get("/studies")
def list_studies(limit: int = 50, status: str | None = None) -> dict:
    store = get_store()
    limit = max(1, min(int(limit), 200))
    rows = store.list_studies(limit=limit, status=status or None)
    return {"studies": [_study_out(store, r, with_memo=False, with_event=False) for r in rows]}


@router.get("/studies/{study_id}")
def get_study(study_id: int) -> dict:
    store = get_store()
    row = store.get_study(int(study_id))
    if not row:
        raise HTTPException(404, "study not found")
    return _study_out(store, row, with_memo=True, with_event=True)


@router.get("/research/spend")
def research_spend() -> dict:
    from src.research.budget import Budget
    store = get_store()
    rcfg = get_config().section("research") or {}
    budget = Budget(store, rcfg)
    now = datetime.now(timezone.utc)
    today = now.astimezone(budget.tz).date().isoformat()
    with store._conn() as c:
        by_level = {str(r[0]): round(float(r[1]), 6) for r in c.execute(
            "SELECT level, SUM(usd) FROM llm_spend WHERE day=? GROUP BY level ORDER BY level", (today,))}
        by_day = [{"day": r[0], "usd": round(float(r[1]), 4)} for r in c.execute(
            "SELECT day, SUM(usd) FROM llm_spend GROUP BY day ORDER BY day DESC LIMIT 14")]
        studies = {str(r[0]): int(r[1]) for r in c.execute(
            "SELECT status, COUNT(*) FROM action_studies GROUP BY status")}
    return {"today_usd": round(store.llm_spend_between(today, today), 6),
            "remaining_usd": round(budget.remaining(now), 6),
            "daily_cap_usd": budget.daily, "weekend_pool_usd": budget.weekend_pool,
            "by_level": by_level, "by_day": by_day, "studies": studies}


@router.get("/research/eval")
def research_eval() -> dict:
    """Per-family / per-level forward statistics of the paper twins + gates."""
    from src.research import study_eval
    store = get_store()
    rcfg = get_config().section("research") or {}
    stats = study_eval.evaluate(store)
    return {**stats, "gates": store.family_gates(), "overrides": rcfg.get("families") or {},
            "gate_min_n": int(rcfg.get("gate_min_n", 20))}
