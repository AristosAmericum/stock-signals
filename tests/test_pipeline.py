"""End-to-end cycle test using the REAL dry-run broker (no network, no creds).

Exercises score -> decide -> guardrails -> execute -> persist via execute_cycle,
the same code path run() uses in production dry-run.
"""
import os
import sqlite3
from datetime import datetime

import pandas as pd

from src.agent.run import execute_cycle
from src.config import Secrets, load_config
from src.execution.robinhood import RobinhoodBroker
from src.storage.db import Store


def canon(rows):
    return pd.DataFrame(rows, columns=["ticker", "date", "value"])


def test_dry_run_cycle_buys_and_sells(tmp_path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)  # fall back to config.yaml (true)
    cfg = load_config()
    assert cfg.dry_run is True
    # Exercise the cycle MECHANICS with a known-weighted signal, independent of
    # the shipped live weights (congress is held at 0 for the paper-first go-live).
    cfg.raw["scoring"]["weights"]["congress"] = 1.0
    # Single-signal fixture: the shipped min_signals=2 cross-confirmation floor
    # would zero it (that behavior is covered in test_scoring).
    cfg.raw["scoring"]["min_signals"] = 1

    store = Store(tmp_path / "t.sqlite")
    run_id = store.start_run(cfg.dry_run)
    # The exit engine only sells AGENT-OPENED positions; seed a prior dry-run
    # buy for OLD so it is manageable and its bearish composite exit can fire.
    store.record_order(run_id, "OLD", "buy", 0, 10.0, 20.0, "market",
                       "submitted", True)
    broker = RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)

    today = datetime.now().strftime("%Y-%m-%d")
    frames = {
        "congress": canon([("AAPL", today, 90000), ("OLD", today, -90000)]),
    }
    acct = {"portfolio_value": 1000.0, "buying_power": 1000.0}
    positions = {"OLD": {"quantity": 2.0, "price": 10.0,
                         "average_buy_price": 10.0, "equity": 20.0}}
    prices = {"AAPL": 50.0, "OLD": 10.0}

    summary = execute_cycle(cfg, store, run_id, broker, acct, positions,
                            frames, lambda syms: prices)
    store.finish_run(run_id, "ok", summary)

    # AAPL bullish -> buy; OLD bearish + held -> sell
    assert summary["executed"] == 2
    assert summary["errors"] == 0
    assert summary["spend"] > 0

    con = sqlite3.connect(store.db_path)
    con.row_factory = sqlite3.Row
    orders = con.execute("SELECT ticker, side, status, dry_run FROM orders").fetchall()
    by = {(o["ticker"], o["side"]): o for o in orders}
    assert by[("AAPL", "buy")]["status"] == "submitted"
    assert by[("AAPL", "buy")]["dry_run"] == 1
    assert by[("OLD", "sell")]["status"] == "submitted"

    n_scores = con.execute("SELECT COUNT(*) FROM scores").fetchone()[0]
    assert n_scores >= 2
    con.close()


def test_span_to_start_translates_to_rfc3339():
    from datetime import datetime, timezone

    from src.execution.robinhood import _span_to_start

    yr = datetime.now(timezone.utc).year
    assert _span_to_start("5y").startswith(f"{yr - 5}-")
    assert _span_to_start("5year").startswith(f"{yr - 5}-")
    assert _span_to_start("1year").startswith(f"{yr - 1}-")
    assert _span_to_start("garbage").startswith(f"{yr - 5}-")  # safe default
    for s in ("5y", "3month", "90d", "2w"):
        assert _span_to_start(s).endswith("Z")


def test_historicals_batch_parses_per_symbol_envelope(monkeypatch):
    """One call -> {SYMBOL: bars}; sends start_time (not span), uppercases syms."""
    broker = RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)
    broker._connected = True  # skip login/network
    captured = {}

    def fake_call(name, args=None):
        captured["name"], captured["args"] = name, args
        return {"results": [
            {"symbol": "AAPL", "interval": "day", "bars": [
                {"begins_at": "2026-01-02T00:00:00Z", "open_price": "1",
                 "high_price": "2", "low_price": "0.5", "close_price": "1.5",
                 "volume": "100"}]},
            {"symbol": "MSFT", "bars": [
                {"begins_at": "2026-01-02T00:00:00Z", "close_price": "9"}]},
        ]}

    monkeypatch.setattr(broker, "_call", fake_call)
    out = broker.historicals_batch(["aapl", "msft", ""], span="5y")

    assert set(out) == {"AAPL", "MSFT"}
    assert len(out["AAPL"]) == 1 and out["AAPL"][0]["close_price"] == "1.5"
    assert captured["name"] == "get_equity_historicals"
    assert captured["args"]["symbols"] == ["AAPL", "MSFT"]  # uppercased, blank dropped
    assert "start_time" in captured["args"] and "span" not in captured["args"]


def test_historicals_batch_caps_at_ten_symbols(monkeypatch):
    broker = RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)
    broker._connected = True
    seen = {}
    monkeypatch.setattr(broker, "_call",
                        lambda n, a=None: seen.update(a or {}) or {"results": []})
    broker.historicals_batch([f"T{i}" for i in range(25)])
    assert len(seen["symbols"]) == 10


def _cycle_cfg(monkeypatch):
    """The same known-weight dry-run cfg the end-to-end test uses."""
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    assert cfg.dry_run is True
    cfg.raw["scoring"]["weights"]["congress"] = 1.0
    cfg.raw["scoring"]["min_signals"] = 1
    return cfg


def _cycle_inputs():
    today = datetime.now().strftime("%Y-%m-%d")
    frames = {"congress": canon([("AAPL", today, 90000), ("OLD", today, -90000)])}
    acct = {"portfolio_value": 1000.0, "buying_power": 1000.0}
    positions = {"OLD": {"quantity": 2.0, "price": 10.0,
                         "average_buy_price": 10.0, "equity": 20.0},
                 "MANUAL": {"quantity": 1.0, "price": 5.0,
                            "average_buy_price": 5.0, "equity": 5.0}}
    prices = {"AAPL": 50.0, "OLD": 10.0, "MANUAL": 5.0}
    return frames, acct, positions, prices


def test_cycle_records_exit_checks_and_skips(tmp_path, monkeypatch):
    """The dissection hooks run inside execute_cycle: one exit_checks row per
    MANAGEABLE position (holds included) and one skips row per scored name the
    cycle did not buy."""
    cfg = _cycle_cfg(monkeypatch)
    store = Store(tmp_path / "t.sqlite")
    run_id = store.start_run(cfg.dry_run)
    store.record_order(run_id, "OLD", "buy", 0, 10.0, 20.0, "market",
                       "submitted", True)          # OLD is agent-opened
    broker = RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)
    frames, acct, positions, prices = _cycle_inputs()

    execute_cycle(cfg, store, run_id, broker, acct, positions, frames,
                  lambda syms: prices)

    checks = store.list_exit_checks()
    assert [c["ticker"] for c in checks] == ["OLD"]   # MANUAL is not manageable
    assert checks[0]["intraday"] == 0
    assert checks[0]["run_id"] == run_id
    assert checks[0]["rule_fired"] == "composite_exit"   # the sell it proposed
    assert checks[0]["price"] == 10.0

    skips = store.list_skips(run_id)
    by = {s["ticker"]: s for s in skips}
    assert "AAPL" not in by                       # AAPL was bought, not skipped
    assert by["OLD"]["reason"] == "already_held"
    assert by["OLD"]["rank"] >= 1 and by["OLD"]["backfilled"] == 0


def test_snapshot_account_persists_the_broker_view(tmp_path):
    store = Store(tmp_path / "t.sqlite")
    run_id = store.start_run(True)
    _, acct, positions, _ = _cycle_inputs()
    store.snapshot_account(run_id, "cycle", acct, positions, True)

    snap = store.latest_account_snapshot()
    assert snap["kind"] == "cycle" and snap["run_id"] == run_id
    assert snap["portfolio_value"] == 1000.0 and snap["n_positions"] == 2
    assert snap["positions"]["OLD"]["quantity"] == 2.0


def test_failing_audit_hook_cannot_change_the_cycle(tmp_path, monkeypatch):
    """A broken side-channel write is invisible to trading: same orders, same
    summary, no exception."""
    class BrokenStore(Store):
        def record_skips(self, *a, **kw):
            raise RuntimeError("disk on fire")

        def record_exit_checks(self, *a, **kw):
            raise RuntimeError("disk on fire")

    cfg = _cycle_cfg(monkeypatch)
    frames, acct, positions, prices = _cycle_inputs()
    broker = RobinhoodBroker(Secrets("", "", "", ""), dry_run=True)

    def _run(store):
        rid = store.start_run(cfg.dry_run)
        store.record_order(rid, "OLD", "buy", 0, 10.0, 20.0, "market",
                           "submitted", True)
        summary = execute_cycle(cfg, store, rid, broker, acct, positions,
                                frames, lambda syms: prices)
        orders = [(o["ticker"], o["side"], o["status"])
                  for o in store.list_orders()]
        return summary, sorted(orders)

    good, good_orders = _run(Store(tmp_path / "good.sqlite"))
    broken, broken_orders = _run(BrokenStore(tmp_path / "broken.sqlite"))
    assert broken == good
    assert broken_orders == good_orders
    assert broken["executed"] == 2 and broken["errors"] == 0
