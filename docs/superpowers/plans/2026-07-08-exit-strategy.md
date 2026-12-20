# Exit Strategy Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a proper position-exit engine: pure rule module (hard stop, trailing stop, scale-out take-profit tiers, signal-loss exit, max-age exit, existing composite exit), persisted per-position state, and an intraday risk-check entrypoint — selling only agent-opened positions.

**Architecture:** `src/strategy/exits.py` is a pure, I/O-free rule module; `position_state` (audit SQLite) persists high-water mark / tier / score-miss counters; `src/agent/risk_check.py` is a single-shot intraday entrypoint (cron every ~15 min in market hours) that applies price-based rules only; the daily cycle (`decide()` / `run.py`) delegates its sell section to the same module with the full rule set.

**Tech Stack:** Python 3.13, pytest, sqlite3, existing repo modules (`src/storage/db.py` Store, `src/risk/guardrails.py`, `src/execution/robinhood.py` broker). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-07-08-exit-strategy-design.md` (read it first).

## Global Constraints

- NEVER flip `DRY_RUN`/`dry_run` to false or weaken write-gating; all order writes stay behind the broker's dry_run gate (`src/execution/robinhood.py`).
- Sells are never blocked by guardrails (existing invariant — keep it).
- Tests must run with NO network: `python -m pytest tests/ -q` from repo root, venv at `.venv` (`source .venv/bin/activate`).
- Follow existing code style: module docstring explaining WHY, plain dicts over dataclasses for row-shaped data, `log = logging.getLogger("agent...")`.
- Commit after each task with a conventional-commit message ending in the repo's standard trailer:
  `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`
- Repo has NO remote — never push.

## Execution Waves (for parallel dispatch)

- **Wave 1 (parallel):** Task 1 (exits.py) ∥ Task 2 (position_state storage)
- **Wave 2 (parallel, after wave 1):** Task 3 (daily-cycle wiring + config) ∥ Task 4 (risk_check entrypoint)
- **Wave 3:** full-suite verification + docs

File-conflict note: Task 1 touches `src/strategy/decide.py` (dataclass only) and Task 3 touches its `decide()` body — wave separation prevents collisions. Task 3 and Task 4 touch disjoint files (Task 3: decide.py/run.py/config.yaml; Task 4: market_calendar.py/risk_check.py/scripts/).

---

### Task 1: Pure exit-rule module `src/strategy/exits.py`

**Files:**
- Create: `src/strategy/exits.py`
- Modify: `src/strategy/decide.py` (ONLY the `TradeProposal` dataclass — add one field; do not touch `decide()`)
- Create: `tests/test_exits.py`

**Interfaces:**
- Consumes: `TradeProposal` from `src/strategy/decide.py`.
- Produces (later tasks rely on these exact signatures):
  - `resolve_exit_cfg(strategy_cfg: dict) -> dict`
  - `evaluate_exits(positions: dict, states: dict, prices: dict, exit_cfg: dict, scores=None, manageable: set | None = None, intraday: bool = False, today: str | None = None) -> list[TradeProposal]`
  - `sync_states(states: dict, positions: dict, prices: dict, manageable: set, scored: set | None = None, today: str | None = None) -> tuple[dict, list[str]]`
  - `TradeProposal.exit_rule: str = ""` (values: `"stop_loss"`, `"trailing_stop"`, `"composite_exit"`, `"signal_loss"`, `"max_age"`, `"tp_tier:<n>"` where `<n>` is the 1-based tier index)

`positions` is the broker shape: `{ticker: {"quantity": float, "price": float, "average_buy_price": float, "equity": float}}`. `states` is the position_state shape: `{ticker: {"opened_at": "YYYY-MM-DD", "high_water_mark": float, "hwm_date": str|None, "tp_tiers_fired": int, "missed_score_runs": int}}`. `scores` is a pandas DataFrame indexed by ticker with a `composite` column, or None.

- [ ] **Step 1: Add `exit_rule` field to TradeProposal**

In `src/strategy/decide.py`, the dataclass currently ends with `reason: str = ""`. Add one field after it:

```python
@dataclass
class TradeProposal:
    ticker: str
    side: str               # 'buy' | 'sell'
    composite: float
    target_usd: float = 0.0  # desired notional (buys)
    quantity: float = 0.0    # shares (sells)
    est_price: float | None = None
    reason: str = ""
    exit_rule: str = ""      # which exit rule fired (sells): stop_loss | trailing_stop | composite_exit | signal_loss | max_age | tp_tier:<n>
```

- [ ] **Step 2: Write failing tests** (`tests/test_exits.py`)

Cover (write ALL of these; the code below shows the pattern — extend it to every listed case):

- `resolve_exit_cfg`: defaults when `exits` block absent; block values used; flat `stop_loss_pct` overrides block; flat `take_profit_pct` overrides tp_tiers with `[{"gain": tp, "sell_frac": 1.0}]`; `exit_threshold` picked up from flat key.
- hard stop fires at exactly `avg*(1-sl)` (<=), not above.
- trailing: not armed below arm gain (no fire even on big drop from HWM); armed + fires when `price <= hwm*(1-trail)`; armed + holds above the line.
- composite exit fires when composite < threshold and `intraday=False`; skipped when `intraday=True`; skipped when scores None or ticker unscored.
- signal loss fires at `missed_score_runs >= signal_loss_runs`, skipped intraday.
- max age fires when `(today - opened_at).days > max_holding_days`; works with `prices` missing the ticker (est_price None); fires intraday too.
- priority: position that trips BOTH hard stop and a TP tier → single stop_loss full sell, no tier proposal.
- tiers: gain past tier 1 only → sell `qty*0.5`, `exit_rule="tp_tier:1"`; `tp_tiers_fired=1` and gain past tier 2 → sell ALL remaining qty (frac 1.0), `exit_rule="tp_tier:2"`; gain past BOTH tiers with none fired → only tier 2 (highest met) fires this run, full qty; `tp_tiers_fired=2` → nothing.
- manageable filter: ticker not in `manageable` set produces no proposal even if stop tripped; `manageable=None` → all positions eligible.
- missing price + missing state: no price-based proposals, no crash.
- zero/negative quantity positions skipped.
- `sync_states`: new manageable position gets state `opened_at=today`, `hwm=max(avg, price)`, zeroed counters; existing state HWM ratchets up (never down) and `hwm_date` updates only on new high; `scored` given → `missed_score_runs` resets to 0 when present, +1 when absent; `scored=None` (intraday) → counter untouched; state for no-longer-held ticker lands in deletions; non-manageable held ticker gets no state.

Test style — plain dict fixtures, no network:

```python
import pandas as pd
import pytest

from src.strategy.exits import evaluate_exits, resolve_exit_cfg, sync_states

CFG = {
    "exit_threshold": -0.10,
    "exits": {
        "stop_loss_pct": 0.15,
        "trailing_stop_pct": 0.10,
        "trailing_arm_gain_pct": 0.10,
        "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5},
                     {"gain": 0.40, "sell_frac": 1.0}],
        "max_holding_days": 45,
        "signal_loss_runs": 10,
    },
}


def _pos(qty=10.0, avg=100.0, price=100.0):
    return {"quantity": qty, "price": price, "average_buy_price": avg, "equity": qty * price}


def _state(opened="2026-07-01", hwm=100.0, tiers=0, missed=0):
    return {"opened_at": opened, "high_water_mark": hwm, "hwm_date": opened,
            "tp_tiers_fired": tiers, "missed_score_runs": missed}


def test_hard_stop_fires_at_boundary():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 85.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    p = props[0]
    assert (p.side, p.exit_rule, p.quantity) == ("sell", "stop_loss", 10.0)


def test_hard_stop_holds_above_boundary():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 85.01}, ecfg, today="2026-07-08")
    assert props == []
```

- [ ] **Step 3: Run tests, verify failure**

Run: `python -m pytest tests/test_exits.py -q`
Expected: FAIL/ERROR with `ModuleNotFoundError: No module named 'src.strategy.exits'`

- [ ] **Step 4: Implement `src/strategy/exits.py`**

```python
"""Position-exit rules: the single source of truth for WHEN we sell.

Pure module — no I/O, no store, no broker. Callers (the daily cycle's
decide() and the intraday risk_check entrypoint) fetch positions/prices/state,
call evaluate_exits, and persist state transitions from sync_states.

Rule table (full-exit rules in priority order, first match wins; scale-out
take-profit tiers are considered only when no full exit fired):

  1. stop_loss       price <= avg_cost * (1 - stop_loss_pct)
  2. trailing_stop   armed once HWM >= avg * (1 + trailing_arm_gain_pct),
                     fires when price <= HWM * (1 - trailing_stop_pct)
  3. composite_exit  composite < exit_threshold      (daily only — needs scores)
  4. signal_loss     unscored for N consecutive daily runs (daily only)
  5. max_age         held longer than max_holding_days
  6. tp_tier:<n>     highest unfired tier whose gain is met; sells
                     sell_frac of current qty (frac >= 1 -> everything);
                     at most one tier per run

`manageable` restricts exits to agent-opened tickers (we never sell manual
holdings); None means "all" (legacy decide() behavior in old tests).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from src.strategy.decide import TradeProposal

DEFAULTS = {
    "stop_loss_pct": 0.15,
    "trailing_stop_pct": 0.10,
    "trailing_arm_gain_pct": 0.10,
    "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5},
                 {"gain": 0.40, "sell_frac": 1.0}],
    "max_holding_days": 45,
    "signal_loss_runs": 10,
    "exit_threshold": -0.10,
}


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def resolve_exit_cfg(strategy_cfg: dict) -> dict:
    """Effective exit knobs: defaults <- strategy.exits block <- legacy flat
    keys. Flat stop_loss_pct/take_profit_pct still win when present so the API
    tune endpoint (which sets the flat keys) keeps working."""
    cfg = dict(DEFAULTS)
    cfg.update(strategy_cfg.get("exits") or {})
    if strategy_cfg.get("stop_loss_pct") is not None:
        cfg["stop_loss_pct"] = float(strategy_cfg["stop_loss_pct"])
    if strategy_cfg.get("take_profit_pct") is not None:
        cfg["tp_tiers"] = [{"gain": float(strategy_cfg["take_profit_pct"]),
                            "sell_frac": 1.0}]
    if strategy_cfg.get("exit_threshold") is not None:
        cfg["exit_threshold"] = float(strategy_cfg["exit_threshold"])
    return cfg


def _held_days(opened_at: str | None, today: str) -> int | None:
    if not opened_at:
        return None
    try:
        return (date.fromisoformat(today) - date.fromisoformat(opened_at[:10])).days
    except ValueError:
        return None


def _sell(tkr: str, qty: float, price: float | None, comp: float | None,
          rule: str, reason: str) -> TradeProposal:
    return TradeProposal(ticker=tkr, side="sell", composite=comp or 0.0,
                         quantity=qty, est_price=price, reason=reason,
                         exit_rule=rule)


def evaluate_exits(positions: dict, states: dict, prices: dict, exit_cfg: dict,
                   scores=None, manageable: set | None = None,
                   intraday: bool = False, today: str | None = None
                   ) -> list[TradeProposal]:
    today = today or _today()
    out: list[TradeProposal] = []
    sl = float(exit_cfg.get("stop_loss_pct") or 0)
    trail = float(exit_cfg.get("trailing_stop_pct") or 0)
    arm = float(exit_cfg.get("trailing_arm_gain_pct") or 0)
    tiers = list(exit_cfg.get("tp_tiers") or [])
    max_days = exit_cfg.get("max_holding_days")
    loss_runs = exit_cfg.get("signal_loss_runs")
    exit_th = exit_cfg.get("exit_threshold")

    for tkr, pos in positions.items():
        if manageable is not None and tkr not in manageable:
            continue
        qty = float(pos.get("quantity", 0) or 0)
        if qty <= 0:
            continue
        st = states.get(tkr) or {}
        avg = pos.get("average_buy_price")
        avg = float(avg) if avg else None
        price = prices.get(tkr) or pos.get("price")
        price = float(price) if price else None
        comp = None
        if scores is not None and tkr in getattr(scores, "index", []):
            comp = float(scores.loc[tkr, "composite"])

        # ---- full-exit rules, priority order ----
        rule = reason = None
        if sl and avg and price and price <= avg * (1 - sl):
            rule, reason = "stop_loss", f"stop-loss: {price} <= {avg}*(1-{sl})"
        if rule is None and trail and avg and price:
            hwm = float(st.get("high_water_mark") or 0)
            armed = arm <= 0 or (hwm and hwm >= avg * (1 + arm))
            if armed and hwm and price <= hwm * (1 - trail):
                rule, reason = "trailing_stop", \
                    f"trailing-stop: {price} <= hwm {hwm}*(1-{trail})"
        if rule is None and not intraday and exit_th is not None \
                and comp is not None and comp < float(exit_th):
            rule, reason = "composite_exit", \
                f"composite {comp:.2f} < exit {exit_th}"
        if rule is None and not intraday and loss_runs \
                and int(st.get("missed_score_runs") or 0) >= int(loss_runs):
            rule, reason = "signal_loss", \
                f"unscored for {st.get('missed_score_runs')} runs (>= {loss_runs})"
        if rule is None and max_days is not None:
            held = _held_days(st.get("opened_at"), today)
            if held is not None and held > int(max_days):
                rule, reason = "max_age", \
                    f"held {held}d > max_holding_days {max_days}"
        if rule:
            out.append(_sell(tkr, qty, price, comp, rule, reason))
            continue

        # ---- scale-out take-profit tiers (no full exit fired) ----
        if not (tiers and avg and price):
            continue
        fired = int(st.get("tp_tiers_fired") or 0)
        best = None
        for i, tier in enumerate(tiers, start=1):
            if i <= fired:
                continue
            if price >= avg * (1 + float(tier["gain"])):
                best = (i, tier)
        if best:
            i, tier = best
            frac = float(tier.get("sell_frac", 1.0))
            sell_qty = qty if frac >= 1.0 else qty * frac
            out.append(_sell(tkr, sell_qty, price, comp, f"tp_tier:{i}",
                             f"take-profit tier {i}: {price} >= "
                             f"{avg}*(1+{tier['gain']}), sell {frac:.0%}"))
    return out


def sync_states(states: dict, positions: dict, prices: dict, manageable: set,
                scored: set | None = None, today: str | None = None
                ) -> tuple[dict, list[str]]:
    """Pure state transition for position_state rows. Returns (updated_states,
    tickers_to_delete). `scored` is the daily scored-universe ticker set; pass
    None on intraday runs so missed_score_runs only advances once per day."""
    today = today or _today()
    updated: dict = {}
    for tkr, pos in positions.items():
        if tkr not in manageable or float(pos.get("quantity", 0) or 0) <= 0:
            continue
        price = prices.get(tkr) or pos.get("price")
        price = float(price) if price else None
        avg = float(pos.get("average_buy_price") or 0) or None
        st = dict(states.get(tkr) or {})
        if not st:
            st = {"opened_at": today,
                  "high_water_mark": max(p for p in (avg, price) if p) if (avg or price) else 0.0,
                  "hwm_date": today, "tp_tiers_fired": 0, "missed_score_runs": 0}
        if price and price > float(st.get("high_water_mark") or 0):
            st["high_water_mark"] = price
            st["hwm_date"] = today
        if scored is not None:
            st["missed_score_runs"] = 0 if tkr in scored \
                else int(st.get("missed_score_runs") or 0) + 1
        updated[tkr] = st
    deletions = [t for t in states
                 if t not in positions
                 or float(positions[t].get("quantity", 0) or 0) <= 0]
    return updated, deletions
```

- [ ] **Step 5: Run tests, verify pass**

Run: `python -m pytest tests/test_exits.py -q`
Expected: all PASS

- [ ] **Step 6: Full suite sanity**

Run: `python -m pytest tests/ -q`
Expected: no regressions (the dataclass field has a default; nothing else changed).

- [ ] **Step 7: Commit**

```bash
git add src/strategy/exits.py src/strategy/decide.py tests/test_exits.py
git commit -m "feat(strategy): pure exit-rule engine (stop/trailing/tiers/age/signal-loss)

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: `position_state` table + Store methods

**Files:**
- Modify: `src/storage/db.py` (append table to SCHEMA string; add methods to Store)
- Create: `tests/test_position_state.py`

**Interfaces:**
- Consumes: nothing new.
- Produces (later tasks rely on these exact signatures):
  - `Store.get_position_states() -> dict` — `{ticker: {"opened_at", "high_water_mark", "hwm_date", "tp_tiers_fired", "missed_score_runs"}}`
  - `Store.upsert_position_state(ticker: str, state: dict) -> None` — `state` uses the same keys; missing keys keep existing values (COALESCE)
  - `Store.delete_position_state(ticker: str) -> None`
  - `Store.increment_tp_tier(ticker: str, tier: int) -> None` — sets `tp_tiers_fired = MAX(tp_tiers_fired, tier)`
  - `Store.agent_opened_tickers(dry_run: bool) -> set[str]` — distinct upper-case tickers with a buy order `status IN ('submitted','filled')` and matching `dry_run`

- [ ] **Step 1: Write failing tests** (`tests/test_position_state.py`)

```python
import pytest

from src.storage.db import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite")


def test_position_state_roundtrip(store):
    store.upsert_position_state("aaa", {
        "opened_at": "2026-07-01", "high_water_mark": 110.0,
        "hwm_date": "2026-07-05", "tp_tiers_fired": 1, "missed_score_runs": 2})
    states = store.get_position_states()
    assert set(states) == {"AAA"}
    st = states["AAA"]
    assert st["opened_at"] == "2026-07-01"
    assert st["high_water_mark"] == 110.0
    assert st["tp_tiers_fired"] == 1
    assert st["missed_score_runs"] == 2


def test_upsert_partial_keeps_existing(store):
    store.upsert_position_state("AAA", {
        "opened_at": "2026-07-01", "high_water_mark": 110.0})
    store.upsert_position_state("AAA", {"high_water_mark": 120.0})
    st = store.get_position_states()["AAA"]
    assert st["high_water_mark"] == 120.0
    assert st["opened_at"] == "2026-07-01"      # untouched
    assert st["tp_tiers_fired"] == 0


def test_delete_position_state(store):
    store.upsert_position_state("AAA", {"opened_at": "2026-07-01",
                                        "high_water_mark": 1.0})
    store.delete_position_state("AAA")
    assert store.get_position_states() == {}


def test_increment_tp_tier_monotonic(store):
    store.upsert_position_state("AAA", {"opened_at": "2026-07-01",
                                        "high_water_mark": 1.0})
    store.increment_tp_tier("AAA", 2)
    store.increment_tp_tier("AAA", 1)   # lower tier must not regress the counter
    assert store.get_position_states()["AAA"]["tp_tiers_fired"] == 2


def test_agent_opened_tickers_filters_mode_side_status(store):
    rid = store.start_run(dry_run=True)
    store.record_order(rid, "AAA", "buy", 0, 10.0, 50.0, "market", "submitted", True)
    store.record_order(rid, "BBB", "buy", 0, 10.0, 50.0, "market", "rejected", True)
    store.record_order(rid, "CCC", "sell", 5, 10.0, 50.0, "market", "submitted", True)
    store.record_order(rid, "DDD", "buy", 0, 10.0, 50.0, "market", "filled", False)
    assert store.agent_opened_tickers(dry_run=True) == {"AAA"}
    assert store.agent_opened_tickers(dry_run=False) == {"DDD"}
```

- [ ] **Step 2: Run tests, verify failure**

Run: `python -m pytest tests/test_position_state.py -q`
Expected: FAIL with `AttributeError: 'Store' object has no attribute 'upsert_position_state'`

- [ ] **Step 3: Implement**

Append to the `SCHEMA` string in `src/storage/db.py` (before the closing `"""`):

```sql
-- Per-position exit-engine state (agent-opened positions only). Derived from
-- broker truth except the ratcheting counters (HWM, tiers, score misses),
-- which must survive between runs. See src/strategy/exits.py.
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

Add methods to `Store` (new section after the paper-book methods):

```python
    # ---- exit-engine position state ----
    def get_position_states(self) -> dict:
        """ticker -> {opened_at, high_water_mark, hwm_date, tp_tiers_fired,
        missed_score_runs}."""
        with self._conn() as c:
            return {r["ticker"]: {
                        "opened_at": r["opened_at"],
                        "high_water_mark": r["high_water_mark"],
                        "hwm_date": r["hwm_date"],
                        "tp_tiers_fired": r["tp_tiers_fired"],
                        "missed_score_runs": r["missed_score_runs"]}
                    for r in c.execute("SELECT * FROM position_state").fetchall()}

    def upsert_position_state(self, ticker: str, state: dict) -> None:
        """Insert/update one state row; keys absent from `state` keep their
        existing values (COALESCE), so partial updates are safe."""
        with self._conn() as c:
            c.execute(
                "INSERT INTO position_state (ticker, opened_at, high_water_mark,"
                " hwm_date, tp_tiers_fired, missed_score_runs, updated_at)"
                " VALUES (?, ?, ?, ?, COALESCE(?, 0), COALESCE(?, 0), ?)"
                " ON CONFLICT(ticker) DO UPDATE SET"
                " opened_at=COALESCE(excluded.opened_at, opened_at),"
                " high_water_mark=COALESCE(excluded.high_water_mark, high_water_mark),"
                " hwm_date=COALESCE(excluded.hwm_date, hwm_date),"
                " tp_tiers_fired=COALESCE(?, tp_tiers_fired),"
                " missed_score_runs=COALESCE(?, missed_score_runs),"
                " updated_at=excluded.updated_at",
                (ticker.upper(), state.get("opened_at"),
                 state.get("high_water_mark"), state.get("hwm_date"),
                 state.get("tp_tiers_fired"), state.get("missed_score_runs"),
                 _now(),
                 state.get("tp_tiers_fired"), state.get("missed_score_runs")))

    def delete_position_state(self, ticker: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM position_state WHERE ticker=?",
                      (ticker.upper(),))

    def increment_tp_tier(self, ticker: str, tier: int) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE position_state SET tp_tiers_fired=MAX(tp_tiers_fired, ?),"
                " updated_at=? WHERE ticker=?",
                (int(tier), _now(), ticker.upper()))

    def agent_opened_tickers(self, dry_run: bool) -> set[str]:
        """Tickers the agent itself bought (mode-matched) — the only positions
        the exit engine may sell. Manual holdings never appear here."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT DISTINCT ticker FROM orders WHERE side='buy'"
                " AND status IN ('submitted','filled') AND dry_run=?",
                (int(dry_run),)).fetchall()
            return {r["ticker"].upper() for r in rows}
```

NOTE the upsert: `INSERT ... VALUES` needs NOT NULL `opened_at`/`high_water_mark` on first insert — tests always provide them on creation; the COALESCE(?, 0) in VALUES covers counters. If `opened_at` is None on a fresh insert sqlite will raise — that is intended (state creation must set it).

- [ ] **Step 4: Run tests, verify pass**

Run: `python -m pytest tests/test_position_state.py -q`
Expected: all PASS

- [ ] **Step 5: Full suite sanity**

Run: `python -m pytest tests/ -q`
Expected: no regressions.

- [ ] **Step 6: Commit**

```bash
git add src/storage/db.py tests/test_position_state.py
git commit -m "feat(storage): position_state table + agent_opened_tickers for exit engine

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: Daily-cycle wiring (`decide()` delegation, state sync, config)

**Files:**
- Modify: `src/strategy/decide.py` (`decide()` body — sell section)
- Modify: `src/agent/run.py` (`vet_proposals`, `execute_cycle`, new `apply_exit_state_updates` helper)
- Modify: `config.yaml` (strategy block)
- Modify: `tests/test_pipeline.py` (only if assertions break — see Step 5)
- Create: `tests/test_decide_exits.py`

**Interfaces:**
- Consumes (from Task 1): `resolve_exit_cfg`, `evaluate_exits`, `sync_states`, `TradeProposal.exit_rule`. From Task 2: `Store.get_position_states`, `upsert_position_state`, `delete_position_state`, `increment_tp_tier`, `agent_opened_tickers`.
- Produces: `decide(scores, positions, portfolio_value, prices, strategy_cfg, risk_cfg, states: dict | None = None, manageable: set | None = None)` — extended signature, old positional calls still valid. `apply_exit_state_updates(store, decisions, order_ids)` is internal to run.py (also used by Task 4's risk_check via import — exact name matters).

- [ ] **Step 1: Update `config.yaml` strategy block**

Replace:

```yaml
strategy:
  top_n: 10            # max buy candidates considered per run
  buy_threshold: 0.30  # composite must exceed this to buy
  exit_threshold: -0.10  # sell a held name if composite falls below this
  stop_loss_pct: 0.15
  take_profit_pct: 0.30
```

with:

```yaml
strategy:
  top_n: 10            # max buy candidates considered per run
  buy_threshold: 0.30  # composite must exceed this to buy
  exit_threshold: -0.10  # sell a held name if composite falls below this
  # Exit engine (src/strategy/exits.py). Flat stop_loss_pct/take_profit_pct
  # keys (e.g. set via the API tune endpoint) still override this block.
  exits:
    stop_loss_pct: 0.15          # hard stop vs avg cost -> full exit
    trailing_stop_pct: 0.10      # drop from high-water mark -> full exit
    trailing_arm_gain_pct: 0.10  # trailing arms only after this gain vs avg
    tp_tiers:                    # scale-out take-profit (one tier per run)
      - {gain: 0.20, sell_frac: 0.5}
      - {gain: 0.40, sell_frac: 1.0}
    max_holding_days: 45         # calendar-days age limit -> full exit
    signal_loss_runs: 10         # consecutive unscored daily runs -> full exit
```

- [ ] **Step 2: Write failing tests** (`tests/test_decide_exits.py`)

```python
import pandas as pd

from src.strategy.decide import decide

STRAT = {
    "buy_threshold": 0.3, "exit_threshold": -0.1, "top_n": 5,
    "exits": {"stop_loss_pct": 0.15, "trailing_stop_pct": 0.10,
              "trailing_arm_gain_pct": 0.10,
              "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5},
                           {"gain": 0.40, "sell_frac": 1.0}],
              "max_holding_days": 45, "signal_loss_runs": 10},
}
RISK = {"max_position_usd": 50}
EMPTY = pd.DataFrame(columns=["composite"])


def _pos(qty=10.0, avg=100.0, price=100.0):
    return {"quantity": qty, "price": price, "average_buy_price": avg,
            "equity": qty * price}


def test_stop_loss_sell_proposed_with_exit_rule():
    props = decide(EMPTY, {"AAA": _pos(price=80.0)}, 1000.0, {"AAA": 80.0},
                   STRAT, RISK)
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1 and sells[0].exit_rule == "stop_loss"


def test_manageable_filter_blocks_manual_holdings():
    props = decide(EMPTY, {"AAA": _pos(price=80.0)}, 1000.0, {"AAA": 80.0},
                   STRAT, RISK, states={}, manageable=set())
    assert [p for p in props if p.side == "sell"] == []


def test_composite_exit_still_works():
    scores = pd.DataFrame({"composite": [-0.5]}, index=["AAA"])
    props = decide(scores, {"AAA": _pos()}, 1000.0, {"AAA": 100.0},
                   STRAT, RISK)
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1 and sells[0].exit_rule == "composite_exit"


def test_trailing_stop_uses_state_hwm():
    st = {"AAA": {"opened_at": "2026-06-01", "high_water_mark": 130.0,
                  "hwm_date": "2026-07-01", "tp_tiers_fired": 2,
                  "missed_score_runs": 0}}
    props = decide(EMPTY, {"AAA": _pos(price=116.0)}, 1000.0, {"AAA": 116.0},
                   STRAT, RISK, states=st, manageable={"AAA"})
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1 and sells[0].exit_rule == "trailing_stop"


def test_legacy_flat_keys_still_drive_exits():
    strat = {"buy_threshold": 0.3, "exit_threshold": -0.1, "top_n": 5,
             "stop_loss_pct": 0.15, "take_profit_pct": 0.30}
    props = decide(EMPTY, {"AAA": _pos(price=131.0)}, 1000.0, {"AAA": 131.0},
                   strat, RISK)
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1
    assert sells[0].exit_rule == "tp_tier:1" and sells[0].quantity == 10.0
```

- [ ] **Step 3: Run tests, verify failure**

Run: `python -m pytest tests/test_decide_exits.py -q`
Expected: FAIL (`decide()` has no `states`/`manageable` params; `exit_rule` empty)

- [ ] **Step 4: Rewrite `decide()` sell section**

In `src/strategy/decide.py`, replace the whole `decide()` function with:

```python
def decide(scores, positions: dict, portfolio_value: float, prices: dict,
           strategy_cfg: dict, risk_cfg: dict, states: dict | None = None,
           manageable: set | None = None) -> list[TradeProposal]:
    from src.strategy.exits import evaluate_exits, resolve_exit_cfg

    buy_th = float(strategy_cfg.get("buy_threshold", 0.3))
    top_n = int(strategy_cfg.get("top_n", 10))
    max_pos = float(risk_cfg.get("max_position_usd", 50))

    held = set(positions)
    proposals: list[TradeProposal] = []

    # ---- SELLS (exits / risk reduction) — single source of truth: exits.py ----
    proposals += evaluate_exits(positions, states or {}, prices,
                                resolve_exit_cfg(strategy_cfg), scores=scores,
                                manageable=manageable, intraday=False)

    # ---- BUYS (new names only in v1) ----
    if scores is not None and not scores.empty and "composite" in scores.columns:
        cands = scores[scores["composite"] > buy_th]
        cands = cands[~cands.index.isin(held)]
        for tkr, row in cands.head(top_n).iterrows():
            price = prices.get(tkr)
            if not price or price <= 0:
                continue
            comp = float(row["composite"])
            target = max_pos * min(max(comp, 0.0), 1.0)
            if target <= 0:
                continue
            proposals.append(TradeProposal(
                ticker=tkr, side="buy", composite=comp,
                target_usd=target, est_price=price,
                reason=f"composite {comp:.2f} > buy {buy_th}"))

    return proposals
```

Local import avoids a circular import (`exits.py` imports `TradeProposal` from `decide.py`). Update the module docstring's "v1 rules" sell bullet to point at `exits.py`.

- [ ] **Step 5: Wire state sync + post-execution updates in `src/agent/run.py`**

(a) In `vet_proposals`, load state and pass through. Replace the `proposals = decide(...)` call:

```python
    states = store.get_position_states()
    manageable = store.agent_opened_tickers(cfg.dry_run) & set(positions)
    proposals = decide(scores, positions, acct["portfolio_value"], prices,
                       cfg.strategy, cfg.risk, states=states,
                       manageable=manageable)
```

(b) Add a helper near `execute_decisions`:

```python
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
            tier = int(p.exit_rule.split(":", 1)[1])
            frac_full = tier >= 1 and p.quantity > 0  # tier sells may be full (last tier)
            store.increment_tp_tier(p.ticker, tier)
        else:
            store.delete_position_state(p.ticker)
```

Import `sync_states` at the top of run.py: `from src.strategy.exits import sync_states`.

(c) In `execute_cycle`, sync state BEFORE proposing and apply updates AFTER executing:

```python
def execute_cycle(cfg, store: Store, run_id: int, broker, acct: dict,
                  positions: dict, frames: dict, price_fn) -> dict:
    """Autonomous core cycle: propose (score -> decide -> vet) then immediately
    execute every approved decision. The propose/execute split lets the API
    insert a human gate between the two halves; here they run back-to-back so
    behavior (and tests) match the original inline implementation."""
    # Refresh exit-engine state (HWM / score-miss counters) from today's data
    # before deciding, so trailing stops + signal-loss exits see current truth.
    try:
        scores_for_sync = score_universe(frames, cfg.scoring)
        prices_for_sync = price_fn(sorted(positions)) if positions else {}
        sync_position_states(store, positions, prices_for_sync, cfg.dry_run,
                             scored=set(scores_for_sync.index))
    except Exception:
        log.exception("Exit-state sync failed (cycle continues, stale state)")
    decisions = propose_cycle(cfg, store, run_id, broker, acct, positions,
                              frames, price_fn)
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
```

NOTE: `score_universe` runs twice (sync + propose). Acceptable — pure pandas over already-pulled frames, no network. Do NOT restructure propose_cycle's contract in this task.

Remove the stray `frac_full` line if you copied it verbatim — it is dead; keep `apply_exit_state_updates` minimal:

```python
        if p.exit_rule.startswith("tp_tier:"):
            store.increment_tp_tier(p.ticker, int(p.exit_rule.split(":", 1)[1]))
        else:
            store.delete_position_state(p.ticker)
```

- [ ] **Step 6: Run new tests + full suite**

Run: `python -m pytest tests/test_decide_exits.py tests/test_exits.py -q`
Expected: PASS

Run: `python -m pytest tests/ -q`
Expected: check `tests/test_pipeline.py` and any test asserting on `decide()` sells — the old flat-key behavior is preserved via `resolve_exit_cfg` fallback, so failures should be rare. If a test asserts exact sell `reason` strings, update the expected strings to the new exits.py messages. Do not weaken assertions — update them to the new exact values.

- [ ] **Step 7: Commit**

```bash
git add src/strategy/decide.py src/agent/run.py config.yaml tests/test_decide_exits.py tests/test_pipeline.py
git commit -m "feat(strategy): daily cycle delegates sells to exit engine + persisted state

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: Intraday risk-check entrypoint

**Files:**
- Modify: `src/agent/market_calendar.py` (add `is_market_hours`)
- Create: `src/agent/risk_check.py`
- Create: `scripts/run_risk_check.sh` (chmod +x)
- Create: `tests/test_risk_check.py`

**Interfaces:**
- Consumes (Task 1): `evaluate_exits`, `resolve_exit_cfg`, `sync_states`. (Task 2): Store position-state methods + `agent_opened_tickers`. Existing: `Guardrails`, `RiskContext` (`src/risk/guardrails.py`), `execute_decisions` + `setup_logging` (`src/agent/run.py` — import them; note run.py may also define `sync_position_states`/`apply_exit_state_updates` from Task 3; if present, REUSE them instead of redefining. If Task 3 hasn't landed yet in your branch, define local equivalents in risk_check.py and leave a `# TODO(wave3): dedupe with run.py` marker), `kill_active`, `is_trading_day`, `RobinhoodBroker`, `Store`, `load_config`.
- Produces:
  - `is_market_hours(now: datetime | None = None) -> bool` in market_calendar.py
  - `risk_cycle(cfg, store, run_id, broker, acct, positions, prices) -> dict` (testable core, no network decisions inside)
  - `main() -> int`; `python -m src.agent.risk_check` entrypoint

- [ ] **Step 1: Write failing tests** (`tests/test_risk_check.py`)

Look at `tests/test_pipeline.py` first and copy its fake-broker pattern. Tests:

```python
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src.agent.market_calendar import is_market_hours
from src.agent.risk_check import risk_cycle
from src.storage.db import Store

ET = ZoneInfo("America/New_York")


def test_market_hours_boundaries():
    assert is_market_hours(datetime(2026, 7, 8, 10, 0, tzinfo=ET))          # Wed mid-day
    assert not is_market_hours(datetime(2026, 7, 8, 9, 29, tzinfo=ET))      # pre-open
    assert is_market_hours(datetime(2026, 7, 8, 9, 30, tzinfo=ET))          # open
    assert not is_market_hours(datetime(2026, 7, 8, 16, 0, tzinfo=ET))      # close
    assert not is_market_hours(datetime(2026, 7, 11, 12, 0, tzinfo=ET))     # Saturday


class FakeBroker:
    """Dry-run-shaped broker: records sells, never touches network."""
    def __init__(self):
        self.sells = []

    def place_sell(self, ticker, quantity):
        self.sells.append((ticker, quantity))
        return {"status": "dry_run", "id": None}

    def place_buy(self, ticker, usd):
        raise AssertionError("risk check must never buy")


class Cfg:
    """Minimal cfg stand-in matching the attributes risk_cycle reads."""
    dry_run = True
    strategy = {"exit_threshold": -0.1,
                "exits": {"stop_loss_pct": 0.15, "trailing_stop_pct": 0.10,
                          "trailing_arm_gain_pct": 0.10,
                          "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5}],
                          "max_holding_days": 45, "signal_loss_runs": 10}}
    risk = {}
    execution = {"order_type": "market"}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "risk.sqlite")


def _seed_agent_buy(store, ticker):
    rid = store.start_run(dry_run=True)
    store.record_order(rid, ticker, "buy", 0, 100.0, 50.0, "market",
                       "submitted", True)
    return rid


def test_stop_loss_fires_only_for_agent_opened(store):
    _seed_agent_buy(store, "AAA")
    positions = {
        "AAA": {"quantity": 5.0, "price": 80.0, "average_buy_price": 100.0, "equity": 400.0},
        "MAN": {"quantity": 5.0, "price": 10.0, "average_buy_price": 100.0, "equity": 50.0},
    }
    broker = FakeBroker()
    rid = store.start_run(dry_run=True)
    acct = {"portfolio_value": 1000.0, "buying_power": 100.0}
    summary = risk_cycle(Cfg(), store, rid, broker, acct, positions,
                         {"AAA": 80.0, "MAN": 10.0})
    assert broker.sells == [("AAA", 5.0)]        # MAN (manual) untouched
    assert summary["executed"] == 1
    assert store.get_position_states() == {}      # full exit dropped state


def test_hwm_persists_and_trailing_fires_next_cycle(store):
    _seed_agent_buy(store, "AAA")
    pos = {"AAA": {"quantity": 5.0, "price": 130.0,
                   "average_buy_price": 100.0, "equity": 650.0}}
    broker = FakeBroker()
    acct = {"portfolio_value": 1000.0, "buying_power": 100.0}
    rid = store.start_run(dry_run=True)
    risk_cycle(Cfg(), store, rid, broker, acct, pos, {"AAA": 130.0})
    # 130 > tier-1 gain -> half sold; HWM recorded at 130
    assert store.get_position_states()["AAA"]["high_water_mark"] == 130.0
    assert store.get_position_states()["AAA"]["tp_tiers_fired"] == 1
    # next cycle: price 116 <= 130*(1-0.10) -> trailing stop full exit
    pos["AAA"]["quantity"] = 2.5
    rid2 = store.start_run(dry_run=True)
    risk_cycle(Cfg(), store, rid2, broker, acct, pos, {"AAA": 116.0})
    assert ("AAA", 2.5) in broker.sells
```

- [ ] **Step 2: Run tests, verify failure**

Run: `python -m pytest tests/test_risk_check.py -q`
Expected: ImportError (`is_market_hours`, `src.agent.risk_check` missing)

- [ ] **Step 3: Add `is_market_hours` to `src/agent/market_calendar.py`**

Read the module first; follow its style. Append:

```python
def is_market_hours(now: datetime | None = None) -> bool:
    """True during regular US equity hours: 9:30-16:00 America/New_York,
    Mon-Fri. Holiday handling is is_trading_day()'s job — callers combine both."""
    from zoneinfo import ZoneInfo
    et = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    if et.weekday() >= 5:
        return False
    minutes = et.hour * 60 + et.minute
    return 9 * 60 + 30 <= minutes < 16 * 60
```

(Adjust imports to what the module already has — it imports `date`/`datetime`; add `timezone` if absent.)

- [ ] **Step 4: Implement `src/agent/risk_check.py`**

```python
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
from src.strategy.exits import evaluate_exits, resolve_exit_cfg

log = logging.getLogger("agent.risk_check")


def risk_cycle(cfg, store: Store, run_id: int, broker, acct: dict,
               positions: dict, prices: dict) -> dict:
    """Testable core: sync exit state, evaluate intraday exits, vet, execute.
    scored=None -> the daily-run score-miss counters are never touched here."""
    manageable = sync_position_states(store, positions, prices, cfg.dry_run,
                                      scored=None)
    proposals = evaluate_exits(positions, store.get_position_states(), prices,
                               resolve_exit_cfg(cfg.strategy), scores=None,
                               manageable=manageable, intraday=True)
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
```

If Task 3's `sync_position_states` / `apply_exit_state_updates` do not exist in `src/agent/run.py` yet (parallel wave), define the same two functions locally in risk_check.py (bodies in Task 3 Step 5) with a `# TODO(wave3): dedupe with run.py` comment, and import only `execute_decisions` + `setup_logging` from run.

- [ ] **Step 5: Create `scripts/run_risk_check.sh`**

Copy the structure of `scripts/run_agent.sh` (read it first), pointing at `python -m src.agent.risk_check`. Header comment:

```bash
#!/usr/bin/env bash
# Intraday exit/risk check — schedule every 15 min during market hours, e.g.:
#   */15 9-16 * * 1-5  /path/to/repo/scripts/run_risk_check.sh
# The entrypoint itself skips non-trading days + out-of-hours minutes, so an
# over-broad cron window is safe.
```

Then `chmod +x scripts/run_risk_check.sh`.

- [ ] **Step 6: Run tests, verify pass**

Run: `python -m pytest tests/test_risk_check.py -q`
Expected: PASS

Run: `python -m pytest tests/ -q`
Expected: no regressions.

- [ ] **Step 7: Commit**

```bash
git add src/agent/market_calendar.py src/agent/risk_check.py scripts/run_risk_check.sh tests/test_risk_check.py
git commit -m "feat(agent): intraday risk-check entrypoint (price-based exits, 15-min cron)

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 5 (wave 3): Integration verification + docs

**Files:**
- Modify: `CLAUDE.md` (architecture table + commands), `README.md` if it documents strategy knobs
- Possibly modify: whatever wave-2 left with `TODO(wave3)` markers

**Steps:**

- [ ] **Step 1:** If risk_check.py carries `TODO(wave3): dedupe with run.py`, delete the local copies and import `sync_position_states` / `apply_exit_state_updates` from `src.agent.run`. Re-run `python -m pytest tests/test_risk_check.py -q`.
- [ ] **Step 2:** Full suite: `python -m pytest tests/ -q` — all green.
- [ ] **Step 3:** End-to-end dry-run smoke of the new entrypoint with the calendar guard bypassed but WITHOUT network if no cached RH token: `FORCE_RUN=1 DRY_RUN=true python -m src.agent.risk_check` — acceptable outcomes: clean run, or clean abort at broker login if no token; anything else (traceback before login) is a bug.
- [ ] **Step 4:** Update `CLAUDE.md`: add `src/strategy/exits.py` and `src/agent/risk_check.py` lines to the architecture tree; add the risk-check command + cron note to Commands; note flat stop_loss/take_profit moved into `strategy.exits` (flat still honored as override).
- [ ] **Step 5:** Commit docs:

```bash
git add CLAUDE.md README.md
git commit -m "docs: exit engine + intraday risk check

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```
