"""Fill sync: mirror the broker's order state into the audit `orders` rows.

Why: an order lands as `submitted` and never moves, so the audit trail has no
fill price or quantity and realized P&L is unknowable (spec section 7,
docs/superpowers/specs/2026-09-08-account-state-and-dissect-dashboard-design.md).

This module is AUDIT-ONLY. It calls exactly two broker READS
(`orders_by_id` / `option_orders_by_id`) and writes only through
`Store.update_order_fill`. It never places, cancels, edits or re-submits an
order, and it never raises: a sync failure must not touch a trading cycle.
"""
from __future__ import annotations

import logging

log = logging.getLogger("agent.fills")

# Broker states that mean the order completed and the fill fields are real.
FILLED_STATES = frozenset({"filled"})

# Broker states that mean the order is dead. With a zero executed size nothing
# was bought/sold, so the row flips to `cancelled`, which correctly drops it
# from the agent-owned queries (status IN ('submitted','filled')) and from
# spend-today; a non-zero executed size is a PARTIAL FILL and stays owned
# (see _apply).
CANCELLED_STATES = frozenset({"cancelled", "canceled", "rejected", "failed",
                              "expired", "voided"})


def sync_fills(store, broker, *, dry_run: bool) -> dict:
    """Update live 'submitted' orders from the broker's order state.

    Read-only at the broker. Returns
    {"checked": n, "filled": n, "cancelled": n, "pending": n}. Never raises
    (logs and returns what it managed). No-op when dry_run — dry-run rows have
    no broker order behind them.
    """
    counts = {"checked": 0, "filled": 0, "cancelled": 0, "pending": 0}
    if dry_run:
        return counts
    try:
        rows = store.unsynced_orders(dry_run=False)
    except Exception:
        log.exception("unsynced_orders failed (cycle unaffected)")
        return counts
    if not rows:
        return counts
    counts["checked"] = len(rows)

    equity = [r for r in rows if str(r.get("instrument") or "equity") != "put"]
    options = [r for r in rows if str(r.get("instrument") or "") == "put"]
    states: dict[str, dict] = {}
    for batch, read in ((equity, getattr(broker, "orders_by_id", None)),
                        (options, getattr(broker, "option_orders_by_id", None))):
        if not batch or read is None:
            continue
        try:
            states.update(read([str(r["rh_order_id"]) for r in batch]) or {})
        except Exception:
            log.exception("broker order read failed (cycle unaffected)")

    for row in rows:
        info = states.get(str(row.get("rh_order_id")))
        if not info:  # the broker doesn't know this id — leave the row alone
            continue
        try:
            counts[_apply(store, row, info)] += 1
        except Exception:
            log.exception("fill sync failed for order %s (cycle unaffected)",
                          row.get("id"))
    log.info("fill sync: %s", counts)
    return counts


def _num(v) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _apply(store, row: dict, info: dict) -> str:
    """Write one broker state onto one audit row; returns the counter to bump."""
    raw = info.get("state")
    state = str(raw or "").lower()
    # STRICTLY the executed size (`orders_by_id` never falls back to the ordered
    # size here): None means the broker didn't say, which is not zero.
    filled_qty = _num(info.get("filled_quantity"))
    if state in FILLED_STATES:
        store.update_order_fill(
            int(row["id"]), status="filled",
            fill_price=info.get("average_price"),
            fill_qty=filled_qty if filled_qty is not None else info.get("quantity"),
            filled_at=info.get("updated_at"), broker_state=raw)
        return "filled"
    if state in CANCELLED_STATES:
        if filled_qty is not None and filled_qty > 0:
            # Partially filled, THEN cancelled: those shares are a real live
            # position. Flipping the row to `cancelled` would drop it out of
            # agent_opened_tickers (no stop, no trail, no max-age exit — the
            # 2026-09-08 orphan bug) and refund its est_cost against the daily
            # spend cap. Record it as the fill it is; `broker_state` keeps the
            # raw cancellation.
            store.update_order_fill(
                int(row["id"]), status="filled",
                fill_price=info.get("average_price"), fill_qty=filled_qty,
                filled_at=info.get("updated_at"), broker_state=raw)
            return "filled"
        if filled_qty is None:
            # Unknown executed size: fail safe. Keep the claim (`submitted`, so
            # the next sync re-checks it) rather than possibly orphaning shares.
            return _keep(store, row, raw)
        # Nothing traded: the fill fields stay NULL so no P&L is inferred.
        store.update_order_fill(
            int(row["id"]), status="cancelled", fill_price=None, fill_qty=None,
            filled_at=None, broker_state=raw)
        return "cancelled"
    # Still working (queued/unconfirmed/partially_filled/...): keep `submitted`
    # so the position stays agent-owned, but record what the broker said.
    return _keep(store, row, raw)


def _keep(store, row: dict, raw) -> str:
    """Leave the row's status and fill fields alone; only note what the broker
    said. Used while an order is still working, and as the fail-safe when a
    cancellation doesn't say how much executed."""
    store.update_order_fill(
        int(row["id"]), status=str(row.get("status") or "submitted"),
        fill_price=row.get("fill_price"), fill_qty=row.get("fill_qty"),
        filled_at=row.get("filled_at"), broker_state=raw)
    return "pending"
