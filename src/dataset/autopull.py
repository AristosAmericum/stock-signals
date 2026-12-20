"""Nightly autopull: run cadence-due loaders, then merge + score rebuild.

Scheduled via launchd (scripts/com.stockmarket.autopull.plist.example, ~21:30
daily). Which sources run is decided here, age-based: a loader is due when its
last completed ingest_log run (ok/empty/partial) is at least `cadence_days`
old, so missed nights (laptop asleep/off) self-heal on the next fire. Cadence
defaults live below; override per-loader via config.yaml `schedule.cadence_days`
(null disables). Failures surface as ingest_log rows only — the Health tab is
the alerting channel.

    python -m src.dataset.autopull [--plan]

Daily prices runs use a short top-up span (schedule.prices_daily_span) instead
of the full dataset.price_history_span; a monthly `prices_full` pseudo-job does
the full-history backfill. The span override mutates the in-memory config only.
"""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from src.config import load_config
from src.dataset.base import acquire_lock, paths
from src.dataset.build import ALL_ORDER, LOADERS, run_merge
from src.storage.dataset_db import DatasetStore

log = logging.getLogger("agent.dataset.autopull")

RAN_STATUSES = ("ok", "empty", "partial")   # ingest statuses that count as "ran"
MANUAL_ONLY = ("bluesky_resolve",)          # needs human handle curation
PRICES_FULL = "prices_full"                 # pseudo-job: full-span backfill
DEFAULT_DAILY_PRICE_SPAN = "10d"            # covers weekends + late corrections

DEFAULT_CADENCE_DAYS: dict[str, int | None] = {
    # daily — cheap pulls the strategy actually consumes
    "prices": 1, "trades": 1, "contracts": 1, "lobbying": 1,
    # daily — Trump-family filing trackers (each ~1-2 cheap requests/run):
    # trump = Quiver trumpstocktrades bulk; oge = one index GET tripwire;
    # sec = two EDGAR submissions polls (+XML only on new accessions)
    "trump": 1, "oge_disclosures": 1, "sec_person_filings": 1,
    # weekly — interaction graph + sentiment
    "bluesky": 7, "cosponsors": 7, "contacts": 7, "sentiment": 7,
    # monthly — slow-moving dimensions + supply-chain series
    "members": 30, "universe": 30, "member_detail": 30, "associates": 30,
    "donors": 30, "fec_donations": 30, "fred_series": 30, "census_imports": 30,
    "openfda_enforcement": 30, "fda_drug_shortages": 30, "cbp_uflpa": 30,
    "insider_form345": 30,   # SEC posts quarterly; monthly check is plenty
    PRICES_FULL: 30,
}


def cadences(cfg) -> dict[str, int | None]:
    """DEFAULT_CADENCE_DAYS with config.yaml `schedule.cadence_days` merged
    over it. A null/0 value disables a job; unknown keys are warned about."""
    overrides = (cfg.section("schedule").get("cadence_days") or {})
    for key in overrides:
        if key not in DEFAULT_CADENCE_DAYS:
            log.warning("schedule.cadence_days: unknown job %r ignored by due-check", key)
    return {**DEFAULT_CADENCE_DAYS, **overrides}


def due_jobs(cadence_map: dict, last_map: dict, today) -> list[str]:
    """Job names whose last completed run is at least cadence_days old.
    Date-based (UTC): ran-yesterday-21:58 is due tonight-21:30. Never-ran is
    due. Order follows ALL_ORDER (pseudo-jobs sort last)."""
    due = []
    for name, cad in cadence_map.items():
        if not cad:
            continue
        last = last_map.get(name)
        if last is None:
            due.append(name)
            continue
        try:
            last_date = datetime.fromisoformat(str(last)).date()
        except ValueError:
            due.append(name)
            continue
        if (today - last_date).days >= cad:
            due.append(name)
    order = {n: i for i, n in enumerate(ALL_ORDER)}
    return sorted(due, key=lambda n: order.get(n, len(order)))


def resolve_prices(due: list[str]) -> tuple[list[str], bool]:
    """Collapse a due `prices_full` into the single prices run (full span
    satisfies the daily job too). Returns (loader names, full_span)."""
    full = PRICES_FULL in due
    names = [n for n in due if n != PRICES_FULL]
    if full and "prices" not in names:
        names.append("prices")
    order = {n: i for i, n in enumerate(ALL_ORDER)}
    return sorted(names, key=lambda n: order.get(n, len(order))), full


def apply_price_span(cfg, span: str) -> None:
    """In-memory only: loaders read cfg.dataset live, config.yaml untouched."""
    cfg.raw.setdefault("dataset", {})["price_history_span"] = span


def cleanup_price_shards(staging_dir) -> int:
    """Remove staging/prices/shard_* left by manual sharded backfills — once
    merged they'd be re-upserted forever. Call ONLY after a successful merge."""
    removed = 0
    for shard in sorted(Path(staging_dir).glob("prices/shard_*")):
        shutil.rmtree(shard, ignore_errors=True)
        removed += 1
    return removed


def run(cfg, store: DatasetStore, *, loaders=None, today=None,
        plan_only: bool = False, job_recorder=None, force=None) -> int:
    """`job_recorder(name, started_at, finished_at, status, notes)` receives one
    call per loader + one for the merge (the conductor binds it to
    Store.record_job_run so durations feed the pre-market start estimate T).
    `force` = loader names run regardless of cadence (weekend heavy pass)."""
    loaders = LOADERS if loaders is None else loaders
    today = today or datetime.now(timezone.utc).date()
    rec = job_recorder or (lambda *a, **k: None)

    due = due_jobs(cadences(cfg), store.last_ingest_dates(RAN_STATUSES), today)
    for name in (force or []):          # forced jobs run regardless of cadence
        if name not in due:
            due.append(name)
    names, full = resolve_prices(due)
    names = [n for n in names if n in loaders]

    if plan_only:
        print(f"due: {names or 'nothing'}"
              + (" (prices at full span)" if full and "prices" in names else ""))
        return 0
    if not names:
        store.log_ingest("autopull", "empty", None, 0, "nothing due")
        print("[autopull] nothing due")
        return 0

    lock_path = paths(cfg)["db"].parent / "autopull.lock"
    lock = acquire_lock(lock_path, exclusive=True)
    if lock is None:
        print("[autopull] lock held (another autopull or manual build) — exiting")
        return 75

    if "prices" in names and not full:
        span = cfg.section("schedule").get("prices_daily_span",
                                           DEFAULT_DAILY_PRICE_SPAN)
        apply_price_span(cfg, span)

    t0 = time.monotonic()
    errors: list[str] = []
    total = 0
    for name in names:
        t_start = datetime.now(timezone.utc).isoformat()
        try:
            res = loaders[name](cfg, limit=None, shard=None)
            store.log_ingest(res.source, res.status, res.http_status, res.rows,
                             res.notes)
            print(f"[{name}] status={res.status} rows={res.rows}")
            total += res.rows
            if res.status == "error":
                errors.append(name)
            if name == "prices" and full:
                store.log_ingest(PRICES_FULL, res.status, None, res.rows,
                                 f"span={cfg.dataset.get('price_history_span')}")
            rec(name, t_start, datetime.now(timezone.utc).isoformat(),
                res.status, res.notes, rows=res.rows)
        except Exception:
            log.exception("loader %s crashed — continuing", name)
            store.log_ingest(name, "error", None, 0, "crashed (see logs)")
            errors.append(name)
            rec(name, t_start, datetime.now(timezone.utc).isoformat(),
                "error", "crashed (see logs)")

    merge_failed = False
    t_start = datetime.now(timezone.utc).isoformat()
    try:
        run_merge(cfg, store)  # includes member_contacts + corruption rebuild
        store.log_ingest("scores", "ok", None, None, "rebuilt via autopull merge")
        cleanup_price_shards(paths(cfg)["staging"])
        rec("merge", t_start, datetime.now(timezone.utc).isoformat(), "ok", None)
    except Exception:
        log.exception("autopull merge failed — staging retained for next run")
        merge_failed = True
        store.log_ingest("merge", "error", None, 0, "crashed (see logs)")
        rec("merge", t_start, datetime.now(timezone.utc).isoformat(),
            "error", "crashed (see logs)")

    runtime = int(time.monotonic() - t0)
    status = "error" if merge_failed else ("partial" if errors else "ok")
    store.log_ingest("autopull", status, None, total,
                     f"due={names} errors={errors} runtime={runtime}s")
    print(f"[autopull] {status}: ran={names} errors={errors} in {runtime}s")
    return 1 if (errors or merge_failed) else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run cadence-due dataset loaders.")
    ap.add_argument("--plan", action="store_true",
                    help="print which sources are due, run nothing")
    args = ap.parse_args(argv)

    cfg = load_config()
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    store = DatasetStore(paths(cfg)["db"])
    if args.plan:
        return run(cfg, store, plan_only=True)
    from src.ops.notify import alert, ping
    ping("autopull", "/start")
    # Manual runs feed the conductor's duration history too (audit Store).
    from src.storage.db import Store
    audit = Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))
    rc = run(cfg, store, plan_only=False, job_recorder=audit.record_job_run)
    # 75 = lock contention (a manual build holds the lock) — not a failure.
    ping("autopull", "" if rc in (0, 75) else "/fail")
    if rc not in (0, 75):
        alert("stockMarket autopull failed",
              f"exit {rc} — see logs/autopull.out.log and the Health tab")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
