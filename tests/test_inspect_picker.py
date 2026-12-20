"""Tests for the interactive fuzzy picker (`src/inspect/picker.py`).

No network, and crucially NO dependency on the real `fzf` binary — every code
path is exercised by monkeypatching `shutil.which`, the tty probes, `input`, and
`subprocess.run`. This keeps the suite hermetic on CI boxes that lack fzf.
"""
from __future__ import annotations

import subprocess

import pytest

from src.inspect import picker
from src.inspect.picker import PickerUnavailable, pick


def _force_tty(monkeypatch, *, interactive: bool) -> None:
    """Pin both std stream tty probes to the same interactivity."""
    monkeypatch.setattr(picker.sys.stdin, "isatty", lambda: interactive)
    monkeypatch.setattr(picker.sys.stdout, "isatty", lambda: interactive)


def _no_fzf(monkeypatch) -> None:
    monkeypatch.setattr(picker.shutil, "which", lambda _name: None)


def _have_fzf(monkeypatch) -> None:
    monkeypatch.setattr(picker.shutil, "which", lambda _name: "/usr/bin/fzf")


# --- trivial cases (no interaction at all) ---------------------------------

def test_empty_items_returns_none(monkeypatch):
    # Even with no tty + no fzf, empty must short-circuit (never raise).
    _force_tty(monkeypatch, interactive=False)
    _no_fzf(monkeypatch)
    assert pick([]) is None


def test_single_item_returns_payload_without_interaction(monkeypatch):
    # Force a hostile environment to prove no prompting happens.
    _force_tty(monkeypatch, interactive=False)
    _no_fzf(monkeypatch)

    def _boom(*_a, **_k):  # pragma: no cover - must not be called
        raise AssertionError("single item must not interact")

    monkeypatch.setattr("builtins.input", _boom)
    monkeypatch.setattr(picker.subprocess, "run", _boom)

    payload = object()
    assert pick([("only", payload)]) is payload


# --- non-interactive (no tty, no fzf) --------------------------------------

def test_not_a_tty_no_fzf_raises_with_candidates(monkeypatch):
    _force_tty(monkeypatch, interactive=False)
    _no_fzf(monkeypatch)
    items = [("Alpha", 1), ("Beta", 2), ("Gamma", 3)]
    with pytest.raises(PickerUnavailable) as excinfo:
        pick(items)
    assert excinfo.value.candidates == ["Alpha", "Beta", "Gamma"]


# --- interactive, no fzf -> numbered prompt --------------------------------

def test_interactive_no_fzf_valid_selection(monkeypatch):
    _force_tty(monkeypatch, interactive=True)
    _no_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b"), ("Gamma", "c")]
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: "2")
    assert pick(items) == "b"


def test_interactive_no_fzf_empty_input_returns_none(monkeypatch):
    _force_tty(monkeypatch, interactive=True)
    _no_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b")]
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: "")
    assert pick(items) is None


def test_interactive_no_fzf_out_of_range_returns_none(monkeypatch):
    _force_tty(monkeypatch, interactive=True)
    _no_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b")]
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: "99")
    assert pick(items) is None


def test_interactive_no_fzf_non_numeric_returns_none(monkeypatch):
    _force_tty(monkeypatch, interactive=True)
    _no_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b")]
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: "nope")
    assert pick(items) is None


def test_interactive_no_fzf_eof_returns_none(monkeypatch):
    # Ctrl-D / closed pipe mid-read -> graceful None, no traceback.
    _force_tty(monkeypatch, interactive=True)
    _no_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b")]

    def _eof(*_a, **_k):
        raise EOFError

    monkeypatch.setattr("builtins.input", _eof)
    assert pick(items) is None


# --- interactive WITH fzf -> shell out -------------------------------------

def test_interactive_with_fzf_returns_selected_payload(monkeypatch):
    _force_tty(monkeypatch, interactive=True)
    _have_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b"), ("Gamma", "c")]

    captured = {}

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["input"] = kwargs.get("input")
        # fzf echoes back the chosen (hidden-index-prefixed) line.
        return subprocess.CompletedProcess(cmd, 0, stdout="1\tBeta\n", stderr="")

    monkeypatch.setattr(picker.subprocess, "run", _fake_run)
    assert pick(items, prompt="pick> ") == "b"

    # The picker must feed "<i>\t<display>" lines and hide the index column.
    assert "0\tAlpha" in captured["input"]
    assert "1\tBeta" in captured["input"]
    cmd = captured["cmd"]
    assert cmd[0] == "fzf"
    assert "--prompt" in cmd
    assert "pick> " in cmd
    assert "--with-nth=2.." in cmd
    assert "--delimiter=\t" in cmd


def test_interactive_with_fzf_nonzero_exit_returns_none(monkeypatch):
    # Esc / no match -> fzf exits non-zero -> cancellation.
    _force_tty(monkeypatch, interactive=True)
    _have_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b")]

    def _fake_run(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    monkeypatch.setattr(picker.subprocess, "run", _fake_run)
    assert pick(items) is None


def test_interactive_with_fzf_empty_stdout_returns_none(monkeypatch):
    _force_tty(monkeypatch, interactive=True)
    _have_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b")]

    def _fake_run(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="\n", stderr="")

    monkeypatch.setattr(picker.subprocess, "run", _fake_run)
    assert pick(items) is None


def test_interactive_with_fzf_garbled_stdout_returns_none(monkeypatch):
    # Defensive: if the leading index isn't parseable, treat as cancel.
    _force_tty(monkeypatch, interactive=True)
    _have_fzf(monkeypatch)
    items = [("Alpha", "a"), ("Beta", "b")]

    def _fake_run(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="not-an-index\tAlpha\n", stderr="")

    monkeypatch.setattr(picker.subprocess, "run", _fake_run)
    assert pick(items) is None


def test_picker_unavailable_message_and_payload():
    exc = PickerUnavailable(["x", "y"])
    assert exc.candidates == ["x", "y"]
    assert "no interactive terminal" in str(exc)
