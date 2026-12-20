"""Conductor: the one resident scheduler for the trading agent.

Replaces the calendar-driven agent (12:00 PT) + autopull (21:30) launchd jobs.
Every tick (60 s) it plans the current LOCAL day once (schedule.plan_day over
job-duration history + the autopull due-set), then runs every Slot whose time
has come. Jobs are the wrappers in jobs.py; each execution lands in job_runs
(its duration feeds tomorrow's T) and pings healthchecks (job "conductor").

Catch-up rules (restart / laptop-asleep safety):
  - collection, the trading cycle, the post-close snapshot and the weekend
    passes are CATCH-UP jobs: if their time passed and job_runs has no
    completed row for that slot day, they run now — except the trading cycle,
    which is only caught up before the market close;
  - intraday risk checks older than 2 intervals are dropped, never replayed;
  - a job that errored is not retried that day (the operator gets an alert).
KILL file -> the daemon idles (no job runs) and alerts once per day.

    python -m src.conductor.daemon            # run forever (launchd KeepAlive)
    python -m src.conductor.daemon --plan     # print today's timeline, exit
    python -m src.conductor.daemon --plan --date 2026-09-08
    python -m src.conductor.daemon --once     # one tick (debug)
"""
from __future__ import annotations

import argparse
import logging
import threading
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
                 durations_fn=None, due_fn=None, kill_fn=None, notify=None, watch=None):
        self.cfg = cfg
        self.store = store
        self.jobs = jobs
        self.watch = watch                       # WatchService or None (ticked after jobs)
        self.ccfg = cfg.section("conductor") or {}
        self.local_tz = ZoneInfo(str(self.ccfg.get("local_tz", "America/Los_Angeles")))
        self.clock = clock or _now_utc
        self.sleep = sleep or time.sleep
        self.durations_fn = durations_fn or store.job_durations
        self.due_fn = due_fn or self._default_due
        self.kill_fn = kill_fn or self._default_kill
        self.notify = notify or self._default_notify
        self._timeline: Timeline | None = None
        self._done: set[tuple[date, int]] = set()      # (slot day, slot index)
        self._failed: set[tuple[date, int]] = set()
        self._kill_alerted_on: date | None = None

    def job_timeout_s(self, job: str) -> float | None:
        """Wall-clock bound for one job: conductor.job_timeouts_min[job], else
        conductor.job_timeout_min (default 180). 0/None disables the bound."""
        per = self.ccfg.get("job_timeouts_min") or {}
        mins = per.get(job, self.ccfg.get("job_timeout_min", 180))
        return float(mins) * 60 if mins else None

    # ---- defaults (real I/O; injected away in tests) ----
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
            self._timeline = plan_day(day, self.durations_fn(), self.due_fn(day), self.ccfg,
                                      self.cfg.section("research") or {})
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
            if self.store.job_ran_on(slot.job, tl.day.isoformat()):
                self._done.add(key)          # ran before a restart
                return False
            if slot.job == "trading_cycle":
                from src.agent.market_calendar import market_close_et
                return now < market_close_et(tl.day)
            return True
        interval = timedelta(minutes=int(self.ccfg.get("risk_check_interval_min", 15)))
        if now - slot.at > STALE_MULT * interval:
            self._done.add(key)              # too old: drop, never replay
            return False
        return True

    def run_job(self, slot: Slot, slot_day: date) -> str:
        fn = self.jobs.get(slot.job)
        if fn is None:
            log.error("no job wrapper for %r", slot.job)
            return "error"
        from src.ops.notify import ping
        ping("conductor", "/start")
        t0 = self.clock().astimezone(timezone.utc).isoformat()
        # Watchdog: the job runs on a worker thread and the supervisor waits a
        # bounded time (conductor.job_timeout_min, per-job job_timeouts_min).
        # A job that never returns (2026-09-08: a half-open broker socket froze
        # the whole daemon for 5 h) is abandoned as "timeout" so the tick loop,
        # the watchers and the remaining slots keep running. The thread is
        # daemonic and left to finish; the job is not retried that day.
        result: dict = {}

        def _target():
            try:
                result["out"] = fn(self.cfg, self.store, dict(slot.args))
            except BaseException as e:            # noqa: BLE001 (re-raised below)
                result["exc"] = e

        worker = threading.Thread(target=_target, name=f"job-{slot.job}", daemon=True)
        worker.start()
        worker.join(self.job_timeout_s(slot.job))
        if worker.is_alive():
            status = "timeout"
            notes = (f"still running after {self.job_timeout_s(slot.job) / 60:.0f} min "
                     f"— abandoned (worker thread left to finish)")
            log.error("job %s %s", slot.job, notes)
            self.notify(f"conductor job {slot.job} timed out", notes)
        elif "exc" in result:
            e = result["exc"]
            status = "error"
            notes = f"{type(e).__name__}: {e}"[:500]
            log.error("job %s failed", slot.job, exc_info=e)
            self.notify(f"conductor job {slot.job} failed", notes)
        else:
            out = result.get("out")
            status = "ok"
            notes = None if out is None else str(out)[:500]
            log.info("job %s ok: %s", slot.job, notes)
        t1 = self.clock().astimezone(timezone.utc).isoformat()
        self.store.record_job_run(slot.job, t0, t1, status, notes,
                                  slot_day=slot_day.isoformat())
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
        due = [i for i, slot in enumerate(tl.slots) if self._is_due(i, slot, now, tl)]
        # Several intraday checks can be due at once after a stall (or exactly
        # on a boundary); only the FRESHEST one per non-catch-up job is worth
        # running — the rest are marked done without executing.
        newest: dict[str, int] = {}
        for i in due:
            job = tl.slots[i].job
            if job not in CATCHUP_JOBS:
                newest[job] = max(newest.get(job, -1), i)
        ran: list[str] = []
        for i in due:
            slot = tl.slots[i]
            if slot.job not in CATCHUP_JOBS and newest.get(slot.job) != i:
                self._done.add((tl.day, i))
                continue
            status = self.run_job(slot, tl.day)
            (self._done if status == "ok" else self._failed).add((tl.day, i))
            ran.append(slot.job)
            now = self.clock()
        if self.watch is not None:
            try:
                self.watch.tick(now)
            except Exception:
                log.exception("watch tick failed (continuing)")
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
    from src.watch.service import build_service
    cfg = cfg or load_config()
    setup_logging(cfg)
    store = store or Store(cfg.path(cfg.storage.get("db_path", "data/agent.sqlite")))
    watch = None
    try:
        watch = build_service(cfg, store)
        if watch is not None:
            watch.start()
    except Exception:
        log.exception("watch service failed to start — scheduler runs without it")
    return Conductor(cfg, store, JOBS, watch=watch)


def format_timeline(tl: Timeline, tz: ZoneInfo) -> str:
    head = f"{tl.day} [{tl.kind}] T={tl.t_seconds / 60:.0f} min start={tl.premarket_start}"
    lines = [head] + [f"  {s.at.astimezone(tz):%H:%M %Z}  {s.job:20s} {s.args or ''}".rstrip()
                      for s in tl.slots]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Conductor daemon.")
    ap.add_argument("--plan", action="store_true", help="print the day's timeline and exit")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD for --plan (default today)")
    ap.add_argument("--once", action="store_true", help="run one tick and exit")
    ap.add_argument("--tick", type=int, default=60, help="seconds between ticks")
    args = ap.parse_args(argv)
    c = build()
    if args.plan:
        day = date.fromisoformat(args.date) if args.date else c.local_day(c.clock())
        print(format_timeline(c.timeline_for(day), c.local_tz))
        return 0
    if args.once:
        print(c.tick())
        return 0
    c.run_forever(args.tick)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
