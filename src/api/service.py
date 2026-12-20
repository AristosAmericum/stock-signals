"""Orchestration the routers call into.

The conductor daemon runs the trading cycle autonomously (user decision
2026-09-06), so the old human-in-the-loop sequencing (propose -> approve ->
execute) and the what-if tuner are gone. What remains is the safety gate the
routers share and the one operator action left in the UI: an emergency SELL of
a position. It still flows through run.execute_decision, so dry-run gating and
audit recording are identical to the autonomous path.
"""
from __future__ import annotations

from src.agent.run import execute_decision
from src.config import Config
from src.risk.guardrails import Guardrails, RiskContext
from src.strategy.decide import TradeProposal

from .state import STATE

_EMPTY_SUMMARY = {"approved": 0, "rejected": 0, "executed": 0, "errors": 0, "spend": 0.0}


# ---------------------------------------------------------------- safety gate
def ensure_live_allowed(cfg: Config, confirm: bool) -> None:
    """Second gate on top of the broker's dry_run. In dry-run the broker stubs
    every write, so this is a no-op. When the PROCESS is live (DRY_RUN=false) a
    real order additionally requires the session to be armed AND an explicit
    per-request confirm. The server never flips DRY_RUN itself."""
    if cfg.dry_run:
        return
    if not STATE.armed:
        raise PermissionError("live mode is not armed (ARM LIVE is off)")
    if not confirm:
        raise PermissionError("live order requires explicit confirm=true")


# ---------------------------------------------------------------- helpers
def _risk_ctx(cfg: Config, store, acct: dict, positions: dict,
              pending_orders: dict | None = None) -> RiskContext:
    return RiskContext(
        portfolio_value=acct["portfolio_value"],
        buying_power=acct["buying_power"],
        open_positions=len(positions),
        spent_today=store.spend_today(cfg.dry_run),
        trades_today=store.trades_today(cfg.dry_run),
        held_value={t: p["equity"] for t, p in positions.items()},
        held_tickers=set(positions),
        pending_orders=pending_orders or {},
    )


MANUAL_BUY_DISABLED = "manual buys are disabled; the conductor trades autonomously"


def manual_order(cfg: Config, store, broker, ticker: str, side: str,
                 quantity: float | None = None, confirm: bool = False) -> dict:
    """The emergency exit: an operator-initiated SELL of one position.

    Buys are refused BEFORE the broker is touched — the conductor is the only
    thing that opens positions now. Sells are still vetted by guardrails (which
    never block a sell) and still dry-run + ARM-LIVE gated."""
    side = side.lower()
    if side == "buy":
        raise ValueError(MANUAL_BUY_DISABLED)
    if side != "sell":
        raise ValueError("side must be 'sell'")
    ensure_live_allowed(cfg, confirm)
    tkr = ticker.upper()

    broker.reset_cycle_cache()
    broker.login()
    acct = broker.account_summary()
    positions = broker.positions()
    price = broker.latest_prices([tkr]).get(tkr)

    held = positions.get(tkr, {})
    qty = float(quantity) if quantity else float(held.get("quantity", 0) or 0)
    p = TradeProposal(ticker=tkr, side="sell", composite=0.0, quantity=qty,
                      est_price=price or held.get("price"), reason="manual order")

    run_id = store.start_run(cfg.dry_run)
    d = Guardrails(cfg.risk, _risk_ctx(cfg, store, acct, positions)).vet([p])[0]
    pid = store.record_proposal(run_id, p.ticker, p.side, 0.0, p.target_usd,
                                p.quantity, p.est_price, d.reason,
                                "approved" if d.approved else "rejected")
    summary = dict(_EMPTY_SUMMARY)
    oid = execute_decision(cfg, store, run_id, broker, d, summary)
    store.update_proposal(pid, status="executed" if d.approved else "rejected",
                          order_id=oid)
    store.finish_run(run_id, "manual", summary)
    return {"run_id": run_id, "proposal_id": pid, "order_id": oid,
            "approved": d.approved, "reason": d.reason, "summary": summary}
