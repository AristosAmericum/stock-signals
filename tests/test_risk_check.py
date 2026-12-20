from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from src.agent.market_calendar import is_market_hours
from src.agent.risk_check import risk_cycle
from src.storage.db import Store

ET = ZoneInfo("America/New_York")


def test_market_hours_boundaries():
    assert is_market_hours(datetime(2026, 7, 8, 10, 0, tzinfo=ET))          # Wed mid-day
    assert not is_market_hours(datetime(2026, 7, 8, 9, 29, tzinfo=ET))      # pre-open
    assert is_market_hours(datetime(2026, 7, 8, 9, 30, tzinfo=ET))          # open
    assert not is_market_hours(datetime(2026, 7, 8, 16, 0, tzinfo=ET))      # close
    assert not is_market_hours(datetime(2026, 7, 11, 12, 0, tzinfo=ET))     # Saturday


class FakeBroker:
    """Dry-run-shaped broker: records sells, never touches network."""
    def __init__(self):
        self.sells = []

    def place_sell(self, ticker, quantity):
        self.sells.append((ticker, quantity))
        return {"status": "dry_run", "id": None}

    def place_buy(self, ticker, usd):
        raise AssertionError("risk check must never buy")


class Cfg:
    """Minimal cfg stand-in matching the attributes risk_cycle reads."""
    dry_run = True
    strategy = {"exit_threshold": -0.1,
                "exits": {"stop_loss_pct": 0.15, "trailing_stop_pct": 0.10,
                          "trailing_arm_gain_pct": 0.10,
                          "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5}],
                          "max_holding_days": 45, "signal_loss_runs": 10}}
    risk = {}
    execution = {"order_type": "market"}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "risk.sqlite")


def _seed_agent_buy(store, ticker):
    rid = store.start_run(dry_run=True)
    store.record_order(rid, ticker, "buy", 0, 100.0, 50.0, "market",
                       "submitted", True)
    return rid


def test_stop_loss_fires_only_for_agent_opened(store):
    _seed_agent_buy(store, "AAA")
    positions = {
        "AAA": {"quantity": 5.0, "price": 80.0, "average_buy_price": 100.0, "equity": 400.0},
        "MAN": {"quantity": 5.0, "price": 10.0, "average_buy_price": 100.0, "equity": 50.0},
    }
    broker = FakeBroker()
    rid = store.start_run(dry_run=True)
    acct = {"portfolio_value": 1000.0, "buying_power": 100.0}
    summary = risk_cycle(Cfg(), store, rid, broker, acct, positions,
                         {"AAA": 80.0, "MAN": 10.0})
    assert broker.sells == [("AAA", 5.0)]        # MAN (manual) untouched
    assert summary["executed"] == 1
    assert store.get_position_states() == {}      # full exit dropped state


def test_hwm_persists_and_trailing_fires_next_cycle(store):
    _seed_agent_buy(store, "AAA")
    pos = {"AAA": {"quantity": 5.0, "price": 130.0,
                   "average_buy_price": 100.0, "equity": 650.0}}
    broker = FakeBroker()
    acct = {"portfolio_value": 1000.0, "buying_power": 100.0}
    rid = store.start_run(dry_run=True)
    risk_cycle(Cfg(), store, rid, broker, acct, pos, {"AAA": 130.0})
    # 130 > tier-1 gain -> half sold; HWM recorded at 130
    assert store.get_position_states()["AAA"]["high_water_mark"] == 130.0
    assert store.get_position_states()["AAA"]["tp_tiers_fired"] == 1
    # next cycle: price 116 <= 130*(1-0.10) -> trailing stop full exit
    pos["AAA"]["quantity"] = 2.5
    rid2 = store.start_run(dry_run=True)
    risk_cycle(Cfg(), store, rid2, broker, acct, pos, {"AAA": 116.0})
    assert ("AAA", 2.5) in broker.sells


def test_intraday_exit_checks_are_recorded_for_holds_and_sells(store):
    """Every manageable position the risk check looked at leaves an audit row
    (intraday=1), including the ones it decided to HOLD."""
    _seed_agent_buy(store, "AAA")
    _seed_agent_buy(store, "HLD")
    positions = {
        "AAA": {"quantity": 5.0, "price": 80.0, "average_buy_price": 100.0, "equity": 400.0},
        "HLD": {"quantity": 4.0, "price": 105.0, "average_buy_price": 100.0, "equity": 420.0},
        "MAN": {"quantity": 5.0, "price": 10.0, "average_buy_price": 100.0, "equity": 50.0},
    }
    rid = store.start_run(dry_run=True)
    risk_cycle(Cfg(), store, rid, FakeBroker(),
               {"portfolio_value": 1000.0, "buying_power": 100.0}, positions,
               {"AAA": 80.0, "HLD": 105.0, "MAN": 10.0})

    rows = {r["ticker"]: r for r in store.list_exit_checks()}
    assert set(rows) == {"AAA", "HLD"}            # MAN is manual -> invisible
    assert all(r["intraday"] == 1 and r["run_id"] == rid for r in rows.values())
    assert rows["AAA"]["rule_fired"] == "stop_loss"
    assert rows["HLD"]["rule_fired"] is None      # held
    assert rows["HLD"]["composite"] is None       # no scores intraday
    assert rows["HLD"]["dist_stop_pct"] < 0 and rows["HLD"]["dist_tp_pct"] > 0


def test_exit_check_write_failure_does_not_change_the_risk_cycle(store, tmp_path):
    class BrokenStore(type(store)):
        def record_exit_checks(self, *a, **kw):
            raise RuntimeError("disk on fire")

    broken = BrokenStore(tmp_path / "broken.sqlite")
    _seed_agent_buy(broken, "AAA")
    positions = {"AAA": {"quantity": 5.0, "price": 80.0,
                         "average_buy_price": 100.0, "equity": 400.0}}
    broker = FakeBroker()
    rid = broken.start_run(dry_run=True)
    summary = risk_cycle(Cfg(), broken, rid, broker,
                         {"portfolio_value": 1000.0, "buying_power": 100.0},
                         positions, {"AAA": 80.0})
    assert broker.sells == [("AAA", 5.0)] and summary["executed"] == 1
