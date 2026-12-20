# CLAUDE.md

Guidance for Claude Code working in this repo.

## What this is
Autonomous trading agent: Quiver Quantitative alt-data signals → score/rank
stocks → place trades in the user's Robinhood account via the **official
Robinhood agent MCP server** (`https://agent.robinhood.com/mcp/trading`, OAuth).
Greenfield Python project. See `README.md` for user-facing docs.

## ⚠️ Safety rules (do not violate)
- **The Mac mini deploy runs LIVE by design** (user decision 2026-09-06):
  `DRY_RUN=false` in the mini's `~/.config/stockmarket/env`; ARM-LIVE boots
  armed and persists (`~/.config/stockmarket/arm_live`, `src/api/state.py`).
  The risk envelope is the account balance + `config.yaml` risk caps + `KILL`
  — NOT the arm gate. Don't flip the mini back to dry-run, don't re-add a
  deploy-time dry-run gate to `scripts/install.sh`, don't make ARM-LIVE reset
  on restart. Elsewhere dry-run stays the default; env `DRY_RUN` overrides config.
- **The schedule is autonomous by design** (user decision 2026-09-06): the
  conductor daemon (`launchd/com.graham.stockmarket.conductor.plist`,
  `src/conductor/`) runs the trading cycle with `propose_only=False` when the
  box is live AND ARM-LIVE is on; an un-armed live box runs it propose-only.
  Don't re-add a `--propose-only` to the scheduled path. `scripts/run_agent.sh`
  is the MANUAL wrapper and stays propose-only. The old calendar-driven
  agent/autopull plists are RETIRED (install.sh boots them out).
- All order WRITES must stay gated by `dry_run` in `src/execution/robinhood.py`.
  A placed order is `submitted` for ANY state in `ACCEPTED_ORDER_STATES`
  (incl. RH's live-pending `unconfirmed`/`new`); only those rows are agent-
  owned for the exit engine — don't narrow that set (2026-09-08 orphan bug).
  Reads (login/account/positions/prices) are live and fine in dry-run.
- Guardrails in `src/risk/guardrails.py` are the last line of defense; keep them
  enforced on every buy. Sells (exits) are intentionally never blocked.
- The `KILL` file (repo root) aborts a cycle. Don't bypass that check.
- **LLM output is a hypothesis, never an order.** Every action-study position
  goes through `validate_study` (tradable universe, instrument rules) and the
  SAME `Guardrails.vet` + `execute_decision` path as score-driven trades;
  study sells only touch agent-opened holdings. Research spend is capped by
  `research.budget` (`llm_spend` ledger) — don't bypass `Budget.affordable_level`.
- **Options (long puts only).** `broker.buy_put`/`close_option` are dry-run
  gated; `review_option_order` is MANDATORY before `place_option_order` (a
  failed review aborts); every order carries a fresh `ref_id`. Put buys pass
  `_vet_option_buy` (`risk.options.max_premium_usd` — default $50 = the equity
  cap, so most puts are rejected until raised deliberately; daily premium cap;
  liquidity: bid > 0, spread ≤ max_spread_pct). Closes are never blocked;
  `risk_check` closes only agent-opened puts (loss/gain/near-expiry).
- **Family gates are evidence, not opinion.** `study_eval` (Sunday) demotes a
  hypothesis family to paper-only when ≥ `research.gate_min_n` matured paper
  twins show mean abnormal return ≤ 0, and re-enables it when the metric turns
  positive; `research.families.<f>.live` is the operator override. Don't hand-
  edit `family_gates`; don't lower `gate_min_n` to force a verdict.
- **The UI has NO buy path** (manual orders are sell-only); the ledger/dissect
  tables are audit side-channels — writes are best-effort and never gate trading.
  Every hook (`snapshot_account`, `record_exit_checks`, `record_skips`,
  `sync_fills`, study notes) is wrapped in `try/except Exception:
  log.exception(...)`; `explain_exits`/`explain_skips` are pure and run AFTER
  the decision. `sync_fills` is a broker READ only.
- Secrets live only in `.env` (gitignored). Never hardcode or print them.

## Architecture
```
src/config.py            load .env (secrets) + config.yaml (tunables)
src/data/quiver.py       wrap quiverquant; normalize each dataset to canonical
                         {ticker,date,value}; cache raw -> data/cache/*.parquet
src/data/resolve.py      SEC EDGAR company name->ticker resolver (fuzzy, cached)
src/data/congress_gov.py Congress.gov API (bills) + congress-legislators YAML
                         (bioguide->committee map); legislation_canonical()
src/data/courtlistener.py CourtListener v4 daily SCOTUS sweep -> signed events
src/signals/congress_committee.py  committee-tag congress trades (relevance x mult)
src/scoring/             base.py (Scorer + tanh/recency utils), one module per
                         signal (congress, insiders, gov, offexchange, attention,
                         scotus, legislation, gov_calendar), engine.py (composite+rank)
src/strategy/decide.py   ranked scores + holdings -> TradeProposal list (buys);
                         sells delegate to exits.py
src/strategy/exits.py    exit-rule engine (pure, no I/O): hard stop, trailing
                         stop (HWM), scale-out TP tiers, signal-loss, max-age,
                         composite exit. Knobs in strategy.exits (config.yaml);
                         legacy flat stop_loss_pct/take_profit_pct override it.
                         Sells only AGENT-OPENED positions (orders-table buys,
                         mode-matched); manual holdings untouched. Per-position
                         state (HWM/tiers/score-misses) in position_state table.
                         explain_exits/check_position = the SAME per-position
                         evaluator, returning PositionCheck rows (distances to
                         stop/trail/TP, held days) -> exit_checks audit table;
                         evaluate_exits is the sells-only view of it.
src/agent/risk_check.py  intraday exit entrypoint (python -m src.agent.risk_check):
                         positions + quotes only, price-based rules, no buys;
                         cron ~15min in market hours (scripts/run_risk_check.sh)
src/strategy/funnel.py   anticipatory funnel: rank_candidates narrows the universe
                         (gov-calendar sectors -> news/social/sentiment gates)
src/watch/               watchers the conductor ticks each minute: rss.py (stdlib
                         RSS/Atom), gdelt.py (DOC 2.0, 1 req/5 s), bluesky_stream.py
                         (Jetstream firehose, curated DIDs, cursor resume), tickers.py
                         (KB name/cashtag matcher), triage.py (rule levels 1-5),
                         service.py (poll cadence + ingest -> events table)
src/research/            research LADDER (Phase 3): budget.py (llm_spend ledger,
                         $1/day + $5 weekend pool, level downgrade; level max_usd
                         is a HARD stop inside the tool-runner loop), kb_tools.py
                         (read-only KB/RH @beta_tool functions), prompts.py,
                         ladder.py (L1 context / L2 Sonnet parse / L3 Opus tool
                         runner + web search -> memo -> ActionStudy),
                         action_study.py (pydantic schema, validate, -> proposals),
                         execute.py (study cycle: priority + story dedupe ->
                         ladder -> guardrails -> execute_decision + study_positions
                         paper twin), ext_tools.py (L4: EDGAR FTS, Form-4 leadership,
                         FEC schedule_a, LDA, USAspending, hearings, KB members),
                         ties.py (L5: bounded BFS over the member graph -> dossier
                         -> refine pass; study_ties table), study_eval.py (twins
                         marked at horizon daily; per-family/level abnormal vs
                         SPY; family_gates; data/research/study_eval.md).
                         Also the older backtest + forward-eval harness (T2
                         study: disclosed-trade signals show no edge -> congress
                         weight 0; paper-first go-live gated on forward results)
src/risk/guardrails.py   hard limits; caps/rejects buys. killswitch.py = KILL file
src/execution/mcp_client.py  MCP plumbing: OAuth(DCR+PKCE), token cache,
                         async->sync bridge (every call/connect bounded by
                         DEFAULT_*_TIMEOUT_S; cancels + raises TimeoutError),
                         browser callback
src/execution/robinhood.py  RobinhoodBroker over the agent MCP server; same
                         interface as before; reads live, writes dry-run-gated.
                         Tool surface discovered at connect, mapped defensively;
                         place_equity_order preceded by review_equity_order check
src/execution/fills.py   sync_fills: mirror the broker's order state onto live
                         'submitted' rows (fill price/qty, cancelled). Broker
                         READ + Store.update_order_fill only; never raises.
src/storage/db.py        SQLite audit: runs, scores, orders (+ daily tallies);
                         dissect side-channels account_snapshots, exit_checks,
                         skips (append-only, audit-only)
src/storage/dataset_db.py DatasetStore for data/reference.sqlite (the relational
                         KNOWLEDGE BASE, distinct from the audit db); idempotent
                         UPSERT (uid hash for facts, COALESCE for dims) + ingest_log
src/dataset/             reference-dataset loaders + merge.py + build.py CLI (see
                         "Reference dataset" below); includes the "sphere of
                         interaction" loaders (cosponsors/bluesky/contacts). Each
                         loader only WRITES staging parquet; merge is sole DB writer.
                         autopull.py = due-set runner (called by the conductor
                         pre-market; manual: python -m src.dataset.autopull):
                         age-based due-check over ingest_log vs DEFAULT_CADENCE_DAYS
                         (config `schedule:` overrides; daily prices = short-span
                         top-up, monthly prices_full backfill), then merge+scores.
                         Exclusive flock data/autopull.lock; manual builds take it
                         shared (warn, never block). `--plan` previews the due set.
src/analytics/           merge-time derived analytics over the KB. corruption.py:
                         trade_returns + member_scores rebuild (directed excess
                         return vs SPY on disclosed trades + FEC-receipt percentile
                         -> composite "corruption" SUSPICION heuristic). Rebuilt
                         authoritatively (clear+insert) after every merge; also
                         `build.py --source scores` recomputes without refetch.
                         decisions.py: read-only dissection over agent.sqlite
                         (+ reference.sqlite closes) — one ledger row per
                         decision (buy/sell/reject/error/hold/skip/study/cycle),
                         forward returns r1/r5/r20, FIFO round_trips, attribution
                         by source/family. Writes nothing. TRIAL_START=2026-09-08.
src/agent/run.py         orchestrator; execute_cycle() splits propose/execute (the
                         testable core); snapshot_cycle() = post-close paper mark
src/agent/risk_check.py  intraday exit check (positions + quotes only; exits.py rules)
src/conductor/           THE scheduler (daemon.py, launchd KeepAlive): plans each
                         local day via schedule.py (pure: T = factor * sum(EMA job
                         durations of the due-set + merge) + pad, clamped to
                         premarket_earliest_local; weekend heavy/eval; holiday
                         collect-only) and dispatches jobs.py wrappers
                         (autopull.run / run.run / risk_check.main / snapshot) on a
                         worker thread under a watchdog (conductor.job_timeout_min,
                         per-job job_timeouts_min): a hung job is abandoned as
                         'timeout' so ticks/watchers continue.
                         job_runs (agent.sqlite) = durations + restart-safe
                         done-check keyed on the planned slot_day. KILL -> idle.
                         `python -m src.conductor.daemon --plan [--date D]`
src/api/                 FastAPI backend over the pipeline (app.py + routers +
                         service.py); React/Vite SPA in client/ is the live UI.
                         READ-ONLY over trading: the human-in-the-loop endpoints
                         (propose/execute/approve/reject/tune, old annotations)
                         are GONE — the conductor decides. routers/account.py =
                         /api/account/summary|curve|positions (live read, falls
                         back to the newest account_snapshots row).
                         routers/dissect.py = /api/dissect/ledger|decision/{key}|
                         attribution|annotate over src/analytics/decisions.py.
                         POST /orders/manual is sell-only (buy -> 400) and stays
                         dry-run + ARM-LIVE gated. deps.get_store honours env
                         AGENT_DB_PATH (laptop dev against a pulled mini db).
                         routers/members.py = read-only study module: corruption
                         leaderboard (/api/members), member card, Bluesky stream
                         (/api/posts) -> client Members + Stream tabs.
                         routers/family.py = Trump-family tracker (/api/family/
                         summary|filings|trades) -> client Family tab.
                         web/dashboard.html is now a static DESIGN reference only
src/inspect/             READ-ONLY data-inspection CLI over reference.sqlite
                         (`python -m src.inspect`, alias `chk`): global fuzzy
                         spotlight (fuzzy.py, rapidfuzz), smart parameterized
                         filters (filters.py), fzf picker (picker.py), curated
                         member/ticker/sphere cards + flat table browse
                         (queries.py), rich/json/csv output (render.py). Opens the
                         DB with mode=ro so it can never mutate the KB.
scripts/                 smoke_quiver.py, smoke_robinhood.py, smoke_bluesky.py
                         (read-only), run_agent.sh (manual propose-only cycle),
                         run_conductor.sh (launchd wrapper), chk (inspect-CLI launcher),
                         install.sh (mini deploy: venv+env link+launchd; run by
                         the mini's post-receive hook), mini (laptop-side ops:
                         status|live|dryrun|restart|prices|logs|deploy|db-pull
                         over ssh; db-pull = sqlite .backup + scp of the mini's
                         audit db -> data/agent.mini.sqlite for AGENT_DB_PATH),
                         backfill_dissect.py (one-shot, idempotent, run on the
                         mini after deploy: fill sync + first account snapshot +
                         reconstructed skips; --no-broker skips the RH steps)
tests/                   test_scoring/guardrails/pipeline/data/dataset, plus
                         test_api, test_research, test_funnel_pipeline, test_scotus,
                         test_legislation, test_congress_committee, test_resolve,
                         test_fills, test_analytics_decisions, test_backfill_dissect
```

Data flow: `run()` does live I/O (RH login/reads, Quiver pulls), then
`execute_cycle()` does score→decide→guardrails→execute→persist on those inputs.
`execute_cycle()` takes a broker + `price_fn`, so it's tested with the real
dry-run broker and no network (`tests/test_pipeline.py`).

## Conventions
- Canonical Quiver schema is `ticker, date, value` (value SIGNED for flows).
  Add new signals by writing a normalizer in `quiver.py` (register in `DATASETS`)
  + a `Scorer` subclass returning a per-ticker Series in `[-1,1]` (register in
  `engine.SCORER_CLASSES` and `run.SCORER_DATASETS`).
- Tune behavior via `config.yaml` (weights, lookbacks, thresholds, risk limits),
  not code, where possible.
- Raw Quiver columns vary — column lookup in `quiver.py` is defensive
  (`_find_col` with candidate lists). Use `scripts/smoke_quiver.py` to see real
  columns before changing a normalizer.
- **Dataset access / gating.** This subscription can query `congress`, `gov`,
  `lobbying`, `offexchange` only. `insiders`, `wsb`, `wikipedia`, `allpatents`
  are plan-gated (403). Each pull is tagged with a status
  (`ok/empty/gated/missing/unavailable/error`, see `quiver.py` `_classify`); a
  gated/missing signal must NOT silently contribute 0 — `run.log_data_availability`
  warns. Gated scorers stay registered but are disabled via **weight 0** in
  `config.yaml` (weight-0 scorers aren't built, so their endpoints are never even
  queried). Re-enable a signal by giving it a non-zero weight once accessible.

## External signal sources (beyond Quiver)
SEC EDGAR, Congress.gov, CourtListener, GovInfo — full API reference, rate
limits, and the committee-tagging/scotus/legislation integrations moved to
skill `external-signals` (`.claude/skills/external-signals/SKILL.md`).

## Reference dataset (`src/dataset/`, `data/reference.sqlite`)
Relational knowledge base build model, loaders, rate limits, sphere-of-
interaction subsystem, and corruption study module — full reference moved to
skill `reference-dataset` (`.claude/skills/reference-dataset/SKILL.md`).

## Commands
Full command reference (tests, dataset builds, smoke checks, RH MCP auth,
dry-run cycle, intraday risk-check, inspect CLI, web service startup) moved to
skill `project-commands` (`.claude/skills/project-commands/SKILL.md`).

## Status / next steps
v1 trading pipeline complete + dry-run tested. Layered on since: external signals
(committee-tagging live; `scotus`/`legislation`/`gov_calendar` at weight 0 until
forward-validated); a paper-first go-live + anticipatory funnel
(`src/strategy/funnel.py`) gated on `src/research` forward-eval (the T2 study found
disclosed-trade signals have **no edge**, so `congress` weight is 0); a **FastAPI +
React/Vite web service** (`src/api` + `client/`, `web/dashboard.html` now a static
design reference); reference dataset (`data/reference.sqlite`: 8.56M price rows +
member/security/principal knowledge base); and "sphere of interaction" subsystem
(per-member interaction graph for top-20 traders). **Dashboard remake 2026-09-08**
(branch `dashboard-remake`, spec
`docs/superpowers/specs/2026-09-08-account-state-and-dissect-dashboard-design.md`):
the human-in-the-loop console is replaced by a read-only **Account** view +
**Dissect** tool (decision ledger, evidence drawer, P&L attribution) over new
audit side-channel tables — the conductor trades, the UI only watches.

**Direction change 2026-09-06** (spec `docs/superpowers/specs/2026-09-06-conductor-consequence-engine-design.md`,
status `history/status-2026-09.md`): autonomous "consequence engine" —
conductor daemon (Phase 1 DONE) -> watchers + events (Phase 2 DONE) -> research
ladder L1-L3 + action studies + paper twin (Phase 3 DONE, needs
ANTHROPIC_API_KEY on the mini) -> puts + L4/L5 (Phase 4 DONE) -> study
evaluation + family gating + Conductor panel (Phase 5 DONE). All five phases
merged to `main` and DEPLOYED to the mini 2026-09-07; first autonomous cycle
2026-09-08 09:35 ET (deploy notes: `history/status-2026-09.md`).

**Active work** (full detail: `history/status-2026-07.md`):
- **Supply-chain leading-indicators pivot** — 5/12 loaders built + integrated
  (UNCOMMITTED); hypothesis UNVALIDATED, data-gathering only, not yet scored.
- **Trump-family filing tracker (Family tab)** — `oge_disclosures` +
  `sec_person_filings` loaders, `principal_filings` table, `src/api/routers/family.py`.
  Gotchas: **zero insider_trades rows for Eric is CORRECT, not a bug** (he files
  13D/G only); **do not seed Bluesky handles for the sons** (parody accounts only,
  verified 2026-07).
- **Corruption study GUI (Members + Stream tabs, UNCOMMITTED)** — composite score
  is a study/ranking heuristic ONLY, not a trading signal, not validated.
  `dataset.network.bluesky_handles` still empty → member stream empty until
  hand-seeded + verified.

**Branch:** `dashboard-remake` (off `main`; mini deploys `deploy.branch`). **Session history:** see `history/`
(`README.md` timeline + `sessions.md`) for why each subsystem exists.
