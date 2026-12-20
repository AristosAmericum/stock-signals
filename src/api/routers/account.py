"""Account state (read-only): what the account holds, what it is worth, and
what the machine did with it this month.

The conductor trades autonomously, so this router only ever READS — a live
broker read when the token works, the stored `account_snapshots` trail when it
does not. Nothing here places, cancels or amends an order.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from src.analytics import decisions as dec

from ..deps import (effective_dry_run, get_broker, get_config, get_store,
                    reference_db_path)

log = logging.getLogger("agent.api.account")

router = APIRouter(prefix="/api/account", tags=["account"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dry_run() -> bool:
    """The mode of the ROWS this router filters on. Pulled from the data when
    the audit DB is an override copy (the laptop serving the mini's live DB),
    otherwise this box's config — see deps.effective_dry_run."""
    return effective_dry_run(get_config(), get_store())


def _live_state() -> tuple[dict, dict]:
    """(account, positions) straight from the broker. Raises on any failure —
    the caller decides whether to degrade to the snapshot trail."""
    b = get_broker()
    b.reset_cycle_cache()
    return b.account_summary(), b.positions()


def _num(v) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _exposure(positions: dict) -> float:
    return sum(_num(p.get("equity")) or 0.0 for p in (positions or {}).values())


def _unrealized(positions: dict) -> float:
    """Mark-to-market on the holdings themselves — independent of the audit
    trail, so it is right even for positions the agent did not open."""
    total = 0.0
    for p in (positions or {}).values():
        price, avg, qty = _num(p.get("price")), _num(p.get("average_buy_price")), _num(p.get("quantity"))
        if price is not None and avg is not None and qty is not None:
            total += (price - avg) * qty
    return total


def _month_base(store, dry_run: bool) -> float | None:
    """Portfolio value at the first snapshot of the trial — the month's base."""
    rows = store.list_account_snapshots(since=dec.TRIAL_START, dry_run=dry_run, limit=1)
    return _num(rows[0]["portfolio_value"]) if rows else None


def _spy_month_pct(store) -> float | None:
    """SPY over the same window, from the daily `price_snapshots` the pipeline
    already writes (no quote call — this endpoint must work with no token)."""
    with store._conn() as c:
        rows = c.execute(
            "SELECT close FROM price_snapshots WHERE ticker='SPY' AND date >= ? "
            "ORDER BY date", (dec.TRIAL_START,)).fetchall()
    if len(rows) < 2:
        return None
    first, last = float(rows[0]["close"]), float(rows[-1]["close"])
    return (last / first - 1.0) if first else None


def _realized_this_month(store, dry_run: bool) -> float:
    """Sum of the FIFO round trips CLOSED since the trial started."""
    return sum(t["realized_usd"] or 0.0 for t in dec.round_trips(store, dry_run)
               if (t.get("exit_ts") or "")[:10] >= dec.TRIAL_START)


@router.get("/summary")
def summary() -> dict:
    """The statement header: equity, exposure, month P&L vs SPY, guardrail room.

    A broker failure is not an error here — the last stored snapshot is a
    perfectly good answer, flagged as `source="snapshot"` so the UI can say so."""
    cfg = get_config()
    store = get_store()
    dry = _dry_run()
    try:
        acct, positions = _live_state()
        source, as_of = "live", _now_iso()
    except Exception:
        log.warning("account summary: live read failed, falling back to snapshot",
                    exc_info=True)
        snap = store.latest_account_snapshot(dry)
        if snap is None:
            raise HTTPException(502, "no live account read and no stored snapshot")
        acct = {"portfolio_value": snap["portfolio_value"],
                "buying_power": snap["buying_power"]}
        positions = snap.get("positions") or {}
        source, as_of = "snapshot", snap["ts"]

    pv = _num(acct.get("portfolio_value")) or 0.0
    base = _month_base(store, dry)
    risk = cfg.risk or {}
    return {
        "as_of": as_of,
        "source": source,
        "dry_run": bool(dry),
        "portfolio_value": pv,
        "buying_power": _num(acct.get("buying_power")) or 0.0,
        "exposure_usd": _exposure(positions),
        "n_positions": len(positions or {}),
        "month_pnl_usd": None if base is None else pv - base,
        "month_pnl_pct": None if not base else pv / base - 1.0,
        "spy_month_pct": _spy_month_pct(store),
        "realized_usd": _realized_this_month(store, dry),
        "unrealized_usd": _unrealized(positions),
        "guardrails": {
            "trades_today": store.trades_today(dry),
            "max_trades": risk.get("max_trades_per_day"),
            "spent_today": store.spend_today(dry),
            "max_daily_spend": risk.get("max_daily_spend_usd"),
            "open_positions": len(positions or {}),
            "max_open_positions": risk.get("max_open_positions"),
        },
    }


@router.get("/curve")
def curve(since: str | None = None) -> dict:
    """Equity points, SPY closes and trade markers since `since` (default: the
    trial start). SPY is not rebased here — the client shares an origin."""
    return dec.account_curve(get_store(), since or None, _dry_run())


@router.get("/positions")
def positions() -> dict:
    """Holdings joined with the exit engine's view of each one (HWM, distance
    to stop/trail/TP, age). Manual holdings list with `agent_opened=false` and
    empty lifecycle fields — the exit engine never touches them."""
    store = get_store()
    dry = _dry_run()
    try:
        _, pos = _live_state()
    except Exception:
        # same degradation as /summary: the snapshot trail keeps the view usable
        # from a laptop with no Robinhood token (see the dev workflow in the spec)
        log.warning("account positions: live read failed, using snapshot",
                    exc_info=True)
        pos = (store.latest_account_snapshot(dry) or {}).get("positions") or {}
    return {"positions": dec.positions_lifecycle(store, reference_db_path(), pos, dry)}
