"""Merge: the single, serial writer that loads staging parquet into SQLite.

Every loader emits staging/<source>/[shard_k/]<table>.parquet and writes nothing
to the database. This step globs that tree and UPSERTs each file into its table
(the filename IS the table). Because it's the only writer, SQLite's
single-writer model is never contended even while many loaders run in parallel.
Idempotent: safe to re-run, and safe to run incrementally as shards land.
"""
from __future__ import annotations

import logging

import pandas as pd

from src.dataset.base import iter_staging, paths
from src.storage.dataset_db import TABLES, DatasetStore

log = logging.getLogger("agent.dataset.merge")


def run(cfg, store: DatasetStore | None = None) -> dict[str, int]:
    """UPSERT all staging parquet into reference.sqlite. Returns {table: rows}."""
    p = paths(cfg)
    store = store or DatasetStore(p["db"])
    summary: dict[str, int] = {}
    for table, path in iter_staging(p["staging"]):
        if table not in TABLES:
            log.warning("merge: skipping unknown staging file %s", path)
            continue
        try:
            df = pd.read_parquet(path)
        except Exception as e:
            log.warning("merge: read failed %s: %s", path, e)
            continue
        try:
            n = store.upsert_frame(table, df)
        except Exception as e:
            log.warning("merge: upsert failed for %s (%s): %s", table, path, e)
            continue
        summary[table] = summary.get(table, 0) + n
        log.info("merge: %s <- %s (%d rows)", table, path.name, n)
    # Derive the interaction-graph rollup from everything now in the DB (spans all
    # sources/runs, so it can't be done per-staging-file). Best-effort: a failure
    # here must not fail the merge of the raw events that feed it.
    try:
        nc = store.rebuild_member_contacts()
        summary["member_contacts"] = nc
        log.info("merge: member_contacts rebuilt (%d rows)", nc)
    except Exception as e:
        log.warning("merge: member_contacts rebuild failed: %s", e)
    # Corruption-score derived tables (same best-effort contract as above).
    try:
        from src.analytics import corruption
        summary |= corruption.rebuild(store, cfg)
    except Exception as e:
        log.warning("merge: corruption-score rebuild failed: %s", e)
    return summary
