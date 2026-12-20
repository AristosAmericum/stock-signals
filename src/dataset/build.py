"""Orchestrator + CLI for building the reference dataset.

    python -m src.dataset.build --source members            # one loader -> staging
    python -m src.dataset.build --source prices --shard 0/100  # one shard of a big loader
    python -m src.dataset.build --source all                 # every loader, then merge
    python -m src.dataset.build --source merge               # staging -> reference.sqlite
    python -m src.dataset.build --source members --limit 50 --merge

Each loader only WRITES staging parquet; this orchestrator is what records the
per-source ingest_log row (the one allowed concurrent DB write — tiny, append-
only, WAL-safe) and runs the serial merge. In the parallel "team of instances"
model, each instance runs one `--source`; a final instance runs `--source merge`.
"""
from __future__ import annotations

import argparse
import logging
import sys

from src.config import load_config
from src.dataset import (
    associates,
    bluesky,
    bluesky_resolve,
    cbp_uflpa,
    census_imports,
    contacts,
    contracts,
    cosponsors,
    donors,
    fda_drug_shortages,
    fec_donations,
    fred_series,
    insider_form345,
    lobbying,
    member_detail,
    members,
    merge,
    oge_disclosures,
    openfda_enforcement,
    prices,
    sec_person_filings,
    sentiment,
    trades,
    trump,
    universe,
)
from src.dataset.base import acquire_lock, paths
from src.storage.dataset_db import DatasetStore

log = logging.getLogger("agent.dataset.build")

# Loader registry. Order in ALL_ORDER respects data dependencies: members +
# universe first (others reference their tickers/bioguides), sentiment last
# (it reads the staged securities sectors).
LOADERS = {
    "members": members.load,
    "universe": universe.load,
    "trades": trades.load,
    "donors": donors.load,
    "fec_donations": fec_donations.load,
    "trump": trump.load,
    # Trump-family filing trackers: OGE 278/278-T event tripwire + EDGAR
    # reporting-owner polling (Don Jr. / Eric). Independent of other loaders.
    "oge_disclosures": oge_disclosures.load,
    "sec_person_filings": sec_person_filings.load,
    "member_detail": member_detail.load,
    "associates": associates.load,
    "contracts": contracts.load,
    "lobbying": lobbying.load,
    # Interaction-graph loaders: cosponsors/bluesky derive the top-20 from a Quiver
    # pull; contacts is network-free and reads the staged trades/donors/lobbying, so
    # it MUST follow them in ALL_ORDER.
    "cosponsors": cosponsors.load,
    "bluesky_resolve": bluesky_resolve.load,
    "bluesky": bluesky.load,
    "contacts": contacts.load,
    "prices": prices.load,
    "sentiment": sentiment.load,
    # Supply-chain leading-indicator loaders (Round 2). Independent of the congress
    # anchor; stage commodity_series / import_flow / security_sentiment. Hypothesis
    # UNVALIDATED (no forward study yet) — gathered, not yet scored.
    "fred_series": fred_series.load,
    "census_imports": census_imports.load,
    "openfda_enforcement": openfda_enforcement.load,
    "fda_drug_shortages": fda_drug_shortages.load,
    "cbp_uflpa": cbp_uflpa.load,
    # T4 insider-trading study (docs/superpowers/specs/2026-07-09-strategy-catalog-
    # and-insider-study-design.md §4): SEC Form 3/4/5 open-market purchases/sales.
    # Independent of the congress anchor and the supply-chain loaders above.
    "insider_form345": insider_form345.load,
}
ALL_ORDER = list(LOADERS)


def _setup_logging(cfg) -> None:
    level = getattr(logging, str(cfg.logging_cfg.get("level", "INFO")).upper(), logging.INFO)
    logging.basicConfig(level=level, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def run_loader(name: str, cfg, store: DatasetStore, *, limit=None, shard=None):
    """Run one loader, record its ingest_log row, print a one-line summary."""
    log.info("loader %s starting (limit=%s shard=%s)", name, limit, shard)
    res = LOADERS[name](cfg, limit=limit, shard=shard)
    store.log_ingest(res.source, res.status, res.http_status, res.rows, res.notes)
    print(f"[{name}] status={res.status} rows={res.rows} tables={res.tables}"
          + (f" notes={res.notes}" if res.notes else ""))
    return res


def run_merge(cfg, store: DatasetStore):
    summary = merge.run(cfg, store)
    total = sum(summary.values())
    store.log_ingest("merge", "ok", None, total, str(summary))
    print(f"[merge] upserted {total} rows: {summary}")
    print(f"[counts] {store.counts()}")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the reference dataset.")
    ap.add_argument("--source", required=True,
                    help="loader name, 'all', 'merge', or 'scores' (" + ", ".join(LOADERS) + ")")
    ap.add_argument("--limit", type=int, default=None,
                    help="cap rows/tickers processed (smoke/dev)")
    ap.add_argument("--shard", default=None, help="k/N ticker-hash shard (prices/universe)")
    ap.add_argument("--merge", action="store_true",
                    help="run merge after a single-source load")
    args = ap.parse_args(argv)

    cfg = load_config()
    _setup_logging(cfg)
    store = DatasetStore(paths(cfg)["db"])

    # Shared lock: parallel manual builds coexist, but warn if the nightly
    # autopull (exclusive holder) is mid-run — same-source staging writes could
    # race it. Merge is idempotent and the DB is upsert-only, so a conscious
    # override is non-corrupting; we proceed either way.
    if acquire_lock(paths(cfg)["db"].parent / "autopull.lock", exclusive=False) is None:
        log.warning("autopull is running — staging writes for the same source "
                    "may race; merge stays idempotent")

    if args.source == "merge":
        run_merge(cfg, store)
        return 0
    if args.source == "scores":
        # Recompute the corruption-score derived tables without refetching or
        # re-merging anything. Not a LOADERS entry: it stages nothing and writes
        # the DB directly (the same authoritative rebuild merge runs).
        from src.analytics import corruption
        summary = corruption.rebuild(store, cfg)
        store.log_ingest("scores", "ok", None, sum(summary.values()), str(summary))
        print(f"[scores] rebuilt: {summary}")
        return 0
    if args.source == "all":
        for name in ALL_ORDER:
            try:
                run_loader(name, cfg, store, limit=args.limit, shard=args.shard)
            except Exception:
                log.exception("loader %s crashed — continuing", name)
                store.log_ingest(name, "error", None, 0, "crashed (see logs)")
        run_merge(cfg, store)
        return 0
    if args.source not in LOADERS:
        ap.error(f"unknown source {args.source!r}; choose from {list(LOADERS)}, all, merge")
    run_loader(args.source, cfg, store, limit=args.limit, shard=args.shard)
    if args.merge:
        run_merge(cfg, store)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
