"""Conductor visibility (read-only): the planned timeline for a day (same
planner the daemon uses, over the real duration history and due-set),
recent job executions, and whether the KILL file is present."""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException

from ..deps import get_config, get_store

router = APIRouter(prefix="/api/conductor", tags=["conductor"])


def due_jobs_for(cfg, day: date) -> list[str]:
    """autopull's due-set for `day` (module-level so tests can stub it)."""
    from src.dataset import autopull
    from src.dataset.base import paths
    from src.storage.dataset_db import DatasetStore
    try:
        ds = DatasetStore(paths(cfg)["db"])
        due = autopull.due_jobs(autopull.cadences(cfg), ds.last_ingest_dates(autopull.RAN_STATUSES), day)
        names, _ = autopull.resolve_prices(due)
        return names
    except Exception:
        return []


@router.get("/plan")
def plan(date_: str | None = None, date: str | None = None) -> dict:  # noqa: A002 (query name)
    from src.conductor.schedule import plan_day
    from src.risk.killswitch import kill_active
    cfg = get_config()
    store = get_store()
    ccfg = cfg.section("conductor") or {}
    rcfg = cfg.section("research") or {}
    tz = ZoneInfo(str(ccfg.get("local_tz", "America/Los_Angeles")))
    raw = date or date_
    try:
        day = date_cls.fromisoformat(raw) if raw else datetime.now(timezone.utc).astimezone(tz).date()
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD")
    durations = store.job_durations()
    tl = plan_day(day, durations, due_jobs_for(cfg, day), ccfg, rcfg)
    return {
        "day": tl.day.isoformat(), "kind": tl.kind, "t_minutes": round(tl.t_seconds / 60, 1),
        "premarket_start": tl.premarket_start.isoformat() if tl.premarket_start else None,
        "slots": [{"at": s.at.isoformat(), "at_local": s.at.astimezone(tz).strftime("%H:%M"),
                   "job": s.job, "args": s.args} for s in tl.slots],
        "durations": durations,
        "recent_jobs": store.recent_job_runs(limit=25),
        "kill": kill_active(cfg.path(cfg.execution.get("kill_file", "KILL"))),
        "local_tz": str(tz),
    }


date_cls = date
