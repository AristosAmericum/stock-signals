"""Tests for the out-of-band RH token refresh (src/execution/rh_token.py) and
the expiry-restoring token storage (src/execution/mcp_client.py).

All offline: the token endpoint is monkeypatched; token dirs are tmp_path."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from src.execution import rh_token
from src.execution.mcp_client import (FileTokenStorage, atomic_write_json,
                                      resolve_token_dir)
from src.execution.rh_token import RhAuthDead, ensure_fresh, token_status


def _seed(d: Path, *, remaining: float = 3 * 86400, refresh: str = "rt-old",
          client_id: str = "cid-1") -> None:
    d.mkdir(parents=True, exist_ok=True)
    (d / "client.json").write_text(json.dumps({"client_id": client_id}))
    (d / "tokens.json").write_text(json.dumps({
        "access_token": "at-old", "refresh_token": refresh,
        "expires_in": 262784, "scope": "internal", "token_type": "Bearer",
        "issued_at": time.time() - (262784 - remaining),
    }))


class _Resp:
    def __init__(self, status_code: int, body):
        self.status_code = status_code
        self._body = body
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        if isinstance(self._body, str):
            raise ValueError("not json")
        return self._body


def test_fresh_tokens_do_not_refresh(tmp_path, monkeypatch):
    _seed(tmp_path, remaining=3 * 86400)
    monkeypatch.setattr(rh_token, "_refresh_request",
                        lambda *a: pytest.fail("refresh must not be called"))
    assert ensure_fresh(tmp_path, margin_s=86400) == "ok"


def test_near_expiry_refreshes_and_rotates(tmp_path, monkeypatch):
    _seed(tmp_path, remaining=3600)
    calls = []

    def fake(url, refresh_token, client_id):
        calls.append((url, refresh_token, client_id))
        return _Resp(200, {"access_token": "at-new", "refresh_token": "rt-new",
                           "expires_in": 259200, "token_type": "Bearer",
                           "scope": "internal",
                           "backup_code": "SHOULD-NEVER-PERSIST",
                           "user_uuid": "u-1"})

    monkeypatch.setattr(rh_token, "_refresh_request", fake)
    assert ensure_fresh(tmp_path, margin_s=86400) == "refreshed"
    assert calls == [(rh_token.DEFAULT_TOKEN_URL, "rt-old", "cid-1")]
    saved = json.loads((tmp_path / "tokens.json").read_text())
    assert saved["access_token"] == "at-new"
    assert saved["refresh_token"] == "rt-new"
    assert "backup_code" not in saved and "user_uuid" not in saved
    assert saved["issued_at"] == pytest.approx(time.time(), abs=5)
    assert (tmp_path / "tokens.json").stat().st_mode & 0o777 == 0o600


def test_missing_cache(tmp_path):
    assert ensure_fresh(tmp_path) == "missing"


def test_unknown_issue_time_forces_refresh(tmp_path, monkeypatch):
    _seed(tmp_path)
    d = json.loads((tmp_path / "tokens.json").read_text())
    del d["issued_at"]  # legacy tokens.json written before this feature
    (tmp_path / "tokens.json").write_text(json.dumps(d))
    monkeypatch.setattr(rh_token, "_refresh_request",
                        lambda *a: _Resp(200, {"access_token": "at-new",
                                               "refresh_token": "rt-new",
                                               "expires_in": 259200}))
    assert ensure_fresh(tmp_path, margin_s=86400) == "refreshed"


def test_invalid_grant_is_dead_end(tmp_path, monkeypatch):
    _seed(tmp_path, remaining=60)
    monkeypatch.setattr(rh_token, "_refresh_request",
                        lambda *a: _Resp(400, '{"error": "invalid_grant"}'))
    alerts = []
    monkeypatch.setattr("src.ops.notify.alert",
                        lambda subject, body="": alerts.append(subject))
    with pytest.raises(RhAuthDead):
        ensure_fresh(tmp_path, margin_s=86400)
    assert alerts  # operator was told
    # old tokens untouched (nothing better to write)
    assert json.loads((tmp_path / "tokens.json").read_text())["refresh_token"] == "rt-old"


def test_transport_errors_keep_old_tokens(tmp_path, monkeypatch):
    _seed(tmp_path, remaining=60)
    monkeypatch.setattr(rh_token, "_RETRY_DELAYS", ())

    def boom(*a):
        raise OSError("network down")

    monkeypatch.setattr(rh_token, "_refresh_request", boom)
    assert ensure_fresh(tmp_path, margin_s=86400) == "error"
    assert json.loads((tmp_path / "tokens.json").read_text())["access_token"] == "at-old"


def test_missing_rotated_token_keeps_old_refresh(tmp_path, monkeypatch):
    _seed(tmp_path, remaining=60)
    monkeypatch.setattr(rh_token, "_refresh_request",
                        lambda *a: _Resp(200, {"access_token": "at-new",
                                               "expires_in": 259200}))
    assert ensure_fresh(tmp_path, margin_s=86400) == "refreshed"
    assert json.loads((tmp_path / "tokens.json").read_text())["refresh_token"] == "rt-old"


def test_token_status_math(tmp_path):
    _seed(tmp_path, remaining=7200)
    st = token_status(tmp_path)
    assert st["tokens_present"] and st["has_refresh_token"] and st["client_registered"]
    assert 7000 < st["remaining_s"] <= 7200


# ---------------------------------------------------------------- storage side
def test_storage_set_tokens_writes_issued_at(tmp_path):
    from mcp.shared.auth import OAuthToken
    store = FileTokenStorage(tmp_path)
    asyncio.run(store.set_tokens(OAuthToken(
        access_token="at", token_type="Bearer", expires_in=1000,
        refresh_token="rt")))
    saved = json.loads((tmp_path / "tokens.json").read_text())
    assert saved["issued_at"] == pytest.approx(time.time(), abs=5)


def test_storage_get_tokens_restores_remaining_expiry(tmp_path):
    _seed(tmp_path, remaining=10_000)
    store = FileTokenStorage(tmp_path)
    tok = asyncio.run(store.get_tokens())
    # remaining minus the 300s skew margin, within test slack
    assert 9_500 < tok.expires_in <= 9_700


def test_storage_get_tokens_expired_clamps_to_zero(tmp_path):
    _seed(tmp_path, remaining=-45 * 86400)  # the real incident: 45 days dead
    store = FileTokenStorage(tmp_path)
    tok = asyncio.run(store.get_tokens())
    assert tok.expires_in == 0  # provider will see it as expired -> refresh


def test_atomic_write_replaces_not_truncates(tmp_path):
    p = tmp_path / "tokens.json"
    atomic_write_json(p, {"a": 1})
    atomic_write_json(p, {"a": 2})
    assert json.loads(p.read_text()) == {"a": 2}
    assert not list(tmp_path.glob(".tokens.json.*"))  # no temp litter


# ------------------------------------------------------------- dir resolution
def test_resolve_token_dir_config_override_wins(tmp_path, monkeypatch):
    monkeypatch.delenv("RH_TOKEN_DIR", raising=False)
    p = resolve_token_dir({"token_dir": str(tmp_path / "custom")}, root=tmp_path)
    assert p == tmp_path / "custom"


def test_resolve_token_dir_legacy_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("RH_TOKEN_DIR", raising=False)
    fake_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(fake_home))
    legacy = tmp_path / "repo" / "data" / ".rh_mcp"
    legacy.mkdir(parents=True)
    (legacy / "tokens.json").write_text("{}")
    assert resolve_token_dir({}, root=tmp_path / "repo") == legacy
    # once the canonical dir has tokens, it wins
    canon = fake_home / ".config" / "stockmarket" / "rh_mcp"
    canon.mkdir(parents=True)
    (canon / "tokens.json").write_text("{}")
    assert resolve_token_dir({}, root=tmp_path / "repo") == canon
