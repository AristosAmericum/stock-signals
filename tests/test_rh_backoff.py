"""RATE_LIMITED backoff in RobinhoodBroker._call (offline)."""
from __future__ import annotations

import pytest

from src.config import Secrets
from src.execution.robinhood import RobinhoodBroker


def _broker(monkeypatch):
    b = RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)
    monkeypatch.setattr("src.execution.robinhood.time.sleep", lambda s: None)
    return b


def test_rate_limited_retries_then_succeeds(monkeypatch):
    b = _broker(monkeypatch)
    calls = {"n": 0}

    def flaky(name, args):
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("MCP tool error: error: RATE_LIMITED: too many requests")
        return {"ok": True}

    monkeypatch.setattr(b.conn, "call", flaky)
    assert b._call("get_equity_quotes", {}) == {"ok": True}
    assert calls["n"] == 3


def test_rate_limited_gives_up_after_budget(monkeypatch):
    b = _broker(monkeypatch)

    def always(name, args):
        raise RuntimeError("MCP tool error: error: RATE_LIMITED: too many requests")

    monkeypatch.setattr(b.conn, "call", always)
    with pytest.raises(RuntimeError, match="RATE_LIMITED"):
        b._call("get_equity_quotes", {})


def test_rate_limited_never_retries_order_placement(monkeypatch):
    b = _broker(monkeypatch)
    calls = {"n": 0}

    def once(name, args):
        calls["n"] += 1
        raise RuntimeError("MCP tool error: error: RATE_LIMITED: too many requests")

    monkeypatch.setattr(b.conn, "call", once)
    with pytest.raises(RuntimeError):
        b._call("place_equity_order", {})
    assert calls["n"] == 1
