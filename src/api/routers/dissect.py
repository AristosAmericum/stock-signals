"""Decision dissection (read-only): the trial-month ledger, per-decision
evidence, P&L attribution by source, and the operator's verdicts.

Every number comes from `src.analytics.decisions`, which reads the audit DB and
the knowledge base with `mode=ro`. The only write in this router is an
annotation — the operator's own note on a decision that already happened.
"""
from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from src.analytics import decisions as dec

from ..deps import get_config, get_store, reference_db_path

router = APIRouter(prefix="/api/dissect", tags=["dissect"])

MAX_LIMIT = 500
VERDICTS = ("sound", "lucky", "wrong")


def _tz() -> ZoneInfo:
    """The conductor's trading-day zone: a decision's `day` (and the from/to
    filter) is that local day, not UTC's."""
    try:
        ccfg = get_config().section("conductor") or {}
        return ZoneInfo(str(ccfg.get("local_tz", "America/Los_Angeles")))
    except Exception:    # stubbed config in tests, or an unknown zone name
        return dec.DEFAULT_TZ


def _csv(value: str | None) -> list[str] | None:
    """"buy,sell" -> ["buy", "sell"]; empty/blank -> None (= no filter)."""
    if not value:
        return None
    parts = [p.strip() for p in value.split(",") if p.strip()]
    return parts or None


@router.get("/ledger")
def ledger(kinds: str | None = None, sources: str | None = None,
           ticker: str | None = None,
           day_from: str | None = Query(None, alias="from"),
           to: str | None = None, annotated: bool | None = None,
           limit: int = 100, offset: int = 0) -> dict:
    """One page of the decision ledger, newest first.

    No `dry_run` filter: studies and conductor failures carry no mode of their
    own and would drop out of the union if one were applied."""
    day_from = day_from or dec.TRIAL_START
    rows, total = dec.ledger(
        get_store(), reference_db_path(),
        kinds=_csv(kinds), sources=_csv(sources), ticker=ticker or None,
        day_from=day_from, day_to=to or None, annotated=annotated,
        limit=max(1, min(int(limit), MAX_LIMIT)), offset=max(0, int(offset)),
        tz=_tz())
    return {"rows": rows, "total": total, "from": day_from, "to": to or None}


@router.get("/decision/{key}")
def decision(key: str) -> dict:
    """Everything behind one ledger row: the evidence the agent had, the
    account state it decided under, and what the price did next."""
    try:
        return dec.decision_detail(get_store(), reference_db_path(), key, tz=_tz())
    except KeyError:
        raise HTTPException(404, f"unknown decision key: {key}")


@router.get("/attribution")
def attribution(day_from: str | None = Query(None, alias="from"),
                to: str | None = None) -> dict:
    return dec.attribution(get_store(), reference_db_path(),
                           day_from=day_from or None, day_to=to or None, tz=_tz())


class AnnotateRequest(BaseModel):
    ref_kind: str
    ref_id: int
    verdict: str | None = None
    text: str = ""


@router.post("/annotate")
def annotate(req: AnnotateRequest) -> dict:
    """The operator's call on one decision. `verdict` separates a good process
    from a good outcome (sound / lucky / wrong); a note alone is fine too."""
    if req.verdict is not None and req.verdict not in VERDICTS:
        raise HTTPException(400, f"verdict must be one of {', '.join(VERDICTS)}")
    aid = get_store().add_annotation(req.text, ref_kind=req.ref_kind,
                                     ref_id=req.ref_id, verdict=req.verdict)
    return {"id": aid}


@router.get("/annotations")
def annotations(ref_kind: str | None = None, ref_id: int | None = None) -> dict:
    return {"annotations": get_store().list_annotations(ref_kind=ref_kind or None,
                                                        ref_id=ref_id)}
