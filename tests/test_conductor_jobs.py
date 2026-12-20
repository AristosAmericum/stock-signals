"""Job wrappers the conductor dispatches (src/conductor/jobs.py). Network-free:
the wrapped entrypoints are monkeypatched; what is tested is the ARM-LIVE /
dry-run gating and that every planner job name has a wrapper."""
from datetime import date

from src.conductor import jobs


class Cfg:
    def __init__(self, dry_run):
        self.dry_run = dry_run


def _capture(seen):
    def fake_run(propose_only=None):
        seen["po"] = propose_only
        return 0
    return fake_run


def test_live_execution_allowed_respects_dry_run_and_arm_file(tmp_path, monkeypatch):
    monkeypatch.setenv("ARM_LIVE_FILE", str(tmp_path / "arm_live"))
    assert jobs.live_execution_allowed(Cfg(dry_run=True)) is False
    assert jobs.live_execution_allowed(Cfg(dry_run=False)) is True      # missing file = armed
    (tmp_path / "arm_live").write_text("off\n")
    assert jobs.live_execution_allowed(Cfg(dry_run=False)) is False
    (tmp_path / "arm_live").write_text("on\n")
    assert jobs.live_execution_allowed(Cfg(dry_run=False)) is True


def test_trading_cycle_passes_propose_only_when_not_armed(monkeypatch, tmp_path):
    monkeypatch.setenv("ARM_LIVE_FILE", str(tmp_path / "arm_live"))
    (tmp_path / "arm_live").write_text("off\n")
    seen = {}
    monkeypatch.setattr(jobs.agent_run, "run", _capture(seen))
    out = jobs.trading_cycle(Cfg(dry_run=False), None, {})
    assert seen["po"] is True
    assert out == {"rc": 0, "propose_only": True}


def test_trading_cycle_executes_when_live_and_armed(monkeypatch, tmp_path):
    monkeypatch.setenv("ARM_LIVE_FILE", str(tmp_path / "arm_live"))
    seen = {}
    monkeypatch.setattr(jobs.agent_run, "run", _capture(seen))
    out = jobs.trading_cycle(Cfg(dry_run=False), None, {})
    assert seen["po"] is False and out["propose_only"] is False


def test_trading_cycle_in_dry_run_executes_stubbed_writes(monkeypatch, tmp_path):
    """Dry-run: the broker stubs every write, so the cycle runs the FULL
    autonomous path (execute_cycle) — that is what the paper twin + audit
    rows need; propose_only is for an un-armed LIVE box only."""
    monkeypatch.setenv("ARM_LIVE_FILE", str(tmp_path / "arm_live"))
    seen = {}
    monkeypatch.setattr(jobs.agent_run, "run", _capture(seen))
    jobs.trading_cycle(Cfg(dry_run=True), None, {})
    assert seen["po"] is False


def test_premarket_collect_binds_recorder_and_weekend_heavy_forces(monkeypatch):
    calls = []

    def fake_autopull_run(cfg, ds, *, plan_only=False, job_recorder=None, force=None):
        calls.append({"plan_only": plan_only, "rec": job_recorder, "force": force})
        return 0

    monkeypatch.setattr(jobs.autopull, "run", fake_autopull_run)
    monkeypatch.setattr(jobs, "_dataset_store", lambda cfg: object())

    class FakeStore:
        def __init__(self):
            self.runs = []

        def record_job_run(self, *a, **k):
            self.runs.append((a, k))
            return 1

    store = FakeStore()
    assert jobs.premarket_collect(Cfg(True), store, {"due": ["trades"]}) == {"rc": 0, "due": ["trades"]}
    assert callable(calls[0]["rec"]) and calls[0]["force"] is None
    calls[0]["rec"]("members", "t0", "t1", "ok", None, rows=5)    # recorder writes job_runs
    assert store.runs == [(("members", "t0", "t1", "ok", None), {"rows": 5})]
    out = jobs.weekend_heavy(Cfg(True), store, {"force": ["prices_full"]})
    assert out["rc"] == 0 and calls[1]["force"] == ["prices_full"]
    assert jobs.holiday_collect is jobs.premarket_collect


def test_job_registry_covers_planner_job_names():
    from src.conductor.schedule import plan_day
    names = set()
    for d in (date(2026, 9, 5), date(2026, 9, 6), date(2026, 9, 7), date(2026, 9, 8)):
        names |= {s.job for s in plan_day(d, {}, ["trades"], {"weekend": {"heavy_loaders": ["x"]}}).slots}
    assert names == {"weekend_heavy", "weekend_eval", "holiday_collect", "premarket_collect",
                     "trading_cycle", "risk_check", "post_close_snapshot"}
    assert names <= set(jobs.JOBS)
    assert all(callable(f) for f in jobs.JOBS.values())
