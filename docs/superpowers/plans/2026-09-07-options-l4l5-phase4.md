# Options Path + Research Levels 4–5 (Phase 4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (user directive: single agent, no subagents). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a study's single-name short view execute as a long put (defined max loss = premium) behind its own guardrails and exits, and give the ladder the government-ties tools and recursive ties expansion the operator described for levels 4 and 5.

**Architecture:** `RobinhoodBroker` gains option reads (`option_positions`, `option_chain`, `option_instruments`, `option_quotes`, `find_put`) and dry-run-gated writes (`buy_put`, `close_option`, via `review_option_order` → `place_option_order` with a `ref_id`). `to_proposals` prices puts from a quote map the execute layer builds; `Guardrails` get `_vet_option_buy` (premium caps, liquidity) and never block closes; `exits.evaluate_option_exits` + `risk_check` close puts on loss/gain/near-expiry. `src/research/ext_tools.py` adds EDGAR full-text, Form-4 leadership, FEC contributions, LDA filings, USAspending awards, Congress hearings, and KB member profile/connections; the ladder's L4 uses them, L5 adds `ties.py` (bounded frontier expansion over officials → KB graph) and a second Opus pass. Level ≥ 4 events age out slower so the Saturday pool can study them.

**Tech Stack:** RH MCP option tools (shapes verified 2026-09-07: instruments `id/chain_symbol/expiration_date/strike_price/type/state/tradability`; quotes `ask_price/bid_price/mark_price/delta/implied_volatility/open_interest/volume/updated_at`), anthropic SDK, `requests`.

**Spec:** `docs/superpowers/specs/2026-09-06-conductor-consequence-engine-design.md` §3 (shorts), §9 (L4/L5), §12 ($50 premium cap risk).

## Global Constraints

- `place_option_order` is only ever called with `dry_run=False` AND after `review_option_order`; it stays in `_NO_RETRY_TOOLS`; every order carries a fresh `ref_id` UUID.
- Put buys: `risk.options.max_premium_usd` (default 50 = `max_position_usd`, no silent widening), `max_daily_premium_usd`, `min_dte`, `max_spread_pct`, bid > 0; contracts = floor(cap × conviction / (ask × 100)); 0 contracts → dropped with a note (expected at $50).
- Option closes are never blocked (same rule as equity sells). Only agent-opened option positions (orders with `instrument='put'`) are ever closed.
- External tools: FEC 3.7 s pacing (`FEC_API_KEY`), LDA 1 s, EDGAR 0.5 s + UA, USAspending 1 s; all read-only; never raise into the model (JSON error strings).
- Network-free tests: fake MCP `_call` surface; fake `get_json`/`post_json`.

---

### Task 1: Broker option reads + dry-run-gated writes

**Files:** Modify `src/execution/robinhood.py`; Test `tests/test_robinhood_options.py`.

**Interfaces:**
```python
broker.option_positions() -> dict[str, dict]      # option_id -> {symbol, type, quantity, average_price, expiration, option_id}
broker.option_chain(symbol) -> dict | None        # {id, expirations: [...], multiplier}
broker.option_instruments(chain_id, expiration, opt_type="put") -> list[dict]   # {id, strike, expiration, type, tradable}
broker.option_quotes(ids) -> dict[str, dict]      # id -> {ask, bid, mark, delta, iv, open_interest, volume, updated_at}
broker.find_put(symbol, spot, min_dte=30, moneyness=0.97, today=None) -> dict | None
    # expiration = first >= today+min_dte; strike = highest strike <= spot*moneyness (fallback nearest); quote attached
broker.buy_put(symbol, option_id, contracts, limit_price) -> dict   # dry_run -> {"status":"dry_run",...}; live: review -> place
broker.close_option(symbol, option_id, contracts, limit_price) -> dict  # sell to close; same gating
```
`_submit_option(side, position_effect, ...)` mirrors `_submit`: review first (alerts logged), then place with `ref_id=str(uuid4())`, parsed by `_parse_order_result`.

- [ ] Tests with a fake `_call` (dict of tool name → canned response using the verified shapes): reads parse; `find_put` picks the 2026-10-16 expiry when `min_dte=30` from 2026-09-07 and the 130 strike for spot 135 × 0.97; dry-run `buy_put` never calls `place_option_order`/`review_option_order`; live path calls review then place with a `ref_id` and returns `submitted`; a review error returns `{"status":"error","reason":...}` without placing.
- [ ] Implement, PASS, commit `feat(broker): option chain/quote reads, find_put, dry-run-gated put orders`.

---

### Task 2: Put proposals, guardrails, orders, exits, risk_check

**Files:** Modify `src/research/action_study.py` (`to_proposals(..., put_quotes=None)`), `src/research/execute.py` (build `put_quotes` via `broker.find_put`), `src/risk/guardrails.py` (`_vet_option_buy`), `src/storage/db.py` (`orders.option_id` column + migration; `option_spend_today`, `agent_opened_options`), `src/agent/run.py` (`execute_decision` routes puts), `src/strategy/exits.py` (`evaluate_option_exits`), `src/agent/risk_check.py` (option pass), `config.yaml` (`risk.options`); Tests `tests/test_options_flow.py`, extend `tests/test_guardrails.py`, `tests/test_exits.py`.

**Interfaces:**
```python
# put_quotes: ticker -> {"option_id", "strike", "expiration", "ask", "bid", "mark", "dte"}
to_proposals(..., put_quotes=None, options_cfg=None)   # put -> TradeProposal(side='buy', instrument='put', option_id, quantity=contracts, est_price=ask, target_usd=contracts*ask*100, reason incl. strike/expiry)
Guardrails._vet_option_buy(p)   # blocklist/allowlist, est_price>0, max_premium_usd (target), max_daily_premium_usd (ctx.option_spent_today + running), max_trades_per_day, buying power; note like buys
RiskContext.option_spent_today: float = 0.0
exits.evaluate_option_exits(option_positions, quotes, opt_cfg, today) -> list[TradeProposal]   # loss_pct / gain_pct vs average_price on mark; dte <= min_dte_close; instrument='put', side='sell', exit_rule
run.execute_decision: p.instrument == 'put' -> broker.buy_put / broker.close_option; record_order(option_id=...)
risk_check.risk_cycle: after equity exits, option_positions() ∩ agent_opened_options -> quotes -> evaluate_option_exits -> vet -> execute
```
`config.yaml`:
```yaml
risk:
  options:
    max_premium_usd: 50        # = max_position_usd on purpose; raise deliberately (a contract = premium x 100)
    max_daily_premium_usd: 100
    min_dte: 30
    moneyness: 0.97            # strike ~3% below spot
    max_spread_pct: 0.25       # (ask-bid)/ask; bid must be > 0
    exit: {loss_pct: 0.50, gain_pct: 1.00, min_dte_close: 5}
```
- [ ] Tests: put proposal math (ask 1.20, cap 50×0.8=40 → 0 contracts → dropped note; ask 0.35 → 1 contract, target 35); guardrail caps (premium cap, daily cap, liquidity dropped upstream); `execute_decision` routes a put buy to `buy_put` and a put sell to `close_option`, order row has `instrument='put'` + `option_id`; `evaluate_option_exits` fires loss/gain/dte rules; `risk_cycle` closes an agent-opened put on a 50% loss with a fake broker.
- [ ] Implement, PASS, commit `feat(options): put proposals, guardrails, execution routing, exits, risk_check`.

---

### Task 3: External government-ties tools

**Files:** Create `src/research/ext_tools.py`; Modify `src/dataset/base.py` (`post_json`); Test `tests/test_ext_tools.py`.

**Tools (`make_ext_tools(cfg, kb_path, get_json=get_json, post_json=post_json, today=None) -> list`):**
- `edgar_fulltext(query, forms="8-K,10-K,10-Q,DEF 14A", days=90)` — `https://efts.sec.gov/LATEST/search-index?q=...&forms=...&dateRange=custom&startdt=&enddt=` → hits (display name, form, filed, url) ≤10.
- `company_leadership(ticker)` — KB `insider_trades` distinct `insider_name/officer_title/is_officer/is_director` (last 2y) → officers + directors.
- `fec_contributions(query, cycle=2026, by="employer")` — `schedule_a` with `contributor_employer` or `contributor_name`, `two_year_transaction_period`; totals by committee (top 10); needs `FEC_API_KEY` else `{"error":"FEC_API_KEY not configured"}`.
- `lobbying_filings(client, year)` — `https://lda.gov/api/v1/filings/?client_name=&filing_year=` → registrants, income, issues ≤10.
- `usaspending_awards(recipient, days=365)` — POST `search/spending_by_award/` (A-D) → top 10 by amount + total; note fuzzy recipient matching.
- `congress_hearings(query, days=30)` — `CongressGovClient(...).upcoming_meetings()` filtered by keyword in title/committee.
- `member_profile(name_or_bioguide)` — KB `members` (fuzzy via rapidfuzz on full_name ≥ 85) + committees + last 10 trades + `member_scores` row if present.
- `member_connections(bioguide, limit=15)` — KB `member_contacts` top counterparties + shared-ticker trades.
Throttle per tool via `Throttle` from cfg `dataset.rate_limits` (fec 3.7 s, govinfo/lda 1 s, sec 0.5 s, usaspending 1 s).

- [ ] Tests with injected getters + a tmp KB (members/member_committees/trades/member_contacts/insider_trades/member_scores minimal tables): each tool's JSON keys; FEC without key → error string; fuzzy member match; caps.
- [ ] Implement, PASS, commit `feat(research): external government-ties tools (EDGAR, FEC, LDA, USAspending, hearings, KB members)`.

---

### Task 4: Ladder L4/L5 + ties expansion + deep queue aging

**Files:** Create `src/research/ties.py`; Modify `src/research/ladder.py` (`_l4`, `_l5`), `src/research/prompts.py` (L4 brief section, L5 ties dossier + refine prompt), `src/research/execute.py` (deep queue aging), `src/storage/db.py` (`record_study_ties`, `expire_events(before, min_level, max_level)`), `config.yaml` (`research.deep_queue_age_h: 96`); Tests `tests/test_ties.py`, extend `tests/test_ladder.py`, `tests/test_research_execute.py`.

```python
class TiesGraph:  # ties.py, pure over injected lookups
    def expand(self, seeds: list[dict], *, lookup_member, lookup_connections, max_nodes=25, depth=2) -> dict
        # seeds: [{name, role}] from the L4 memo (Sonnet parse -> OfficialsList schema)
        # BFS: official -> member_profile (bioguide) -> connections (top counterparts) -> their profiles; stop at max_nodes/depth
        # returns {"nodes": [...], "edges": [{"from","to","kind","weight"}], "notes": [...]}
Ladder._l4: like _l3 with tools = web_search(max_uses cap4) + kb tools + ext tools, effort "high", brief adds the leadership/financials/ties mandate
Ladder._l5: _l4 memo -> parse OfficialsList (extract model) -> TiesGraph.expand -> dossier text -> second runner turn (Opus, tools) refining the memo with the dossier -> parse ActionStudy; store.record_study_ties(study_id, graph) after the study is recorded (execute.py passes info["ties"])
execute.run_study_cycle: expire_events(since_shallow, 1, 3) + expire_events(since_deep, 4, 5)   # deep_queue_age_h
```
- [ ] Tests: `TiesGraph.expand` bounded (max_nodes, depth) on a fixture graph, dedupes, records edges; L4 path uses ext tools + higher caps (fake client); L5 path runs runner → officials parse → expand → runner → parse (call order asserted) and returns ties in info; deep events (level 4) older than 24 h but younger than 96 h are NOT expired; weekend budget lets a level-5 event study at 5 (Budget test).
- [ ] Implement, PASS, commit `feat(research): ladder L4/L5 — government-ties tools, bounded ties expansion, deep queue`.

---

### Task 5: Docs + status

- [ ] `CLAUDE.md` (options path safety: review→place, caps, closes never blocked; L4/L5), `history/status-2026-09.md` Phase 4 section, memory update, commit `docs: options path + research L4/L5`.

## Self-review
- Spec coverage: shorts via puts (T1/T2), L4 tools (T3), L5 recursive ties (T4), weekend pool drain via deep queue aging + Budget weekend window (T4), premium-cap risk stays default $50 (config).
- Consistency: `put_quotes` shape shared by `execute.py` → `to_proposals`; `TradeProposal.option_id` used by `execute_decision`, `record_order(option_id=)`, `agent_opened_options`; `evaluate_option_exits` returns `TradeProposal(side='sell', instrument='put')` consumed by the same vet/execute path.
