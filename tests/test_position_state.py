import pytest

from src.storage.db import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite")


def test_position_state_roundtrip(store):
    store.upsert_position_state("aaa", {
        "opened_at": "2026-07-01", "high_water_mark": 110.0,
        "hwm_date": "2026-07-05", "tp_tiers_fired": 1, "missed_score_runs": 2})
    states = store.get_position_states()
    assert set(states) == {"AAA"}
    st = states["AAA"]
    assert st["opened_at"] == "2026-07-01"
    assert st["high_water_mark"] == 110.0
    assert st["tp_tiers_fired"] == 1
    assert st["missed_score_runs"] == 2


def test_upsert_partial_keeps_existing(store):
    store.upsert_position_state("AAA", {
        "opened_at": "2026-07-01", "high_water_mark": 110.0})
    store.upsert_position_state("AAA", {"high_water_mark": 120.0})
    st = store.get_position_states()["AAA"]
    assert st["high_water_mark"] == 120.0
    assert st["opened_at"] == "2026-07-01"      # untouched
    assert st["tp_tiers_fired"] == 0


def test_delete_position_state(store):
    store.upsert_position_state("AAA", {"opened_at": "2026-07-01",
                                        "high_water_mark": 1.0})
    store.delete_position_state("AAA")
    assert store.get_position_states() == {}


def test_increment_tp_tier_monotonic(store):
    store.upsert_position_state("AAA", {"opened_at": "2026-07-01",
                                        "high_water_mark": 1.0})
    store.increment_tp_tier("AAA", 2)
    store.increment_tp_tier("AAA", 1)   # lower tier must not regress the counter
    assert store.get_position_states()["AAA"]["tp_tiers_fired"] == 2


def test_agent_opened_tickers_filters_mode_side_status(store):
    rid = store.start_run(dry_run=True)
    store.record_order(rid, "AAA", "buy", 0, 10.0, 50.0, "market", "submitted", True)
    store.record_order(rid, "BBB", "buy", 0, 10.0, 50.0, "market", "rejected", True)
    store.record_order(rid, "CCC", "sell", 5, 10.0, 50.0, "market", "submitted", True)
    store.record_order(rid, "DDD", "buy", 0, 10.0, 50.0, "market", "filled", False)
    assert store.agent_opened_tickers(dry_run=True) == {"AAA"}
    assert store.agent_opened_tickers(dry_run=False) == {"DDD"}
