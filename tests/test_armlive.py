"""ARM-LIVE persistence — the arm flag survives server restarts.

Policy (user decision 2026-09-06): the live gate is not the safety model — the
account size + config risk caps + KILL file are. So when the process is live
(DRY_RUN=false) it is ARMED by default, and an operator's pause (arm off) is
persisted to a file and honored on the next boot. Dry-run never touches the
file. Network-free: routers are exercised through TestClient with get_config
stubbed.
"""
from types import SimpleNamespace

import pytest


@pytest.fixture
def arm_file(tmp_path, monkeypatch):
    p = tmp_path / "arm_live"
    monkeypatch.setenv("ARM_LIVE_FILE", str(p))
    return p


def _fresh_state():
    from src.api.state import AppState
    return AppState()


def test_armed_by_default_when_no_file(arm_file):
    assert not arm_file.exists()
    assert _fresh_state().armed is True


def test_pause_persists_across_restart(arm_file):
    s = _fresh_state()
    s.set_armed(False)
    assert arm_file.read_text().strip() == "off"
    assert _fresh_state().armed is False


def test_rearm_persists_across_restart(arm_file):
    s = _fresh_state()
    s.set_armed(False)
    s.set_armed(True)
    assert _fresh_state().armed is True


def _client(monkeypatch, dry_run: bool):
    from fastapi.testclient import TestClient

    from src.api import state as state_mod
    from src.api.app import app
    from src.api.routers import armlive as armmod

    fresh = state_mod.AppState()
    monkeypatch.setattr(armmod, "STATE", fresh)
    monkeypatch.setattr(armmod, "get_config", lambda: SimpleNamespace(dry_run=dry_run))
    return TestClient(app), fresh


def test_endpoint_live_reports_armed_by_default(arm_file, monkeypatch):
    c, _ = _client(monkeypatch, dry_run=False)
    body = c.get("/api/arm-live").json()
    assert body == {"dry_run": False, "armed": True, "can_arm": True}


def test_endpoint_live_pause_writes_file(arm_file, monkeypatch):
    c, _ = _client(monkeypatch, dry_run=False)
    body = c.post("/api/arm-live", json={"armed": False}).json()
    assert body["armed"] is False
    assert arm_file.read_text().strip() == "off"
    assert _fresh_state().armed is False


def test_endpoint_dry_run_never_touches_file(arm_file, monkeypatch):
    c, _ = _client(monkeypatch, dry_run=True)
    body = c.post("/api/arm-live", json={"armed": False}).json()
    assert body == {"dry_run": True, "armed": False, "can_arm": False}
    assert not arm_file.exists()
    # a later live boot is still armed — dry-run left no "off" behind
    assert _fresh_state().armed is True
