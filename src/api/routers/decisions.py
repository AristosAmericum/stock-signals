"""What the agent proposed, and the one operator action left: an emergency sell.

The conductor runs the cycle autonomously (user decision 2026-09-06), so the
approve/reject/edit queue, the propose/execute buttons and the free-form
journal are gone. `GET /proposals` stays as a read of what the last cycle
decided; the journal now lives per-decision under `/api/dissect`.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import service
from ..deps import get_broker, get_config, get_store

router = APIRouter(prefix="/api", tags=["decisions"])


# ---- proposals (read-only) ----
@router.get("/proposals")
def list_proposals(run_id: int | None = None, status: str | None = None) -> dict:
    store = get_store()
    if run_id is None:
        run = store.latest_run()
        run_id = run["id"] if run else None
    proposals = store.list_proposals(run_id, status) if run_id else []
    return {"run_id": run_id, "proposals": proposals}


# ---- emergency sell ----
class ManualOrderRequest(BaseModel):
    """`side` must be 'sell'. There is deliberately no `usd` field: nothing in
    the UI may open a position."""
    ticker: str
    side: str
    quantity: float | None = None
    confirm: bool = False


@router.post("/orders/manual")
def manual_order(req: ManualOrderRequest) -> dict:
    try:
        return service.manual_order(get_config(), get_store(), get_broker(),
                                    req.ticker, req.side, req.quantity, req.confirm)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"manual order failed: {type(e).__name__}: {e}")
