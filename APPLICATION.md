# Application Documentation — stockMarket

Autonomous trading agent. Pulls [Quiver Quantitative](https://api.quiverquant.com)
alt-data signals → scores/ranks stocks → proposes trades → vets against hard risk
limits → places orders in a Robinhood account via the **official Robinhood agent
MCP server** (OAuth). Every run/score/order is persisted to SQLite for audit.

**Dry-run by default.** Real money moves only when `dry_run` is explicitly false
(env `DRY_RUN` overrides config). Reads (account/positions/prices) are always
live; only order *writes* are gated.

---

## Project tree

```
stockMarket/
├── CLAUDE.md                  # guidance for Claude Code in this repo
├── README.md                  # user-facing docs (setup, running, safety)
├── APPLICATION.md             # this file
├── config.yaml                # tunables: weights, lookbacks, thresholds, risk limits
├── requirements.txt           # deps (quiverquant, mcp, pandas, pyarrow, ...)
├── conftest.py                # pytest path/setup
├── .env / .env.example        # secrets (QUIVER_TOKEN, ...) — .env gitignored
├── KILL                       # (if present) emergency stop — aborts a cycle
│
├── src/
│   ├── config.py              # load .env secrets + config.yaml tunables
│   ├── data/
│   │   ├── quiver.py          # Quiver API wrapper; normalize → {ticker,date,value}; parquet cache; status-tags pulls (ok/gated/...)
│   │   ├── resolve.py         # SEC EDGAR company-name → ticker resolver (fuzzy, cached, no key)
│   │   ├── congress_gov.py    # Congress.gov bills + congress-legislators YAML committee map (bioguide-keyed)
│   │   └── courtlistener.py   # CourtListener v4 daily SCOTUS sweep → signed events (125/day)
│   ├── signals/
│   │   └── congress_committee.py  # committee-tag congress trades (relevance × multiplier)
│   ├── scoring/
│   │   ├── base.py            # Scorer interface + tanh/recency/lookback utils
│   │   ├── congress.py        # congressional-trading signal               [queryable]
│   │   ├── insiders.py        # insider (Form 4) signal + cluster-buy boost [GATED: weight 0]
│   │   ├── gov.py             # gov contracts (+ lobbying, down-weighted)   [queryable]
│   │   ├── offexchange.py     # off-exchange short ratio (contrarian)       [queryable]
│   │   ├── attention.py       # WSB + Wikipedia momentum                    [GATED: weight 0]
│   │   ├── scotus.py          # SCOTUS disposition signal (external)        [weight 0 until validated]
│   │   ├── legislation.py     # bill policy-area signal (external)          [weight 0 until validated]
│   │   └── engine.py          # run scorers → weighted composite → rank
│   ├── strategy/
│   │   └── decide.py          # ranked scores + holdings → TradeProposal list
│   ├── risk/
│   │   ├── guardrails.py      # HARD limits; caps/rejects buys (last defense)
│   │   └── killswitch.py      # KILL file check
│   ├── execution/
│   │   ├── mcp_client.py      # MCP plumbing: OAuth (DCR+PKCE), token cache, async↔sync bridge
│   │   └── robinhood.py       # RobinhoodBroker over agent MCP; reads live, writes dry-run-gated
│   ├── storage/
│   │   ├── db.py              # SQLite audit: runs, scores, orders (+ daily tallies)
│   │   └── dataset_db.py      # DatasetStore for data/reference.sqlite (knowledge base; idempotent UPSERT)
│   ├── dataset/              # reference-dataset loaders + merge.py + build.py CLI (staging-parquet → serial merge)
│   │                         #   incl. sphere-of-interaction loaders: cosponsors / bluesky / contacts
│   ├── api/                  # FastAPI backend over the pipeline (app.py + routers/ + service.py + state.py)
│   └── agent/
│       └── run.py             # orchestrator; execute_cycle() splits propose/execute (testable core)
│
├── client/                   # React/Vite SPA — the live web UI (talks to src/api)
├── web/
│   └── dashboard.html         # static DESIGN reference only (superseded by client/ + src/api)
│
├── history/                   # per-session development log (README.md timeline + sessions.md)
│
├── scripts/
│   ├── smoke_quiver.py        # read-only Quiver check (row counts + columns)
│   ├── smoke_resolve.py       # read-only EDGAR name→ticker check (no key)
│   ├── smoke_congress_gov.py  # read-only committee map + bills check
│   ├── smoke_courtlistener.py # read-only SCOTUS sweep check
│   ├── smoke_bluesky.py       # read-only Bluesky AppView check (no key)
│   ├── rh_mcp_auth.py         # ONE-TIME browser OAuth + tool/schema dump
│   ├── smoke_robinhood.py     # read-only RH check via MCP (needs cached token)
│   ├── run_agent.sh           # cron/launchd entry wrapper
│   └── com.stockmarket.agent.plist.example  # launchd scheduling example
│
├── tests/
│   ├── test_scoring.py        # scorers on fixtures
│   ├── test_guardrails.py     # cap/reject logic
│   ├── test_data.py           # data-layer status classification (gated vs empty)
│   ├── test_dataset.py        # reference-dataset + sphere loader transforms (network-free)
│   ├── test_pipeline.py       # dry-run end-to-end execute_cycle (no network)
│   └── test_api / test_research / test_funnel_pipeline / test_scotus / test_legislation / test_congress_committee / test_resolve
│
├── data/
│   ├── cache/*.parquet        # per-day raw Quiver pulls (gitignored)
│   ├── cache/dataset/         # SEPARATE wide-history cache for the reference dataset
│   ├── staging/<source>/      # per-loader staging parquet (merge is the sole DB writer)
│   ├── .rh_mcp/               # cached OAuth client + tokens (gitignored)
│   ├── agent.sqlite           # audit DB (runs/scores/orders)
│   └── reference.sqlite       # relational KNOWLEDGE BASE (members/securities/principals + sphere: member_interactions/member_contacts)
└── logs/agent_YYYY-MM-DD.log  # per-day run logs
```

> **Note:** the module summaries / diagrams below cover the v1 core pipeline.
> Three later subsystems — **external signal sources**, the **reference
> dataset**, and the **web dashboard** — are summarized in the sections appended
> at the end of this doc. See `history/sessions.md` for the build narrative.

---

## Module summaries

### Config & entry

| Module | Responsibility |
|---|---|
| `src/config.py` | `Secrets.from_env()` loads `.env`; `Config` wraps `config.yaml` with typed section accessors. `dry_run` property: `DRY_RUN` env wins over config, **default True**. `path()` resolves config paths vs repo root. |
| `src/agent/run.py` | Orchestrator. `run()` does live I/O (RH login/reads, Quiver pulls, KILL check, logging, DB run record) then hands fetched inputs to `execute_cycle()` which is the pure, testable score→decide→vet→execute→persist core. Maps scorers→datasets (`SCORER_DATASETS`) to pull only what's needed. `log_data_availability()` reads each frame's status and **warns loudly** when a needed signal came back gated/missing rather than letting it silently contribute 0. |

### Data layer

| Module | Responsibility |
|---|---|
| `src/data/quiver.py` | `QuiverClient` pulls each dataset off the authenticated Quiver live endpoints, caches raw pulls per-day to parquet, and normalizes to canonical `{ticker, date, value}`. Column lookup is **defensive** (`_find_col` candidate lists) since raw API columns vary. `value` is SIGNED for flows (congress/insiders), positive $ for gov/lobbying, raw level for attention/offexchange. Empty/throttle responses → empty canonical frame, **not** cached so the next run retries. `DATASETS` registry maps name → (URL, normalizer). **Status tagging**: every pull carries `df.attrs["status"]` via `_classify` (`ok`/`empty`/`gated` (401-403)/`missing` (404)/`unavailable` (throttle/5xx/non-JSON)/`error`), so the rest of the app can tell "no subscription" from "genuinely no rows" instead of silently zeroing a signal. |

### Scoring

Each `Scorer` is a pure function of canonical frames → per-ticker Series in `[-1, 1]` (positive = bullish).

| Module | Responsibility |
|---|---|
| `src/scoring/base.py` | `Scorer` base class; `recency_weight` (exp decay, ~1/e at lookback), `within_lookback` (date filter), `tanh_normalize` (robust MAD z-score → tanh, centered to keep sign meaningful). |
| `src/scoring/congress.py` | Recency-weighted **net** buy/sell $ per ticker from congressional trades → tanh. |
| `src/scoring/insiders.py` | Recency-weighted net Form-4 $ per ticker, with a **cluster-buy boost** (up to +50%) when multiple distinct buys cluster in window. |
| `src/scoring/gov.py` | Federal contract awards (primary) blended with lobbying spend (×0.3). Each positive-only flow normalized independently, then combined. |
| `src/scoring/offexchange.py` | Mean off-exchange short ratio per ticker, normalized around the cross-sectional median and **negated** (high short pressure = bearish, contrarian). Split out of `attention.py` because it's the one queryable attention dataset. |
| `src/scoring/attention.py` | WSB-mention momentum + Wikipedia-view momentum (recent-half vs older-half mean). Both datasets plan-gated → scorer wired up but **disabled (weight 0)**; re-enable when available. |
| `src/scoring/engine.py` | `SCORER_CLASSES` registers all scorers; `build_scorers` instantiates only **non-zero-weight** ones (so gated signals at weight 0 aren't built, and their endpoints are never queried). `score_universe` runs them, builds a ticker×signal matrix, computes a **per-row renormalized weighted average** (a missing signal doesn't vote, isn't bearish), appends `composite`, sorts descending. |

### Strategy

| Module | Responsibility |
|---|---|
| `src/strategy/decide.py` | `decide()` turns ranked scores + holdings into `TradeProposal`s. **Sells**: held name with composite < `exit_threshold`, or stop-loss / take-profit vs avg cost. **Buys**: new names with composite > `buy_threshold` (top-N), sized `max_position_usd × composite`. Strategy expresses *intent only* — no hard limits here. |

### Risk

| Module | Responsibility |
|---|---|
| `src/risk/guardrails.py` | Last line of defense. `Guardrails.vet()` checks every **buy** against blocklist/allowlist, min price, per-position cap, per-portfolio %, max open positions, daily spend, trades/day, buying power — **capping** notional to fit rather than overspending. Cumulative tallies tracked across the batch. **Sells are never blocked** (must always be able to exit). |
| `src/risk/killswitch.py` | `kill_active()` — true if the `KILL` file exists; aborts the whole cycle. |

### Execution

| Module | Responsibility |
|---|---|
| `src/execution/mcp_client.py` | MCP plumbing. `McpConnection` is a synchronous facade over an async streamable-HTTP MCP session (`_AsyncBridge` runs an event loop on a background thread). OAuth 2.1 via DCR + PKCE; `FileTokenStorage` persists `client.json` + `tokens.json` (chmod 600). First connect opens a browser (one-shot localhost callback server captures `?code=`); tokens cached + auto-refreshed for headless runs. |
| `src/execution/robinhood.py` | `RobinhoodBroker` — same interface, agent MCP backend. Discovers tool surface at connect; auto-selects the `agentic_allowed` account. **Reads live**: `account_summary`, `positions` (mark-to-market via quotes, bounded pagination, per-cycle cache), `latest_prices`. **Writes dry-run-gated**: `place_buy`(by $)/`place_sell`(by qty) return `{status: dry_run}` and never call `place_equity_order` in dry-run. Live path optionally runs `review_equity_order` first and aborts on broker `order_checks`. Numeric order fields sent as strings per schema; responses parsed defensively. |

### Storage

| Module | Responsibility |
|---|---|
| `src/storage/db.py` | `Store` over SQLite. Tables: `runs`, `scores`, `orders`. Records every run/score/order in both dry-run and live (distinguished by `dry_run` flag). Backs daily guardrail accounting: `spend_today` / `trades_today` count only `submitted`/`filled` orders matching the current mode + today's date. |

### Scripts & tests

| File | Responsibility |
|---|---|
| `scripts/smoke_quiver.py` | Read-only: pulls each dataset, prints raw row counts + columns + canonical counts. Flags datasets that normalize to empty. |
| `scripts/rh_mcp_auth.py` | One-time browser OAuth; dumps tool list + sample read responses + a `review_equity_order` simulation (no real order). Confirms field mappings. |
| `scripts/smoke_robinhood.py` | Read-only RH check via MCP: account value, buying power, positions, sample prices. Forces dry-run. |
| `scripts/run_agent.sh` / `*.plist.example` | Scheduling wrappers (cron / launchd). |
| `tests/test_scoring.py`, `test_guardrails.py`, `test_pipeline.py` | Scorers on fixtures; cap/reject logic; full dry-run `execute_cycle` end-to-end with the real dry-run broker and no network. |

---

## Workflow diagrams

### 1. High-level architecture / data flow

```mermaid
flowchart LR
    QV[Quiver API<br/>alt-data signals]
    RH[(Robinhood<br/>agent MCP server)]

    subgraph agent[src/agent/run.py — orchestrator]
        direction TB
        Q[data/quiver.py<br/>pull + normalize<br/>→ ticker,date,value]
        S[scoring/*<br/>per-signal score<br/>→ composite + rank]
        D[strategy/decide.py<br/>→ TradeProposals]
        G[risk/guardrails.py<br/>cap / reject buys]
        X[execution/robinhood.py<br/>place orders<br/>dry-run gated]
        DB[(storage/db.py<br/>SQLite audit)]
    end

    QV -->|raw datasets| Q
    Q --> S --> D --> G --> X
    RH <-->|account / positions / prices reads| X
    X -->|orders writes if live| RH
    S -.scores.-> DB
    G -.rejections.-> DB
    X -.orders.-> DB
```

### 2. Trading-cycle orchestration (`run()` → `execute_cycle()`)

```mermaid
flowchart TD
    Start([python -m src.agent.run]) --> Cfg[load_config + setup_logging]
    Cfg --> Store[(open SQLite Store)]
    Store --> Kill{KILL file present?}
    Kill -->|yes| Abort[record run status=killed<br/>return 0 — no trading]
    Kill -->|no| RunRec[start_run → run_id]
    RunRec --> Login[broker.login<br/>OAuth connect + select agentic acct]
    Login --> Reads[account_summary + positions<br/>LIVE reads]
    Reads --> Pull[Quiver pull_all<br/>only needed datasets]
    Pull --> Cycle[[execute_cycle]]

    subgraph Cycle [execute_cycle — testable core]
        direction TB
        Sc[score_universe → composite, rank] --> RecS[record_score top 50]
        RecS --> Px[price_fn for candidates + holdings]
        Px --> Dec[decide → proposals]
        Dec --> Vet[Guardrails.vet → decisions]
        Vet --> Loop{for each decision}
        Loop -->|rejected| RecR[record_order status=rejected]
        Loop -->|approved buy| Buy[broker.place_buy $notional]
        Loop -->|approved sell| Sell[broker.place_sell qty]
        Buy --> RecO[record_order + tally]
        Sell --> RecO
        RecR --> Loop
        RecO --> Loop
    end

    Cycle --> Finish[finish_run status=ok + summary]
    Finish --> Close[broker.close]
    Close --> Done([exit 0])
    Abort --> Done
```

### 3. Scoring pipeline (`score_universe`)

Only scorers with a non-zero weight are built; gated signals (insiders,
attention) sit at weight 0, so they are neither built nor queried. Active path
below is solid; disabled (weight-0) scorers are dashed.

```mermaid
flowchart TD
    Frames[canonical frames<br/>congress, gov, lobbying, offexchange]
    Frames --> Build[build_scorers<br/>only weight ≠ 0]

    Build --> C[CongressScorer<br/>recency-weighted net $ → tanh]
    Build --> Gv[GovScorer<br/>contracts + 0.3·lobbying]
    Build --> O[OffExchangeScorer<br/>− short ratio contrarian]
    Build -.weight 0.-> I[InsidersScorer<br/>GATED]
    Build -.weight 0.-> A[AttentionScorer<br/>WSB+Wiki — GATED]

    C --> M[ticker × signal matrix]
    Gv --> M
    O --> M
    I -.-> M
    A -.-> M

    M --> W[per-row weighted average<br/>missing signal = no vote<br/>weights renormalized]
    W --> Comp[+ composite column]
    Comp --> Sort[sort by composite desc]
    Sort --> Out[ranked scores DataFrame]
```

### 4. Decide — proposal logic (`decide()`)

```mermaid
flowchart TD
    In[ranked scores + positions + prices]

    In --> Sells{{For each held position}}
    Sells --> E1{composite < exit_threshold?}
    E1 -->|yes| MkSell[propose SELL full qty]
    E1 -->|no| E2{price ≤ avg·1-stop_loss?}
    E2 -->|yes| MkSell
    E2 -->|no| E3{price ≥ avg·1+take_profit?}
    E3 -->|yes| MkSell
    E3 -->|no| Hold[no action]

    In --> Buys{{Candidates: composite > buy_threshold,<br/>not already held, top N}}
    Buys --> B1{valid price?}
    B1 -->|no| Skip[skip]
    B1 -->|yes| MkBuy[propose BUY<br/>target = max_position_usd × composite]

    MkSell --> Props[(TradeProposal list)]
    MkBuy --> Props
```

### 5. Guardrails — buy vetting (`Guardrails.vet`)

```mermaid
flowchart TD
    P[proposal] --> Side{side?}
    Side -->|sell, qty>0| ApproveSell[APPROVE — exits never blocked]
    Side -->|buy| Block{in blocklist?}

    Block -->|yes| Rej[REJECT]
    Block -->|no| Allow{allowlist set<br/>and not in it?}
    Allow -->|yes| Rej
    Allow -->|no| Price{price valid<br/>and ≥ min_price?}
    Price -->|no| Rej
    Price -->|yes| Cap[cap = min max_position_usd,<br/>max_portfolio_pct · value − existing]
    Cap --> Room{room > 0?}
    Room -->|no| Rej
    Room -->|yes| Open{new name and<br/>max_open_positions hit?}
    Open -->|yes| Rej
    Open -->|no| Daily[cap to remaining daily spend]
    Daily --> Trades{max_trades_per_day hit?}
    Trades -->|yes| Rej
    Trades -->|no| BP[cap to buying power]
    BP --> Min{target ≥ $1?}
    Min -->|no| Rej
    Min -->|yes| Approve[APPROVE possibly capped<br/>+ update running tallies]
```

### 6. Order execution & dry-run gating (`RobinhoodBroker`)

```mermaid
flowchart TD
    Call[place_buy $ / place_sell qty] --> Dry{dry_run?}
    Dry -->|yes| Stub[return status=dry_run<br/>place_equity_order NEVER called]
    Dry -->|no| Conn[ensure connected]
    Conn --> Rev{review_before_order?}
    Rev -->|yes| Review[review_equity_order simulation]
    Review --> Checks{order_checks present?}
    Checks -->|yes| Err[return status=error — aborted]
    Checks -->|no| Place
    Rev -->|no| Place[place_equity_order<br/>numeric fields as strings]
    Place --> Parse[parse result → id / state / detail]
    Parse --> Ret[return status + order id]
```

### 7. Robinhood MCP connection & OAuth (`McpConnection.connect`)

```mermaid
sequenceDiagram
    participant Agent as RobinhoodBroker
    participant Conn as McpConnection
    participant Store as FileTokenStorage
    participant RH as Robinhood MCP server
    participant Browser

    Agent->>Conn: connect()
    Conn->>Conn: start _AsyncBridge (loop on bg thread)
    Conn->>Store: get_client_info / get_tokens
    alt cached tokens valid
        Store-->>Conn: access + refresh token
        Conn->>RH: streamable-HTTP (Bearer)
    else first run / expired
        Conn->>RH: dynamic client registration (DCR)
        Conn->>Browser: open authorization URL (PKCE S256)
        Browser->>RH: user authorizes
        RH-->>Conn: redirect ?code= (localhost callback)
        Conn->>RH: exchange code → tokens
        Conn->>Store: persist client.json + tokens.json (600)
    end
    RH-->>Conn: session initialized
    Conn->>RH: list_tools
    RH-->>Conn: tool surface (get_accounts, get_portfolio, ...)
    Conn-->>Agent: ready
```

### 8. Persistence & daily accounting (`storage/db.py`)

```mermaid
erDiagram
    runs ||--o{ scores : has
    runs ||--o{ orders : has

    runs {
        int id PK
        text started_at
        text finished_at
        int dry_run
        text status
        text summary
    }
    scores {
        int id PK
        int run_id FK
        text ticker
        real composite
        text subscores
        text created_at
    }
    orders {
        int id PK
        int run_id FK
        text ticker
        text side
        real quantity
        real est_price
        real est_cost
        text order_type
        text status
        text reason
        int dry_run
        text rh_order_id
        text created_at
    }
```

`spend_today` / `trades_today` aggregate `orders` where `status IN (submitted,
filled)`, matching the current `dry_run` mode and today's date — feeding the
guardrail daily caps.

---

## Dataset availability / subscription gating

The Quiver subscription does not include every dataset. The app is built so a
missing dataset degrades **loudly and predictably**, never silently.

| Dataset | Live status | Scorer | Weight |
|---|---|---|---|
| congress | ✅ queryable | `congress` | 1.0 |
| gov + lobbying | ✅ queryable | `gov` | 0.5 |
| offexchange | ✅ queryable | `offexchange` | 0.5 |
| insiders | ❌ gated (403) | `insiders` | 0 (disabled) |
| wsb | ❌ gated (403) | `attention` | 0 (disabled) |
| wikipedia | ❌ missing (404) | `attention` | 0 (disabled) |
| allpatents | ❌ gated (403) | — (no scorer) | — |

How the design enforces this:

1. **Status tagging** — `quiver.py` `_classify` labels each pull `ok` / `empty`
   / `gated` / `missing` / `unavailable` / `error`, distinguishing "no access"
   from "no rows".
2. **Loud warning** — `run.log_data_availability` logs a WARNING for any needed
   dataset that isn't `ok`, naming the signal that won't contribute.
3. **Weight-0 = off, and never queried** — `build_scorers` skips zero-weight
   scorers, so disabled signals don't even hit (gated) endpoints.
4. **Future-ready** — gated scorers/normalizers stay registered; flip a weight
   in `config.yaml` to re-enable once the subscription includes the dataset.

## Safety controls (summary)

- **Dry-run default** — `DRY_RUN` env overrides `config.yaml`; writes gated in `robinhood.py`.
- **KILL file** — presence aborts the cycle before any trading.
- **Hard guardrails** — per-position/portfolio/daily/trade-count/open-position/buying-power/min-price/allow-block, capped not overshot. Sells never blocked.
- **Full audit** — every run, score, order in `data/agent.sqlite`.

## v1 limitations / next steps

- Orders are **market fractional** (buy by $, sell by qty); limit orders not yet wired through the broker.
- No backtesting harness yet (cached parquet in `data/cache/` is the raw material).
- Buys target **new** names only; position averaging-up not implemented.
- Scoring is intentionally basic — tune `config.yaml` weights/lookbacks.
- **Sphere-of-interaction** graph is gathered but **not yet wired to scoring**, and
  its core hypothesis (the orbit leaks before the trade) is unvalidated — needs a
  forward correlation study. Bluesky handles must be hand-seeded; donor edges are
  Quiver-gated; the noisy indirect-lobbying edges may want quarantining out of
  `member_contacts`.

---

## Subsystem: external signal sources (beyond Quiver)

Three free public sources feed extra signals. All are read-only GETs, daily
parquet-cached, and status-tagged like the Quiver layer; a missing key/token
degrades to "no signal" (logged), never a crash.

| Module | Source | Key | Role |
|---|---|---|---|
| `src/data/resolve.py` | SEC EDGAR `company_tickers.json` | none (needs descriptive User-Agent) | fuzzy name → ticker; bridges name-keyed sources to the ticker-keyed pipeline. |
| `src/data/congress_gov.py` | Congress.gov API + `unitedstates/congress-legislators` YAML | `CONGRESS_GOV_API_KEY` (5,000/hr) | advanced bills + `policyArea`; **bioguide-keyed** committee rosters (trades↔committees join with no name matching). House roll-call votes only (2023+). |
| `src/data/courtlistener.py` | CourtListener v4 | `COURTLISTENER_TOKEN` (**125/day**) | one cached SCOTUS cluster sweep/day; parties from the caption, signed by disposition, names→tickers via EDGAR. |
| `src/dataset/cosponsors.py` | GovInfo BILLSTATUS bulk ZIPs | none (no limit) | bioguide-keyed sponsor+cosponsor pairs → the reference dataset's co-sponsorship sphere (feeds the knowledge base, not a scorer). |

Three integrations preserve the canonical pipeline:
- **Committee-tagging** (`src/signals/congress_committee.py`, **live by
  default**) — enriches the *existing* congress signal: `apply_committee_weights`
  folds a relevance multiplier into a trade's `value` when the member's committee
  jurisdiction covers the ticker's sector. No new scorer/weight; toggled via
  `scoring.congress_committee_tagging` + `committee_relevance_multiplier`.
- **`scotus`** + **`legislation`** scorers — standalone signals, **weight 0 by
  default** until validated. Their datasets are external, so `run.needed_datasets`
  filters them out of the Quiver pull and `run.build_external_signals` fetches
  them via their own clients. Maps live in `config.yaml` under `external`
  (`committee_sectors`, `policy_sectors`).

## Subsystem: reference dataset (`src/dataset/`, `data/reference.sqlite`)

A relational **knowledge base** the agent reasons over, **separate from the audit
`agent.sqlite`**. Three anchors — **members** (Congress), **securities** (full
RH-tradable universe), **principals** (Trump/executive) — joined by trades,
holdings, committees, social, donors, gov contracts, lobbying, and sentiment.
BioGuide is the universal member join key. Schema + `DatasetStore` UPSERT live in
`src/storage/dataset_db.py` (`TABLES` registry).

- **Build model:** every loader only WRITES staging parquet to
  `data/staging/<source>/[shard_k/]<table>.parquet`; `merge.py` is the **single
  serial DB writer** (UPSERT) — this keeps SQLite's one-writer model happy while
  loaders run in parallel (`prices`/`universe` shard by `--shard k/N`). `build.py`
  records one `ingest_log` row per loader run. Quiver pulls here use a *separate*
  `data/cache/dataset/` so the wide-history window never collides with scoring's
  narrow lookback cache.
- **Build CLI:** `python -m src.dataset.build --source <name>|all|merge [--limit N] [--shard k/N] [--merge]`.
- **Initial build (2026-06-19):** `security_prices` **8,560,355** rows (6,821
  tickers, 2021→2026), `securities` 10,400, `lobbying` 92,739, `gov_contracts`
  10,936, `member_committees` 3,879, `members` 537, `trades` 952. Empty tables
  (`donors`, `member_associates`, twitter sentiment) are **known/flagged gaps**
  (no free source), not failures.

### Sphere of interaction (`cosponsors` / `bluesky` / `contacts` loaders)

A per-member **interaction graph** for the top-N most-FREQUENT traders
(`trades.top_traders` / `rank_traders`; knob `dataset.network.top_traders_n`,
default 20). The bet: disclosed trades are a *delayed* signal, so the people a
member interacts with may leak information *earlier*. **Data-gathering only — not
yet wired to scoring/trading, and the thesis is UNVALIDATED.**

- **Tables:** raw dated edges land in **`member_interactions`** (uid-hashed facts:
  `bioguide_id, source, kind, counterparty_*, date, ticker, detail`); they roll up
  into **`member_contacts`** (`first_seen` / `last_seen` / `interaction_count` =
  who + timing + relationship length) via `DatasetStore.rebuild_member_contacts`,
  re-derived from the full table at the end of every `merge.run`.
- **Sources:** **cosponsorship** (member↔member, both directions, dated by
  sponsorshipDate) from **GovInfo BILLSTATUS bulk ZIPs** — no key, no per-bill
  calls; **Bluesky** reply/repost/mention from the free **AT Protocol AppView** —
  no key, counterparties keyed by DID; **donor + indirect-lobbying** contacts
  derived network-free from already-staged `donors`/`lobbying`/`trades` parquet
  (like `sentiment.py`).
- **Config / pacing:** `dataset.network` (`top_traders_n`, `cosponsor_congresses`,
  `cosponsor_bill_types`, `social_lookback_days`, `bluesky_handles`); throttles
  `rate_limits.bluesky` / `rate_limits.govinfo`.
- **Gaps + status:** the congress-legislators feed carries **no Bluesky handles**,
  so seed `dataset.network.bluesky_handles {bioguide: handle}` by hand; `donors` is
  Quiver-gated so donor edges are empty. The cosponsor graph is **populated**
  (≈8.6k edges, all 20 members, real allies/dates); validating the hypothesis needs
  a forward study correlating sphere activity with subsequent trades + price moves.
- **Secret hygiene:** GovInfo + Bluesky need no key; `base.get_json` redacts
  `api_key`/`token` from any logged URL as a backstop.

## Subsystem: web service + dashboard

The **live UI is now a FastAPI backend (`src/api`: `app.py` + `routers/` +
`service.py` + `state.py`) with a React/Vite SPA in `client/`** that reads the real
pipeline (`execute_cycle` split into propose/execute). `web/dashboard.html` below is
retained only as a **static design reference** — superseded by `src/api` + `client/`.

The design-reference console is a standalone, single-file page (no build step):
- **Signals** tab — "thermal console" prototype (mock data).
- **Congress** tab — **live Quiver `congresstrading`**, mimics the "most
  popular" view, click a member → full trade history.
- **Reference** tab — live navigator over `data/reference.sqlite` via **sql.js
  WASM** (reads the real file): a patchbay of all tables by anchor with live row
  counts, a join-trail breadcrumb following FK hops, a filter/sort data grid, and
  a read-only SQL console.
