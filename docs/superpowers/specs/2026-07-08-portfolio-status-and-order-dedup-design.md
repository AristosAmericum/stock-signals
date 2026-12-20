# Portfolio status page + queued-order dedup — design

Date: 2026-07-08. Status: approved by operator.

## Problem

1. **Double-buy risk.** `decide()` excludes only *held* positions from buy
   proposals. Orders sitting in Robinhood's queue (placed, unfilled — e.g.
   market closed) are invisible, so a propose cycle re-proposes tickers that
   already have live orders. Approving one would double-buy.
2. **No queue visibility.** The GUI cannot show what orders are pending on
   Robinhood.
3. **Signals tab** is a scores-first page; the operator wants a *current
   portfolio status* page.

## Decisions (operator-approved)

- Dedup surfaces as **auto-rejected proposals with a reason** (visible in the
  Decisions tab), enforced in the **guardrails layer** so both the GUI propose
  path and the autonomous cycle are covered.
- Open-orders UI is **read-only v1** (no cancel button).
- Signal tape + price chart are **kept, demoted** below the portfolio content.
- Sells remain **never blocked** (existing invariant). A duplicate queued sell
  is Robinhood's to reject; we do not gate exits.

## 1. Broker: `open_orders()`

New read on `RobinhoodBroker` (`src/execution/robinhood.py`):

- Calls `get_equity_orders` (`{"account_number": ...}`), paginated with the
  same bounded cursor loop as `positions()` (max 20 pages, `next`/`cursor`/
  `next_cursor`).
- Rows unwrap from the `{data, guide}` envelope; the list may arrive under
  `orders`/`results`. Field lookup is defensive (`_first`) like the rest of the
  file.
- Filters to **live states**: `queued`, `new`, `unconfirmed`,
  `partially_filled`, `pending_cancelled`, `locating`.
- Returns `{ticker: {"side", "state", "notional_usd", "quantity", "order_id",
  "created_at"}}`. `notional_usd` comes from `dollar_based_amount.amount` when
  present, else `quantity * average/limit price` best-effort, else `None`.
  Multiple live orders on one ticker collapse to one entry (sum notional,
  keep newest state) — the dedup rule only needs existence + rough size.
- Cached per cycle (`self._orders_cache`), cleared in `reset_cycle_cache()`.
- **Failure degrades**: any exception → log warning, return `{}`. A queue-read
  failure must never kill propose; guardrails then behave as before.

## 2. Guardrails: pending-order rule

`src/risk/guardrails.py`:

- `RiskContext` gains `pending_orders: dict` (default `{}`), keyed by ticker,
  values as above (only `side`/`state`/`notional_usd` are read).
- In `vet`, before the buy-cap logic: a **buy** whose ticker has a live pending
  order with `side == "buy"` → `Decision(p, False, "order already queued on
  Robinhood (<state>, $<notional>)")`.
- Sells: rule does not apply.

## 3. Plumbing

- `run.vet_proposals(...)` gains a `pending_orders: dict | None = None` param,
  passed into `RiskContext`.
- Callers fetch `broker.open_orders()` and pass it through:
  - `run.propose_cycle` (GUI propose + autonomous cycle both route here),
  - `src/api/service.py` manual-order path (`manual_order`) for buys.
- Daily spend/trade counters (audit db) unchanged — submitted orders are
  already counted there; no double counting.

## 4. API

New `GET /api/orders/open` (router `src/api/routers/portfolio.py`):

```json
{"orders": [{"ticker": "NOEM", "side": "buy", "state": "queued",
             "notional_usd": 20.91, "quantity": null,
             "order_id": "6a4d...", "created_at": "..."}]}
```

- List sorted newest-first. 502 with `type(e).__name__` detail on failure
  (same idiom as `/api/account`).

## 5. Frontend: Signals → Portfolio

`client/src/views/SignalsView.tsx` reworked; tab label renamed to
**Portfolio** (id stays `signals` — no routing churn).

Layout (top → bottom in the main column):

1. **Stat tiles**: portfolio value, buying power, committed (value − buying
   power), open positions count, open orders count.
2. **Positions table**: ticker, qty, avg cost, live price, equity, unrealized
   P&L in $ and % (green/red). Clicking a row selects the chart ticker.
3. **Open Robinhood orders table (read-only)**: ticker, side, $, state, age
   (from `created_at`). Empty state: "no orders in queue".
4. **Demoted**: compact SignalTape + PriceChart (chart follows selection).

Rail unchanged: GuardrailMeters, propose-cycle button, ARM state.
Data: `api.openOrders()` added to `client/src/lib/api.ts`; refetch account +
positions + open orders on load, after propose, and via a manual refresh
button.

## 6. Tests

- `tests/test_guardrails.py`: buy with pending order → rejected with reason;
  sell with pending order → still approved; empty `pending_orders` → no change.
- `tests/test_robinhood_orders.py`: `open_orders()` parsing (envelope, state
  filter, pagination, dollar/qty notional, error → `{}`).
- `tests/test_api.py`: `/api/orders/open` via fake broker; propose path passes
  pending orders (fake broker with queued ticker → proposal auto-rejected).

## 7. Deploy

Commit on worktree branch → ff-merge to `main` (running `--reload` server
picks it up) → verify `/api/orders/open`, propose dedup, and the Portfolio tab
against the live queue. Note: server reload resets ARM LIVE.

## Out of scope

- Cancel-order button (v2).
- Counting queued notional in daily-spend guardrails (audit db covers it).
- Sell-side dedup.
