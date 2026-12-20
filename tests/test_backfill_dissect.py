"""scripts/backfill_dissect.py — reconstructing the day-1 dissection rows.

The backfill runs against a LIVE audit db on the mini, so the property that
matters is idempotency: re-running it must add nothing. These tests seed a
Store the way a pre-instrumentation cycle left it (run + scores + price
snapshots + an account snapshot) and pin the skip reasons to `explain_skips`
itself, so the audit trail can never claim a reason the buy logic did not use.
"""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from src.storage.db import Store
from src.strategy.decide import explain_skips

ROOT = Path(__file__).resolve().parents[1]
SINCE = "2020-01-01"          # the seeded run is "now", so accept everything
STRATEGY = {"buy_threshold": 0.3, "top_n": 10}


def _load_script():
    """scripts/ is not a package — load the module by path."""
    spec = importlib.util.spec_from_file_location(
        "backfill_dissect", ROOT / "scripts/backfill_dissect.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def seeded(tmp_path):
    """A run as a pre-instrumentation cycle left it: 50 scores, that day's
    price snapshots, an account snapshot taken before the run, one buy order,
    and NO skips rows."""
    store = Store(tmp_path / "agent.sqlite")
    positions = {"T03": {"quantity": 2.0, "price": 30.0,
                         "average_buy_price": 25.0, "equity": 60.0}}
    store.snapshot_account(None, "cycle", {"portfolio_value": 500.0,
                                           "buying_power": 100.0},
                           positions, dry_run=False)
    run_id = store.start_run(dry_run=False)
    day = store.get_run(run_id)["started_at"][:10]

    prices = {}
    for i in range(50):
        tkr = f"T{i:02d}"
        composite = 0.9 - i * 0.02          # T00 .. T29 above 0.3, then below
        store.record_score(run_id, tkr, composite, {"congress": composite})
        prices[tkr] = 10.0 + i
    prices.pop("T05")                        # a top-N candidate with no price
    store.snapshot_prices(prices, day=day)
    # T00 was bought this cycle -> not a skip.
    store.record_order(run_id, "T00", "buy", 1.0, 10.0, 10.0, "market",
                       "submitted", dry_run=False, rh_order_id="rh-1")
    store.finish_run(run_id, "executed", {"executed": 1})
    return store, run_id, day, positions, prices


def _expected(store, run_id, positions, prices):
    rows = store.list_scores(run_id, limit=50)
    scores = pd.DataFrame({"composite": [r["composite"] for r in rows]},
                          index=[r["ticker"] for r in rows])
    return explain_skips(scores, positions, prices, STRATEGY, {"T00"})


def test_backfill_skips_is_idempotent_and_matches_explain_skips(seeded):
    mod = _load_script()
    store, run_id, _day, positions, prices = seeded

    first = mod.backfill_skips(store, STRATEGY, SINCE)
    assert first["runs"] == 1 and first["rows"] > 0

    got = store.list_skips(run_id=run_id)
    assert len(got) == first["rows"]
    assert all(r["backfilled"] == 1 for r in got)

    want = _expected(store, run_id, positions, prices)
    assert [(r["ticker"], r["reason"], r["rank"]) for r in got] \
        == [(w["ticker"], w["reason"], w["rank"]) for w in want]
    assert {r["reason"] for r in got} >= {"already_held", "below_threshold",
                                          "no_price", "not_top_n"}

    # Second run: the run now HAS skips, so it is off the work list entirely.
    second = mod.backfill_skips(store, STRATEGY, SINCE)
    assert second == {"runs": 0, "rows": 0}
    assert len(store.list_skips(run_id=run_id)) == len(got)


def test_backfill_snapshot_only_when_table_empty(tmp_path):
    mod = _load_script()
    store = Store(tmp_path / "agent.sqlite")

    class Broker:
        def account_summary(self):
            return {"portfolio_value": 42.0, "buying_power": 7.0}

        def positions(self):
            return {"AAA": {"quantity": 1.0, "price": 5.0,
                            "average_buy_price": 4.0, "equity": 5.0}}

    assert mod.backfill_snapshot(store, Broker(), dry_run=False) == 1
    assert mod.backfill_snapshot(store, Broker(), dry_run=False) == 0
    snap = store.latest_account_snapshot()
    assert snap["kind"] == "backfill" and snap["n_positions"] == 1


def test_main_no_broker_never_touches_the_broker(seeded, monkeypatch, capsys):
    """--no-broker must complete the skips step without a broker at all."""
    mod = _load_script()
    store, run_id, _day, _positions, _prices = seeded

    class Cfg:
        dry_run = False
        strategy = STRATEGY
        storage = {"db_path": str(store.db_path)}
        execution: dict = {}
        secrets = None

        def path(self, p):
            return Path(p)

    monkeypatch.setattr(mod, "load_config", lambda: Cfg())
    monkeypatch.setattr(mod, "RobinhoodBroker",
                        lambda *a, **k: pytest.fail("broker built with --no-broker"))
    assert mod.main(["--no-broker", "--since", SINCE]) == 0
    out = capsys.readouterr().out
    assert "skips" in out
    assert store.list_skips(run_id=run_id)
    # No broker => no fill sync and no backfill snapshot row.
    assert store.latest_account_snapshot()["kind"] == "cycle"


def test_mini_has_db_pull():
    mini = (ROOT / "scripts/mini").read_text()
    assert "  db-pull)" in mini and "cmd_db_pull" in mini
    assert ".backup" in mini and "data/agent.mini.sqlite" in mini
    assert "AGENT_DB_PATH" in mini
    assert "scripts/mini db-pull" in mini            # documented in the usage block


def test_mini_db_pull_is_in_the_usage_block():
    """usage() prints the header comment lines — the new line must be inside it."""
    lines = (ROOT / "scripts/mini").read_text().splitlines()
    header = "\n".join(lines[1:17])                  # sed -n '2,17p'
    assert "db-pull" in header


def test_agent_mini_db_is_gitignored():
    assert "data/agent.mini.sqlite" in (ROOT / ".gitignore").read_text()
