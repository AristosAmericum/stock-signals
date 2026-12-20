"""Conductor supervisor (src/conductor/daemon.py) with an injected clock, fake
jobs, fake due-set and fake KILL. Verifies: due slots run once, catch-up rules
(collection/cycle/snapshot replay; stale risk checks dropped; no cycle after the
close), KILL idles with one alert per day, job errors are recorded + alerted
and not retried that day, and a restarted instance skips recorded jobs."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from src.conductor.daemon import CATCHUP_JOBS, Conductor
from src.storage.db import Store

ET = ZoneInfo("America/New_York")
PT = ZoneInfo("America/Los_Angeles")
CCFG = {"weekend": {"heavy_loaders": ["prices_full"]}, "fallback_duration_s": 600,
        "premarket_pad_min": 0, "premarket_safety_factor": 1.0,
        "risk_check_interval_min": 15}
ALL_JOBS = ("premarket_collect", "trading_cycle", "risk_check", "post_close_snapshot",
            "weekend_heavy", "weekend_eval", "holiday_collect")


class Cfg:
    dry_run = True
    execution = {"kill_file": "KILL"}
    storage = {"db_path": "x"}

    def section(self, name):
        return CCFG if name == "conductor" else {}

    def path(self, p):
        return p


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _mk(tmp_path, t, jobs=None, kill=False):
    store = Store(tmp_path / "a.sqlite")
    ran = []

    def job(name):
        def f(cfg, store, args):
            ran.append((name, args))
            return {"ok": 1}
        return f

    jobs = jobs if jobs is not None else {n: job(n) for n in ALL_JOBS}
    alerts = []
    c = Conductor(Cfg(), store, jobs, clock=Clock(t), sleep=lambda s: None,
                  durations_fn=lambda: {}, due_fn=lambda day: ["trades"],
                  kill_fn=lambda: kill, notify=lambda subj, body="": alerts.append(subj))
    return c, store, ran, alerts


def test_tick_runs_due_slots_once(tmp_path):
    t = datetime(2026, 9, 8, 9, 36, tzinfo=ET)        # just after open+5
    c, store, ran, alerts = _mk(tmp_path, t)
    first = c.tick()
    assert first == ["premarket_collect", "trading_cycle"]
    assert ran[0] == ("premarket_collect", {"due": ["trades"]})
    assert c.tick() == []                              # idempotent within the day
    assert store.job_ran_on("trading_cycle", "2026-09-08")
    assert store.job_durations()["trading_cycle"] == [0.0]   # fixed clock
    assert alerts == []


def test_stale_risk_checks_are_dropped_not_replayed(tmp_path):
    t = datetime(2026, 9, 8, 12, 0, tzinfo=ET)
    c, store, ran, _ = _mk(tmp_path, t)
    c.tick()
    names = [n for n, _ in ran]
    # 11:30/11:45/12:00 are all within 2 intervals, but only the FRESHEST
    # due check runs; older ones are marked done without executing.
    assert names.count("risk_check") == 1
    assert "trading_cycle" in names                     # catch-up: still before the close
    assert "post_close_snapshot" not in names


def test_trading_cycle_not_caught_up_after_close(tmp_path):
    t = datetime(2026, 9, 8, 17, 0, tzinfo=ET)
    c, store, ran, _ = _mk(tmp_path, t)
    c.tick()
    names = [n for n, _ in ran]
    assert "trading_cycle" not in names
    assert "post_close_snapshot" in names
    assert "risk_check" not in names


def test_kill_file_idles_and_alerts_once(tmp_path):
    t = datetime(2026, 9, 8, 9, 36, tzinfo=ET)
    c, store, ran, alerts = _mk(tmp_path, t, kill=True)
    assert c.tick() == [] and c.tick() == []
    assert ran == [] and len(alerts) == 1 and "KILL" in alerts[0]


def test_job_error_recorded_and_alerted(tmp_path):
    t = datetime(2026, 9, 5, 7, 0, tzinfo=PT)          # Saturday, after 06:00 slot

    def boom(cfg, store, args):
        raise RuntimeError("loader died")

    c, store, ran, alerts = _mk(tmp_path, t, jobs={"weekend_heavy": boom})
    assert c.tick() == ["weekend_heavy"]
    assert alerts and "weekend_heavy" in alerts[0]
    assert not store.job_ran_on("weekend_heavy", "2026-09-05")   # error != ran
    assert c.tick() == []                                          # not retried this day


def test_restart_skips_jobs_already_recorded(tmp_path):
    t = datetime(2026, 9, 8, 9, 36, tzinfo=ET)
    c, store, ran, _ = _mk(tmp_path, t)
    assert c.tick() == ["premarket_collect", "trading_cycle"]
    c2, _, ran2, _ = _mk(tmp_path, t)        # fresh instance, same store
    assert c2.tick() == [] and ran2 == []


def test_done_check_keys_on_slot_day_not_utc_start_date(tmp_path):
    """A post-close snapshot that runs late (after 17:00 PT = next UTC day)
    must still count as done for its planned day after a restart."""
    t = datetime(2026, 9, 8, 18, 0, tzinfo=PT)          # 01:00 UTC on 09-09
    c, store, ran, _ = _mk(tmp_path, t)
    c.tick()
    assert ("post_close_snapshot", {}) in ran
    assert store.job_ran_on("post_close_snapshot", "2026-09-08")
    assert not store.job_ran_on("post_close_snapshot", "2026-09-09")
    c2, _, ran2, _ = _mk(tmp_path, t)
    assert c2.tick() == []


def test_new_day_replans_and_weekend_eval_runs(tmp_path):
    c, store, ran, _ = _mk(tmp_path, datetime(2026, 9, 5, 7, 0, tzinfo=PT))
    assert c.tick() == ["weekend_heavy"]
    c.clock.t = datetime(2026, 9, 6, 7, 0, tzinfo=PT)
    assert c.tick() == ["weekend_eval"]
    assert c.timeline_for(date(2026, 9, 6)).kind == "weekend"


def test_catchup_set_is_explicit():
    assert CATCHUP_JOBS == {"premarket_collect", "holiday_collect", "trading_cycle",
                            "post_close_snapshot", "weekend_heavy", "weekend_eval"}


def test_hung_job_is_abandoned_as_timeout_and_loop_continues(tmp_path, monkeypatch):
    """Watchdog: a job that never returns is recorded as 'timeout', alerted, not
    retried that day, and the tick keeps running the other slots. 2026-09-08:
    a half-open broker socket inside premarket_collect froze the daemon 5 h."""
    import threading
    t = datetime(2026, 9, 5, 7, 0, tzinfo=PT)          # Saturday, after 06:00 slot
    release = threading.Event()

    def hang(cfg, store, args):
        release.wait(30)                                 # "never" returns on its own
        return {"ok": 1}

    c, store, ran, alerts = _mk(tmp_path, t, jobs={"weekend_heavy": hang})
    monkeypatch.setitem(CCFG, "job_timeouts_min", {"weekend_heavy": 0.002})   # 0.12 s
    try:
        assert c.tick() == ["weekend_heavy"]
        assert alerts and "timed out" in alerts[0]
        assert not store.job_ran_on("weekend_heavy", "2026-09-05")   # timeout != ran
        assert c.tick() == []                                          # not retried this day
    finally:
        release.set()                                                  # let the worker exit
        monkeypatch.delitem(CCFG, "job_timeouts_min", raising=False)


def test_job_timeout_config_resolution(tmp_path):
    t = datetime(2026, 9, 5, 7, 0, tzinfo=PT)
    c, *_ = _mk(tmp_path, t)
    assert c.job_timeout_s("trading_cycle") == 180 * 60                # default
    CCFG["job_timeout_min"] = 30
    CCFG["job_timeouts_min"] = {"weekend_heavy": 480, "risk_check": 0}
    try:
        assert c.job_timeout_s("trading_cycle") == 30 * 60
        assert c.job_timeout_s("weekend_heavy") == 480 * 60
        assert c.job_timeout_s("risk_check") is None                   # 0 disables
    finally:
        del CCFG["job_timeout_min"], CCFG["job_timeouts_min"]
