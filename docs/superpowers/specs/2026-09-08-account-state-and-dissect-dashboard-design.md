# Account-state dashboard + decision dissection tool — design

Date: 2026-09-08. Status: approved in brainstorming (user), implementation next.
Branch: `dashboard-remake` (off `main`). Deploy target: the Mac mini (live, armed).

## 1. Problem

The web UI (`src/api` + `client/`) is a human-in-the-loop decision console:
propose → approve/reject → execute, plus a weight tuner, a manual order form
and a journal. Since 2026-09-07 the conductor daemon runs the trading cycle
autonomously (live + armed), so every one of those controls is a dead path.
The first autonomous cycle ran 2026-09-08 09:37 ET (5 buys, 7 guardrail
rejects, 1 broker error, 1 study-driven buy). This month is the trial.

Two things are needed instead:

1. An **account-state view**: what the account holds, what it is worth, what
   the machine did today and what it will do next. Read-only.
2. A **dissection tool** for the trial month: every decision the agent made
   (and every decision it did not make), the evidence it had at the time, and
   what happened afterwards. Headline = P&L attribution by decision source;
   drill-down = per-decision evidence and the operator's verdict.

Gaps found in the audit data (2026-09-08, mini `agent.sqlite`):

| Missing | Consequence |
|---|---|
| No live-account equity series (only the paper book) | no account curve |
| Orders never leave `submitted` (no fill price / qty) | no realized P&L |
| Risk checks log nothing per position | holds are invisible |
| Scored-but-not-proposed tickers leave no reason | skips are invisible |
| Exit rule survives only as the `reason` text prefix | no structured exit evidence |
| Study validation notes (dropped positions) only logged | studies that produced nothing are opaque |
| Account state at decision time not stored | guardrail context lost |

## 2. Decisions (user, 2026-09-08)

- Purpose: **both** — P&L attribution headline AND per-decision process audit.
- Decision unit: **trades + holds + skips** (+ studies without action, conductor
  cycle failures). New instrumentation from deploy forward; day-1 rows
  backfilled where reconstructable.
- Manual controls: **strip to an ops strip + annotations**. Approve/reject
  queue, propose button, weight tuner, manual BUY form are removed. ARM-LIVE
  toggle, KILL flag, RH token age stay in the masthead. One emergency "sell
  position" action remains (per position row, confirm dialog). The journal
  becomes a per-decision verdict + note in the dissection tool.
- Other tabs: **keep untouched, demote**. Events + Health stay top-level
  system tabs; Congress / Members / Family / Stream / Reference collapse under
  a "Research" group. No rework there.
- Data layer: **side-channel tables + API union** (approach C). `orders` /
  `proposals` remain the single source of truth for trades; new append-only
  tables cover what is missing; the API unions them into one ledger.
- Account view layout: **statement, single column** (option A).
- Dissect tool shape: **ledger + evidence drawer** (option A).

## 3. Safety invariants (unchanged, restated)

- No new broker WRITES anywhere in this work. Fill sync is a broker READ;
  the resulting `orders` update is audit-only.
- `manual_order` stays dry-run + ARM-LIVE gated and becomes **sell-only** at
  the API (buy → HTTP 400). Sells are never blocked (existing rule).
- Every new audit write (`snapshot_account`, `record_exit_checks`,
  `record_skips`, `sync_fills`, study notes) is wrapped in
  `try/except Exception: log.exception(...)`. A failure can never change what
  the cycle trades and never aborts a cycle.
- `explain_exits` / `explain_skips` are pure and are called AFTER the
  decisions are made, on the same inputs. They cannot alter proposals.
- KILL, `Guardrails`, `ACCEPTED_ORDER_STATES`, family gates, `Budget`:
  untouched. Order statuses the agent-owned queries accept
  (`'submitted','filled'`) are unchanged; a broker-cancelled order becomes
  `cancelled`, which correctly drops it from agent-owned / spend-today.
- The mini keeps running live + armed through deploy (install.sh restarts the
  web + conductor jobs; schema migrations are additive on first `Store()`).

## 4. Data model (`src/storage/db.py`)

All additions go into `SCHEMA` (CREATE TABLE IF NOT EXISTS) and, for columns
on existing tables, into `Store._migrate` (PRAGMA table_info + ALTER TABLE
ADD COLUMN — same pattern as `job_runs.slot_day`).

### 4.1 New tables

```sql
-- One row per broker login inside a job: the account as the agent saw it.
CREATE TABLE IF NOT EXISTS account_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER,                 -- runs.id when inside a run (NULL for backfill)
    ts              TEXT NOT NULL,           -- ISO-8601 UTC
    kind            TEXT NOT NULL,           -- cycle | risk_check | snapshot | study | backfill
    dry_run         INTEGER NOT NULL,
    portfolio_value REAL NOT NULL,
    buying_power    REAL NOT NULL,
    n_positions     INTEGER NOT NULL,
    positions_json  TEXT NOT NULL            -- {ticker: {quantity, price, average_buy_price, equity}}
);
CREATE INDEX IF NOT EXISTS idx_account_snapshots_ts ON account_snapshots(ts);

-- One row per manageable position per exit evaluation (daily cycle AND every
-- intraday risk check). rule_fired NULL = the position was HELD.
CREATE TABLE IF NOT EXISTS exit_checks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           INTEGER NOT NULL,
    ts               TEXT NOT NULL,
    ticker           TEXT NOT NULL,
    intraday         INTEGER NOT NULL,       -- 1 = risk_check, 0 = daily cycle
    price            REAL,
    avg_price        REAL,
    quantity         REAL,
    hwm              REAL,
    pnl_pct          REAL,                   -- price/avg - 1
    dd_from_hwm_pct  REAL,                   -- price/hwm - 1 (<= 0)
    held_days        INTEGER,
    composite        REAL,                   -- NULL intraday
    missed_runs      INTEGER,
    tiers_fired      INTEGER,
    rule_fired       TEXT,                   -- NULL | stop_loss | trailing_stop | composite_exit | signal_loss | max_age | tp_tier:<n>
    dist_stop_pct    REAL,                   -- fractional price move (<= 0) to the hard stop; NULL if no stop
    dist_trail_pct   REAL,                   -- fractional move (<= 0) to the trailing stop; NULL when not armed
    dist_tp_pct      REAL,                   -- fractional move (>= 0) to the next unfired TP tier; NULL if none
    days_to_max_age  INTEGER                 -- max_holding_days - held_days; NULL if no max
);
CREATE INDEX IF NOT EXISTS idx_exit_checks_ticker_ts ON exit_checks(ticker, ts);
CREATE INDEX IF NOT EXISTS idx_exit_checks_run ON exit_checks(run_id);

-- Scored-but-not-proposed tickers per trading cycle (the persisted top-50).
CREATE TABLE IF NOT EXISTS skips (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL,
    ticker      TEXT NOT NULL,
    composite   REAL NOT NULL,
    rank        INTEGER NOT NULL,            -- 1-based rank in the run's scores
    reason      TEXT NOT NULL,               -- below_threshold | already_held | not_top_n | no_price
    detail      TEXT,                        -- e.g. "0.29 <= 0.30", "rank 12 > top_n 10"
    price       REAL,
    backfilled  INTEGER NOT NULL DEFAULT 0,  -- 1 = reconstructed by scripts/backfill_dissect.py
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_skips_run ON skips(run_id);
```

### 4.2 Column additions (additive migrations)

| Table | Columns |
|---|---|
| `orders` | `fill_price REAL`, `fill_qty REAL`, `filled_at TEXT`, `broker_state TEXT`, `synced_at TEXT` |
| `action_studies` | `notes TEXT` (JSON list of strings: validation + proposal notes) |
| `annotations` | `ref_kind TEXT`, `ref_id INTEGER`, `verdict TEXT` (`sound` / `lucky` / `wrong` / NULL) |

`orders.status` gains two post-sync values: `filled` (already listed in the
schema comment) and `cancelled` (broker cancelled / rejected after
submission). `broker_state` keeps the raw broker string.

### 4.3 Store methods (new / extended)

```python
# account snapshots
def snapshot_account(self, run_id: int | None, kind: str, acct: dict, positions: dict, dry_run: bool) -> int
def latest_account_snapshot(self, dry_run: bool | None = None) -> dict | None
def list_account_snapshots(self, since: str | None = None, dry_run: bool | None = None, limit: int = 5000) -> list[dict]
# exit checks
def record_exit_checks(self, run_id: int, checks: list[dict], intraday: bool, ts: str | None = None) -> int
def latest_exit_checks(self) -> dict[str, dict]                       # ticker -> newest row
def list_exit_checks(self, ticker: str | None = None, since: str | None = None, holds_only: bool = False, limit: int = 2000) -> list[dict]
# skips
def record_skips(self, run_id: int, skips: list[dict], backfilled: bool = False) -> int
def list_skips(self, run_id: int | None = None, since: str | None = None, limit: int = 2000) -> list[dict]
def runs_without_skips(self, since: str) -> list[int]                 # run ids with scores rows and no skips rows
# fills
def unsynced_orders(self, dry_run: bool = False) -> list[dict]         # status='submitted' AND rh_order_id IS NOT NULL AND dry_run=?
def update_order_fill(self, order_id: int, *, status: str, fill_price: float | None, fill_qty: float | None, filled_at: str | None, broker_state: str | None) -> None
# studies / annotations (extended signatures, backward compatible)
def update_study(self, study_id: int, *, status: str | None = None, cost_usd: float | None = None, notes: str | None = None) -> None   # today's kwargs + notes (JSON string)
def add_annotation(self, text: str, run_id=None, proposal_id=None, ticker=None, ref_kind: str | None = None, ref_id: int | None = None, verdict: str | None = None) -> int
def list_annotations(self, run_id=None, proposal_id=None, ticker=None, ref_kind: str | None = None, ref_id: int | None = None) -> list[dict]
def annotated_keys(self) -> dict[str, dict]                            # "kind:id" -> {verdict, text, created_at} (newest per key)
```

`positions` dicts are the broker's shape (`{ticker: {quantity, price,
average_buy_price, equity}}`); `snapshot_account` serialises that as-is.

## 5. Pure explain functions

### 5.1 `src/strategy/exits.py`

Refactor `evaluate_exits` around one per-position evaluator so the hold
diagnostics and the sell decision cannot diverge:

```python
@dataclass
class PositionCheck:
    ticker: str
    quantity: float
    price: float | None
    avg_price: float | None
    hwm: float | None
    pnl_pct: float | None          # price/avg - 1
    dd_from_hwm_pct: float | None  # price/hwm - 1
    held_days: int | None
    composite: float | None
    missed_runs: int
    tiers_fired: int
    rule: str | None               # None = hold
    reason: str | None
    sell_qty: float | None         # full qty, or the tier fraction
    dist_stop_pct: float | None    # (avg*(1-sl))/price - 1
    dist_trail_pct: float | None   # (hwm*(1-trail))/price - 1, only when the trail is armed
    dist_tp_pct: float | None      # (avg*(1+gain_of_next_unfired_tier))/price - 1
    days_to_max_age: int | None    # max_holding_days - held_days

def check_position(ticker, pos, state, price, composite, exit_cfg, *, intraday, today) -> PositionCheck
def explain_exits(positions, states, prices, exit_cfg, scores=None, manageable=None,
                  intraday=False, today=None) -> list[PositionCheck]
def evaluate_exits(...same signature as today...) -> list[TradeProposal]
    # == [_sell(c.ticker, c.sell_qty, c.price, c.composite, c.rule, c.reason)
    #     for c in explain_exits(...) if c.rule]
```

Rule priority, arming logic, tier selection and reason strings are moved
verbatim into `check_position`; the existing exit tests must pass unchanged.
`PositionCheck.as_row()` returns the dict `record_exit_checks` stores.

### 5.2 `src/strategy/decide.py`

```python
def explain_skips(scores, positions: dict, prices: dict, strategy_cfg: dict,
                  proposed: set[str], limit: int = 50) -> list[dict]
```

Walks `scores.head(limit)` in order (rank = 1-based position). For each
ticker not in `proposed`, the reason mirrors `decide()` exactly, in this
precedence: `already_held` (ticker in positions) → `below_threshold`
(`composite <= buy_threshold`, detail `"0.29 <= 0.30"`) → `no_price` (inside
the top-N candidate slice but `prices.get(t)` falsy / ≤ 0) → `not_top_n`
(candidate rank among threshold-clearing, unheld names > `top_n`, detail
`"cand #12 > top_n 10"`). Returns `[{ticker, composite, rank, reason, detail,
price}]`.

## 6. Write points (hooks)

| Where | What | kind / notes |
|---|---|---|
| `run.run()` right after `gather_inputs` | `store.snapshot_account(run_id, "cycle", acct, positions, cfg.dry_run)` | |
| `run.run()` right after `broker.login()` | `sync_fills(store, broker, dry_run=cfg.dry_run)` | overnight fills before the day's decisions |
| `run.propose_cycle` right after `vet_proposals` | `store.record_skips(run_id, explain_skips(scores, positions, prices, cfg.strategy, proposed={d.proposal.ticker for d in decisions if d.proposal.side == "buy"}))` — `prices` = `price_fn` over `scores.head(50).index` (already fetched inside `vet_proposals`; refactor so the same dict is reused rather than re-fetched) | |
| `run.execute_cycle` after `propose_cycle` | `store.record_exit_checks(run_id, [c.as_row() for c in explain_exits(positions, store.get_position_states(), prices_for_sync, resolve_exit_cfg(cfg.strategy), scores=scores_for_sync, manageable=<the set sync_position_states returned>, intraday=False)], intraday=False)` | `sync_position_states` must return the manageable set (it computes it) |
| `risk_check.risk_cycle` after `evaluate_exits` | same with `intraday=True` | |
| `risk_check.main` after `positions` | `snapshot_account(run_id, "risk_check", ...)` | |
| `run.snapshot_cycle` after `gather_inputs` | `snapshot_account(run_id, "snapshot", ...)` | |
| `research/execute.execute_study` after its `positions`/`acct` reads | `snapshot_account(run_id, "study", ...)` | |
| `research/execute.execute_study` where `notes` is final | `store.update_study(study_id, notes=json.dumps(notes))` | |
| `conductor/jobs.post_close_snapshot` after `snapshot_cycle` | `sync_fills(...)` with a fresh broker (login/close) | |

Every hook: `try: ... except Exception: log.exception("<hook> failed (cycle unaffected)")`.

## 7. Fill sync

`src/execution/robinhood.py`:

```python
def orders_by_id(self, order_ids: list[str]) -> dict[str, dict]
    # walks get_equity_orders pages (bounded, same pagination as open_orders);
    # returns {id: {state, average_price, quantity, symbol, side, updated_at}}
    # quantity = cumulative/filled quantity when the payload has it, else quantity.
    # Best-effort: any failure logs and returns {}.
def option_orders_by_id(self, order_ids: list[str]) -> dict[str, dict]
    # same over get_option_orders; returns {} if the tool is absent.
```

`src/execution/fills.py`:

```python
FILLED_STATES = {"filled"}
CANCELLED_STATES = {"cancelled", "canceled", "rejected", "failed", "expired", "voided"}

def sync_fills(store, broker, *, dry_run: bool) -> dict:
    """Update live 'submitted' orders from the broker's order state. Read-only
    at the broker. Returns {"checked": n, "filled": n, "cancelled": n, "pending": n}.
    Never raises (logs and returns what it managed). No-op when dry_run."""
```

Mapping: broker state in `FILLED_STATES` → `status='filled'` + fill fields;
in `CANCELLED_STATES` → `status='cancelled'`, fill fields NULL; anything else
→ status unchanged, `broker_state` + `synced_at` updated. Equity orders and
put orders (`instrument='put'`) are both synced; `option_orders_by_id` for the
latter.

## 8. Analytics: `src/analytics/decisions.py`

Reads `agent.sqlite` (via `Store`) and `reference.sqlite` (read-only URI,
`security_prices`). Writes nothing.

### 8.1 Ledger row shape

```python
{
  "key": "order:23",            # "<kind_table>:<id>": order | skip | exit_check | study | job_run | run
  "ts": "2026-09-08T15:42:16Z", "day": "2026-09-08",
  "kind": "buy" | "sell" | "reject" | "error" | "hold" | "skip" | "study" | "cycle",
  "ticker": "EXP" | None,
  "source": "score" | "study" | "exit" | "manual" | "conductor",
  "family": "policy_shock" | None, "study_id": 4 | None, "run_id": 39,
  "side": "buy" | "sell" | None, "instrument": "equity" | "inverse_etf" | "put" | None,
  "why": "approved (capped from 27.50)",       # one line
  "amount_usd": 20.97 | None, "qty": 0.1096 | None, "price": 191.3 | None,
  "status": "submitted" | "filled" | "cancelled" | "rejected" | "error" | "executed" | "failed" | ...,
  "dry_run": 0,
  "outcome": {"r1": 0.007 | None, "r5": None, "r20": None, "realized_usd": None},
  "annotated": true, "verdict": "sound" | "lucky" | "wrong" | None
}
```

Kind / source derivation:

| Rows from | kind | source |
|---|---|---|
| `orders` status submitted/filled, side buy | buy | `study` if `study_id` else `manual` if reason starts with "manual" else `score` |
| `orders` side sell (submitted/filled) | sell | `study` if `study_id` else `manual` if reason starts with "manual" else `exit` |
| `orders` status rejected | reject | as above by side |
| `orders` status error / cancelled | error | as above |
| `skips` | skip | score |
| `exit_checks` where `rule_fired IS NULL` | hold | exit |
| `action_studies` | study | study (`why` = status + first 120 chars of thesis; ticker = first position's ticker or NULL) |
| `job_runs` status in (error, timeout) and `runs` status in (error, killed, skipped) | cycle | conductor |

Exit checks with a rule are not ledger rows (the resulting sell order is).

### 8.2 Outcomes

- `price_path(ref_db_path, ticker, day, before=10, after=30) -> list[{date, close}]`
  from `security_prices` (mode=ro). Cached per (ticker, day) within one request.
- `r_n` = `close(day + n trading days) / anchor - 1` where anchor = the row's
  `price` when present else `close(day)`; `None` until the n-th later close
  exists. Trading days = rows present in `security_prices` for that ticker.
- Sign convention: the number is always the underlying's long return. The UI
  labels meaning per kind (buy/hold/skip/reject/error = "what the long did";
  sell = "what it did after the exit"). For `instrument='put'` rows the sign
  is flipped (short proxy), matching `study_eval`.
- `round_trips(store, dry_run) -> list[{ticker, entry_ts, exit_ts, qty, entry_price, exit_price, realized_usd, est: bool, entry_order_id, exit_order_id, source, family}]`
  FIFO per ticker over `orders` with status in (submitted, filled), buys then
  sells by `created_at`. Quantity = `fill_qty` if set, else `quantity` if > 0,
  else `est_cost / est_price` (notional buys store `quantity=0`), and `est=true`
  whenever a fill field was substituted. Price = `fill_price` else `est_price`.
- `realized_usd` on a sell row = the sum over its closed lots; on a buy row =
  the same when the lot is fully closed, else `None`.

### 8.3 Functions

```python
def ledger(store, ref_db_path, *, kinds=None, sources=None, ticker=None, day_from=None, day_to=None,
           annotated=None, dry_run=None, limit=100, offset=0) -> tuple[list[dict], int]
def decision_detail(store, ref_db_path, key: str) -> dict          # see 9.2
def attribution(store, ref_db_path, *, day_from=None, day_to=None, dry_run=None) -> dict   # see 9.2
def positions_lifecycle(store, ref_db_path, positions: dict, dry_run: bool) -> list[dict]   # see 9.1
def account_curve(store, since: str | None, dry_run: bool) -> dict                          # see 9.1
```

Default `day_from` for the ledger and attribution = `2026-09-08` (constant
`TRIAL_START` in the module) so the June–July dry-run rows stay out unless
asked for.

## 9. API

### 9.1 `src/api/routers/account.py` (prefix `/api/account`)

- `GET /summary` →
  `{as_of, source: "live"|"snapshot", dry_run, portfolio_value, buying_power, exposure_usd, n_positions,
    month_pnl_usd, month_pnl_pct, spy_month_pct, realized_usd, unrealized_usd, guardrails: {trades_today, max_trades, spent_today, max_daily_spend, open_positions, max_open_positions}}`.
  Live broker read (`account_summary` + `positions`); if it raises, fall back
  to `latest_account_snapshot` and set `source="snapshot"`. Month base = the
  first `account_snapshots` row on/after `TRIAL_START` (portfolio_value);
  SPY from `price_snapshots`.
- `GET /curve?since=YYYY-MM-DD` →
  `{points: [{ts, portfolio_value, buying_power}], spy: [{date, close}], markers: [{ts, side, ticker, order_id, source}]}`.
- `GET /positions` → `{positions: [lifecycle rows]}`, each
  `{ticker, quantity, price, average_buy_price, equity, pnl_pct, agent_opened, source, family, study_id, entry_ts, entry_order_id, hwm, dd_from_hwm_pct, held_days, tiers_fired, dist_stop_pct, dist_trail_pct, dist_tp_pct, days_to_max_age, last_check_ts}`.
  Manual (non-agent) holdings appear with `agent_opened=false` and NULL lifecycle fields.

The existing `/api/account`, `/api/positions`, `/api/orders/open`
(`portfolio.py`) stay as they are.

### 9.2 `src/api/routers/dissect.py` (prefix `/api/dissect`)

- `GET /ledger?kinds=buy,sell&sources=score&ticker=&from=&to=&annotated=&limit=&offset=` →
  `{rows, total, from, to}`. `limit` ≤ 500.
- `GET /decision/{key}` → `{row, evidence, account_then, price_path, annotations}`:
  - `evidence` by kind:
    - buy/reject/error (source score): `{order, proposal, rank, composite, subscores, buy_threshold_reason, run_summary}`; rank from the run's `scores`.
    - buy/reject/error (source study): `{order, proposal, study: {id, level, family, thesis, memo, study_json, notes, status, cost_usd, model}, event, twins: [study_positions rows]}`.
    - sell: `{order, exit_rule (parsed from reason prefix), last_exit_check (the newest exit_checks row for the ticker at/before ts), position_state}`.
    - hold: `{exit_check, position_state, entry_order}`.
    - skip: `{skip, composite, subscores, rank, run_summary}`.
    - study: `{study, event, twins, orders}`.
    - cycle: `{job_run | run}`.
  - `account_then` = newest `account_snapshots` row with `ts <= row.ts`.
  - `price_path` = 8.2 for the row's ticker, plus `intraday: [{ts, price}]`
    from `exit_checks` for that ticker (empty for non-held names).
  - 404 for an unknown key.
- `GET /attribution?from=&to=` →
  `{from, to, buckets: [{source, family, n_buys, n_sells, n_open, n_closed, realized_usd, unrealized_usd, hit_rate_r5, mean_r5, would_be: {n, mean_r5}}], skips: {n, mean_r5, best: {ticker, r5}}, llm_spend_usd, twins: <research eval by_family>}`.
  `would_be` for reject/error/skip rows = mean `r5` over rows where it exists.
- `POST /annotate` body `{ref_kind, ref_id, verdict?, text}` → `{id}`.
  `verdict` ∈ sound / lucky / wrong / null.
- `GET /annotations?ref_kind=&ref_id=` → `{annotations}`.

### 9.3 Removals / changes

- `routers/decisions.py`: DELETE `POST /cycle/propose`, `POST /cycle/execute`,
  `POST /proposals/{id}/approve|reject|edit`, `POST/GET /annotations`. KEEP
  `GET /proposals`. `POST /orders/manual`: `side` must be `sell` (buy → 400
  "manual buys are disabled; the conductor trades autonomously").
- `routers/signals.py`: DELETE `POST /score` (tune). KEEP `GET /scores`.
- `service.py`: delete `run_propose`, `execute_approved`, `rescore`,
  `_merge_cfg`, `_decision_dict`, `_proposal_from_row`, `latest_local_prices`,
  `scores_to_list` (all only used by the removed endpoints); keep
  `ensure_live_allowed`, `_risk_ctx`, `manual_order` (reject buys before any
  broker call).
- `state.py`: delete `CycleInputs` and `AppState.last_inputs`.
- `deps.get_store`: honour env `AGENT_DB_PATH` (absolute or repo-relative)
  over `storage.db_path` — for the laptop dev workflow (§12).
- `app.py`: register `account` and `dissect` routers.

## 10. Client (`client/src`)

### 10.1 Navigation + masthead (`App.tsx`)

- Tabs: `Account`, `Dissect` (group `trade`) · `Events`, `Health` (group
  `system`) · `Research ▾` (a collapsed group: Congress, Members, Family,
  Stream, Reference — one click opens the group, the study tabs render as
  today). Default tab = Account. `TAB_DESCS` updated.
- Masthead: brand, API dot (existing), mode badge (`LIVE` / `DRY-RUN` from
  `/api/health`), `ArmLiveToggle` (existing), KILL flag (from
  `/api/conductor/plan.kill`, red badge when present), RH token age (from
  `/api/status/rh-token.remaining_s`, amber under 1 h, red when absent), font
  scale (existing). Polled every 60 s with the health check.

### 10.2 Account view (`views/AccountView.tsx`) — single column, top to bottom

1. `KpiStrip` — equity (+ month %), cash/buying power, exposure (n positions ·
   $), month P&L vs SPY, realized / unrealized. `source: snapshot` renders an
   amber "RH unreachable · last snapshot <relTime>" note.
2. `GuardrailRow` — compact one-line meters from `summary.guardrails`
   (trades n/max, spend $/max, positions n/max). Replaces `GuardrailMeters`.
3. `EquityCurve` — lightweight-charts `LineSeries` for portfolio value and a
   second series for SPY rebased to the first point; buy/sell markers via
   `createSeriesMarkers`. Span buttons: trial / 1w / 1m.
4. `PositionsLifecycle` — table: ticker · source (score composite / study #id
   family / manual) · entry · last · P&L % · HWM dd · to stop · to trail · to
   TP · age / max · tiers. Row click selects the ticker for the chart below.
   Agent-opened rows carry an "emergency sell" button → confirm dialog
   (ticker, qty, LIVE warning) → `POST /api/orders/manual {side:"sell", confirm:true}`.
   Non-agent holdings show "manual" and no button.
5. `OpenOrdersTable` (existing) — rendered only when the broker queue is non-empty.
6. `ActivityFeed` — today's ledger rows (`/api/dissect/ledger?from=today&to=today`),
   newest first, kind-coloured dot, one line each; hold rows grouped
   client-side by `run_id` into one line per risk check ("HOLD ×5 · nearest
   stop GM −7.7%", expandable). Row click →
   opens the Dissect tab with that decision selected.
7. `UpNext` — remaining slots today from `/api/conductor/plan` + tomorrow's
   first slot; last cycle summary line.
8. `SignalTape` (existing) — collapsed card "today's ranking", click → chart.
9. `PriceChart` (existing) — for the selected ticker.

### 10.3 Dissect view (`views/DissectView.tsx`)

1. `AttributionHeader` — one tile per bucket (score, each study family,
   exits, guardrail rejects, broker errors, skips, LLM spend) with the
   numbers from `/api/dissect/attribution`; date range picker (default
   trial-to-date) applies to the header AND the ledger.
2. `LedgerFilters` — kind chips (multi), source chips (multi), ticker input,
   day range, "annotated only". State in the URL hash (`#dissect?kinds=..`)
   so a deep link from `ActivityFeed` works (`#dissect?key=order:23`).
3. `LedgerTable` — columns: when · kind · ticker · source · why · +1d · +5d ·
   +20d · realized · ✎. Paged (100). Row click → drawer. `+Nd` cells coloured
   by sign; `—` when null; a tooltip states the meaning per kind.
4. `DecisionDrawer` — right-hand panel (≈ 46 % width, stacked under the table
   below 920 px). Header (kind · ticker · ts · source · status). Kind-specific
   panels: `ScoreEvidence` (rank, composite, subscore bars, threshold reason,
   vet reason, fill), `StudyEvidence` (thesis, consequence chain, position
   with conviction / horizon / invalidation, validation notes, memo
   collapsible, twins, source event, cost), `ExitEvidence` (rule, distances,
   HWM, state), `SkipEvidence`, `CycleEvidence`. Then `AccountThen`
   (portfolio value, buying power, n positions, trades/spend that day),
   `PricePath` (lightweight-charts: daily closes −10…+30 d, intraday points,
   the decision marked, stop/HWM lines for held names), and `VerdictForm`
   (sound / lucky / wrong segmented control + note + previous annotations).

### 10.4 `lib/api.ts`

Add types `AccountSummary`, `CurvePoint`, `AccountCurve`, `LifecycleRow`,
`LedgerRow`, `LedgerResp`, `DecisionDetail`, `Attribution`, `Annotation`
and calls `accountSummary`, `accountCurve(since)`, `accountPositions`,
`ledger(q)`, `decision(key)`, `attribution(q)`, `annotate(b)`,
`dissectAnnotations(q)`. Remove `propose`, `execute`, `approve`, `reject`,
`tune`, `annotate` (old), `annotations` (old). `manualOrder` body type loses
`usd`; `side` is `'sell'`.

### 10.5 Deleted files

`views/DecisionsView.tsx`, `views/SignalsView.tsx`,
`components/DecisionQueue.tsx`, `components/WeightTuner.tsx`,
`components/ManualOrder.tsx`, `components/JournalNote.tsx`,
`components/StatTiles.tsx`, `components/GuardrailMeters.tsx`,
`components/PositionsTable.tsx`.

### 10.6 Style

Existing tokens in `theme.css` (ink/panel/hairline, hot = buy, cold = sell,
amber, green, red, mono). New classes for the KPI strip, ledger table,
drawer, kind dots and verdict control live in `theme.css`. No new
dependencies.

## 11. Backfill + ops

`scripts/backfill_dissect.py [--since 2026-09-08] [--no-broker]`:

1. `sync_fills` for live `submitted` orders (skipped with `--no-broker`).
2. One `account_snapshots` row `kind='backfill'` from a live read (skipped
   with `--no-broker`).
3. `skips` for every run since `--since` that has `scores` rows and no
   `skips` rows (`runs_without_skips`), reconstructed with
   `explain_skips` over the persisted scores, held tickers from the nearest
   earlier `account_snapshots` row (or empty), prices = the scores' run-day
   `price_snapshots` close, current `strategy` thresholds; `backfilled=1`.

Idempotent (re-running adds nothing). Prints counts.

`scripts/mini db-pull`: on the mini, `sqlite3 data/agent.sqlite ".backup
/tmp/agent.bak.sqlite"`, then `scp` it to `data/agent.mini.sqlite` (gitignored);
prints the `AGENT_DB_PATH=data/agent.mini.sqlite` hint for the laptop API.

## 12. Dev workflow

- Laptop: `scripts/mini db-pull`, then run the API with
  `AGENT_DB_PATH=data/agent.mini.sqlite` and the Vite dev server — the UI
  shows real trial data read-only. Broker reads still need the laptop's RH
  token; `summary` falls back to snapshots when they fail.
- Deploy: `scripts/mini deploy` from `dashboard-remake` after setting
  `deploy.branch` on the mini's bare repo, or merge to `main` first
  (operator's call; the mini deploys `deploy.branch`). Then
  `scripts/backfill_dissect.py` on the mini once.

## 13. Testing

- `tests/test_exits.py` (extend): `explain_exits` ⇔ `evaluate_exits` parity on
  every existing fixture (same rules fire, same reason strings, same sell
  qty); distance signs (stop/trail ≤ 0, TP ≥ 0); `dist_trail_pct` NULL until
  armed; `days_to_max_age`.
- `tests/test_decide.py` (new or extend): `explain_skips` — one case per
  reason, rank numbering, `proposed` exclusion, `no_price` only inside the
  top-N slice.
- `tests/test_pipeline.py` (extend): the dry-run `execute_cycle` fixture
  populates `account_snapshots` (1 via `run()`-level test if present, else
  via direct call), `exit_checks` (= manageable positions), `skips`
  (= 50 − buys proposed); a `Store` whose `record_skips` raises does not
  change `orders` rows or the returned summary.
- `tests/test_fills.py` (new): broker stub with paginated `get_equity_orders`
  → filled / cancelled / pending / unknown-id; dry-run no-op; put orders via
  `option_orders_by_id`.
- `tests/test_analytics_decisions.py` (new): seeded `Store` + tiny
  `security_prices` fixture: one row of every kind in the ledger, kind/source
  derivation table, `r_n` null-until-elapsed, put sign flip, FIFO
  `round_trips` with `est` flag, attribution buckets, `decision_detail` per
  kind, 404 key.
- `tests/test_api.py` (extend): `/api/account/*`, `/api/dissect/*`, removed
  endpoints → 404/405, manual buy → 400, `AGENT_DB_PATH` override.
- Existing suite stays green (except the documented DRY_RUN env fails on the
  laptop). Client: `cd client && npm run build` and `npm run lint` clean.

## 14. Rollout order

1. Schema + migrations + Store methods (+ tests).
2. `explain_exits` / `explain_skips` refactor + all write hooks (+ tests).
3. Broker `orders_by_id` / `option_orders_by_id` + `fills.py` + job hooks (+ tests).
4. `src/analytics/decisions.py` (+ tests).
5. API routers + removals + `AGENT_DB_PATH` (+ tests).
6. Client foundation: `api.ts`, `App.tsx` nav/masthead, deletions, theme.
7. Client views: `AccountView`, `DissectView` (+ components).
8. `scripts/backfill_dissect.py`, `scripts/mini db-pull`, docs
   (`CLAUDE.md` architecture + safety note, `history/status-2026-09.md`).
9. Deploy to the mini, run the backfill, watch one risk check populate
   `exit_checks`.

## 15. Out of scope

- Per-run config snapshots (thresholds live in the reason strings).
- Paper-book (`paper_*`) redesign; the Health tab; the Events tab.
- Any change to scoring, guardrails, exits, the ladder or the conductor's
  schedule beyond the pure-function refactor in §5.
- Manual buys from the UI (deliberately removed).
