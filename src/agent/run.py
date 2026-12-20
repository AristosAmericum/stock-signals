"""Orchestrator: pull -> score -> decide -> guardrails -> execute -> persist.

Entry point for one trading cycle. Designed to be invoked on a schedule (cron /
launchd). Honors DRY_RUN (default true) and the KILL switch. Every run, score,
and order is written to SQLite for a full audit trail.

    python -m src.agent.run            # uses config.yaml / DRY_RUN env
    DRY_RUN=true python -m src.agent.run

The live I/O (Robinhood login/reads, Quiver pulls) lives in run(); the decision
+ execution logic lives in execute_cycle(), which takes already-fetched inputs
and a broker, so it can be tested without credentials.
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone

from src.config import load_config
from src.agent.market_calendar import is_trading_day
from src.data.congress_gov import (
    CongressGovClient,
    gov_calendar_canonical,
    legislation_canonical,
    meetings_to_sector_scores,
)
from src.data.courtlistener import CourtListenerClient
from src.data.quiver import DATASETS as QUIVER_DATASETS
from src.data.quiver import QuiverClient
from src.data.resolve import TickerResolver
from src.execution.robinhood import ACCEPTED_ORDER_STATES, RobinhoodBroker
from src.signals.congress_committee import apply_committee_weights
from src.risk.guardrails import Guardrails, RiskContext
from src.risk.killswitch import kill_active
from src.scoring.engine import build_scorers, score_universe
from src.storage.db import Store
from src.strategy.decide import decide, explain_skips
from src.strategy.exits import explain_exits, resolve_exit_cfg, sync_states
from src.strategy.funnel import rank_candidates
from src.strategy.paper import PaperBook, BENCHMARK as PAPER_BENCHMARK

log = logging.getLogger("agent")

# which canonical Quiver datasets each scorer consumes. Only scorers with a
# non-zero weight are built (see engine.build_scorers), so only THEIR datasets
# get pulled — gated signals left at weight 0 are never even queried, which both
# avoids wasted calls and keeps us off plan-gated endpoints entirely.
SCORER_DATASETS = {
    "congress": ["congress"],
    "insiders": ["insiders"],
    "gov": ["gov", "lobbying"],
    "offexchange": ["offexchange"],
    "attention": ["wsb", "wikipedia"],
    "scotus": ["scotus"],            # external (CourtListener), not a Quiver pull
    "legislation": ["legislation"],  # external (Congress.gov), not a Quiver pull
    "gov_calendar": ["gov_calendar"], # external (Congress.gov meetings), not a Quiver pull
}


def setup_logging(cfg) -> None:
    log_dir = cfg.path(cfg.logging_cfg.get("dir", "logs"))
    log_dir.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, str(cfg.logging_cfg.get("level", "INFO")).upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_dir / f"agent_{datetime.now():%Y-%m-%d}.log"),
        ],
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def needed_datasets(scoring_cfg: dict) -> list[str]:
    """Quiver-backed datasets to pull for the active scorers.

    External datasets (scotus, legislation) are filtered out here — they aren't
    Quiver endpoints and are fetched by their own clients in
    build_external_signals(), so the QuiverClient is never asked for them.
    """
    names: list[str] = []
    for scorer in build_scorers(scoring_cfg):
        names += SCORER_DATASETS.get(scorer, [])
    return sorted(n for n in set(names) if n in QUIVER_DATASETS)


def _candidate_tickers(frames: dict, positions: dict) -> list[str]:
    """Union of tickers across pulled frames + current holdings (for sector ctx)."""
    tickers = {str(t).upper() for t in positions}
    for df in frames.values():
        if df is not None and not df.empty and "ticker" in df.columns:
            tickers.update(df["ticker"].astype(str).str.upper())
    return sorted(tickers)


def build_external_signals(cfg, client, broker, frames: dict, positions: dict) -> None:
    """Mutate `frames` in place: committee-tag congress + add scotus/legislation.

    Each piece runs only when its scorer is active (non-zero weight). Everything
    is best-effort: a failure logs and leaves the base signals intact, mirroring
    the data layer's "one source failing never sinks the run" rule.
    """
    active = build_scorers(cfg.scoring)
    cache = cfg.path(cfg.data.get("cache_dir", "data/cache"))
    ext = cfg.section("external")
    scoring = cfg.scoring

    # Sector context (best-effort) shared by committee-tagging + legislation +
    # gov-calendar (all three need ticker->sector to map sector signals onto names).
    ticker_sectors: dict = {}
    tag_congress = "congress" in active and scoring.get("congress_committee_tagging")
    if tag_congress or "legislation" in active or "gov_calendar" in active:
        try:
            ticker_sectors = broker.sectors(_candidate_tickers(frames, positions))
        except Exception:
            log.warning("sector lookup failed — committee/legislation/calendar context off")

    # A. Committee-tagging: swap in a committee-weighted congress frame.
    if tag_congress:
        try:
            member_committees = CongressGovClient(cfg.secrets.congress_gov_key, cache).committee_map()
            enriched = apply_committee_weights(
                client.pull_raw("congress"), member_committees,
                ext.get("committee_sectors", {}), ticker_sectors,
                float(scoring.get("committee_relevance_multiplier", 2.5)))
            if enriched is not None and not enriched.empty:
                enriched.attrs["status"] = "ok"
                frames["congress"] = enriched
                log.info("Committee-tagging applied (%d members mapped)", len(member_committees))
        except Exception:
            log.exception("Committee-tagging failed — using plain congress signal")

    # B. SCOTUS litigation events (CourtListener).
    if "scotus" in active:
        resolver = TickerResolver(cache, threshold=int(ext.get("fuzzy_match_threshold", 88)))
        clcfg = ext.get("courtlistener", {}) or {}
        frames["scotus"] = CourtListenerClient(
            cfg.secrets.courtlistener_token, resolver, cache,
            sweep_days=int(clcfg.get("sweep_days", 120)),
            max_pages=int(clcfg.get("max_pages", 5)),
            fetch_delay=float(clcfg.get("fetch_delay", 13.0)),
            max_opinion_fetches=int(clcfg.get("max_opinion_fetches", 20))).pull()

    # C. Legislation sector tilt (Congress.gov bills).
    if "legislation" in active:
        lookback = int((scoring.get("lookback_days") or {}).get("legislation", 90))
        events = CongressGovClient(cfg.secrets.congress_gov_key, cache,
                                   lookback_days=lookback).recent_bills()
        leg = legislation_canonical(events, ext.get("policy_sectors", {}), ticker_sectors)
        leg.attrs["status"] = "ok" if not leg.empty else events.attrs.get("status", "empty")
        frames["legislation"] = leg

    # D. Gov-calendar (Congress.gov committee meetings/hearings) — Stage 1 funnel.
    if "gov_calendar" in active:
        lookback = int((scoring.get("lookback_days") or {}).get("gov_calendar", 21))
        meetings = CongressGovClient(cfg.secrets.congress_gov_key, cache,
                                     lookback_days=lookback).upcoming_meetings()
        sector_scores = meetings_to_sector_scores(
            meetings, ext.get("committee_sectors", {}), ext.get("policy_sectors", {}))
        cal = gov_calendar_canonical(sector_scores, ticker_sectors)
        cal.attrs["status"] = "ok" if not cal.empty else meetings.attrs.get("status", "empty")
        frames["gov_calendar"] = cal


def log_data_availability(frames: dict) -> list[str]:
    """Log each pulled dataset's status; warn loudly on anything that isn't real
    data, and return the names of degraded datasets.

    This is the visible half of the silent-gating fix. The data layer now tags
    every frame with a status (ok / empty / gated / missing / unavailable /
    error). A dataset that's only pulled because a scorer with weight > 0 needs
    it, yet comes back gated, would otherwise contribute 0 with no signal to the
    operator. Here we surface exactly which signal lost its data and why.
    """
    degraded: list[str] = []
    for name, df in frames.items():
        status = df.attrs.get("status", "ok")
        if status == "ok":
            log.info("Quiver %s: %d rows [ok]", name, len(df))
        else:
            degraded.append(name)
            extra = f" ({df.attrs['error']})" if df.attrs.get("error") else ""
            log.warning("Quiver %s: NO DATA [%s]%s — this signal will NOT "
                        "contribute to the composite", name, status, extra)
    return degraded


def gather_inputs(cfg, broker) -> tuple[dict, dict, dict]:
    """Live I/O for one cycle: account + positions reads, the Quiver pull, and
    the external-signal enrichment. Returns (acct, positions, frames) ready to
    hand to propose_cycle / execute_cycle. Used by both run() and the API."""
    acct = broker.account_summary()
    positions = broker.positions()
    log.info("Account: value=$%.2f buying_power=$%.2f positions=%d",
             acct["portfolio_value"], acct["buying_power"], len(positions))

    # Bound pulls to the widest configured signal lookback so no scorer is
    # starved while still trimming the over-the-wire payload.
    windows = list((cfg.scoring.get("lookback_days") or {}).values())
    windows.append(cfg.data.get("lookback_days", 0) or 0)
    lookback = max(windows) if any(windows) else 180
    client = QuiverClient(cfg.secrets.quiver_token,
                          cfg.path(cfg.data.get("cache_dir", "data/cache")),
                          lookback_days=lookback)
    frames = client.pull_all(needed_datasets(cfg.scoring))
    # Enrich congress with committee context + add external (SCOTUS,
    # legislation) signals. Best-effort; base Quiver signals stay intact.
    build_external_signals(cfg, client, broker, frames, positions)
    log_data_availability(frames)
    return acct, positions, frames


def vet_proposals(cfg, store: Store, acct: dict, positions: dict, scores,
                  price_fn, pending_orders: dict | None = None,
                  prices_out: dict | None = None) -> list:
    """decide() on a ranked-scores frame, then guardrail-vet. No DB writes, no
    execution. Returns a list[Decision]. Shared by the autonomous cycle and the
    API's tune/re-run endpoint (which calls it with an overridden cfg).

    `pending_orders` (broker.open_orders(); ticker -> live order) lets guardrails
    reject a buy on a ticker already queued at Robinhood (double-buy guard).
    `prices_out`, when given, is filled with the prices this call fetched so the
    caller can explain skips on the SAME prices without a second fetch."""
    top_n = int(cfg.strategy.get("top_n", 10))
    buy_th = float(cfg.strategy.get("buy_threshold", 0.3))
    cands = list(scores[scores["composite"] > buy_th].head(top_n).index) if not scores.empty else []
    symbols = sorted(set(cands) | set(positions))
    prices = price_fn(symbols) if symbols else {}
    if prices_out is not None:
        prices_out.update(prices or {})

    states = store.get_position_states()
    manageable = store.agent_opened_tickers(cfg.dry_run) & set(positions)
    proposals = decide(scores, positions, acct["portfolio_value"], prices,
                       cfg.strategy, cfg.risk, states=states,
                       manageable=manageable)
    ctx = RiskContext(
        portfolio_value=acct["portfolio_value"],
        buying_power=acct["buying_power"],
        open_positions=len(positions),
        spent_today=store.spend_today(cfg.dry_run),
        trades_today=store.trades_today(cfg.dry_run),
        held_value={t: p["equity"] for t, p in positions.items()},
        held_tickers=set(positions),
        pending_orders=pending_orders or {},
    )
    return Guardrails(cfg.risk, ctx).vet(proposals)


def propose_cycle(cfg, store: Store, run_id: int, broker, acct: dict,
                  positions: dict, frames: dict, price_fn) -> list:
    """Score -> record scores -> decide -> guardrail-vet. Returns the vetted
    decisions WITHOUT executing — the point where a human gate sits in the UI.
    The autonomous path (execute_cycle) calls this then executes immediately."""
    scores = score_universe(frames, cfg.scoring)
    log.info("Scored %d tickers", len(scores))
    for tkr, row in scores.head(50).iterrows():
        subs = {c: float(row[c]) for c in scores.columns
                if c != "composite" and row[c] == row[c]}
        store.record_score(run_id, tkr, float(row["composite"]), subs)

    # Live Robinhood queue (best-effort; open_orders() degrades to {}) so a
    # buy on an already-queued ticker is rejected instead of double-bought.
    prices: dict = {}
    decisions = vet_proposals(cfg, store, acct, positions, scores, price_fn,
                              pending_orders=broker.open_orders(),
                              prices_out=prices)
    # Audit-only: why the scored names we did NOT buy were passed over. Pure
    # function on the inputs the decision was made from; can never change it.
    try:
        proposed = {d.proposal.ticker for d in decisions
                    if d.proposal.side == "buy"}
        store.record_skips(run_id, explain_skips(scores, positions, prices,
                                                 cfg.strategy, proposed))
    except Exception:
        log.exception("skip recording failed (cycle unaffected)")
    log.info("Proposals: %d (%d buys, %d sells)", len(decisions),
             sum(d.proposal.side == "buy" for d in decisions),
             sum(d.proposal.side == "sell" for d in decisions))
    return decisions


def execute_decision(cfg, store: Store, run_id: int, broker, d, summary: dict) -> int | None:
    """Record + (if approved) execute ONE vetted Decision, updating `summary`
    counters in place. Returns the orders-table row id written (or None). The
    single source of truth for placing an order; both the autonomous batch and
    the API's per-proposal execution go through here, so dry-run gating and audit
    recording behave identically."""
    dry = cfg.dry_run
    order_type = cfg.execution.get("order_type", "market")
    p = d.proposal
    prov = {"study_id": getattr(p, "study_id", None),
            "instrument": getattr(p, "instrument", None) or None,
            "family": getattr(p, "family", None) or None,
            "option_id": getattr(p, "option_id", None)}
    is_put = getattr(p, "instrument", "equity") == "put"
    if not d.approved:
        summary["rejected"] += 1
        log.info("REJECT %s %s: %s", p.side, p.ticker, d.reason)
        return store.record_order(run_id, p.ticker, p.side, p.quantity, p.est_price,
                                  p.target_usd, order_type, "rejected", dry, reason=d.reason,
                                  **prov)
    summary["approved"] += 1
    try:
        if is_put and p.side == "buy":
            res = broker.buy_put(p.ticker, p.option_id, int(p.quantity), float(p.est_price))
            est_cost = p.target_usd
        elif is_put:
            res = broker.close_option(p.ticker, p.option_id, int(p.quantity), float(p.est_price or 0))
            est_cost = (p.est_price or 0) * p.quantity * 100
        elif p.side == "buy":
            res = broker.place_buy(p.ticker, p.target_usd)
            est_cost = p.target_usd
        else:
            res = broker.place_sell(p.ticker, p.quantity)
            est_cost = (p.est_price or 0) * p.quantity
        # Any state in which the order exists at the broker counts as placed —
        # including RH's live-pending states (unconfirmed/new/...), which fill
        # seconds later. See ACCEPTED_ORDER_STATES for why this must stay wide.
        status = "submitted" if res.get("status") in ACCEPTED_ORDER_STATES else "error"
        if status == "error":
            summary["errors"] += 1
        else:
            summary["executed"] += 1
            if p.side == "buy":
                summary["spend"] += p.target_usd
        log.info("%s %s %s -> %s (%s)", p.side.upper(), p.ticker,
                 (f"{int(p.quantity)} put(s) ${p.target_usd:.2f}" if is_put and p.side == "buy"
                  else f"{int(p.quantity)} put(s) close" if is_put
                  else f"${p.target_usd:.2f}" if p.side == "buy" else f"{p.quantity} sh"),
                 res.get("status"), d.reason)
        # On error, prefer the broker's reject reason over the guardrail decision
        # reason so the audit row explains WHY the order failed.
        audit_reason = res.get("reason") if status == "error" and res.get("reason") else d.reason
        return store.record_order(run_id, p.ticker, p.side, p.quantity, p.est_price,
                                  est_cost, order_type, status, dry,
                                  reason=audit_reason, rh_order_id=res.get("id"), **prov)
    except Exception as e:
        summary["errors"] += 1
        log.exception("Order failed for %s %s", p.side, p.ticker)
        return store.record_order(run_id, p.ticker, p.side, p.quantity, p.est_price,
                                  None, order_type, "error", dry, reason=str(e), **prov)


def execute_decisions(cfg, store: Store, run_id: int, broker, decisions: list) -> dict:
    """Record + execute a list of vetted Decisions. Rejected ones are recorded
    as rejected orders; approved ones go through the broker (dry-run gated
    internally). Used by the autonomous cycle and by the API once an operator
    has approved a subset."""
    summary = {"approved": 0, "rejected": 0, "executed": 0, "errors": 0, "spend": 0.0}
    for d in decisions:
        execute_decision(cfg, store, run_id, broker, d, summary)
    return summary


def sync_position_states(store: Store, positions: dict, prices: dict,
                         dry_run: bool, scored: set | None = None) -> set:
    """Persist exit-engine state (HWM ratchet, score-miss counters) for
    agent-opened held positions; drop state for positions no longer held.
    Returns the manageable ticker set. Called by the daily cycle (with the
    scored universe) and the intraday risk check (scored=None)."""
    manageable = store.agent_opened_tickers(dry_run) & set(positions)
    updated, deletions = sync_states(store.get_position_states(), positions,
                                     prices, manageable, scored=scored)
    for tkr, st in updated.items():
        store.upsert_position_state(tkr, st)
    for tkr in deletions:
        store.delete_position_state(tkr)
    return manageable


def apply_exit_state_updates(store: Store, decisions: list) -> None:
    """After execution: a fired take-profit tier ratchets tp_tiers_fired; a
    full exit drops the state row (position gone). Only submitted sells count."""
    for d in decisions:
        p = d.proposal
        if not d.approved or p.side != "sell" or not p.exit_rule:
            continue
        if p.exit_rule.startswith("tp_tier:"):
            store.increment_tp_tier(p.ticker, int(p.exit_rule.split(":", 1)[1]))
        else:
            store.delete_position_state(p.ticker)


def record_daily_snapshot(cfg, store: Store, frames: dict, price_fn) -> dict | None:
    """Daily forward-data step (paper-first go-live): snapshot the scored
    universe's closes point-in-time, then rebalance the shadow PAPER book toward
    the funnel's candidates and mark it vs the benchmark. No real money — this is
    the lookahead-free forward record that src/research/forward_eval.py validates.
    Independent of live execution, so it runs even when no real order is placed.
    """
    pcfg = cfg.section("paper")
    if not pcfg.get("enabled", True):
        return None
    scores = score_universe(frames, cfg.scoring)
    if scores is None or scores.empty:
        return None
    top_n = int(cfg.strategy.get("top_n", 10))
    buy_th = float(cfg.strategy.get("buy_threshold", 0.3))
    cands = rank_candidates(scores, top_n=top_n, min_composite=buy_th)
    held = list(store.get_paper_positions())
    snap_syms = sorted(set(scores.head(50).index) | set(cands) | set(held) | {PAPER_BENCHMARK})
    prices = price_fn(snap_syms) if snap_syms else {}
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    n = store.snapshot_prices({t: p for t, p in prices.items() if p})
    log.info("Snapshot: %d prices for %d scored names [%s]", n, len(scores), day)
    reasons = {t: f"composite {float(scores.loc[t, 'composite']):.2f}"
               for t in cands if t in scores.index}
    book = PaperBook(store, float(pcfg.get("capital", 10_000)), top_n)
    return book.rebalance(day, cands, prices, reasons)


def execute_cycle(cfg, store: Store, run_id: int, broker, acct: dict,
                  positions: dict, frames: dict, price_fn) -> dict:
    """Autonomous core cycle: propose (score -> decide -> vet) then immediately
    execute every approved decision. The propose/execute split lets the API
    insert a human gate between the two halves; here they run back-to-back so
    behavior (and tests) match the original inline implementation."""
    # Refresh exit-engine state (HWM / score-miss counters) from today's data
    # before deciding, so trailing stops + signal-loss exits see current truth.
    scores_for_sync = None
    prices_for_sync: dict = {}
    manageable: set | None = None
    try:
        scores_for_sync = score_universe(frames, cfg.scoring)
        prices_for_sync = price_fn(sorted(positions)) if positions else {}
        manageable = sync_position_states(store, positions, prices_for_sync,
                                          cfg.dry_run,
                                          scored=set(scores_for_sync.index))
    except Exception:
        log.exception("Exit-state sync failed (cycle continues, stale state)")
    decisions = propose_cycle(cfg, store, run_id, broker, acct, positions,
                              frames, price_fn)
    # Audit-only: one row per manageable position (holds included) on the same
    # inputs the exit engine just decided from.
    try:
        if manageable is not None:
            checks = explain_exits(positions, store.get_position_states(),
                                   prices_for_sync, resolve_exit_cfg(cfg.strategy),
                                   scores=scores_for_sync, manageable=manageable,
                                   intraday=False)
            store.record_exit_checks(run_id, [c.as_row() for c in checks],
                                     intraday=False)
    except Exception:
        log.exception("exit-check recording failed (cycle unaffected)")
    summary = execute_decisions(cfg, store, run_id, broker, decisions)
    try:
        apply_exit_state_updates(store, decisions)
    except Exception:
        log.exception("Exit-state post-update failed (audit unaffected)")
    # Daily forward-data pipeline (paper book + price snapshots) — best-effort:
    # a failure here must never sink the live cycle.
    try:
        record_daily_snapshot(cfg, store, frames, price_fn)
    except Exception:
        log.exception("Daily snapshot/paper-book step failed (cycle unaffected)")
    return summary


def snapshot_cycle(cfg, store: Store) -> dict:
    """Post-close forward-data step only: login, pull today's (daily-cached)
    inputs, snapshot closes + mark the paper book. No scoring rows, no
    proposals, no orders. The conductor runs this at 16:15 ET so the forward
    record is marked on real closes even though the trading cycle itself now
    runs at the open."""
    run_id = store.start_run(cfg.dry_run)
    broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run, order_cfg=cfg.execution)
    try:
        broker.login()
        acct, positions, frames = gather_inputs(cfg, broker)
        try:    # audit-only: the account as the agent saw it at the close
            store.snapshot_account(run_id, "snapshot", acct, positions, cfg.dry_run)
        except Exception:
            log.exception("account snapshot failed (cycle unaffected)")
        out = record_daily_snapshot(cfg, store, frames, broker.latest_prices) or {}
        try:  # study twins at their horizon get today's mark (best-effort)
            from src.research.study_eval import mark_matured
            out["twins_marked"] = mark_matured(store, broker.latest_prices,
                                               datetime.now(timezone.utc).date().isoformat())
        except Exception:
            log.exception("study twin marking failed (snapshot unaffected)")
        store.finish_run(run_id, "snapshot", out)
        return out
    except Exception as e:
        store.finish_run(run_id, "error", {"snapshot": True, "error": str(e)})
        raise
    finally:
        broker.close()


def run(propose_only: bool | None = None) -> int:
    """One agent cycle. propose_only (or PROPOSE_ONLY env, or --propose-only)
    stops after propose + the daily paper/price snapshot: scores, rankings and
    proposals land in the audit DB for the dashboard's Decisions queue, the
    forward (paper) record accrues, and NO orders are executed — the scheduled
    mode until the forward-eval go-live gate is earned."""
    cfg = load_config()
    setup_logging(cfg)
    if propose_only is None:
        propose_only = bool(os.environ.get("PROPOSE_ONLY"))
    mode = "PROPOSE-ONLY" if propose_only else (
        "DRY-RUN" if cfg.dry_run else "*** LIVE ***")
    log.info("Starting agent cycle [%s]", mode)

    store = Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))

    kill_file = cfg.path(cfg.execution.get("kill_file", "KILL"))
    if kill_active(kill_file):
        log.warning("KILL switch present (%s) — aborting, no trading.", kill_file)
        rid = store.start_run(cfg.dry_run)
        store.finish_run(rid, "killed", {"kill_file": str(kill_file)})
        return 0

    # Market-day guard: the scheduler fires every weekday, but a run on a market
    # holiday would snapshot stale prices. Skip unless FORCE_RUN is set (manual
    # testing / ad-hoc runs).
    if (cfg.execution.get("skip_non_trading_days", True)
            and not os.environ.get("FORCE_RUN") and not is_trading_day()):
        log.info("Not a US market trading day — skipping cycle.")
        rid = store.start_run(cfg.dry_run)
        store.finish_run(rid, "skipped", {"reason": "non-trading day"})
        return 0

    run_id = store.start_run(cfg.dry_run)
    broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run, order_cfg=cfg.execution)
    try:
        broker.login()
        # Overnight fills land on yesterday's orders before today's decisions.
        # Broker READ only; the orders update is audit-only.
        try:
            from src.execution.fills import sync_fills
            sync_fills(store, broker, dry_run=cfg.dry_run)
        except Exception:
            log.exception("fill sync failed (cycle unaffected)")
        acct, positions, frames = gather_inputs(cfg, broker)
        try:    # audit-only: the account state this cycle's decisions were made under
            store.snapshot_account(run_id, "cycle", acct, positions, cfg.dry_run)
        except Exception:
            log.exception("account snapshot failed (cycle unaffected)")
        if propose_only:
            decisions = propose_cycle(cfg, store, run_id, broker, acct,
                                      positions, frames, broker.latest_prices)
            # The forward (paper) record must accrue from scheduled propose
            # runs too — it is the evidence the go-live gate reads. Previously
            # this only ran inside execute_cycle, so human-gated runs left the
            # paper tables empty and the gate could never fire.
            try:
                record_daily_snapshot(cfg, store, frames, broker.latest_prices)
            except Exception:
                log.exception("Daily snapshot/paper-book step failed "
                              "(propose run unaffected)")
            summary = {"proposed": len(decisions),
                       "approved": sum(1 for d in decisions if d.approved),
                       "rejected": sum(1 for d in decisions if not d.approved)}
            store.finish_run(run_id, "proposed", summary)
        else:
            summary = execute_cycle(cfg, store, run_id, broker, acct, positions,
                                    frames, broker.latest_prices)
            store.finish_run(run_id, "ok", summary)
        log.info("Cycle complete [%s]: %s", mode, summary)
        return 0
    except Exception as e:
        log.exception("Cycle aborted")
        store.finish_run(run_id, "error", {"error": str(e)})
        from src.ops.notify import alert
        alert("stockMarket agent cycle failed", f"{type(e).__name__}: {e}")
        return 1
    finally:
        broker.close()


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Run one agent cycle.")
    ap.add_argument("--propose-only", action="store_true",
                    help="propose + snapshot only; never execute orders")
    args = ap.parse_args(argv)
    from src.ops.notify import ping
    ping("agent", "/start")
    rc = run(propose_only=args.propose_only or None)
    ping("agent", "" if rc == 0 else "/fail")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
