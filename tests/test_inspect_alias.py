"""Tests for the configurable inspect-CLI shell alias (no network).

Covers the fallback-to-default behavior, line/name rendering, rc-file
detection per shell, and idempotent install.
"""
from __future__ import annotations

from pathlib import Path

from src.inspect import alias as A


class _StubCfg:
    """Minimal stand-in for src.config.Config exposing an `inspect` dict."""

    def __init__(self, inspect: dict):
        self.inspect = inspect


def test_alias_name_falls_back_when_cfg_none(monkeypatch):
    # If load_config raises, we must still get the default.
    monkeypatch.setattr(A, "load_config", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert A.alias_name(None) == A.DEFAULT_ALIAS == "chk"


def test_alias_name_falls_back_when_key_missing():
    assert A.alias_name(_StubCfg({})) == "chk"
    # A non-dict / weird inspect value also falls back, never crashes.
    assert A.alias_name(_StubCfg(None)) == "chk"


def test_alias_name_custom_value():
    assert A.alias_name(_StubCfg({"alias": "peek"})) == "peek"


def test_alias_line_default(monkeypatch):
    # Force alias_name's no-cfg path to the default for a deterministic line.
    monkeypatch.setattr(A, "load_config", lambda: _StubCfg({}))
    # The alias points at the scripts/chk wrapper (absolute path) so it works from
    # any directory; assert the shape rather than a hard-coded path.
    assert A.alias_line(None) == f"alias chk='{A.CANONICAL_CMD}'"
    assert A.CANONICAL_CMD.endswith("/scripts/chk")


def test_alias_line_explicit_name():
    assert A.alias_line("peek") == f"alias peek='{A.CANONICAL_CMD}'"


def test_detect_rc_zsh():
    assert A.detect_rc("/bin/zsh") == Path.home() / ".zshrc"


def test_detect_rc_bash():
    assert A.detect_rc("/usr/bin/bash") == Path.home() / ".bashrc"


def test_detect_rc_other_shell():
    assert A.detect_rc("/bin/sh") == Path.home() / ".profile"


def test_install_writes_line_and_is_idempotent(tmp_path):
    rc = tmp_path / ".somerc"
    line = A.alias_line("peek")

    path1, added1 = A.install("peek", rc_path=rc)
    assert path1 == rc
    assert added1 is True
    assert rc.exists()
    assert line in rc.read_text()

    # Second install is a no-op and must not duplicate the line.
    path2, added2 = A.install("peek", rc_path=rc)
    assert path2 == rc
    assert added2 is False
    assert rc.read_text().count(line) == 1


def test_install_creates_missing_rc(tmp_path):
    rc = tmp_path / "nested" / ".profile"
    path, added = A.install("chk", rc_path=rc)
    assert added is True
    assert rc.exists()
    assert A.alias_line("chk") in rc.read_text()
