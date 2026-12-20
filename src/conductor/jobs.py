"""Job wrappers the conductor daemon dispatches.

Each wrapper takes (cfg, store, args) and returns a summary dict; a hard
failure raises so the daemon records an error job_runs row and alerts. Thin on
purpose: every wrapper delegates to an existing entrypoint (autopull.run,
agent.run.run, risk_check.main) so behavior — dry-run gating, guardrails,
audit rows, KILL handling inside those entrypoints — is identical to running
them by hand.

Live execution policy (user decision 2026-09-06): the cycle executes
autonomously when the process is live (DRY_RUN=false) AND the file-backed
ARM-LIVE flag is on. An un-armed live box still collects, scores, snapshots
and paper-trades — it just runs the cycle propose-only. In dry-run the broker
stubs every write, so the full autonomous path runs (that is what the audit
rows + paper record need).
"""
from __future__ import annotations

import logging

from src.agent import risk_check
from src.agent import run as agent_run
from src.dataset import autopull
from src.dataset.base import paths
from src.dataset.build import run_merge
from src.storage.dataset_db import DatasetStore

log = logging.getLogger("agent.conductor.jobs")


def live_execution_allowed(cfg) -> bool:
    """Live orders need DRY_RUN=false AND ARM-LIVE on (missing file = armed,
    matching src/api/state.py; only an explicit 'off' pauses)."""
    from src.api.state import AppState
    return (not cfg.dry_run) and AppState._load_armed()


def _dataset_store(cfg) -> DatasetStore:
    return DatasetStore(paths(cfg)["db"])


# Loaders whose fresh rows are a research trigger ("new data landed"): each
# completed run with rows > 0 lands a level-2 data_landed event.
SIGNAL_LOADERS = frozenset({
    "trades", "contracts", "lobbying", "trump", "sec_person_filings", "oge_disclosures",
    "insider_form345", "openfda_enforcement", "fda_drug_shortages", "cbp_uflpa",
})


def make_recorder(store):
    """Job recorder for autopull: writes the job_runs row and, for signal
    loaders that produced rows, a `data_landed:<loader>` event (level 2)."""
    from src.watch.events import Event

    def rec(name, started_at, finished_at, status, notes=None, rows=None):
        store.record_job_run(name, started_at, finished_at, status, notes, rows=rows)
        if name in SIGNAL_LOADERS and status in ("ok", "partial") and rows:
            day = str(finished_at)[:10]
            store.record_event(Event(source=f"data_landed:{name}", kind="data_landed",
                                     title=f"{name}: {int(rows)} rows staged ({day})",
                                     level=2, meta={"loader": name, "rows": int(rows)}),
                               seen_at=str(finished_at))
    return rec


def _recorder(store):
    return make_recorder(store) if store is not None else None


def premarket_collect(cfg, store, args: dict) -> dict:
    """Cadence-due loaders -> merge -> scores (autopull), durations recorded."""
    rc = autopull.run(cfg, _dataset_store(cfg), plan_only=False,
                      job_recorder=_recorder(store))
    return {"rc": rc, "due": list(args.get("due") or [])}


holiday_collect = premarket_collect


def trading_cycle(cfg, store, args: dict) -> dict:
    propose_only = (not cfg.dry_run) and (not live_execution_allowed(cfg))
    if propose_only:
        log.warning("ARM-LIVE is off — trading cycle runs propose-only")
    rc = agent_run.run(propose_only=propose_only)
    return {"rc": rc, "propose_only": propose_only}


def risk_check_job(cfg, store, args: dict) -> dict:
    return {"rc": risk_check.main()}


def post_close_snapshot(cfg, store, args: dict) -> dict:
    """Post-close paper mark, then mirror the day's broker order states into the
    audit rows (spec section 7). The fill sync is a broker READ + an audit-only
    write: it is wrapped so a failure can never lose the snapshot result."""
    out = agent_run.snapshot_cycle(cfg, store)
    try:
        from src.execution.fills import sync_fills
        from src.execution.robinhood import RobinhoodBroker
        broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run, order_cfg=cfg.execution)
        try:
            broker.login()
            out["fills"] = sync_fills(store, broker, dry_run=cfg.dry_run)
        finally:
            broker.close()
    except Exception:
        log.exception("post-close fill sync failed (snapshot unaffected)")
    return out


def weekend_heavy(cfg, store, args: dict) -> dict:
    """Forced heavy loaders (regardless of cadence) + merge; weekend only."""
    force = list(args.get("force") or [])
    rc = autopull.run(cfg, _dataset_store(cfg), plan_only=False,
                      job_recorder=_recorder(store), force=force)
    return {"rc": rc, "force": force}


def weekend_eval(cfg, store, args: dict) -> dict:
    """Merge any staged parquet, rebuild the derived scores, write the
    forward-eval report. Read-only against the market; no orders."""
    ds = _dataset_store(cfg)
    merged = run_merge(cfg, ds)
    from src.analytics import corruption
    scores = corruption.rebuild(ds, cfg)
    ds.log_ingest("scores", "ok", None, sum(scores.values()), str(scores))
    from src.research.forward_eval import forward_eval
    report = forward_eval()
    # Action-study evaluation: stats per family/level, auto-demotion gates,
    # Sunday report. Twins were marked daily by the post-close snapshot.
    from src.ops.notify import alert
    from src.research import study_eval
    rcfg = cfg.section("research") or {}
    ev = study_eval.run(store, lambda syms: {}, report_path=cfg.path("data/research/study_eval.md"),
                        min_n=int(rcfg.get("gate_min_n", 20)), alert=alert)
    return {"merged": sum(merged.values()), "scores": sum(scores.values()),
            "report": report, "study_eval": {"closed": ev["stats"]["closed"],
                                             "demoted": ev["demoted"], "report": ev["report"]}}


_warned_no_key = False


def study_cycle(cfg, store, args: dict) -> dict:
    """Drain the event queue through the research ladder and execute the
    resulting studies (guardrails + dry-run/ARM gating inside). Idles when
    research is disabled or no ANTHROPIC_API_KEY is configured."""
    global _warned_no_key
    import os
    rcfg = cfg.section("research") or {}
    if not rcfg.get("enabled", False):
        return {"skipped": "research disabled"}
    if not os.environ.get("ANTHROPIC_API_KEY"):
        if not _warned_no_key:
            log.warning("study_cycle: ANTHROPIC_API_KEY not set — research ladder idle")
            _warned_no_key = True
        return {"skipped": "no ANTHROPIC_API_KEY"}
    from src.execution.robinhood import RobinhoodBroker
    from src.research.budget import Budget
    from src.research.execute import run_study_cycle, universe_from_kb
    from src.research.ladder import Ladder
    from src.watch.tickers import TickerMatcher
    kb = paths(cfg)["db"]
    budget = Budget(store, {**rcfg, "local_tz": (cfg.section("conductor") or {}).get(
        "local_tz", "America/Los_Angeles")})
    broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run, order_cfg=cfg.execution)
    try:
        broker.login()
        held = list(broker.positions())
        ladder = Ladder(cfg, store, budget, kb_path=kb, broker=broker,
                        matcher=TickerMatcher.from_kb(kb), held=held)
        return run_study_cycle(cfg, store, broker, ladder, budget,
                               max_studies=int(rcfg.get("max_studies_per_cycle", 3)),
                               universe=universe_from_kb(kb),
                               live_allowed=cfg.dry_run or live_execution_allowed(cfg))
    finally:
        broker.close()


JOBS = {
    "study_cycle": study_cycle,
    "premarket_collect": premarket_collect,
    "holiday_collect": holiday_collect,
    "trading_cycle": trading_cycle,
    "risk_check": risk_check_job,
    "post_close_snapshot": post_close_snapshot,
    "weekend_heavy": weekend_heavy,
    "weekend_eval": weekend_eval,
}
