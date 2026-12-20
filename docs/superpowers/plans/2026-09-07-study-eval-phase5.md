# Study Evaluation + Family Gating + Conductor Panel (Phase 5) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (user directive: single agent, no subagents). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the paper twin into evidence: mark every study position at its horizon, report abnormal return vs SPY per hypothesis family and ladder level, automatically demote a family that is not working to paper-only, and show the operator what the conductor is doing.

**Architecture:** `src/research/study_eval.py` has two pure-ish entry points: `mark_matured(store, price_fn, today)` closes twins whose horizon has passed (called from the post-close snapshot job daily), and `evaluate(store, benchmark_fn, today) -> EvalReport` (per family/level stats; called by the Sunday `weekend_eval` job, which also applies gates and writes `data/research/study_eval.md`). Gates live in a new `family_gates` table; `execute_study` consults `Store.family_live(family)` (operator overrides in `research.families` win) and records proposals as `proposed` instead of executing for a gated family. API adds `/api/research/eval` and `/api/conductor/plan`; the Health tab gets a Conductor panel and the Events tab a family table.

**Tech Stack:** stdlib statistics, existing `Store`, FastAPI, React client.

**Spec:** design §10 (learning loop), §5 (conductor panel).

## Global Constraints

- Paper-twin returns are directional on the **underlying**: long equity/inverse ETF = exit/entry − 1; put = −(exit/entry − 1) of the underlying (a short proxy, not option P&L — stated in the report).
- Demotion rule (spec): family with n ≥ 20 matured twins and mean abnormal ≤ 0 at horizon → `live = 0` (paper-only) + alert; re-promotion is manual (operator sets `research.families.<f>.live: true`, which overrides).
- No model calls in this phase. Network-free tests with fake price functions.

---

### Task 1: mark matured twins + family gates (store)

**Files:** Modify `src/storage/db.py` (`family_gates` table; `set_family_gate`, `family_gates()`, `family_live(family, overrides)`; `matured_study_positions(today)`), Create `src/research/study_eval.py` (`mark_matured`), Modify `src/agent/run.py` (`snapshot_cycle` calls `mark_matured`), `src/research/execute.py` (gate check); Test `tests/test_study_eval.py`, extend `tests/test_research_execute.py`.

```sql
CREATE TABLE IF NOT EXISTS family_gates (
    family TEXT PRIMARY KEY, live INTEGER NOT NULL DEFAULT 1, n INTEGER, mean_abn REAL,
    hit_rate REAL, reason TEXT, updated_at TEXT NOT NULL);
```
```python
Store.matured_study_positions(today: str) -> list[dict]        # exit_date IS NULL AND horizon_end <= today
Store.set_family_gate(family, live: bool, n, mean_abn, hit_rate, reason) -> None
Store.family_gates() -> dict[family, row]
Store.family_live(family, overrides: dict | None = None) -> bool   # overrides[family]["live"] wins; default True
study_eval.mark_matured(store, price_fn, today: str) -> int    # closes with exit_price=price_fn([tickers]), reason "horizon"; no price -> leave open
execute_study(..., family_overrides=cfg.section("research").get("families")) : if not store.family_live(family) -> proposals recorded 'proposed', status 'paper_only'
```
- [ ] Tests: matured selection by date; `mark_matured` closes priced ones only; gate default live; operator override beats stored gate; `execute_study` with a gated family places nothing and marks the study `paper_only`.
- [ ] Implement, PASS, commit `feat(research): mark matured study twins; family gates`.

---

### Task 2: evaluation + demotion + report

**Files:** Modify `src/research/study_eval.py` (`evaluate`, `apply_gates`, `write_report`, `run(store, price_fn, today, cfg)`), `src/conductor/jobs.py` (`weekend_eval` calls `study_eval.run`); Test `tests/test_study_eval.py`.

```python
@dataclass
class FamilyStats: family: str; level: int | None; n: int; mean_ret: float; mean_abn: float | None; hit_rate: float; t_stat: float | None
evaluate(store, benchmark_fn, today) -> dict   # {"by_family": [FamilyStats...], "by_level": [...], "open": n_open, "closed": n_closed}
   # benchmark_fn(entry_date, exit_date) -> float | None  (SPY return between dates; from price_snapshots via store.price_on, else None)
apply_gates(store, stats, min_n=20, alert=notify.alert) -> list[str]   # demoted families
write_report(path, stats, gates, today) -> str
run(store, price_fn, today, cfg) -> dict   # mark_matured -> evaluate -> apply_gates -> write_report
```
- [ ] Tests: returns per instrument sign convention; abnormal uses SPY snapshots when present; t-stat with n<2 is None; demotion fires only at n ≥ 20 and mean_abn ≤ 0 (and not when an override keeps it live); report file contains the table; `weekend_eval` job calls `study_eval.run` (monkeypatched).
- [ ] Implement, PASS, commit `feat(research): study evaluation per family/level, auto-demotion, Sunday report`.

---

### Task 3: API + UI (eval table, conductor panel)

**Files:** Modify `src/api/routers/events.py` (`GET /api/research/eval`), Create `src/api/routers/conductor.py` (`GET /api/conductor/plan` → today's timeline via `schedule.plan_day` with real durations/due set, recent `job_runs`, watch counts), `src/api/app.py`; client: `api.ts`, `EventsView.tsx` (family table), `HealthView.tsx` (Conductor panel); Tests `tests/test_events_api.py`, `tests/test_conductor_api.py`.

- [ ] Tests over tmp stores; `npm run build`; commit `feat(api,ui): research eval + conductor plan endpoints; Health conductor panel`.

---

### Task 4: docs + deploy checklist

- [ ] `CLAUDE.md` (Phase 5 done; family gates rule), `history/status-2026-09.md` (Phase 5 + the full deploy checklist), project-commands skill, memory. Commit `docs: study evaluation + conductor panel; deploy checklist`.

## Self-review
- Spec §10 covered (T1/T2); §5 conductor panel (T3). Deployment is the operator's call and stays out of scope.
