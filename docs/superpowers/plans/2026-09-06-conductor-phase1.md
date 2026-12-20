# Conductor Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (user directive: single agent, no subagents). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the two calendar-driven launchd jobs with one `conductor` daemon that plans each day (variable pre-market start T, weekend heavy jobs) and runs the trading cycle autonomously.

**Architecture:** A pure planner (`src/conductor/schedule.py`) turns job-duration history + the autopull due-set + the market calendar into a `Timeline` of `Slot`s; a supervisor (`src/conductor/daemon.py`) ticks every 60 s, runs due slots through job wrappers (`src/conductor/jobs.py`) that record durations to a new `job_runs` table, and honors KILL / ARM-LIVE. Existing entrypoints (`autopull.run`, `run.run`, `risk_check.main`) are reused, not rewritten.

**Tech Stack:** Python 3.13 stdlib (`zoneinfo`, `sqlite3`, `dataclasses`), pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-09-06-conductor-consequence-engine-design.md`

## Global Constraints

- Safety rules in `CLAUDE.md` hold: `KILL` aborts, `dry_run` gates writes, guardrails on every buy, sells never blocked, ARM-LIVE file-backed and boots armed.
- The scheduled cycle becomes autonomous by design (user decision 2026-09-06): the conductor calls `run.run(propose_only=False)` when live+armed.
- All datetimes crossing module boundaries are timezone-aware. Market times use `America/New_York`; the operator clamp uses `conductor.local_tz` (default `America/Los_Angeles`).
- Tests are network-free; the daemon takes an injectable clock, sleeper, planner and job map.
- Commit after every task; run `.venv/bin/python -m pytest tests/ -q` before each commit.

---

### Task 1: `job_runs` table + duration capture in autopull

**Files:**
- Modify: `src/storage/db.py` (SCHEMA + `Store.record_job_run`, `Store.job_durations`, `Store.job_ran_on`)
- Modify: `src/dataset/autopull.py:120-190` (`run()` gains `job_recorder` + `force`)
- Test: `tests/test_job_runs.py`, `tests/test_autopull.py`

**Interfaces:**
- Produces: `Store.record_job_run(job: str, started_at: str, finished_at: str, status: str, notes: str | None = None) -> int`; `Store.job_durations(limit: int = 10) -> dict[str, list[float]]` (seconds, newest first, statuses ok/partial/empty only); `Store.job_ran_on(job: str, day: str) -> bool`.
- Produces: `autopull.run(cfg, store, *, loaders=None, today=None, plan_only=False, job_recorder=None, force=None) -> int` where `job_recorder(name: str, started_at: str, finished_at: str, status: str, notes: str | None)`; `force` = loader names run regardless of cadence.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_job_runs.py
from datetime import datetime, timedelta, timezone
from src.storage.db import Store

def _iso(dt): return dt.isoformat()

def test_record_and_durations(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    t0 = datetime(2026, 9, 8, 10, 0, tzinfo=timezone.utc)
    store.record_job_run("prices", _iso(t0), _iso(t0 + timedelta(seconds=120)), "ok")
    store.record_job_run("prices", _iso(t0 + timedelta(hours=1)),
                         _iso(t0 + timedelta(hours=1, seconds=300)), "ok")
    store.record_job_run("prices", _iso(t0 + timedelta(hours=2)),
                         _iso(t0 + timedelta(hours=2, seconds=999)), "error")  # excluded
    d = store.job_durations(limit=5)
    assert d["prices"] == [300.0, 120.0]          # newest first, error dropped
    assert store.job_ran_on("prices", "2026-09-08") is True
    assert store.job_ran_on("prices", "2026-09-09") is False
```

```python
# append to tests/test_autopull.py
def test_run_calls_job_recorder_and_force(tmp_path, monkeypatch):
    from src.dataset import autopull
    store = DatasetStore(tmp_path / "ref.sqlite")
    calls = []
    def fake_loader(cfg, limit=None, shard=None):
        from src.dataset.base import LoaderResult
        return LoaderResult(source="trades", status="ok", rows=3)
    monkeypatch.setattr(autopull, "run_merge", lambda cfg, store: None)
    monkeypatch.setattr(autopull, "cleanup_price_shards", lambda staging: 0)
    monkeypatch.setattr(autopull, "acquire_lock", lambda p, exclusive=True: object())
    class Cfg:
        raw = {}
        def section(self, name): return {}
        def path(self, p): return tmp_path / p
        dataset = {"reference_db_path": str(tmp_path / "ref.sqlite"),
                   "staging_dir": str(tmp_path / "staging"),
                   "raw_cache_dir": str(tmp_path / "cache")}
    _seed_ingest(store.db_path, "trades", _iso(0), "ok")   # NOT due by cadence
    rc = autopull.run(Cfg(), store, loaders={"trades": fake_loader},
                      job_recorder=lambda *a: calls.append(a), force=["trades"])
    assert rc == 0
    names = [c[0] for c in calls]
    assert names == ["trades", "merge"]
    assert calls[0][3] == "ok" and calls[0][1] <= calls[0][2]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_job_runs.py tests/test_autopull.py -q`
Expected: FAIL — `AttributeError: 'Store' object has no attribute 'record_job_run'`; `TypeError: run() got an unexpected keyword argument 'job_recorder'`.

- [ ] **Step 3: Implement**

`src/storage/db.py` — append to `SCHEMA`:

```sql
-- Conductor job history: one row per job execution (loaders, merge, cycle,
-- risk_check, ...). Durations feed the pre-market start estimate T.
CREATE TABLE IF NOT EXISTS job_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job         TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    duration_s  REAL NOT NULL,
    status      TEXT NOT NULL,      -- ok | partial | empty | error | skipped
    notes       TEXT
);
CREATE INDEX IF NOT EXISTS idx_job_runs_job ON job_runs(job, started_at);
```

`Store` methods (after the paper-book methods):

```python
    # ---- conductor job history ----
    JOB_RAN_STATUSES = ("ok", "partial", "empty")

    def record_job_run(self, job: str, started_at: str, finished_at: str,
                       status: str, notes: str | None = None) -> int:
        t0 = datetime.fromisoformat(started_at)
        t1 = datetime.fromisoformat(finished_at)
        dur = max((t1 - t0).total_seconds(), 0.0)
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO job_runs (job, started_at, finished_at, duration_s, status, notes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (job, started_at, finished_at, dur, status, notes))
            return int(cur.lastrowid)

    def job_durations(self, limit: int = 10) -> dict[str, list[float]]:
        """{job: [duration_s, ...]} newest first, completed runs only."""
        qmarks = ", ".join("?" for _ in self.JOB_RAN_STATUSES)
        with self._conn() as c:
            rows = c.execute(
                f"SELECT job, duration_s FROM job_runs WHERE status IN ({qmarks}) "
                "ORDER BY started_at DESC", self.JOB_RAN_STATUSES).fetchall()
        out: dict[str, list[float]] = {}
        for r in rows:
            lst = out.setdefault(r["job"], [])
            if len(lst) < limit:
                lst.append(float(r["duration_s"]))
        return out

    def job_ran_on(self, job: str, day: str) -> bool:
        """True if `job` has a completed run whose started_at date (UTC) == day."""
        qmarks = ", ".join("?" for _ in self.JOB_RAN_STATUSES)
        with self._conn() as c:
            row = c.execute(
                f"SELECT 1 FROM job_runs WHERE job=? AND substr(started_at,1,10)=? "
                f"AND status IN ({qmarks}) LIMIT 1", (job, day, *self.JOB_RAN_STATUSES)).fetchone()
        return row is not None
```

`src/dataset/autopull.py` — `run()` signature and body changes:

```python
def run(cfg, store: DatasetStore, *, loaders=None, today=None,
        plan_only: bool = False, job_recorder=None, force=None) -> int:
    loaders = LOADERS if loaders is None else loaders
    today = today or datetime.now(timezone.utc).date()
    rec = job_recorder or (lambda *a: None)

    due = due_jobs(cadences(cfg), store.last_ingest_dates(RAN_STATUSES), today)
    for name in (force or []):          # forced jobs run regardless of cadence
        if name not in due:
            due.append(name)
    names, full = resolve_prices(due)
    names = [n for n in names if n in loaders]
    ...
    for name in names:
        t0 = datetime.now(timezone.utc).isoformat()
        try:
            res = loaders[name](cfg, limit=None, shard=None)
            store.log_ingest(res.source, res.status, res.http_status, res.rows, res.notes)
            print(f"[{name}] status={res.status} rows={res.rows}")
            total += res.rows
            if res.status == "error":
                errors.append(name)
            if name == "prices" and full:
                store.log_ingest(PRICES_FULL, res.status, None, res.rows,
                                 f"span={cfg.dataset.get('price_history_span')}")
            rec(name, t0, datetime.now(timezone.utc).isoformat(), res.status, res.notes)
        except Exception:
            log.exception("loader %s crashed — continuing", name)
            store.log_ingest(name, "error", None, 0, "crashed (see logs)")
            errors.append(name)
            rec(name, t0, datetime.now(timezone.utc).isoformat(), "error", "crashed")

    merge_failed = False
    t0 = datetime.now(timezone.utc).isoformat()
    try:
        run_merge(cfg, store)
        store.log_ingest("scores", "ok", None, None, "rebuilt via autopull merge")
        cleanup_price_shards(paths(cfg)["staging"])
        rec("merge", t0, datetime.now(timezone.utc).isoformat(), "ok", None)
    except Exception:
        log.exception("autopull merge failed — staging retained for next run")
        merge_failed = True
        store.log_ingest("merge", "error", None, 0, "crashed (see logs)")
        rec("merge", t0, datetime.now(timezone.utc).isoformat(), "error", "crashed")
```

`autopull.main()` passes a recorder bound to the audit `Store` so manual runs also feed T:

```python
    from src.storage.db import Store
    audit = Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))
    rc = run(cfg, store, plan_only=False, job_recorder=audit.record_job_run)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_job_runs.py tests/test_autopull.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/storage/db.py src/dataset/autopull.py tests/test_job_runs.py tests/test_autopull.py
git commit -m "feat(conductor): job_runs table + per-loader duration capture in autopull"
```

---

### Task 2: Pure day planner (`src/conductor/schedule.py`)

**Files:**
- Create: `src/conductor/__init__.py`, `src/conductor/schedule.py`
- Modify: `src/agent/market_calendar.py` (add `market_open_et`, `market_close_et`)
- Modify: `config.yaml` (new `conductor:` block)
- Test: `tests/test_schedule.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Slot:  at: datetime; job: str; args: dict = field(default_factory=dict)
  @dataclass
  class Timeline: day: date; kind: str  # trading | holiday | weekend
                  t_seconds: float; premarket_start: datetime | None; slots: list[Slot]
  def ema(samples: list[float], alpha: float = 0.3) -> float | None   # newest-first
  def estimate_t(durations: dict[str, list[float]], jobs: list[str], factor: float,
                 pad_s: float, fallback_s: float) -> float
  def plan_day(day: date, durations: dict[str, list[float]], due_jobs: list[str],
               ccfg: dict) -> Timeline
  ```
  `ccfg` = `cfg.section("conductor")` with keys: `premarket_safety_factor` (1.3), `premarket_pad_min` (10), `premarket_earliest_local` ("03:00"), `local_tz` ("America/Los_Angeles"), `cycle_after_open_min` (5), `risk_check_interval_min` (15), `post_close_min` (15), `weekend.heavy_loaders` (list), `weekend.heavy_day` ("sat"), `weekend.eval_day` ("sun"), `weekend.start_local` ("06:00"), `holiday_collect_local` ("06:00"), `fallback_duration_s` (3420 = 57 min).
- Job names emitted: `premarket_collect` (args `{"due": [...]}`), `trading_cycle`, `risk_check`, `post_close_snapshot`, `weekend_heavy` (args `{"force": [...]}`), `weekend_eval`, `holiday_collect` (args `{"due": [...]}`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_schedule.py
from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.conductor.schedule import Slot, ema, estimate_t, plan_day

ET = ZoneInfo("America/New_York")
PT = ZoneInfo("America/Los_Angeles")
CFG = {
    "premarket_safety_factor": 1.3, "premarket_pad_min": 10,
    "premarket_earliest_local": "03:00", "local_tz": "America/Los_Angeles",
    "cycle_after_open_min": 5, "risk_check_interval_min": 15, "post_close_min": 15,
    "fallback_duration_s": 3420,
    "weekend": {"heavy_loaders": ["prices_full", "insider_form345"],
                "heavy_day": "sat", "eval_day": "sun", "start_local": "06:00"},
    "holiday_collect_local": "06:00",
}

def test_ema_newest_first():
    assert ema([]) is None
    assert ema([100.0]) == 100.0
    # newest 100, older 200: EMA walks oldest->newest, so the newest dominates
    assert 100.0 < ema([100.0, 200.0], alpha=0.5) < 200.0

def test_estimate_t_sums_due_jobs_with_factor_and_pad():
    durs = {"trades": [60.0], "prices": [600.0, 500.0]}
    t = estimate_t(durs, ["trades", "prices", "merge"], factor=1.3, pad_s=600, fallback_s=3420)
    # merge unknown -> fallback; trades 60 + prices ema(~600) + 3420 -> x1.3 + 600
    assert t > (60 + 3420) * 1.3 + 600
    assert t < (60 + 600 + 3420) * 1.3 + 600 + 1

def test_trading_day_timeline():
    day = date(2026, 9, 8)  # Tuesday
    tl = plan_day(day, {"trades": [60.0], "merge": [120.0]}, ["trades"], CFG)
    assert tl.kind == "trading"
    jobs = [s.job for s in tl.slots]
    assert jobs[0] == "premarket_collect"
    assert "trading_cycle" in jobs and "post_close_snapshot" in jobs
    assert jobs.count("risk_check") == 25            # 09:45 .. 15:45 ET every 15 min
    open_et = datetime(2026, 9, 8, 9, 30, tzinfo=ET)
    assert tl.premarket_start < open_et
    assert (open_et - tl.premarket_start).total_seconds() == tl.t_seconds
    cyc = next(s for s in tl.slots if s.job == "trading_cycle")
    assert cyc.at == datetime(2026, 9, 8, 9, 35, tzinfo=ET)
    assert tl.slots == sorted(tl.slots, key=lambda s: s.at)
    assert next(s for s in tl.slots if s.job == "premarket_collect").args == {"due": ["trades"]}

def test_premarket_clamped_to_earliest_local():
    day = date(2026, 9, 8)
    huge = {"prices": [8 * 3600.0]}
    tl = plan_day(day, huge, ["prices"], CFG)
    assert tl.premarket_start == datetime(2026, 9, 8, 3, 0, tzinfo=PT)

def test_weekend_and_holiday():
    sat = plan_day(date(2026, 9, 5), {}, [], CFG)
    assert sat.kind == "weekend"
    assert [s.job for s in sat.slots] == ["weekend_heavy"]
    assert sat.slots[0].args == {"force": ["prices_full", "insider_form345"]}
    assert sat.slots[0].at == datetime(2026, 9, 5, 6, 0, tzinfo=PT)
    sun = plan_day(date(2026, 9, 6), {}, [], CFG)
    assert [s.job for s in sun.slots] == ["weekend_eval"]
    labor = plan_day(date(2026, 9, 7), {}, ["trades"], CFG)   # NYSE holiday
    assert labor.kind == "holiday"
    assert [s.job for s in labor.slots] == ["holiday_collect"]
    assert "risk_check" not in [s.job for s in labor.slots]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_schedule.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.conductor'`

- [ ] **Step 3: Implement**

`src/agent/market_calendar.py` — add:

```python
def market_open_et(d: date) -> datetime:
    from zoneinfo import ZoneInfo
    return datetime(d.year, d.month, d.day, 9, 30, tzinfo=ZoneInfo("America/New_York"))

def market_close_et(d: date) -> datetime:
    from zoneinfo import ZoneInfo
    return datetime(d.year, d.month, d.day, 16, 0, tzinfo=ZoneInfo("America/New_York"))
```

`src/conductor/schedule.py`:

```python
"""Pure day planner for the conductor daemon.

Turns (job-duration history, the autopull due-set, the market calendar) into a
Timeline of Slots for one calendar day. No I/O, no clock: the daemon supplies
`durations` (Store.job_durations) and `due_jobs` (autopull.due_jobs) and reads
the result. Trading day: pre-market collection starts at open - T, where
T = factor * sum(EMA duration of each due job + merge) + pad, clamped to no
earlier than `premarket_earliest_local`; then the trading cycle, intraday risk
checks, and a post-close snapshot. Weekend: heavy loaders (Sat) and the merge +
scores + forward-eval pass (Sun). Weekday holiday: a collection-only day.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from src.agent.market_calendar import is_trading_day, market_close_et, market_open_et

MERGE_JOB = "merge"
DAY_NAMES = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


@dataclass(frozen=True)
class Slot:
    at: datetime
    job: str
    args: dict = field(default_factory=dict)


@dataclass
class Timeline:
    day: date
    kind: str                          # trading | holiday | weekend
    t_seconds: float
    premarket_start: datetime | None
    slots: list[Slot]


def ema(samples: list[float], alpha: float = 0.3) -> float | None:
    """EMA over `samples` given NEWEST FIRST; walks oldest->newest so the most
    recent observation carries the most weight."""
    if not samples:
        return None
    val = float(samples[-1])
    for s in reversed(samples[:-1]):
        val = alpha * float(s) + (1 - alpha) * val
    return val


def estimate_t(durations: dict[str, list[float]], jobs: list[str], factor: float,
               pad_s: float, fallback_s: float) -> float:
    """Seconds of pre-market lead: jobs run serially, so sum their EMAs; a job
    with no history costs the fallback (the observed heavy night)."""
    total = 0.0
    for j in jobs:
        e = ema(durations.get(j) or [])
        total += fallback_s if e is None else e
    return factor * total + pad_s


def _local_dt(day: date, hhmm: str, tz: str) -> datetime:
    h, m = (int(x) for x in str(hhmm).split(":"))
    return datetime.combine(day, time(h, m), tzinfo=ZoneInfo(tz))


def plan_day(day: date, durations: dict[str, list[float]], due_jobs: list[str],
             ccfg: dict) -> Timeline:
    tz = str(ccfg.get("local_tz", "America/Los_Angeles"))
    wk = ccfg.get("weekend") or {}
    heavy_day = DAY_NAMES.get(str(wk.get("heavy_day", "sat")).lower(), 5)
    eval_day = DAY_NAMES.get(str(wk.get("eval_day", "sun")).lower(), 6)

    if day.weekday() >= 5:
        at = _local_dt(day, wk.get("start_local", "06:00"), tz)
        slots: list[Slot] = []
        if day.weekday() == heavy_day:
            slots.append(Slot(at, "weekend_heavy", {"force": list(wk.get("heavy_loaders") or [])}))
        if day.weekday() == eval_day:
            slots.append(Slot(at, "weekend_eval"))
        return Timeline(day, "weekend", 0.0, None, slots)

    if not is_trading_day(day):
        at = _local_dt(day, ccfg.get("holiday_collect_local", "06:00"), tz)
        return Timeline(day, "holiday", 0.0, None,
                        [Slot(at, "holiday_collect", {"due": list(due_jobs)})])

    open_et, close_et = market_open_et(day), market_close_et(day)
    t_s = estimate_t(durations, list(due_jobs) + [MERGE_JOB],
                     float(ccfg.get("premarket_safety_factor", 1.3)),
                     float(ccfg.get("premarket_pad_min", 10)) * 60.0,
                     float(ccfg.get("fallback_duration_s", 3420)))
    start = open_et - timedelta(seconds=t_s)
    earliest = _local_dt(day, ccfg.get("premarket_earliest_local", "03:00"), tz)
    if start < earliest:
        start = earliest
        t_s = (open_et - start).total_seconds()

    slots = [Slot(start, "premarket_collect", {"due": list(due_jobs)})]
    slots.append(Slot(open_et + timedelta(minutes=int(ccfg.get("cycle_after_open_min", 5))),
                      "trading_cycle"))
    every = int(ccfg.get("risk_check_interval_min", 15))
    at = open_et + timedelta(minutes=every)
    while at < close_et:
        slots.append(Slot(at, "risk_check"))
        at += timedelta(minutes=every)
    slots.append(Slot(close_et + timedelta(minutes=int(ccfg.get("post_close_min", 15))),
                      "post_close_snapshot"))
    slots.sort(key=lambda s: s.at)
    return Timeline(day, "trading", t_s, start, slots)
```

`config.yaml` — add after the `schedule:` block:

```yaml
# Conductor daemon (src/conductor/): the single scheduler that replaced the
# calendar-driven agent + autopull launchd jobs. Plans each day from job
# duration history (job_runs) + the autopull due-set + the market calendar.
conductor:
  enabled: true
  local_tz: America/Los_Angeles
  premarket_safety_factor: 1.3      # T = factor * sum(EMA job durations) + pad
  premarket_pad_min: 10
  premarket_earliest_local: "03:00" # never start collection before this local time
  fallback_duration_s: 3420         # unknown job cost = the observed 57-min heavy night
  cycle_after_open_min: 5           # trading cycle at 09:35 ET
  risk_check_interval_min: 15       # intraday exit checks 09:45..15:45 ET
  post_close_min: 15                # price snapshot / paper mark at 16:15 ET
  holiday_collect_local: "06:00"
  weekend:
    start_local: "06:00"
    heavy_day: sat                  # forced heavy loaders + merge
    eval_day: sun                   # merge + scores + forward-eval report
    heavy_loaders: [prices_full, insider_form345, cosponsors, contacts, fec_donations,
                    fred_series, census_imports, openfda_enforcement,
                    fda_drug_shortages, cbp_uflpa]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_schedule.py -q`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add src/conductor/__init__.py src/conductor/schedule.py src/agent/market_calendar.py config.yaml tests/test_schedule.py
git commit -m "feat(conductor): pure day planner — variable pre-market T, weekend + holiday plans"
```

---

### Task 3: Job wrappers (`src/conductor/jobs.py`) + `snapshot_cycle` in run.py

**Files:**
- Create: `src/conductor/jobs.py`
- Modify: `src/agent/run.py` (add `snapshot_cycle(cfg, store) -> dict`, factor `_should_execute_live`)
- Test: `tests/test_conductor_jobs.py`

**Interfaces:**
- Produces: `JOBS: dict[str, Callable[[Config, Store, dict], dict]]` keyed by the planner's job names; every wrapper returns a summary dict and raises on hard failure (the daemon records status).
- Produces: `run.snapshot_cycle(cfg, store) -> dict` — login, `gather_inputs`, `record_daily_snapshot`, `finish_run(..., "snapshot")`; no scoring persistence, no orders.
- Produces: `jobs.live_execution_allowed(cfg) -> bool` — `not cfg.dry_run and armed` where armed comes from `src.api.state.AppState._load_armed()` (file-backed, boots armed).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_conductor_jobs.py
import os
from src.conductor import jobs

class Cfg:
    def __init__(self, dry_run): self.dry_run = dry_run

def test_live_execution_allowed_respects_dry_run_and_arm_file(tmp_path, monkeypatch):
    monkeypatch.setenv("ARM_LIVE_FILE", str(tmp_path / "arm_live"))
    assert jobs.live_execution_allowed(Cfg(dry_run=True)) is False
    assert jobs.live_execution_allowed(Cfg(dry_run=False)) is True      # missing file = armed
    (tmp_path / "arm_live").write_text("off\n")
    assert jobs.live_execution_allowed(Cfg(dry_run=False)) is False

def test_trading_cycle_passes_propose_only_when_not_armed(monkeypatch, tmp_path):
    monkeypatch.setenv("ARM_LIVE_FILE", str(tmp_path / "arm_live"))
    (tmp_path / "arm_live").write_text("off\n")
    seen = {}
    monkeypatch.setattr(jobs.agent_run, "run", lambda propose_only=None: seen.setdefault("po", propose_only) or 0)
    out = jobs.trading_cycle(Cfg(dry_run=False), store=None, args={})
    assert seen["po"] is True and out["rc"] == 0

def test_trading_cycle_executes_when_armed(monkeypatch, tmp_path):
    monkeypatch.setenv("ARM_LIVE_FILE", str(tmp_path / "arm_live"))
    seen = {}
    monkeypatch.setattr(jobs.agent_run, "run", lambda propose_only=None: seen.setdefault("po", propose_only) or 0)
    jobs.trading_cycle(Cfg(dry_run=False), store=None, args={})
    assert seen["po"] is False

def test_job_registry_covers_planner_job_names():
    from src.conductor.schedule import plan_day
    from datetime import date
    names = set()
    for d in (date(2026, 9, 5), date(2026, 9, 6), date(2026, 9, 7), date(2026, 9, 8)):
        names |= {s.job for s in plan_day(d, {}, ["trades"], {"weekend": {"heavy_loaders": ["x"]}}).slots}
    assert names <= set(jobs.JOBS)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_conductor_jobs.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.conductor.jobs'`

- [ ] **Step 3: Implement**

`src/agent/run.py` — add after `execute_cycle`:

```python
def snapshot_cycle(cfg, store: Store) -> dict:
    """Post-close forward-data step only: login, pull today's (cached) inputs,
    snapshot closes + mark the paper book. No scoring rows, no proposals, no
    orders — the conductor runs this at 16:15 ET so the forward record is
    marked on real closes even though the trading cycle ran at the open."""
    run_id = store.start_run(cfg.dry_run)
    broker = RobinhoodBroker(cfg.secrets, dry_run=cfg.dry_run, order_cfg=cfg.execution)
    try:
        broker.login()
        acct, positions, frames = gather_inputs(cfg, broker)
        out = record_daily_snapshot(cfg, store, frames, broker.latest_prices) or {}
        store.finish_run(run_id, "snapshot", out)
        return out
    except Exception as e:
        store.finish_run(run_id, "error", {"snapshot": True, "error": str(e)})
        raise
    finally:
        broker.close()
```

`src/conductor/jobs.py`:

```python
"""Job wrappers the conductor daemon dispatches. Each takes (cfg, store, args)
and returns a summary dict; hard failures raise so the daemon records an error
row and alerts. Thin on purpose: every wrapper delegates to an existing
entrypoint (autopull.run, agent.run, risk_check.main) so behavior — dry-run
gating, guardrails, audit rows — is identical to running those by hand.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from src.agent import risk_check
from src.agent import run as agent_run
from src.api.state import AppState
from src.dataset import autopull
from src.dataset.base import paths
from src.dataset.build import run_merge
from src.storage.dataset_db import DatasetStore

log = logging.getLogger("agent.conductor.jobs")


def live_execution_allowed(cfg) -> bool:
    """Live orders need DRY_RUN=false AND the file-backed ARM-LIVE flag. An
    un-armed live box still collects, scores and paper-trades (propose-only)."""
    return (not cfg.dry_run) and AppState._load_armed()


def _dataset_store(cfg) -> DatasetStore:
    return DatasetStore(paths(cfg)["db"])


def _recorder(store):
    return store.record_job_run if store is not None else None


def premarket_collect(cfg, store, args: dict) -> dict:
    rc = autopull.run(cfg, _dataset_store(cfg), plan_only=False,
                      job_recorder=_recorder(store))
    return {"rc": rc, "due": args.get("due", [])}


holiday_collect = premarket_collect


def trading_cycle(cfg, store, args: dict) -> dict:
    propose_only = not live_execution_allowed(cfg)
    if propose_only and not cfg.dry_run:
        log.warning("ARM-LIVE is off — trading cycle runs propose-only")
    rc = agent_run.run(propose_only=propose_only)
    return {"rc": rc, "propose_only": propose_only}


def risk_check_job(cfg, store, args: dict) -> dict:
    return {"rc": risk_check.main()}


def post_close_snapshot(cfg, store, args: dict) -> dict:
    return agent_run.snapshot_cycle(cfg, store)


def weekend_heavy(cfg, store, args: dict) -> dict:
    rc = autopull.run(cfg, _dataset_store(cfg), plan_only=False,
                      job_recorder=_recorder(store), force=list(args.get("force") or []))
    return {"rc": rc, "force": args.get("force", [])}


def weekend_eval(cfg, store, args: dict) -> dict:
    ds = _dataset_store(cfg)
    summary = run_merge(cfg, ds)
    from src.analytics import corruption
    scores = corruption.rebuild(ds, cfg)
    ds.log_ingest("scores", "ok", None, sum(scores.values()), str(scores))
    from src.research.forward_eval import forward_eval
    report = forward_eval()
    return {"merged": sum(summary.values()), "scores": sum(scores.values()), "report": report}


JOBS = {
    "premarket_collect": premarket_collect,
    "holiday_collect": holiday_collect,
    "trading_cycle": trading_cycle,
    "risk_check": risk_check_job,
    "post_close_snapshot": post_close_snapshot,
    "weekend_heavy": weekend_heavy,
    "weekend_eval": weekend_eval,
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_conductor_jobs.py -q`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add src/conductor/jobs.py src/agent/run.py tests/test_conductor_jobs.py
git commit -m "feat(conductor): job wrappers over autopull/run/risk_check + post-close snapshot cycle"
```

---

### Task 4: Supervisor daemon (`src/conductor/daemon.py`)

**Files:**
- Create: `src/conductor/daemon.py`, `src/conductor/__main__.py`
- Test: `tests/test_conductor_daemon.py`

**Interfaces:**
- Produces:
  ```python
  class Conductor:
      def __init__(self, cfg, store, jobs: dict, *, clock=None, sleep=None,
                   durations_fn=None, due_fn=None, kill_fn=None, notify=None)
      def timeline_for(self, day: date) -> Timeline          # cached per day
      def tick(self, now: datetime | None = None) -> list[str] # jobs run this tick
      def run_forever(self, tick_seconds: int = 60) -> None
  CATCHUP_JOBS = {"premarket_collect", "holiday_collect", "trading_cycle",
                  "post_close_snapshot", "weekend_heavy", "weekend_eval"}
  ```
  Semantics: a slot runs when `slot.at <= now`, it is not done, and (`slot.job in CATCHUP_JOBS` or `now - slot.at <= 2 * interval`) — stale risk checks are dropped, not replayed; `trading_cycle` catch-up only before market close. Done-ness persists via `store.job_ran_on(job, day)` for catch-up jobs (survives restart) plus an in-memory set for the rest. KILL present → no job runs; one alert per day. Every job execution writes a `job_runs` row (status `ok`/`error`) and pings `HEALTHCHECKS_URL_CONDUCTOR` (job `conductor`).
- CLI: `python -m src.conductor.daemon [--plan [--date YYYY-MM-DD]] [--once]` — `--plan` prints the timeline and exits; `--once` runs one tick.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_conductor_daemon.py
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from src.conductor.daemon import Conductor
from src.storage.db import Store

ET = ZoneInfo("America/New_York")
CCFG = {"weekend": {"heavy_loaders": ["prices_full"]}, "fallback_duration_s": 600,
        "premarket_pad_min": 0, "premarket_safety_factor": 1.0}

class Cfg:
    dry_run = True
    def section(self, name): return CCFG if name == "conductor" else {}
    def path(self, p): return p
    execution = {"kill_file": "KILL"}

class Clock:
    def __init__(self, t): self.t = t
    def __call__(self): return self.t

def _mk(tmp_path, t, jobs=None, kill=False):
    store = Store(tmp_path / "a.sqlite")
    ran = []
    def job(name):
        def f(cfg, store, args): ran.append((name, args)); return {"ok": 1}
        return f
    jobs = jobs or {n: job(n) for n in ("premarket_collect", "trading_cycle", "risk_check",
                                          "post_close_snapshot", "weekend_heavy",
                                          "weekend_eval", "holiday_collect")}
    alerts = []
    c = Conductor(Cfg(), store, jobs, clock=Clock(t), sleep=lambda s: None,
                  durations_fn=lambda: {}, due_fn=lambda day: ["trades"],
                  kill_fn=lambda: kill, notify=lambda subj, body="": alerts.append(subj))
    return c, store, ran, alerts

def test_tick_runs_due_slots_once(tmp_path):
    t = datetime(2026, 9, 8, 9, 36, tzinfo=ET)        # after open+5
    c, store, ran, _ = _mk(tmp_path, t)
    first = c.tick()
    assert "premarket_collect" in first and "trading_cycle" in first
    assert c.tick() == []                              # idempotent within the day
    assert store.job_ran_on("trading_cycle", "2026-09-08")
    assert store.job_durations()["trading_cycle"]

def test_stale_risk_checks_are_dropped_not_replayed(tmp_path):
    t = datetime(2026, 9, 8, 12, 0, tzinfo=ET)
    c, store, ran, _ = _mk(tmp_path, t)
    c.tick()
    names = [n for n, _ in ran]
    assert names.count("risk_check") <= 1               # only the 11:45 one is fresh enough
    assert "trading_cycle" in names                     # catch-up: still before close

def test_trading_cycle_not_caught_up_after_close(tmp_path):
    t = datetime(2026, 9, 8, 17, 0, tzinfo=ET)
    c, store, ran, _ = _mk(tmp_path, t)
    c.tick()
    names = [n for n, _ in ran]
    assert "trading_cycle" not in names
    assert "post_close_snapshot" in names

def test_kill_file_idles_and_alerts_once(tmp_path):
    t = datetime(2026, 9, 8, 9, 36, tzinfo=ET)
    c, store, ran, alerts = _mk(tmp_path, t, kill=True)
    assert c.tick() == [] and c.tick() == []
    assert ran == [] and len(alerts) == 1

def test_job_error_recorded_and_alerted(tmp_path):
    t = datetime(2026, 9, 5, 7, 0, tzinfo=ZoneInfo("America/Los_Angeles"))  # Saturday
    def boom(cfg, store, args): raise RuntimeError("loader died")
    c, store, ran, alerts = _mk(tmp_path, t, jobs={"weekend_heavy": boom})
    assert c.tick() == ["weekend_heavy"]
    assert alerts and "weekend_heavy" in alerts[0]
    assert not store.job_ran_on("weekend_heavy", "2026-09-05")   # error != ran
    assert c.tick() == []                                          # not retried this day

def test_restart_skips_jobs_already_recorded(tmp_path):
    t = datetime(2026, 9, 8, 9, 36, tzinfo=ET)
    c, store, ran, _ = _mk(tmp_path, t)
    c.tick()
    c2, _, ran2, _ = _mk(tmp_path, t)        # fresh instance, same store
    assert c2.tick() == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_conductor_daemon.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.conductor.daemon'`

- [ ] **Step 3: Implement**

`src/conductor/daemon.py`:

```python
"""Conductor: the one resident scheduler for the trading agent.

Replaces the calendar-driven agent (12:00 PT) + autopull (21:30) launchd jobs.
Every tick (60 s) it plans the current day once (schedule.plan_day over
job-duration history + the autopull due-set), then runs every Slot whose time
has come. Jobs are the wrappers in jobs.py; each execution lands in job_runs
(duration feeds tomorrow's T) and pings healthchecks. KILL file -> idle. Crash
-> launchd KeepAlive restarts it and job_runs tells the new instance what
already ran today, so nothing is double-executed.

    python -m src.conductor.daemon            # run forever (launchd)
    python -m src.conductor.daemon --plan     # print today's timeline, exit
    python -m src.conductor.daemon --plan --date 2026-09-08
    python -m src.conductor.daemon --once     # one tick (debug)
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from src.conductor.schedule import Slot, Timeline, plan_day

log = logging.getLogger("agent.conductor")

CATCHUP_JOBS = frozenset({"premarket_collect", "holiday_collect", "trading_cycle",
                          "post_close_snapshot", "weekend_heavy", "weekend_eval"})
STALE_MULT = 2  # a non-catch-up slot older than this * interval is dropped


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Conductor:
    def __init__(self, cfg, store, jobs: dict, *, clock=None, sleep=None,
                 durations_fn=None, due_fn=None, kill_fn=None, notify=None):
        self.cfg = cfg
        self.store = store
        self.jobs = jobs
        self.ccfg = cfg.section("conductor") or {}
        self.local_tz = ZoneInfo(str(self.ccfg.get("local_tz", "America/Los_Angeles")))
        self.clock = clock or _now_utc
        self.sleep = sleep or time.sleep
        self.durations_fn = durations_fn or store.job_durations
        self.due_fn = due_fn or self._default_due
        self.kill_fn = kill_fn or self._default_kill
        self.notify = notify or self._default_notify
        self._timeline: Timeline | None = None
        self._done: set[tuple[date, int]] = set()      # (day, slot index)
        self._failed: set[tuple[date, int]] = set()
        self._kill_alerted_on: date | None = None

    # ---- defaults (real I/O) ----
    def _default_due(self, day: date) -> list[str]:
        from src.dataset import autopull
        from src.dataset.base import paths
        from src.storage.dataset_db import DatasetStore
        ds = DatasetStore(paths(self.cfg)["db"])
        due = autopull.due_jobs(autopull.cadences(self.cfg),
                                ds.last_ingest_dates(autopull.RAN_STATUSES), day)
        names, _ = autopull.resolve_prices(due)
        return names

    def _default_kill(self) -> bool:
        from src.risk.killswitch import kill_active
        return kill_active(self.cfg.path(self.cfg.execution.get("kill_file", "KILL")))

    @staticmethod
    def _default_notify(subject: str, body: str = "") -> None:
        from src.ops.notify import alert
        alert(subject, body)

    # ---- planning ----
    def local_day(self, now: datetime) -> date:
        return now.astimezone(self.local_tz).date()

    def timeline_for(self, day: date) -> Timeline:
        if self._timeline is None or self._timeline.day != day:
            self._timeline = plan_day(day, self.durations_fn(), self.due_fn(day), self.ccfg)
            self._done = set()
            self._failed = set()
            log.info("Planned %s (%s): T=%.0f min, start=%s, %d slots", day,
                     self._timeline.kind, self._timeline.t_seconds / 60,
                     self._timeline.premarket_start, len(self._timeline.slots))
        return self._timeline

    # ---- execution ----
    def _is_due(self, i: int, slot: Slot, now: datetime, tl: Timeline) -> bool:
        key = (tl.day, i)
        if key in self._done or key in self._failed or slot.at > now:
            return False
        if slot.job in CATCHUP_JOBS:
            if self.store.job_ran_on(slot.job, slot.at.astimezone(timezone.utc).strftime("%Y-%m-%d")):
                self._done.add(key)
                return False
            if slot.job == "trading_cycle":
                from src.agent.market_calendar import market_close_et
                return now < market_close_et(tl.day)
            return True
        interval = timedelta(minutes=int(self.ccfg.get("risk_check_interval_min", 15)))
        if now - slot.at > STALE_MULT * interval:
            self._done.add(key)          # too old: drop, never replay
            return False
        return True

    def run_job(self, slot: Slot) -> str:
        fn = self.jobs.get(slot.job)
        if fn is None:
            log.error("no job wrapper for %r", slot.job)
            return "error"
        from src.ops.notify import ping
        ping("conductor", "/start")
        t0 = self.clock().astimezone(timezone.utc).isoformat()
        try:
            out = fn(self.cfg, self.store, dict(slot.args))
            status, notes = "ok", str(out)[:500] if out is not None else None
            log.info("job %s ok: %s", slot.job, notes)
        except Exception as e:
            status, notes = "error", f"{type(e).__name__}: {e}"[:500]
            log.exception("job %s failed", slot.job)
            self.notify(f"conductor job {slot.job} failed", notes)
        t1 = self.clock().astimezone(timezone.utc).isoformat()
        self.store.record_job_run(slot.job, t0, t1, status, notes)
        ping("conductor", "" if status == "ok" else "/fail")
        return status

    def tick(self, now: datetime | None = None) -> list[str]:
        now = now or self.clock()
        day = self.local_day(now)
        tl = self.timeline_for(day)
        if self.kill_fn():
            if self._kill_alerted_on != day:
                self._kill_alerted_on = day
                self.notify("conductor idle: KILL file present", str(day))
            return []
        ran: list[str] = []
        for i, slot in enumerate(tl.slots):
            if not self._is_due(i, slot, now, tl):
                continue
            status = self.run_job(slot)
            (self._done if status == "ok" else self._failed).add((tl.day, i))
            ran.append(slot.job)
            now = self.clock()
        return ran

    def run_forever(self, tick_seconds: int = 60) -> None:
        log.info("conductor started (tick=%ss, tz=%s)", tick_seconds, self.local_tz)
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("tick failed (continuing)")
            self.sleep(tick_seconds)


def build(cfg=None, store=None) -> Conductor:
    from src.agent.run import setup_logging
    from src.config import load_config
    from src.conductor.jobs import JOBS
    from src.storage.db import Store
    cfg = cfg or load_config()
    setup_logging(cfg)
    store = store or Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))
    return Conductor(cfg, store, JOBS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Conductor daemon.")
    ap.add_argument("--plan", action="store_true", help="print today's timeline and exit")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD for --plan")
    ap.add_argument("--once", action="store_true", help="run one tick and exit")
    ap.add_argument("--tick", type=int, default=60)
    args = ap.parse_args(argv)
    c = build()
    if args.plan:
        day = date.fromisoformat(args.date) if args.date else c.local_day(c.clock())
        tl = c.timeline_for(day)
        print(f"{tl.day} [{tl.kind}] T={tl.t_seconds/60:.0f} min start={tl.premarket_start}")
        for s in tl.slots:
            print(f"  {s.at.astimezone(c.local_tz):%H:%M %Z}  {s.job:20s} {s.args or ''}")
        return 0
    if args.once:
        print(c.tick())
        return 0
    c.run_forever(args.tick)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

`src/conductor/__main__.py`:

```python
from src.conductor.daemon import main
raise SystemExit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_conductor_daemon.py -q`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add src/conductor/daemon.py src/conductor/__main__.py tests/test_conductor_daemon.py
git commit -m "feat(conductor): supervisor daemon — tick loop, catch-up rules, KILL idle, job_runs audit"
```

---

### Task 5: Ops wiring (launchd, install.sh, run script, mini, run_agent.sh)

**Files:**
- Create: `launchd/com.graham.stockmarket.conductor.plist`, `scripts/run_conductor.sh`
- Modify: `scripts/install.sh` (JOBS list, legacy bootout), `scripts/mini` (`plan`, `logs conductor`), `scripts/run_agent.sh` (comment), `launchd/com.graham.stockmarket.agent.plist` + `autopull.plist` (header comment: retired, kept for manual reinstall)
- Test: `tests/test_ops_scripts.py` (static checks: plist labels, install.sh job list)

- [ ] **Step 1: Write the failing test**

```python
# tests/test_ops_scripts.py
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def test_conductor_plist_and_installer_wired():
    plist = (ROOT / "launchd/com.graham.stockmarket.conductor.plist").read_text()
    assert "<string>com.graham.stockmarket.conductor</string>" in plist
    assert "<key>KeepAlive</key>" in plist
    assert "@REPO@/scripts/run_conductor.sh" in plist
    install = (ROOT / "scripts/install.sh").read_text()
    assert 'JOBS="conductor rhrefresh web"' in install
    for legacy in ("com.graham.stockmarket.agent", "com.graham.stockmarket.autopull"):
        assert f'bootout "gui/$UID_N/{legacy}"' in install
    run = (ROOT / "scripts/run_conductor.sh").read_text()
    assert "python -m src.conductor.daemon" in run
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_ops_scripts.py -q`
Expected: FAIL — `FileNotFoundError` on the conductor plist.

- [ ] **Step 3: Implement**

`launchd/com.graham.stockmarket.conductor.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!-- macOS launchd agent: the CONDUCTOR daemon — the single scheduler that
     replaced the calendar-driven agent (12:00 PT) and autopull (21:30) jobs.
     It plans each day itself (variable pre-market start T from job-duration
     history, weekend heavy loaders, intraday risk checks) and runs the
     trading cycle AUTONOMOUSLY when the box is live + ARM-LIVE is on
     (user decision 2026-09-06). KeepAlive restarts it after crashes; job_runs
     in agent.sqlite tells a fresh instance what already ran today.
     Installed by scripts/install.sh; @REPO@ is sed-templated. Do not load
     this file directly. Emergency stop: touch @REPO@/KILL (daemon idles). -->
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.graham.stockmarket.conductor</string>
    <key>ProgramArguments</key>
    <array>
        <string>@REPO@/scripts/run_conductor.sh</string>
    </array>
    <key>WorkingDirectory</key>
    <string>@REPO@</string>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>30</integer>
    <key>StandardOutPath</key>
    <string>@REPO@/logs/conductor.out.log</string>
    <key>StandardErrorPath</key>
    <string>@REPO@/logs/conductor.err.log</string>
</dict>
</plist>
```

`scripts/run_conductor.sh`:

```bash
#!/usr/bin/env bash
# Wrapper for the conductor daemon (launchd, KeepAlive). Plans + runs every
# scheduled job (pre-market collection at open-T, autonomous trading cycle,
# intraday risk checks, post-close snapshot, weekend heavy loaders + eval).
# DRY_RUN / ARM-LIVE come from ~/.config/stockmarket/env + the arm_live file.
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m src.conductor.daemon
```

`scripts/install.sh` — replace `JOBS="autopull rhrefresh web agent"` with `JOBS="conductor rhrefresh web"` and, next to the legacy `com.stockmarket.autopull` bootout, add:

```bash
# Retired calendar jobs (replaced by the conductor daemon, 2026-09): remove so
# a box that ran the old installer doesn't ALSO fire them.
for legacy in com.graham.stockmarket.agent com.graham.stockmarket.autopull; do
  launchctl bootout "gui/$UID_N/$legacy" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$legacy.plist"
done
```
Also update the usage comment (`agent — PROPOSE-ONLY` line → `conductor — autonomous scheduler`).

`scripts/mini` — add `cmd_plan` (`m "cd $REPO && .venv/bin/python -m src.conductor.daemon --plan"`), accept `conductor` in `cmd_logs`, update the usage header.

`scripts/run_agent.sh` — comment: manual one-shot cycle; the schedule is the conductor; keep `--propose-only` for the manual wrapper (a human running it by hand wants the queue).

Legacy plists: prepend a comment line "RETIRED 2026-09: replaced by com.graham.stockmarket.conductor; not installed by install.sh."

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_ops_scripts.py -q`; also `bash -n scripts/install.sh scripts/mini scripts/run_conductor.sh` and `plutil -lint launchd/com.graham.stockmarket.conductor.plist`.
Expected: PASS; `OK`.

- [ ] **Step 5: Commit**

```bash
git add launchd scripts tests/test_ops_scripts.py
git commit -m "feat(ops): conductor launchd job replaces agent+autopull; mini plan/logs"
```

---

### Task 6: Docs + full-suite verification

**Files:**
- Modify: `CLAUDE.md` (safety rules: scheduled cycle autonomous via conductor; architecture map entries for `src/conductor/`), `.claude/skills/project-commands/SKILL.md` (conductor commands), `history/status-2026-07.md` → add `history/status-2026-09.md` pointer line.

- [ ] **Step 1: Edit docs** (CLAUDE.md bullet replacing the `--propose-only` rule:
  "The conductor daemon (`launchd/com.graham.stockmarket.conductor.plist`) runs the cycle AUTONOMOUSLY when DRY_RUN=false and ARM-LIVE is on (user decision 2026-09-06). Un-armed → propose-only. `scripts/run_agent.sh` stays propose-only for manual runs.")
- [ ] **Step 2: Run the full suite** — `.venv/bin/python -m pytest tests/ -q` → all pass.
- [ ] **Step 3: Dry-run the planner locally** — `.venv/bin/python -m src.conductor.daemon --plan --date 2026-09-08` prints a trading timeline; `--date 2026-09-05` prints `weekend_heavy`.
- [ ] **Step 4: Commit** — `git commit -m "docs: conductor replaces scheduled agent/autopull jobs"`.

---

## Self-review

- Spec coverage: variable T (Task 2), weekend heavy (Task 2/3), autonomous cycle (Task 3), KILL/ARM (Task 3/4), ops replacement (Task 5), per-loader durations (Task 1). Watchers/ladder/options are Phases 2–4 (separate plans).
- Type consistency: `job_recorder(name, started_at, finished_at, status, notes)` matches `Store.record_job_run` positional order; `JOBS` keys match planner job names (pinned by `test_job_registry_covers_planner_job_names`).
