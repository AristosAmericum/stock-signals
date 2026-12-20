# Exit Strategy (Position Sell Engine) — Design Spec

**Date:** 2026-07-08
**Status:** Approved (user, this session)

## Problem

The daily cycle's sell logic (`src/strategy/decide.py`) has three price rules
(composite < exit_threshold, fixed stop-loss, fixed take-profit) but real gaps:

1. **Score coverage** — composite exit only fires for tickers in the scored
   universe. With `congress` at weight 0, most held names have no score →
   only SL/TP apply.
2. **Daily-check only** — SL/TP evaluated once per day at cycle time. No
   intraday protection.
3. **No time exit** — an unscored position between −15%/+30% rides forever.
4. **Full-position sells only** — no partial exits, no trailing stop.
5. **All account positions treated the same** — the agent could sell manually
   bought holdings.

(Deliberately out of scope, user-deselected: paper-book exit parity, resting
broker stop orders. Both flagged as pre-go-live follow-ups.)

## Decisions (user-confirmed)

- **Intraday architecture: risk-check loop**, not resting broker stops. A
  lightweight single-shot entrypoint run every ~15 min during market hours by
  cron/launchd. No Quiver pull, no scoring — positions + quotes only.
- **Sell scope: agent-opened positions only.** A ticker is manageable iff it
  has an agent buy order (status submitted/filled, matching the current
  dry_run mode) in the audit `orders` table AND is currently held. Manual
  holdings are never touched. (Consequence: in dry-run, exits only fire for
  tickers previously dry-run-bought; acceptable — dry-run sells are no-ops
  and rule coverage comes from unit tests.)

## Exit rules

Evaluated per manageable position. Full-exit rules checked in priority order,
first match wins; if none fires, scale-out tiers are considered.

| # | Rule | Trigger | Action | Intraday? |
|---|------|---------|--------|-----------|
| 1 | Hard stop | price ≤ avg_cost × (1 − stop_loss_pct) | sell all | yes |
| 2 | Trailing stop | armed once HWM ≥ avg × (1 + trailing_arm_gain_pct); fires when price ≤ HWM × (1 − trailing_stop_pct) | sell all | yes |
| 3 | Composite exit | composite < exit_threshold (existing rule) | sell all | no (needs scores) |
| 4 | Signal loss | ticker absent from scored universe for N consecutive daily runs | sell all | no |
| 5 | Max age | held > max_holding_days | sell all | yes |
| 6 | Scale-out TP | highest unfired tier with gain ≥ tier.gain: sell tier.sell_frac of current qty (frac ≥ 1 → all); one tier per run | partial | yes |

HWM = high-water mark of observed price since entry, persisted.

## Config (`config.yaml`)

```yaml
strategy:
  exit_threshold: -0.10   # unchanged, flat (API tune endpoint keeps working)
  exits:
    stop_loss_pct: 0.15
    trailing_stop_pct: 0.10
    trailing_arm_gain_pct: 0.10
    tp_tiers:
      - {gain: 0.20, sell_frac: 0.5}
      - {gain: 0.40, sell_frac: 1.0}
    max_holding_days: 45
    signal_loss_runs: 10
```

Flat `strategy.stop_loss_pct` / `strategy.take_profit_pct` are REMOVED from
config.yaml but still honored as overrides when present (legacy/API-tune
path): flat `stop_loss_pct` overrides the block's value; flat
`take_profit_pct` overrides `tp_tiers` with a single full-exit tier
`[{gain: tp, sell_frac: 1.0}]`. Resolution lives in one place
(`resolve_exit_cfg` in `src/strategy/exits.py`).

## Components

### `src/strategy/exits.py` (new, pure — no I/O, no store)
- `resolve_exit_cfg(strategy_cfg: dict) -> dict` — merged effective knobs.
- `evaluate_exits(positions, states, prices, exit_cfg, scores=None,
  manageable=None, intraday=False, today=None) -> list[TradeProposal]` —
  the rule table above. Skips rules 3–4 when `intraday=True` or scores absent.
- `sync_states(states, positions, prices, manageable, scored=None,
  today=None) -> (updated_states, deletions)` — pure state transition:
  creates state for newly seen manageable positions (opened_at=today,
  HWM=max(avg, price)), ratchets HWM, updates missed_score_runs (only when
  `scored` is provided, i.e. daily runs), lists states to delete (no longer
  held).
- `TradeProposal` gains `exit_rule: str = ""` (e.g. `stop_loss`,
  `trailing_stop`, `composite_exit`, `signal_loss`, `max_age`, `tp_tier:1`)
  so post-execution state updates know what fired.

### `position_state` table (audit DB, `src/storage/db.py`)
```sql
CREATE TABLE IF NOT EXISTS position_state (
    ticker            TEXT PRIMARY KEY,
    opened_at         TEXT NOT NULL,      -- ISO date first seen held
    high_water_mark   REAL NOT NULL,
    hwm_date          TEXT,
    tp_tiers_fired    INTEGER NOT NULL DEFAULT 0,
    missed_score_runs INTEGER NOT NULL DEFAULT 0,
    updated_at        TEXT NOT NULL
);
```
Store methods: `get_position_states()`, `upsert_position_state(...)`,
`delete_position_state(ticker)`, `agent_opened_tickers(dry_run) -> set`
(distinct tickers with a buy order in submitted/filled status for the mode).

### `src/agent/risk_check.py` (new entrypoint)
`python -m src.agent.risk_check`. Single-shot, crash-proof, no state between
runs beyond DB:
1. KILL file → abort (record run status `killed`).
2. Trading-day + market-hours guard (`is_market_hours()` new in
   `src/agent/market_calendar.py`, 9:30–16:00 America/New_York) unless
   `FORCE_RUN`.
3. `broker.login()`, `positions()`, `account_summary()`; manageable =
   agent-opened ∩ held; quotes via `broker.latest_prices`.
4. `sync_states` (no `scored` arg — intraday never touches score counters),
   persist; `evaluate_exits(intraday=True)`; `Guardrails.vet` (sells pass,
   audited); existing `execute_decisions` (dry-run gated).
5. Post-execution state updates: tier sells bump `tp_tiers_fired`; full
   exits delete state. Run recorded in `runs` table like the daily cycle.

Wrapper script `scripts/run_risk_check.sh` mirroring `run_agent.sh`;
scheduling note (cron every 15 min, market hours) in README of the script
header — actual cron/launchd install is the user's, as with the daily run.

### Daily-cycle integration (`decide.py`, `run.py`)
- `decide()` sell section delegates to `evaluate_exits` (full rule set,
  `intraday=False`); gains optional `states` + `manageable` params
  (None → legacy behavior degrades gracefully: no age/trailing/signal-loss,
  manageable=all, so existing tests keep meaning).
- `vet_proposals` loads states + agent-opened set from store, passes them
  through; `execute_cycle` syncs states (with `scored` = scores index) before
  deciding and applies post-execution state updates after.

## Error handling
- Missing price for a held ticker → rules needing price skip that ticker
  (never sell blind); max-age still fires (price-independent, est_price None
  → broker market sell by quantity is still valid).
- Missing state (first sight) → created by sync before evaluation; HWM
  bootstraps to max(avg_cost, price) so trailing can't misfire on day one.
- Store/state failures in risk_check log + abort that run; next run resyncs
  from broker truth (positions + orders table are authoritative, state is
  derived except HWM/tier counters which resume from last persisted value).

## Testing
- `tests/test_exits.py` — pure rule table: each rule fires/holds at
  boundaries, priority order, trailing arm/fire sequence, tier state machine
  (one tier per run, frac≥1 sells rest), intraday skips rules 3–4,
  manageable filter, missing-price behavior, sync_states transitions,
  resolve_exit_cfg legacy overrides.
- `tests/test_risk_check.py` — risk cycle with dry-run fake broker + tmp
  store, no network (mirrors test_pipeline.py): end-to-end fire of stop-loss
  + tier sell, state persistence across two cycles, KILL/market-hours guards.
- Storage tests: position_state CRUD + agent_opened_tickers mode filter.
- Existing tests updated where flat stop_loss/take_profit config moved.
