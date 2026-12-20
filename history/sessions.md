# Session log

Chronological record of Claude Code sessions, 2026-06-18 → 06-19. Several ran in
parallel (overlapping timestamps). Session IDs are the `.jsonl` transcript names
under `~/.claude/projects/-Users-user-Developer-stockMarket/`.

---

## 1. Foundation / v1  — `eeef46cf`
**06-18 02:34 → 14:17.** Started from `init`.

Built the v1 autonomous trading agent from scratch and made the **initial
commit `3681cdd`**. Established the canonical pipeline:
Quiver alt-data → normalize `{ticker,date,value}` → scoring engine → strategy
`decide()` → risk guardrails → dry-run broker → SQLite audit. Verified the
congress dataset via `smoke_quiver.py`. Explored Robinhood TOTP/2FA auth (later
abandoned for MCP — see session 3).

**Conclusion:** dry-run-tested v1 in place; `DRY_RUN` safe default; guardrails
enforced on every buy, sells never blocked.

---

## 2. API-call efficiency  — `28508eee` (+ short tail `ef780d58`)
**06-18 17:26 → 17:59.** Goal: *"find waste in API call making so I don't get
rate limited."*

Ran a `/batch` analysis across the project, which required a git repo — **the
repo was git-init'd here**, and the user directed **no remote** (sensitive
financial data; risk of accidental publish). Produced and merged the A2–A5
efficiency series:
- **A2** `a1133dd` — bound Quiver pulls to the configured lookback window.
- **A3** `fd6a5d3` — don't cache empty/throttled pulls (so the next run retries).
- **A5** `3e3605b` — surface Quiver throttling via a status check + backoff retry.
- **A4** `19277b2` — dedupe within-cycle position + quote reads.

**Conclusion:** *"Branch deleted, only `main` left at `19277b2`. A2–A5 fully
merged, tests green, local only."* (`ef780d58` was a brief tail: re-ran RH MCP
auth — *"robinhood-trading connected, /doctor issue resolved."*)

---

## 3. Robinhood MCP migration  — `75a7ab04`
**06-18 16:37 → 17:53.** Goal: *"finish app setup, attach my RH account"* →
*"change the architecture so Robinhood is accessed through MCP."*

Re-architected execution from `robin_stocks`/TOTP to the **official Robinhood
agent MCP server** (`agent.robinhood.com/mcp/trading`): OAuth 2.1 with DCR +
PKCE, token cache under `data/.rh_mcp/`, async↔sync bridge, browser callback for
the one-time authorize, auto-refresh for headless runs. The agentic account
(`agentic_allowed=true`) is auto-selected.

**Conclusion (verified):** end-to-end dry-run cycle **exit 0, clean** — MCP
connected, live reads correct (account connected, 0 positions), Quiver pulls fine,
5,769 tickers scored → 6 buy proposals → **all rejected by guardrails** (notional
too small) → 0 executed, **no real orders**. 23 tests pass. `robin_stocks`/TOTP
fully replaced.

---

## 4. Docs + dataset-gating discovery  — `933738c7`
**06-18 17:55 → 19:26.** Goal: write `APPLICATION.md` (project tree, module
summaries, mermaid diagrams) and annotate `quiver.py` for a novice reader.

The annotation surfaced **a major flaw**: a gated dataset was silently scoring 0.
Investigated subscription access — **only `congress`, `gov`, `lobbying`,
`offexchange` are queryable; `insiders`, `wsb`, `wikipedia`, `allpatents` are
plan-gated (401/403/404)**. The user chose **not to upgrade** (Quiver stopped
offering subscriptions; avoid drawing attention to the account).

Fixes:
- `quiver.py` `_classify` → `df.attrs["status"]` = `ok`/`empty`/`gated`/
  `missing`/`unavailable`/`error` (distinguishes *no access* from *no rows*).
- `run.log_data_availability()` **WARNs** when a weighted signal returns no data.
- Gated scorers stay registered but disabled via **weight 0** (weight-0 scorers
  aren't built, so their endpoints are never even queried).
- Split `OffExchangeScorer` out of `attention.py` (the one queryable "attention"
  dataset stands alone).

**Conclusion:** *"The flaw — fixed. 27 tests pass."* Only queryable signals
active; gated ones future-ready (flip a weight to re-enable).

---

## 5. Signals dashboard  — `e30c8173` (+ `8a3c5ad6`)
**06-18 18:08 → 21:55**, then **06-19 00:48 → 01:33.** Frontend-design skill;
built `web/dashboard.html`.

- `91a5228` — static "thermal console" **Signals** tab (mock data, design
  prototype).
- `55ece2c` — **Congress** tab using **live Quiver `congresstrading`**, mimicking
  the "most popular" view, with click-through to a single member's full trade
  history.
- `8a3c5ad6` — added a **Reference** tab: a live navigator over
  `data/reference.sqlite` via **sql.js WASM** (reads the real file, not a
  snapshot). Patchbay of all 18 tables grouped by the 3 anchors with live row
  counts; a join-trail breadcrumb that records FK hops (click a `bioguide_id`/
  `ticker` chip → pivot to that anchor); filterable/sortable data grid; ad-hoc
  read-only SQL console. **This tab is the current uncommitted change in
  `dashboard.html`.**

**Conclusion:** dashboard is a design/exploration surface separate from the
trading backend; backend WIP left untouched on each dashboard commit.

---

## 6. External signals  — `509e087d`
**06-18 20:55 → 22:31.** Added `COURTLISTENER_TOKEN` + `CONGRESS_GOV_API_KEY`
(both in gitignored `.env`).

Integrated three free public sources, all read-only daily-cached GETs that
degrade to "no signal" rather than crashing:
- **SEC EDGAR** (`resolve.py`, no key) — fuzzy company-name → ticker; bridges
  name-keyed sources to the ticker-keyed pipeline.
- **Congress.gov** (`congress_gov.py`) — advanced bills + `policyArea`; committee
  **rosters** from the no-key `unitedstates/congress-legislators` YAML, keyed by
  **BioGuide ID** (so trades↔committees join with no name matching). Built a
  **528-member** committee map; added a bounded detail-fetch to recover
  `policyArea` (the list endpoint omits it).
- **CourtListener v4** (`courtlistener.py`, 125/day) — one cached SCOTUS sweep/
  day. Fixed query params; discovered disposition text lives in the opinion
  `plain_text`, not the cluster → resolve parties first, deep-fetch the opinion
  only for the rare public-company case (throttled, capped 20/sweep).

Three integrations preserving the canonical pipeline: **committee-tagging**
(integration A, **live** — folds a relevance multiplier into a congress trade's
`value` when the member's committee jurisdiction covers the ticker's sector), and
standalone **`scotus`** + **`legislation`** scorers (B, C — **weight 0** until
validated).

**Conclusion:** both external sources verified live; 45 tests pass. (Landed in
commit `04bebfc`.)

---

## 7. Reference dataset subsystem + initial build  — `609bd848` → `069de454`
**06-18 ~22:00 → 06-19 07:03** (with `b31719c0`/`3cd3259f` resume stubs; the
user paused once to move the computer — work was committed and the build left
resumable).

Built `src/dataset/` and the **`data/reference.sqlite` knowledge base** — a
relational store the agent reasons over, **separate from the audit
`agent.sqlite`**. Three anchors — **members** (Congress), **securities** (full
RH-tradable universe), **principals** (Trump/executive) — joined by trades,
holdings, committees, social, donors, gov contracts, lobbying, sentiment.
BioGuide is the universal member join key.

- **Build model:** every loader only WRITES staging parquet to
  `data/staging/<source>/`; `merge.py` is the single serial DB writer (UPSERT),
  keeping SQLite's one-writer model happy while loaders run in parallel
  (`prices`/`universe` shard by `--shard k/N`). Committed as **`04bebfc`** on
  branch `reference-dataset`.
- **Prices fix + batching** (`069de454`, commit **`3dfe176`**): fixed RH
  historicals (`start_time`), batched the prices loader to **10 symbols/call**.

**Conclusion — initial build complete.** `reference.sqlite` final counts:
`security_prices` **8,560,355** (6,821 tickers, 2021→2026), `securities` 10,400,
`lobbying` 92,739, `gov_contracts` 10,936, `member_committees` 3,879,
`member_social` 1,658, `members` 537, `trades` 952, `member_holdings` 265,
`principal_trades` 135. Integrity ok, zero null closes. **Empty tables are
known/flagged gaps, not failures:** `donors` (bulk endpoint empty this plan),
`member_associates` (Wikidata best-effort), twitter sentiment + `principal_mentions`
(no free source → NULL).

---

## Loose ends carried forward
- Branch **`reference-dataset` not merged into `main`.**
- `web/dashboard.html` **Reference tab uncommitted.**
- `scotus` + `legislation` scorers still at **weight 0** (validate, then enable).
- Still open from v1: limit orders through the broker (currently market
  fractional), a backtesting harness over cached parquet, position averaging-up.
