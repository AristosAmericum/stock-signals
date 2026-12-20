"""Conductor plan + research eval endpoints over tmp stores."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.storage.db import Store

CCFG = {"local_tz": "America/Los_Angeles", "weekend": {"heavy_loaders": ["prices_full"]},
        "fallback_duration_s": 600, "premarket_pad_min": 0, "premarket_safety_factor": 1.0}
RCFG = {"enabled": True, "interval_min": 15, "window_local": ["06:00", "20:00"],
        "budget": {"daily_usd": 5, "weekend_pool_usd": 15}, "level_caps": {}, "families": {}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    store = Store(tmp_path / "a.sqlite")
    t0 = datetime(2026, 9, 8, 10, 0, tzinfo=timezone.utc)
    store.record_job_run("trades", t0.isoformat(), (t0 + timedelta(seconds=90)).isoformat(), "ok", slot_day="2026-09-08")
    store.record_job_run("trading_cycle", t0.isoformat(), (t0 + timedelta(seconds=20)).isoformat(), "ok", slot_day="2026-09-08")
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.1)
    store.record_study_position(study_id=sid, family="policy_shock", level=3, ticker="X", instrument="equity",
                                direction="long", conviction=0.6, entry_date="2026-08-01", entry_price=100.0,
                                horizon_days=20, horizon_end="2026-08-21", invalidation="i")
    store.close_study_position(1, "2026-08-21", 110.0, "horizon")
    store.set_family_gate("macro_flow", False, 22, -0.02, 0.4, "auto")
    cfg = SimpleNamespace(section=lambda n: {"conductor": CCFG, "research": RCFG}.get(n, {}),
                          path=lambda p: tmp_path / p, execution={"kill_file": "KILL"},
                          dataset={"reference_db_path": str(tmp_path / "ref.sqlite")})
    from src.api import deps
    monkeypatch.setattr(deps, "get_store", lambda: store)
    monkeypatch.setattr(deps, "get_config", lambda: cfg)
    from src.api.routers import conductor as cr, events as er
    monkeypatch.setattr(cr, "get_store", lambda: store)
    monkeypatch.setattr(cr, "get_config", lambda: cfg)
    monkeypatch.setattr(cr, "due_jobs_for", lambda cfg, day: ["trades"])
    monkeypatch.setattr(er, "get_store", lambda: store)
    monkeypatch.setattr(er, "get_config", lambda: cfg)
    from src.api.app import app
    return TestClient(app), store, tmp_path


def test_conductor_plan(client):
    c, store, tmp = client
    r = c.get("/api/conductor/plan?date=2026-09-08")
    assert r.status_code == 200
    j = r.json()
    assert j["day"] == "2026-09-08" and j["kind"] == "trading" and j["t_minutes"] > 0
    jobs = [s["job"] for s in j["slots"]]
    assert {"premarket_collect", "trading_cycle", "study_cycle", "post_close_snapshot"} <= set(jobs)
    assert all("at" in s and "at_local" in s for s in j["slots"])
    pre = next(s for s in j["slots"] if s["job"] == "premarket_collect")
    assert pre["args"] == {"due": ["trades"]}
    ats = [datetime.fromisoformat(s["at"]) for s in j["slots"]]     # mixed ET/PT offsets: compare datetimes
    assert ats == sorted(ats)
    assert j["recent_jobs"][0]["job"] in ("trades", "trading_cycle") and j["recent_jobs"][0]["duration_s"] >= 20
    assert j["kill"] is False and j["durations"]["trades"] == [90.0]
    (tmp / "KILL").write_text("")
    assert c.get("/api/conductor/plan?date=2026-09-08").json()["kill"] is True
    assert c.get("/api/conductor/plan?date=2026-09-05").json()["kind"] == "weekend"


def test_research_eval(client):
    c, store, _ = client
    r = c.get("/api/research/eval")
    assert r.status_code == 200
    j = r.json()
    fam = {s["family"]: s for s in j["by_family"]}
    assert fam["policy_shock"]["n"] == 1 and abs(fam["policy_shock"]["mean_ret"] - 0.10) < 1e-9
    assert j["gates"]["macro_flow"]["live"] == 0 and j["closed"] == 1 and j["open"] == 0
    assert j["gate_min_n"] == 20
