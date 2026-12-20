"""Backfill the decision-dissection tables for the days before the
instrumentation landed (spec section 11,
docs/superpowers/specs/2026-09-08-account-state-and-dissect-dashboard-design.md).

Three idempotent, AUDIT-ONLY steps — re-running adds nothing:

  1. `sync_fills` over live `submitted` orders (broker READ; skipped with
     --no-broker).
  2. one `account_snapshots` row (kind='backfill') from a live read, only when
     the table is still empty — otherwise the real cycle snapshots are better
     evidence (skipped with --no-broker).
  3. `skips` rows for every run since --since that has `scores` and no `skips`,
     reconstructed with the pure `explain_skips` over the persisted scores.

This script NEVER places, cancels or changes an order: the only broker calls
are login / account_summary / positions and the order reads inside sync_fills.

    .venv/bin/python scripts/backfill_dissect.py [--since 2026-09-08] [--no-broker]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from src.config import load_config
from src.execution.fills import sync_fills
from src.execution.robinhood import RobinhoodBroker
from src.storage.db import Store
from src.strategy.decide import explain_skips

log = logging.getLogger("backfill")

# First autonomous live day — the trial window the dissect tool covers.
TRIAL_START = "2026-09-08"
SCORES_LIMIT = 50          # the cycle persists (and explains) the top 50


def _scores_frame(rows: list[dict]) -> pd.DataFrame:
    """Persisted `scores` rows (already composite-DESC) -> the frame shape
    `explain_skips` expects: index = ticker, one `composite` column."""
    return pd.DataFrame({"composite": [float(r["composite"]) for r in rows]},
                        index=[r["ticker"] for r in rows])


def _held_at(store: Store, run: dict) -> dict:
    """Positions from the newest account snapshot taken at/before the run.

    Day-1 runs predate the snapshot hook and get {} — an unknowable holding is
    better left out than guessed, since `already_held` outranks every other
    skip reason."""
    snaps = [s for s in store.list_account_snapshots(dry_run=bool(run["dry_run"]))
             if s["ts"] <= (run["started_at"] or "")]
    return snaps[-1]["positions"] if snaps else {}


def _proposed(store: Store, run_id: int) -> set[str]:
    """Tickers the run DID propose to buy. A guardrail reject is a proposal,
    not a skip, so every order row counts regardless of status; study-driven
    buys arrive through `proposals`."""
    out = {o["ticker"] for o in store.list_orders(run_id=run_id, limit=1000)
           if o["side"] == "buy"}
    out |= {p["ticker"] for p in store.list_proposals(run_id=run_id)
            if p["side"] == "buy"}
    return out


def backfill_skips(store: Store, strategy_cfg: dict, since: str) -> dict:
    """Reconstruct `skips` for runs that have scores and none.

    Idempotent by construction: a run leaves `runs_without_skips` the moment it
    has a skip row. Returns {"runs": n, "rows": n}."""
    counts = {"runs": 0, "rows": 0}
    for run_id in store.runs_without_skips(since):
        run = store.get_run(run_id) or {}
        rows = store.list_scores(run_id, limit=SCORES_LIMIT)
        if not rows:
            continue
        scores = _scores_frame(rows)
        day = (run.get("started_at") or "")[:10]
        prices = {t: store.price_on(t, day) for t in scores.index}
        prices = {t: p for t, p in prices.items() if p}
        skips = explain_skips(scores, _held_at(store, run), prices, strategy_cfg,
                              _proposed(store, run_id), limit=SCORES_LIMIT)
        n = store.record_skips(run_id, skips, backfilled=True)
        log.info("run %s: %d skip rows (day %s, %d prices)", run_id, n, day, len(prices))
        counts["runs"] += 1
        counts["rows"] += n
    return counts


def backfill_snapshot(store: Store, broker, dry_run: bool) -> int:
    """One `account_snapshots` row from a live read, only if the table is empty
    (the curve needs a starting point). Returns rows written (0 or 1)."""
    if store.latest_account_snapshot() is not None:
        return 0
    store.snapshot_account(None, "backfill", broker.account_summary(),
                           broker.positions(), dry_run)
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Backfill the dissection tables (fills, one account "
                    "snapshot, skips). Read-only at the broker; idempotent.")
    ap.add_argument("--since", default=TRIAL_START, metavar="YYYY-MM-DD",
                    help=f"earliest run day to reconstruct (default {TRIAL_START})")
    ap.add_argument("--no-broker", action="store_true",
                    help="skip steps 1-2 (fill sync + snapshot); no Robinhood login")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cfg = load_config()
    store = Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))

    fills = {"checked": 0, "filled": 0, "cancelled": 0, "pending": 0}
    snapped = 0
    if not args.no_broker:
        # Broker trouble must not cost us the skips step, which needs no broker.
        try:
            broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run,
                                     order_cfg=cfg.execution)
            broker.login()
            fills = sync_fills(store, broker, dry_run=cfg.dry_run)
            snapped = backfill_snapshot(store, broker, cfg.dry_run)
        except Exception:
            log.exception("broker steps failed — continuing with skips only")

    skips = backfill_skips(store, cfg.strategy, args.since)

    print(f"db:       {store.db_path}")
    print("fills:    checked={checked} filled={filled} cancelled={cancelled} "
          "pending={pending}".format(**fills))
    print(f"snapshot: {snapped} row (kind=backfill)")
    print(f"skips:    {skips['runs']} runs, {skips['rows']} rows "
          f"(backfilled=1, since {args.since})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
