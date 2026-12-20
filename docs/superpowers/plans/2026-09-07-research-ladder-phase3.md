# Research Ladder L1–L3 + Action Studies (Phase 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (user directive: single agent, no subagents). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn triaged events into **action studies** (what to buy / sell / short, plus the albatross idea) through a budgeted 3-level research ladder, execute the resulting proposals through the existing guardrails, and record a size-independent paper twin per study position so the edge can be measured.

**Architecture:** `src/research/budget.py` (LLM spend ledger + level downgrade), `kb_tools.py` (read-only KB/RH tools exposed to the model), `action_study.py` (pydantic schema → `TradeProposal`s, persistence), `ladder.py` (L1 no-LLM context; L2 Sonnet `messages.parse` over inlined context; L3 Opus tool-runner research memo + web search, then a structured parse), `execute.py` (study → guardrails → `execute_decisions` → `study_positions` twin). A new conductor job `study_cycle` drains the event queue every 15 min inside a daily window. Model calls are behind an injectable client factory; tests use a fake client.

**Tech Stack:** `anthropic` 1.4.0 (installed; `claude-opus-5`, `claude-sonnet-5`; `messages.parse` structured outputs; `client.beta.messages.tool_runner` + `@beta_tool`; `web_search_20260209`), pydantic 2, sqlite.

**Spec:** `docs/superpowers/specs/2026-09-06-conductor-consequence-engine-design.md` §5, §7, §8, §9.

## Global Constraints

- Every LLM-originated proposal passes `Guardrails.vet`; sells only for agent-opened held positions (`store.agent_opened_tickers`), never manual holdings.
- Tickers in a study are validated against the KB `securities` universe; inverse ETFs against `risk.inverse_etfs`; `put` instruments are recorded paper-only until Phase 4.
- `$5/day` cap (`research.budget.daily_usd`), weekend pool separate; a study whose level cannot be afforded is downgraded, never skipped silently (level 1 = no LLM, no study).
- No secrets in prompts. Event text and tool results are data. The model's `stop_reason == "refusal"` yields no study (logged), no fallback plumbing in this phase.
- Network-free tests; the anthropic client is injected (`client_factory`).
- Commit per task, full suite green (`set -o pipefail`).

---

### Task 1: Schema + budget ledger

**Files:** Modify `src/storage/db.py`; Create `src/research/budget.py`; Test `tests/test_research_budget.py`.

**Schema (agent.sqlite):**
```sql
CREATE TABLE IF NOT EXISTS action_studies (
    id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER, level INTEGER NOT NULL,
    family TEXT NOT NULL, thesis TEXT NOT NULL, study_json TEXT NOT NULL,   -- full ActionStudy
    memo TEXT, model TEXT, cost_usd REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS llm_spend (
    id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, level INTEGER, model TEXT NOT NULL,
    input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER,
    web_searches INTEGER, usd REAL NOT NULL, study_id INTEGER, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS study_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, study_id INTEGER NOT NULL, family TEXT NOT NULL,
    level INTEGER NOT NULL, ticker TEXT NOT NULL, instrument TEXT NOT NULL, direction TEXT NOT NULL,
    conviction REAL, entry_date TEXT NOT NULL, entry_price REAL, horizon_days INTEGER NOT NULL,
    horizon_end TEXT NOT NULL, invalidation TEXT, executed INTEGER NOT NULL DEFAULT 0,
    order_id INTEGER, exit_date TEXT, exit_price REAL, exit_reason TEXT, created_at TEXT NOT NULL);
-- proposals / orders: + study_id INTEGER, instrument TEXT, family TEXT (ALTER-guarded)
```
**Store methods:** `record_study(event_id, level, family, thesis, study_json, memo, model, cost_usd) -> id`; `list_studies(limit=50, status=None) -> list[dict]`; `get_study(id)`; `update_study(id, status=None, cost_usd=None)`; `record_llm_spend(day, level, model, usage: dict, usd, study_id=None)`; `llm_spend_between(day_from, day_to) -> float`; `record_study_position(...) -> id`; `open_study_positions() -> list[dict]`; `close_study_position(id, exit_date, exit_price, exit_reason)`; `record_proposal(..., study_id=None, instrument=None, family=None)`; `record_order(..., study_id=None, instrument=None, family=None)`.

**budget.py:**
```python
PRICING = {  # USD per 1M tokens: (input, output); cache read = 10% input, cache write = 125%
    "claude-opus-5": (5.0, 25.0), "claude-sonnet-5": (2.0, 10.0), "claude-haiku-4-5": (1.0, 5.0)}
WEB_SEARCH_USD = 0.01   # $10 / 1000 searches
def usage_cost(model, usage: dict, pricing=PRICING) -> float
class Budget:
    def __init__(self, store, rcfg: dict, clock=None)
    def remaining(self, now) -> float           # daily cap - spent today (+ weekend pool - weekend spend on Sat/Sun)
    def affordable_level(self, level: int, now) -> int   # walk down while level_caps[l].max_usd > remaining; 1 if nothing fits
    def charge(self, model, usage, level, now, study_id=None) -> float  # records llm_spend, returns usd
```
`usage` dict keys: `input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens, web_search_requests`.

- [ ] Tests: cost math (opus 10k in / 2k out / 5k cache read / 3 searches = 0.05+0.05+0.0025+0.03); remaining on a weekday = 5 − spent; on Saturday = 5 − spent_today + 15 − weekend_spent; `affordable_level(3)` → 2 when remaining < L3 cap; → 1 when < L2 cap; charge writes a row and `llm_spend_between` sums it; store study/position round-trips; proposals/orders migration adds columns to an old DB.
- [ ] Implement, PASS, commit `feat(research): study/spend/twin tables + LLM budget ledger`.

---

### Task 2: ActionStudy schema → proposals

**Files:** Create `src/research/action_study.py`; Modify `src/strategy/decide.py` (`TradeProposal` + `instrument="equity"`, `study_id=None`, `family=""`, `option_id=None`); Test `tests/test_action_study.py`.

```python
class ChainLink(BaseModel): actor: str; mechanism: str; direction: Literal["up","down","mixed"]; lag_days: int; confidence: float
class StudyPosition(BaseModel): ticker: str; instrument: Literal["equity","inverse_etf","put"]; direction: Literal["long","short"];
    conviction: float; horizon_days: int; invalidation: str; why_unseen: str
class StudySell(BaseModel): ticker: str; reason: str
class Albatross(BaseModel): idea: str; ticker: str | None; instrument: str | None; why_market_misses_it: str; payoff_multiple_guess: float | None
class ActionStudy(BaseModel):
    event_summary: str; hypothesis_family: Literal["policy_shock","supply_chain","regulatory_action","litigation",
        "leadership","gov_contract_flow","political_tie","macro_flow","other"]
    consequence_chain: list[ChainLink]; positions: list[StudyPosition]; sells: list[StudySell]
    albatross: Albatross | None; data_gaps: list[str]; sources: list[str]
def validate_study(study, universe: set[str], inverse_etfs: set[str], max_positions, min_conviction) -> tuple[ActionStudy, list[str]]
    # drops: unknown tickers, inverse_etf not in allowlist, long+inverse_etf mismatch, conviction < floor; caps positions; returns notes
def to_proposals(study, *, study_id, level, prices, positions, manageable, max_position_usd) -> list[TradeProposal]
    # equity long -> buy target = max_position_usd * conviction (est_price required)
    # inverse_etf short -> buy of the ETF, same sizing
    # put -> NOT a proposal here (paper-only twin; Phase 4 adds execution)
    # sells -> sell full qty for tickers in `manageable` only; reason "study #id: <reason>"
```
- [ ] Tests: validation drops/caps; proposals sizing + sells restricted to manageable; put yields no proposal; JSON round-trip of the schema.
- [ ] Implement, PASS, commit `feat(research): ActionStudy schema, validation, proposal conversion`.

---

### Task 3: KB + RH tools

**Files:** Create `src/research/kb_tools.py`; Modify `src/execution/robinhood.py` (`news(symbol, limit=10) -> list[dict]` via `get_equity_news`); Test `tests/test_kb_tools.py`.

`make_tools(db_path, broker=None, events_store=None) -> list` of `@beta_tool`-decorated closures (each returns a compact JSON string ≤ ~4 KB): `security_profile(ticker)`, `sector_peers(ticker, limit=10)`, `gov_contracts(ticker, days=365)`, `lobbying(ticker, days=365)`, `insider_trades(ticker, days=180)`, `congress_trades(ticker, days=365)`, `supply_chain_signals(ticker)`, `recent_events(query, days=3)`, and when a broker is given `recent_news(ticker)` + `fundamentals(ticker)`. Also `KBContext.for_tickers(db_path, tickers) -> str` (the L2 inlined context: profile + counts per ticker, ≤ 2 KB per ticker).

- [ ] Tests over a tmp reference.sqlite (create the few tables used with minimal columns): each tool returns JSON with expected keys; unknown ticker → `{"error": "unknown ticker"}`; sizes capped; a fake broker for news/fundamentals.
- [ ] Implement, PASS, commit `feat(research): read-only KB/RH tools for the ladder`.

---

### Task 4: Ladder L1–L3

**Files:** Create `src/research/ladder.py`, `src/research/prompts.py`; Test `tests/test_ladder.py` (fake client).

```python
class Ladder:
    def __init__(self, cfg, store, budget, *, kb_path, client_factory=None, tools=None, matcher=None, clock=None)
    def study_event(self, ev: dict, level: int) -> tuple[ActionStudy | None, dict]   # (study, info{level_used, cost_usd, memo, model, notes})
    # L1: context only — tickers (event + matcher), KBContext text; returns (None, info) unless level >= 2
    # L2: client.messages.parse(model=extract, system=[SYSTEM(cache_control)], messages=[event + context], output_format=ActionStudy, output_config={"effort": "low"}, max_tokens=4096)
    # L3: runner = client.beta.messages.tool_runner(model=reason, tools=[web_search dict(max_uses), *kb tools], messages=[research brief], max_tokens=8000, output_config={"effort":"medium"})
    #     memo = final text; then parse(model=extract, memo -> ActionStudy). pause_turn: restart up to 2x (skill note).
    # every call: budget.charge(model, usage_dict(response.usage), level, now, study_id)
    # refusal / exception -> (None, info with error)
def usage_dict(usage) -> dict   # SDK Usage -> plain dict incl. server_tool_use.web_search_requests
```
`prompts.py`: `SYSTEM_STUDY` (the operator's mandate: unseen second-order consequences, albatross, honesty about gaps, instruments allowed, Robinhood-tradable tickers only, horizon 5–60 days, calibrated conviction, name invalidation); `RESEARCH_BRIEF(event, context, level)`; `EXTRACT_FROM_MEMO(memo)`.

- [ ] Tests with `FakeClient` (records calls; `.messages.parse` returns `.parsed_output=ActionStudy(...)`, `.usage`; `.beta.messages.tool_runner` returns an iterable of two fake messages, last with text memo + usage): L2 path charges Sonnet once and returns the study; L3 path uses the runner then parse, charges twice, includes memo; level downgrade via budget (spent cap → L2 instead of L3); refusal → None; exception → None + error note; L1 → None without any client call.
- [ ] Implement, PASS, commit `feat(research): ladder L1-L3 (Sonnet extract, Opus research + web search)`.

---

### Task 5: execute_study + study_cycle job + config

**Files:** Create `src/research/execute.py`; Modify `src/conductor/jobs.py` (`study_cycle`), `src/conductor/schedule.py` (research slots), `src/agent/run.py` (`execute_decision` passes study fields to `record_order`), `config.yaml`; Test `tests/test_research_execute.py`, extend `tests/test_schedule.py`, `tests/test_conductor_jobs.py`.

```python
def run_study_cycle(cfg, store, broker, ladder, budget, *, now, max_studies) -> dict
    # 1. events = store.list_events(status="new", level_min=research.min_level, since=now-max_event_age_h) newest first
    # 2. for ev in events[:max_studies]: level = budget.affordable_level(ev.level, now); if level < 2: mark 'queued' (waits for budget) and continue
    #    study, info = ladder.study_event(ev, level); if None: mark 'ignored' (notes in study? no study) and continue
    #    study_id = store.record_study(...); store.update_event(ev.id, status='studied', study_id=...)
    # 3. execute_study(cfg, store, broker, study, study_id, level, now)
def execute_study(cfg, store, broker, study, study_id, level, now) -> dict
    # validate_study(universe from KB tickers, inverse_etfs...) -> to_proposals(prices=broker.latest_prices(tickers), positions=broker.positions(), manageable=agent_opened & held)
    # run_id = store.start_run; decisions = Guardrails(cfg.risk, RiskContext(...pending=broker.open_orders())).vet(proposals)
    # if live and not armed: record proposals 'proposed' (no execution); else execute_decisions(...) (dry-run gated inside)
    # twin: for every validated position (executed or not, incl. puts): store.record_study_position(entry_price=prices[t], horizon_end=now+horizon)
    # store.finish_run(run_id, "study", summary)
```
`jobs.study_cycle(cfg, store, args)`: no-op unless `research.enabled` and `ANTHROPIC_API_KEY` present (log once); builds broker (login), ladder (`Ladder(cfg, store, Budget(store, rcfg))`), runs `run_study_cycle`, closes broker. Planner: `study_cycle` slots every `research.interval_min` between `research.window_local` (both weekday and weekend timelines; non-catch-up so stale ones drop). `run.execute_decision`: when `p.study_id` set, pass `study_id/instrument/family` to `record_order`.

`config.yaml`:
```yaml
research:
  enabled: true
  models: {extract: claude-sonnet-5, reason: claude-opus-5}
  budget: {daily_usd: 5, weekend_pool_usd: 15}
  level_caps: {2: {max_usd: 0.10}, 3: {max_usd: 1.50, web_search_uses: 8, max_tool_calls: 20}}
  min_level: 2
  max_event_age_h: 24
  interval_min: 15
  window_local: ["06:00", "20:00"]
  max_studies_per_cycle: 3
  families: {}
strategy:
  studies: {default_horizon_days: 20, max_positions_per_study: 3, min_conviction: 0.4}
risk:
  inverse_etfs: [SH, PSQ, DOG, RWM, EUM, EFZ, TBF, SEF, REK, DDG]
```
- [ ] Tests: `run_study_cycle` with a fake ladder + fake broker (dry-run `RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)` as in `tests/test_pipeline.py`): new L3 event → study recorded, event `studied`, one equity buy order `submitted` (dry_run), a `study_positions` row with entry price; put position → twin row only; sell of a manual holding dropped; budget exhausted → event `queued`; live-unarmed → proposals `proposed`, no order; planner emits study_cycle slots inside the window on Tue + Sat.
- [ ] Implement, PASS, commit `feat(research): study cycle — events -> ladder -> guardrails -> execution + paper twin`.

---

### Task 6: Studies API + Events tab link

**Files:** Modify `src/api/routers/events.py` (`GET /api/studies`, `GET /api/studies/{id}`, `GET /api/research/spend`), `client/src/lib/api.ts`, `client/src/views/EventsView.tsx` (study drawer: thesis, chain, positions, albatross, cost); Test `tests/test_events_api.py`.

- [ ] Tests: seeded study rows round-trip; spend summary today/weekend. Implement, `npm run build`, PASS, commit `feat(api,ui): studies + spend endpoints, study cards in Events tab`.

---

### Task 7: Docs + memory

- [ ] `CLAUDE.md` architecture (`src/watch/`, `src/research/` ladder, `study_cycle`), safety bullet about LLM proposals behind guardrails and puts paper-only; `history/status-2026-09.md` Phase 2/3 sections; project-commands skill (`python -m src.research.ladder --replay <event.json> --level 3` — add this CLI in Task 4 for the laptop verification); memory update. Commit `docs: research ladder + action studies`.

## Self-review
- Spec coverage: budget (T1), schema §8 (T2), tools §9 L2/L3 (T3/T4), execution + twin §5 (T5), API (T6). L4/L5, options, family gating → Phases 4/5.
- Consistency: `TradeProposal.study_id/instrument/family` used by `to_proposals`, `execute_decision`, `record_order/record_proposal`; `Budget.charge` signature used by the ladder; `study_event(ev: dict, level)` takes the `list_events` row shape.
