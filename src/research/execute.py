"""Study execution + the study cycle.

`run_study_cycle` drains the event queue (status new/queued, level >=
research.min_level, younger than max_event_age_h): for each event it asks
the Budget which level is affordable, runs the Ladder, records the study
(even a failed one, for its cost), and hands a real study to
`execute_study`, which validates it against the tradable universe, turns
it into TradeProposals, vets them with the SAME Guardrails every trade
passes, executes through `run.execute_decision` (dry-run gated inside),
and records the paper twin (`study_positions`) for every validated
position — executed or not, puts included — so the evaluator can measure
each hypothesis family independent of size.

Live policy: the caller passes `live_allowed` = DRY_RUN (stubbed writes)
OR (live AND ARM-LIVE on); a live-but-unarmed box records the vetted
proposals as `proposed` for the Decisions tab instead of executing.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.agent.run import execute_decision
from src.research.action_study import ActionStudy, to_proposals, validate_study
from src.risk.guardrails import Guardrails, RiskContext

log = logging.getLogger("agent.research.execute")

FAILED_FAMILY = "none"


def universe_from_kb(kb_path) -> set[str]:
    path = Path(kb_path)
    if not path.exists():
        return set()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {str(r[0]).upper() for r in con.execute("SELECT ticker FROM securities") if r[0]}
    finally:
        con.close()


def execute_study(cfg, store, broker, study: ActionStudy, *, study_id: int, level: int,
                  now: datetime, universe: set[str], live_allowed: bool,
                  family_overrides: dict | None = None) -> dict:
    scfg = (cfg.strategy.get("studies") or {})
    risk = cfg.risk
    family_ok = store.family_live(study.hypothesis_family, family_overrides)
    if not family_ok:
        log.info("study #%d: family %s is paper-only (gate) — no execution", study_id,
                 study.hypothesis_family)
    validated, notes = validate_study(
        study, universe=universe, inverse_etfs=set(risk.get("inverse_etfs") or []),
        max_positions=int(scfg.get("max_positions_per_study", 3)),
        min_conviction=float(scfg.get("min_conviction", 0.4)))
    for n in notes:
        log.info("study #%d: %s", study_id, n)

    positions = broker.positions()
    acct = broker.account_summary()
    manageable = store.agent_opened_tickers(cfg.dry_run) & set(positions)
    tickers = sorted({p.ticker for p in validated.positions} | {s.ticker for s in validated.sells}
                     | set(positions))
    prices = {t: p for t, p in (broker.latest_prices(tickers) if tickers else {}).items() if p}
    ocfg = risk.get("options") or {}
    put_quotes: dict = {}
    find_put = getattr(broker, "find_put", None)
    for p in validated.positions:
        if p.instrument == "put" and find_put is not None and prices.get(p.ticker):
            try:
                q = find_put(p.ticker, prices[p.ticker], min_dte=int(ocfg.get("min_dte", 30)),
                             moneyness=float(ocfg.get("moneyness", 0.97)), today=now.date())
            except Exception as e:
                log.warning("find_put %s failed: %s", p.ticker, e)
                q = None
            if q:
                put_quotes[p.ticker] = q
    proposals, pnotes = to_proposals(validated, study_id=study_id, level=level, prices=prices,
                                     positions=positions, manageable=manageable,
                                     max_position_usd=float(risk.get("max_position_usd", 50)),
                                     put_quotes=put_quotes, options_cfg=ocfg, return_notes=True)
    for n in pnotes:
        log.info("study #%d: %s", study_id, n)
    notes += pnotes

    run_id = store.start_run(cfg.dry_run)
    try:    # audit-only: the account state this study's trades were vetted under
        store.snapshot_account(run_id, "study", acct, positions, cfg.dry_run)
    except Exception:
        log.exception("account snapshot failed (study unaffected)")
    ctx = RiskContext(
        portfolio_value=acct["portfolio_value"], buying_power=acct["buying_power"],
        open_positions=len(positions), spent_today=store.spend_today(cfg.dry_run),
        trades_today=store.trades_today(cfg.dry_run),
        held_value={t: p.get("equity", 0.0) for t, p in positions.items()},
        held_tickers=set(positions), pending_orders=broker.open_orders() or {},
        option_spent_today=store.option_spend_today(cfg.dry_run))
    decisions = Guardrails(risk, ctx).vet(proposals)

    execute = bool(live_allowed) and family_ok   # caller: dry_run OR (live AND armed)
    summary = {"approved": 0, "rejected": 0, "executed": 0, "errors": 0, "spend": 0.0, "proposed": 0}
    order_ids: dict[str, int] = {}
    for d in decisions:
        p = d.proposal
        if execute:
            oid = execute_decision(cfg, store, run_id, broker, d, summary)
            if d.approved and oid is not None:
                order_ids[p.ticker] = oid
        else:
            store.record_proposal(run_id, p.ticker, p.side, p.composite, p.target_usd, p.quantity,
                                  p.est_price, d.reason, "proposed" if d.approved else "rejected",
                                  study_id=study_id, instrument=p.instrument, family=p.family or None)
            summary["proposed" if d.approved else "rejected"] += 1
    if execute:
        for d in decisions:            # audit trail for the Decisions tab too
            p = d.proposal
            store.record_proposal(run_id, p.ticker, p.side, p.composite, p.target_usd, p.quantity,
                                  p.est_price, d.reason, "executed" if d.approved else "rejected",
                                  study_id=study_id, instrument=p.instrument, family=p.family or None)

    entry_day = now.date().isoformat()
    submitted = {t for t, oid in order_ids.items()}
    twins = 0
    for p in validated.positions:
        store.record_study_position(
            study_id=study_id, family=validated.hypothesis_family, level=level, ticker=p.ticker,
            instrument=p.instrument, direction=p.direction, conviction=p.conviction,
            entry_date=entry_day, entry_price=prices.get(p.ticker),
            horizon_days=p.horizon_days,
            horizon_end=(now + timedelta(days=p.horizon_days)).date().isoformat(),
            invalidation=p.invalidation, executed=int(p.ticker in submitted),
            order_id=order_ids.get(p.ticker))
        twins += 1

    status = "executed" if execute else ("paper_only" if not family_ok else "proposed")
    store.update_study(study_id, status=status)
    try:    # audit-only: why the study produced (or dropped) each position
        store.update_study(study_id, notes=json.dumps(notes))
    except Exception:
        log.exception("study #%d notes persistence failed (study unaffected)", study_id)
    out = {"run_id": run_id, "proposals": len(proposals), "twins": twins, "notes": notes,
           "status": status, **summary}
    store.finish_run(run_id, "study", {"study_id": study_id, **{k: v for k, v in out.items() if k != "notes"}})
    log.info("study #%d %s: %s", study_id, status, {k: v for k, v in out.items() if k != "notes"})
    return out


def run_study_cycle(cfg, store, broker, ladder, budget, *, now: datetime | None = None,
                    max_studies: int = 3, universe: set[str], live_allowed: bool) -> dict:
    now = now or datetime.now(timezone.utc)
    rcfg = cfg.section("research") or {}
    min_level = int(rcfg.get("min_level", 2))
    since = (now - timedelta(hours=float(rcfg.get("max_event_age_h", 24)))).isoformat()
    since_deep = (now - timedelta(hours=float(rcfg.get("deep_queue_age_h", 96)))).isoformat()
    out = {"studied": 0, "queued": 0, "ignored": 0, "duplicates": 0, "executed": 0, "errors": 0,
           "cost_usd": 0.0}
    # shallow (1-3) events expire at max_event_age_h; deep (4-5) at deep_queue_age_h
    out["ignored"] += store.expire_events(since, min_level=1, max_level=3)
    out["ignored"] += store.expire_events(since_deep, min_level=4, max_level=5)

    events = []
    for status in ("new", "queued"):
        events += store.list_events(limit=max_studies * 5, level_min=min_level, status=status, since=since_deep)
    events = [e for e in events if e["seen_at"] >= since or int(e["level"]) >= 4]

    # Same story already studied (any outlet's version) -> link + skip.
    studied = store.studied_clusters(since_deep)
    fresh = []
    for e in events:
        sid = studied.get(e.get("cluster_key") or "")
        if sid:
            store.update_event(e["id"], status="ignored", study_id=sid)
            out["duplicates"] += 1
        else:
            fresh.append(e)
    events = fresh
    # Priority: level, then story velocity (same cluster in 6h), then whether
    # any ticker was identified, then recency. Newest-first alone burned the
    # daily budget on whichever noise arrived last.
    vel_since = (now - timedelta(hours=6)).isoformat()

    def _priority(e):
        vel = store.cluster_count(e.get("cluster_key") or "", vel_since)
        return (int(e["level"]) * 10 + min(vel, 5) * 2 + (3 if e.get("tickers") else 0), e["seen_at"], e["id"])

    events.sort(key=_priority, reverse=True)
    picked_clusters: dict[str, int | None] = {}     # cluster -> study id studied this cycle
    n_picked = 0
    for ev in events:
        if n_picked >= int(max_studies):
            break
        ck = ev.get("cluster_key") or ""
        if ck and ck in picked_clusters:            # two outlets, one story, same cycle
            store.update_event(ev["id"], status="ignored", study_id=picked_clusters[ck])
            out["duplicates"] += 1
            continue
        n_picked += 1
        level = budget.affordable_level(int(ev["level"]), now)
        if level < 2:
            if ev["status"] != "queued":
                store.update_event(ev["id"], status="queued")
            out["queued"] += 1
            log.info("event %s: budget exhausted (remaining $%.2f) — queued", ev["id"],
                     budget.remaining(now))
            continue
        study, info = ladder.study_event(ev, level)
        out["cost_usd"] += float(info.get("cost_usd") or 0.0)
        level_used = int(info.get("level_used") or level)
        if study is None and any(str(n).startswith("error:") for n in info.get("notes") or []):
            # Transport/API failure (billing, network, 5xx): the event is not
            # the problem — keep it for retry and stop burning the queue this
            # cycle (circuit breaker; the conductor retries next slot).
            if ev["status"] != "queued":
                store.update_event(ev["id"], status="queued")
            out["errors"] = out.get("errors", 0) + 1
            log.warning("event %s: research API error — requeued, cycle stopped (%s)",
                        ev["id"], "; ".join(info.get("notes") or [])[:300])
            break
        if study is None:
            sid = store.record_study(ev["id"], level_used, FAILED_FAMILY, "(no study)", "{}",
                                     info.get("memo"), info.get("model"), info.get("cost_usd") or 0.0)
            store.update_study(sid, status="failed")
            store.update_event(ev["id"], status="ignored", study_id=sid)
            picked_clusters[ck] = sid
            out["ignored"] += 1
            log.warning("event %s: no study (%s)", ev["id"], "; ".join(info.get("notes") or []))
            continue
        sid = store.record_study(ev["id"], level_used, study.hypothesis_family, study.event_summary,
                                 study.model_dump_json(), info.get("memo"), info.get("model"),
                                 info.get("cost_usd") or 0.0)
        store.update_event(ev["id"], status="studied", study_id=sid)
        picked_clusters[ck] = sid
        out["studied"] += 1
        if info.get("ties"):
            try:
                store.record_study_ties(sid, info["ties"])
            except Exception:
                log.exception("study #%d: ties persistence failed", sid)
        try:
            res = execute_study(cfg, store, broker, study, study_id=sid, level=level_used, now=now,
                                universe=universe, live_allowed=live_allowed,
                                family_overrides=rcfg.get("families") or {})
            out["executed"] += int(res.get("executed") or 0)
        except Exception:
            log.exception("study #%d execution failed", sid)
            store.update_study(sid, status="error")
    return out
