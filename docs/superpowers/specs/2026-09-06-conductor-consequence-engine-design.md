# Conductor + Consequence Engine — Design

**Date:** 2026-09-06
**Status:** Approved (user, this session; plan file `~/.claude/plans/rosy-painting-finch.md`)
**Branch:** `conductor` (off `sell-study`)

## 1. Problem

The pipeline needs a human every day: the launchd job runs `--propose-only`,
proposals wait in the Decisions tab, and nothing trades unless the operator
approves. That measures the operator's consistency, not the data edge. The
ranking signals studied so far (congress buys/sells, insider Form 4) showed no
edge, so "rank tickers by composite score" is not where the money is either.

## 2. Direction (user, 2026-09-06)

The app's job is to find money in the **unseen second-order consequences of
market shifts**, automatically:

- Data collection starts before the open at a **variable time T** = the
  estimated duration of that day's collection routines. Not every day is the
  same.
- Large, infrequent routines run on the **weekend**.
- **Bluesky + news** are monitored continuously; a hit triggers a **5-level
  "news-cycle data collect"**: 1 = cable-news sites + executive social only;
  5 = all company leadership, financial data, government ties, and keep
  researching every tie found.
- Every time new data lands, an **action study** is produced: what to sell,
  what to buy, what to short. Every situation has an **albatross upside** — a
  rare, outsized asymmetric payoff hiding somewhere (golf sense).
- Execution is automatic so the edge, not the operator, is what gets measured.

## 3. Decisions (user-confirmed)

| Question | Decision |
|---|---|
| Execution | **Live tiny + paper twin.** Studies execute live on the mini at the current caps (`risk.max_position_usd` 50, `max_daily_spend_usd` 200, 5 trades/day) AND record a size-independent paper twin. The scheduled cycle drops `--propose-only`. |
| Shorts | **Long puts + inverse ETFs.** Robinhood has no equity shorting; the Agentic account is option level 2. Single-name bearish = buy a put; sector/market bearish = inverse ETF via the equity path. |
| LLM spend | **$5/day** cap. L1–L3 run daily; L4/L5 ride a weekend pool (assumed $15; confirm). |
| Executive social | **Bluesky Jetstream + news RSS + GDELT.** X is pay-per-use with no free tier; Truth Social exposes no feed (its RSS URL returns an SPA shell). |

## 4. Verified facts the design rests on (checked 2026-09-06)

- Mini is LIVE and armed; latest run 36 executed nothing (propose-only). Nightly
  autopull healthy (23/24 sources ok). Real autopull runtimes 21–57 min.
  Per-loader durations are not logged today.
- Exit-engine branch `claude/position-sell-strategy-24185c` (`exits.py`,
  `position_state`, 15-min `risk_check.py`) merges onto `sell-study` with 0
  conflicts.
- Bluesky `searchPosts` is 403 unauthenticated. Jetstream v2
  (`wss://jetstream.us-east.bsky.network/subscribe`) needs no auth; a
  subscription accepts ≤100 collections and ≤10,000 DIDs; `cursor` resumes.
- GDELT DOC 2.0 is free, no key, 1 request per 5 s. FEC
  `schedule_a?contributor_employer=` works (free key, 1000/hr). LDA
  `lda.gov/api/v1/filings/?client_name=` works anonymously. EDGAR full-text
  `efts.sec.gov/LATEST/search-index` works with a UA. RSS: CNN, Fox Business,
  NBC, WSJ, Google News return items; CNBC 403s without a browser UA.
- RH MCP exposes `get_option_chains/instruments/quotes`,
  `review_option_order`, `place_option_order` (single-leg at level 2),
  `get_equity_news`, `get_earnings_calendar`, `get_sec_filing*`.
- No LLM code exists in the repo. Claude API contract: `claude-opus-5` default,
  adaptive thinking, `output_config.effort`, `messages.parse()` structured
  outputs, `web_search_20260209` server tool, `tool_runner` + `@beta_tool`,
  task budgets.

## 5. Architecture

One long-running **`conductor` daemon** under launchd `KeepAlive` replaces the
two calendar-driven jobs (agent 12:00 PT, autopull 21:30). `rhrefresh` and
`web` stay. Rejected: rewriting plist times nightly (launchd cannot schedule
dynamic times cleanly, and the Jetstream listener needs a resident process
anyway); Managed Agents scheduled deployments (would move secrets and the
broker off the mini and break the KILL/ARM model).

```
src/conductor/  daemon.py (60 s tick, job registry, KILL/ARM checks, notify)
                schedule.py (PURE planner: durations + due-set + calendar -> timeline, T)
                jobs.py (job wrappers with duration capture -> job_runs)
src/watch/      events.py, rss.py, gdelt.py, bluesky_stream.py, triage.py
src/research/   ladder.py, kb_tools.py, ext_tools.py, ties.py, action_study.py,
                budget.py, study_eval.py
src/execution/robinhood.py  + options path (chain -> instrument -> review -> place; dry-run gated)
src/risk/guardrails.py      + _vet_option_buy; sells/closes never blocked
src/strategy/paper.py       + book column: 'funnel' | 'studies'
src/api/routers/events.py   + client EventsView + Conductor panel in HealthView
launchd/com.graham.stockmarket.conductor.plist ; scripts/install.sh ; scripts/mini
```

### Data flow

```
watchers (RSS/GDELT/Jetstream) -> events (level 1-5) -> ladder(level, budget) -> ActionStudy
loader completion (new rows)   -> "data_landed" events (L2) ---^
ActionStudy -> TradeProposal[] (equity long | inverse_etf | put | sell held)
   -> Guardrails.vet -> execute_decision (live, dry-run gated)
   -> PaperBook('studies').apply_study (paper twin)
timeline: premarket_collect @ (09:30 ET - T) -> trading_cycle @ open+5m
   -> risk_check every 15 min in hours -> post-close snapshot -> nightly due-set
weekend: Sat heavy loaders + L4/L5 queue; Sun merge/scores/study_eval/report
```

### T (pre-market start)

`T = safety_factor * EMA(critical-path job durations) + 10 min`, where the
critical path is the due set that the trading cycle depends on (Quiver pulls,
prices top-up, merge). Durations come from the new `job_runs` table; unknown
durations fall back to the observed 57-min heavy night. Start is clamped to no
earlier than `premarket_earliest_local` (03:00 PT).

### Safety invariants (unchanged)

- `KILL` checked every tick and before every execution; the daemon idles while
  it exists.
- `dry_run` gates every write, including `place_option_order`.
- Every buy (equity or put) passes `Guardrails`; sells/closes are never blocked.
  LLM output never bypasses guardrails; tickers are validated against KB
  `securities` and `broker.tradability()`.
- ARM-LIVE `off`: the daemon still collects, studies and paper-trades; it skips
  live execution.
- The LLM never sees secrets; only KB rows, public API results and RH reads.

## 6. Config additions

```yaml
conductor:
  enabled: true
  premarket_safety_factor: 1.3
  premarket_earliest_local: "03:00"
  cycle_after_open_min: 5
  risk_check_interval_min: 15
  weekend:
    heavy_loaders: [prices_full, insider_form345, cosponsors, contacts, fec_donations,
                    fred_series, census_imports, openfda_enforcement, fda_drug_shortages, cbp_uflpa]
    deep_research_day: sat
    eval_day: sun
watch:
  rss_feeds: {...}
  gdelt_terms: [...]
  bluesky_dids_file: data/watch_dids.json
  level_rules: {...}
research:
  models: {triage: claude-haiku-4-5, extract: claude-sonnet-5, reason: claude-opus-5}
  budget: {daily_usd: 5, weekend_pool_usd: 15}
  level_caps: {1: {llm: false}, 2: {max_usd: 0.10}, 3: {max_usd: 1.5, web_search_uses: 8},
               4: {max_usd: 5, tool_calls: 40}, 5: {max_usd: 15, task_budget_tokens: 150000}}
  families: {}
strategy:
  studies: {default_horizon_days: 20, max_positions_per_study: 3, paper_sleeve_usd: 1000}
risk:
  options: {max_premium_usd: 50, max_daily_premium_usd: 100, min_dte: 30,
            max_spread_pct: 0.20, exit: {loss_pct: 0.50, gain_pct: 1.00}}
  inverse_etfs: [SH, PSQ, DOG, RWM, SEF, ...]
```

Secrets: `ANTHROPIC_API_KEY` (new), `HEALTHCHECKS_URL_CONDUCTOR` (optional).

## 7. New tables (`agent.sqlite`)

`job_runs(job, started_at, finished_at, duration_s, status, notes)`;
`events(id, source, kind, level, title, url, text_hash, tickers, created_at, seen_at, study_id)`;
`action_studies(id, event_id, level, family, thesis, chain_json, positions_json, albatross_json, model, cost_usd, created_at)`;
`llm_spend(date, level, model, input_tokens, output_tokens, usd)`;
`study_ties(study_id, node_type, node_id, parent_id, edge_kind, source)`;
paper tables gain `book` (`funnel`|`studies`), `study_id`, `family`, `horizon_end`;
`proposals`/`orders` gain `instrument`, `study_id`, `family` (additive migration).
`TradeProposal` gains `instrument`, `study_id`, `family`, `option_id`.

## 8. ActionStudy schema

```
event_summary, level, hypothesis_family (policy_shock | supply_chain | regulatory_action |
   litigation | leadership | gov_contract_flow | political_tie | macro_flow | other)
consequence_chain: [{actor, mechanism, direction, lag_days, confidence}]
positions: [{ticker, instrument, direction, conviction 0-1, horizon_days, invalidation, why_unseen}]
sells: [{ticker, reason}]
albatross: {idea, ticker, instrument, why_market_misses_it, payoff_multiple_guess}
data_gaps: [str]; sources: [url]
```

## 9. Escalation ladder

| L | Collect | LLM | Tools |
|---|---|---|---|
| 1 | RSS + curated Bluesky DIDs + GDELT headlines; entity→ticker via `TickerResolver` | none | — |
| 2 | + RH news/fundamentals, KB joins (securities, gov_contracts, lobbying, insider_trades, supply-chain) | Sonnet 5 extract | KB reads |
| 3 | + `web_search_20260209` (≤8), sector peers, option-chain IV snapshot | Opus 5 | KB + RH reads |
| 4 | + EDGAR FTS/companyfacts, insider_trades by person, FEC schedule_a by employer, LDA by client, USAspending, Congress.gov hearings | Opus 5 tool_runner ≤40 calls | + ext tools |
| 5 | + recursive government ties (official → committees → KB trades/holdings/cosponsors/contacts + FEC receipts) until no new nodes or budget | Opus 5, task budget | + ties |

Triage base level: wire item = 1; ≥3 sources in 30 min = 2; government-action
keywords = 3; named public company + government actor = 4; named official +
company + money = 5. Budget downgrades; L4/L5 that don't fit queue for the
Saturday pool (paper-recorded at L3 meanwhile).

## 10. Learning loop

`study_eval.py` computes, per hypothesis family and level, abnormal return vs
SPY at horizon from the paper twin (size-independent) and from live fills,
plus hit-rate; writes `data/research/study_eval.md` on Sunday; auto-demotes a
family to paper-only when n ≥ 20 and mean abnormal ≤ 0 (alert). This is the
instrument that tests the data edge.

## 11. Roadmap

Phase 0 prerequisites (spec, merge exit engine, per-loader durations) →
Phase 1 conductor + adaptive schedule + ops → Phase 2 watchers + events +
Events tab → Phase 3 ladder L1–L3 + action studies + auto-execution + paper
twin → Phase 4 options path + L4/L5 → Phase 5 study_eval + Conductor panel +
docs. Each phase: TDD, tests pass, commit.

## 12. Risks flagged (operator decides)

- `risk.options.max_premium_usd` of $50 rejects most puts (a contract is
  premium × 100); inverse ETFs carry the bearish side until it is raised.
- Single daemon = single failure domain; mitigated by KeepAlive, dead-man ping
  and KILL.
- Studies are hypotheses, not validated signals; live exposure is bounded by
  the caps and `study_eval` turns them into evidence.
- Trump posts arrive only via news coverage (minutes of lag).
- The mini deploys `deploy.branch` (default `main`); merge or repoint before
  `scripts/mini deploy`.
