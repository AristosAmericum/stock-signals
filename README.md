# stockMarket — Quiver-driven autonomous Robinhood trading agent

Pulls alternative-data signals from the [Quiver Quantitative API](https://api.quiverquant.com),
scores/ranks stocks, and (when enabled) **autonomously** places trades in your
Robinhood account via the **official Robinhood agent MCP server** (OAuth). The
scoring logic is intentionally simple in v1 and meant to evolve.

> ⚠️ **Real money + real risk.** Trades go through Robinhood's official agent
> MCP API on an account you explicitly enable for agentic trading
> (`agentic_allowed`). Fully autonomous trading means a bug can lose money with
> no confirmation prompt. Keep `DRY_RUN=true` until you have watched several
> dry-run cycles, then go live with the **tightest** guardrails on a **small
> dedicated account**.

## Getting started (new clone)

```bash
git clone https://github.com/AristosAmericum/stockMarket.git
cd stockMarket

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # fill in keys — see table below
bash scripts/install-hooks.sh # installs pre-push secret scanner
```

**API keys** — what you actually need:

| Variable | Required for | Where to get | Cost |
|---|---|---|---|
| `QUIVER_TOKEN` | Live signal pulls | [quiverquant.com](https://api.quiverquant.com) | Paid |
| `CONGRESS_GOV_API_KEY` | Committee signal | [api.congress.gov](https://api.congress.gov/sign-up/) | Free |
| `COURTLISTENER_TOKEN` | SCOTUS signal | [courtlistener.com](https://www.courtlistener.com/sign-in/) | Free |
| `FEC_API_KEY` | Donation scores | [api.data.gov/signup](https://api.data.gov/signup/) | Free |
| `FRED_API_KEY` | Supply-chain cost data | [fred.stlouisfed.org/docs/api](https://fred.stlouisfed.org/docs/api/api_key.html) | Free |
| `CENSUS_API_KEY` | Import-flow data | [api.census.gov/data/key_signup](https://api.census.gov/data/key_signup.html) | Free |
| `TIINGO_TOKEN` | Back-test price data | [tiingo.com](https://www.tiingo.com/account/token) | Free tier |
| Robinhood OAuth | Live trading | `python scripts/rh_mcp_auth.py` (browser flow) | Needs agentic account |

**Without any keys** — tests and static code still work:

```bash
python -m pytest tests/ -q          # no network, no keys needed
```

**Without Robinhood OAuth** — can still run dry-run cycles if you have Quiver:

```bash
DRY_RUN=true python -m src.agent.run
```

**Web dashboard** — works as long as backend starts (Quiver key needed for live data):

```bash
python -m src.api.app &      # backend on :8000
cd client && npm run dev     # frontend on :5173 → open http://localhost:5173
```

---

## How it works

```
Quiver API ─► data/quiver.py ─► scoring/ ─► strategy/decide.py ─► risk/guardrails.py ─► execution/robinhood.py
 (signals)     (normalize)     (rank)       (propose trades)      (cap/reject)          (place orders / dry-run)
                                                   │
                                            storage/db.py  (SQLite audit: runs, scores, orders)
```

Signals (each maps to a per-ticker score in `[-1, 1]`; the composite is a
config-weighted blend — see `config.yaml`):

- **Active** (subscription can query): **congressional trading**, **gov
  contracts + lobbying**, **off-exchange short volume** (contrarian).
- **Wired but disabled** (plan-gated on this subscription, weight 0 in config):
  **insider (Form 4)** and **retail attention** (WSB mentions + Wikipedia views).
  The code keeps these registered; give them a non-zero weight to re-enable once
  your plan includes them.

The data layer tags every pull with a status (`ok`/`gated`/`missing`/…), and a
run **warns** if a weighted signal can't be fetched — a gated dataset never
silently contributes 0. Disabled (weight-0) signals are not built and their
endpoints are never queried.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # then fill in credentials (see below)
```

### Credentials
- `QUIVER_TOKEN` (`.env`, gitignored) — from https://api.quiverquant.com (paid;
  some datasets need a higher tier — those simply contribute 0 if your plan
  lacks access).
- **Robinhood** uses OAuth via the agent MCP server — no username/password/TOTP.
  Authorize once in a browser; tokens cache under `data/.rh_mcp/` (gitignored)
  and refresh automatically for headless runs:
  ```bash
  python scripts/rh_mcp_auth.py   # opens browser; on success dumps the tool schema
  ```
  Trades require an account with **agentic trading enabled** (`agentic_allowed`,
  shown as the "Agentic" account in the Robinhood app); it is auto-selected.

## Running

Always validate read-only access first:

```bash
python scripts/smoke_quiver.py      # pulls each dataset, prints columns + counts
python scripts/rh_mcp_auth.py       # one-time browser OAuth (skip if already done)
python scripts/smoke_robinhood.py   # connects via MCP, prints account + positions. NO orders.
```

Then a full **dry-run** cycle (default — places no real trades):

```bash
DRY_RUN=true python -m src.agent.run
```

Inspect what it *would* have done:

```bash
sqlite3 data/agent.sqlite "SELECT ticker, side, status, target_usd, reason FROM orders ORDER BY id DESC LIMIT 20;"
# logs also in logs/agent_YYYY-MM-DD.log
```

### Going live (deliberate, separate step)
1. Fund a **small dedicated** Robinhood account.
2. In `config.yaml` set the tightest guardrails (e.g. `max_position_usd: 10`,
   `max_daily_spend_usd: 30`, low `max_trades_per_day`).
3. Set `DRY_RUN=false` (env) **or** `dry_run: false` (config). Env wins.
   On the mini deploy: `scripts/mini live` (rewrites the env line, restarts
   the web job, verifies `/api/health` + `/api/arm-live`).
4. Run once manually, confirm the Robinhood push notification and the SQLite
   `orders` row agree. Widen limits only after observing behavior.

## Safety controls
- **Dry-run by default.** `DRY_RUN` env overrides `config.yaml`; empty/unset →
  config's `dry_run` (true). The Mac mini deploy runs **live** on purpose.
- **ARM-LIVE (web console).** A live process boots armed; the dashboard toggle
  pauses real orders, and the pause persists across restarts
  (`~/.config/stockmarket/arm_live`). Each execute still asks for confirmation.
- **Kill switch.** Create a `KILL` file in the repo root → the next cycle aborts
  before any trading. Delete it to resume.
  ```bash
  touch KILL     # stop    /    rm KILL   # resume
  ```
- **Hard guardrails** (in `config.yaml` → `risk`), enforced on every buy and
  capped rather than overshooting: per-position $, per-portfolio %, daily spend,
  trades/day, max open positions, min price, allow/block lists, buying power.
  Sells (exits) are never blocked.
- **Full audit trail** in `data/agent.sqlite` (`runs`, `scores`, `orders`).

## Scheduling
Run daily after Quiver's data refresh. Example with launchd (macOS):

```bash
cp scripts/com.stockmarket.agent.plist.example ~/Library/LaunchAgents/com.stockmarket.agent.plist
# edit paths inside, then:
launchctl load ~/Library/LaunchAgents/com.stockmarket.agent.plist
```

Or cron:
```
30 16 * * 1-5  cd /Users/user/Developer/stockMarket && ./scripts/run_agent.sh >> logs/cron.log 2>&1
```

### Nightly data pulls (autopull)
The reference dataset refreshes itself via `python -m src.dataset.autopull`:
an age-based due-check over `ingest_log` runs each loader on its cadence
(prices/trades/contracts/lobbying daily, Trump-family filing trackers daily —
Quiver Trump trades + OGE 278/278-T release tripwire + EDGAR polling of
Donald Trump Jr. / Eric Trump reporting-owner CIKs, interaction graph weekly,
dimensions + supply-chain monthly, full 5y price backfill monthly), then
merges and rebuilds scores. Daily price runs use a short top-up span
(`schedule.prices_daily_span`, default 10d). Missed nights self-heal — the
due-check catches up at the next fire. Preview with
`python -m src.dataset.autopull --plan`; failures surface in the dashboard's
Health tab (no separate alerting).

```bash
cp scripts/com.stockmarket.autopull.plist.example ~/Library/LaunchAgents/com.stockmarket.autopull.plist
# edit paths inside, then:
launchctl load ~/Library/LaunchAgents/com.stockmarket.autopull.plist
```

## Web dashboard
A live FastAPI backend + React/Vite frontend for real-time signal browsing, reference
data exploration, and audit trail inspection:

```bash
# Terminal 1: start the FastAPI backend on :8000
python -m src.api.app

# Terminal 2: start the React dev server on :5173
cd client && npm run dev

# Open http://localhost:5173 in your browser. Frontend auto-proxies /api to the backend.
```

Tabs: **Account** (equity curve, positions with their exit distances, today's
activity, what the conductor does next), **Dissect** (every decision the agent
made or skipped, its evidence, forward returns and P&L attribution), **Events**,
**Health**, and a **Research** group (Congress, Members, Family, Stream,
Reference). The dashboard is read-only over trading: the conductor decides, and
the UI has NO buy path — the only order it can send is an emergency sell on an
agent-opened position (dry-run + ARM-LIVE gated, with a confirm dialog).

To browse the Mac mini's live trial data from the laptop: `scripts/mini db-pull`,
then start the backend with `AGENT_DB_PATH=data/agent.mini.sqlite`.

## Inspecting the data (`chk`)
A read-only CLI for browsing the reference knowledge base (`data/reference.sqlite`)
by hand — global fuzzy search, smart filters, and curated cards that join across
the schema. It never writes (the DB is opened read-only).

```bash
python -m src.inspect find pelosi               # fuzzy spotlight across members/tickers/orgs
python -m src.inspect member boozman            # member card: trades, committees, sphere
python -m src.inspect ticker nvda               # security card: who traded it, contracts, price
python -m src.inspect sphere boozman            # the member's interaction graph
python -m src.inspect trades --ticker NVDA --txn_type sell --since 2026-01   # smart filters
python -m src.inspect query "SELECT ..." --csv  # read-only SELECT escape hatch (json/csv too)
```

Tired of typing `python -m src.inspect`? It has a configurable alias (default
`chk`, set in `config.yaml` under `inspect.alias`). Use `scripts/chk` directly, or
install a permanent shell alias with `python -m src.inspect alias --install`.
Needs `fzf` on PATH for the interactive `--pick` picker (optional — it degrades to
a numbered menu).

## Tests
```bash
python -m pytest tests/ -q     # scoring, guardrails, and a dry-run end-to-end cycle (no network)
```

## Beyond v1
**Web dashboard** is live (see above). **Reference dataset** built (`data/reference.sqlite`:
8.56M price rows + Congress members, securities, principals, interactions, contracts, lobbying).
**Supply-chain data pivot:** Congress signal showed no edge in backtesting; now piloting
free/public supply-chain signals (cost→margin, shortage→pricing, volume→demand, disruption
events) across 5 consumer/health sectors. 5 loaders integrated (fred_series, census_imports,
openfda_enforcement, fda_drug_shortages, cbp_uflpa); 7 remaining. Hypothesis unvalidated.

**Still on the backlog:**
- Orders are **market fractional** (buy by dollar, sell by quantity); limit
  orders not yet wired through the broker.
- Scoring is deliberately basic — tune weights/lookbacks in `config.yaml`, then
  add backtesting against the cached parquet pulls in `data/cache/`.
- Buys target **new** names only; position averaging-up is not yet implemented.
- Supply-chain loaders are data-gathering only — not yet wired to scoring/trading.
