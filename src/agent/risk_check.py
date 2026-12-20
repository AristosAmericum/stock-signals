"""Intraday risk check: price-based exits between daily cycles.

Single-shot entrypoint meant for cron/launchd every ~15 minutes during market
hours. Deliberately light: NO Quiver pull, NO scoring, NO buys — just broker
positions + quotes, the price-based exit rules (stop-loss, trailing stop,
take-profit tiers, max age; see src/strategy/exits.py), and the same
guardrail/execute/audit path the daily cycle uses. Only agent-opened positions
(orders-table buys, mode-matched) are ever sold; manual holdings are invisible
to it. Crash-proof by design: no state between runs beyond the DB.

    python -m src.agent.risk_check          # honors DRY_RUN / KILL / market hours
    FORCE_RUN=1 python -m src.agent.risk_check   # skip the calendar guards
"""
from __future__ import annotations

import logging
import os

from src.agent.market_calendar import is_market_hours, is_trading_day
from src.agent.run import (apply_exit_state_updates, execute_decisions,
                           setup_logging, sync_position_states)
from src.config import load_config
from src.execution.robinhood import RobinhoodBroker
from src.risk.guardrails import Guardrails, RiskContext
from src.risk.killswitch import kill_active
from src.storage.db import Store
from src.strategy.exits import evaluate_exits, explain_exits, resolve_exit_cfg

log = logging.getLogger("agent.risk_check")


def risk_cycle(cfg, store: Store, run_id: int, broker, acct: dict,
               positions: dict, prices: dict) -> dict:
    """Testable core: sync exit state, evaluate intraday exits, vet, execute.
    scored=None -> the daily-run score-miss counters are never touched here."""
    manageable = sync_position_states(store, positions, prices, cfg.dry_run,
                                      scored=None)
    exit_cfg = resolve_exit_cfg(cfg.strategy)
    states = store.get_position_states()
    proposals = evaluate_exits(positions, states, prices, exit_cfg, scores=None,
                               manageable=manageable, intraday=True)
    # Audit-only: every manageable position this check looked at, holds
    # included — same pure evaluation, same inputs, after the fact.
    try:
        checks = explain_exits(positions, states, prices, exit_cfg, scores=None,
                               manageable=manageable, intraday=True)
        store.record_exit_checks(run_id, [c.as_row() for c in checks],
                                 intraday=True)
    except Exception:
        log.exception("exit-check recording failed (risk check unaffected)")
    log.info("Risk check: %d positions (%d manageable) -> %d exit proposals",
             len(positions), len(manageable), len(proposals))
    ctx = RiskContext(
        portfolio_value=acct["portfolio_value"],
        buying_power=acct["buying_power"],
        open_positions=len(positions),
        spent_today=store.spend_today(cfg.dry_run),
        trades_today=store.trades_today(cfg.dry_run),
        held_value={t: p["equity"] for t, p in positions.items()},
        held_tickers=set(positions),
    )
    decisions = Guardrails(cfg.risk, ctx).vet(proposals)
    summary = execute_decisions(cfg, store, run_id, broker, decisions)
    apply_exit_state_updates(store, decisions)

    # Options pass: agent-opened long puts only (manual option positions are
    # invisible), closed on loss / gain / near-expiry via the same path.
    try:
        opened = store.agent_opened_options(cfg.dry_run)
        if opened and hasattr(broker, "option_positions"):
            held = {oid: p for oid, p in (broker.option_positions() or {}).items() if oid in opened}
            if held:
                from src.strategy.exits import evaluate_option_exits
                quotes = broker.option_quotes(list(held))
                ocfg = (cfg.risk.get("options") or {}).get("exit") or {}
                oprops = evaluate_option_exits(held, quotes, ocfg)
                if oprops:
                    odec = Guardrails(cfg.risk, ctx).vet(oprops)
                    osum = execute_decisions(cfg, store, run_id, broker, odec)
                    for k, v in osum.items():
                        summary[k] = summary.get(k, 0) + v
                    log.info("Option exits: %d proposals -> %s", len(oprops), osum)
    except Exception:
        log.exception("Option exit pass failed (equity pass unaffected)")
    return summary


def main() -> int:
    cfg = load_config()
    setup_logging(cfg)
    store = Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))

    kill_file = cfg.path(cfg.execution.get("kill_file", "KILL"))
    if kill_active(kill_file):
        log.warning("KILL switch present (%s) — skipping risk check.", kill_file)
        return 0
    if not os.environ.get("FORCE_RUN") and not (is_trading_day() and is_market_hours()):
        log.info("Outside market hours / non-trading day — skipping risk check.")
        return 0

    run_id = store.start_run(cfg.dry_run)
    broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run,
                             order_cfg=cfg.execution)
    try:
        broker.login()
        acct = broker.account_summary()
        positions = broker.positions()
        try:    # audit-only: the account as this risk check saw it
            store.snapshot_account(run_id, "risk_check", acct, positions, cfg.dry_run)
        except Exception:
            log.exception("account snapshot failed (risk check unaffected)")
        prices = broker.latest_prices(sorted(positions)) if positions else {}
        summary = risk_cycle(cfg, store, run_id, broker, acct, positions, prices)
        store.finish_run(run_id, "ok", {"risk_check": True, **summary})
        log.info("Risk check complete: %s", summary)
        return 0
    except Exception as e:
        log.exception("Risk check aborted")
        store.finish_run(run_id, "error", {"risk_check": True, "error": str(e)})
        return 1
    finally:
        broker.close()


if __name__ == "__main__":
    raise SystemExit(main())
