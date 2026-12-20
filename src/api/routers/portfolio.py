"""Live account + positions reads (via the broker)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..deps import get_broker

router = APIRouter(prefix="/api", tags=["portfolio"])


@router.get("/account")
def account() -> dict:
    try:
        b = get_broker()
        b.reset_cycle_cache()
        return b.account_summary()
    except Exception as e:
        raise HTTPException(502, f"account read failed: {type(e).__name__}: {e}")


@router.get("/positions")
def positions() -> dict:
    try:
        b = get_broker()
        b.reset_cycle_cache()
        pos = b.positions()
    except Exception as e:
        raise HTTPException(502, f"positions read failed: {type(e).__name__}: {e}")
    return {"positions": [{"ticker": t, **v} for t, v in pos.items()]}


@router.get("/orders/open")
def open_orders() -> dict:
    """Live Robinhood order queue (read-only). Flattened to a list with the
    ticker inlined, sorted newest-first by created_at."""
    try:
        b = get_broker()
        b.reset_cycle_cache()
        orders = b.open_orders()
    except Exception as e:
        raise HTTPException(502, f"open orders read failed: {type(e).__name__}: {e}")
    rows = [{"ticker": t, **v} for t, v in orders.items()]
    rows.sort(key=lambda r: (r.get("created_at") or ""), reverse=True)
    return {"orders": rows}
