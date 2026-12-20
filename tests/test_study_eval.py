"""Study evaluation (src/research/study_eval.py): mark twins at horizon,
per family/level stats vs SPY, auto-demotion gates, report. Network-free."""
from datetime import datetime, timezone

from src.research import study_eval
from src.storage.db import Store


def _twin(store, sid, ticker, instrument, direction, entry, entry_date, horizon_end, family="policy_shock", level=3):
    return store.record_study_position(study_id=sid, family=family, level=level, ticker=ticker,
                                       instrument=instrument, direction=direction, conviction=0.6,
                                       entry_date=entry_date, entry_price=entry, horizon_days=20,
                                       horizon_end=horizon_end, invalidation="i")


def test_matured_selection_and_marking(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.1)
    a = _twin(store, sid, "X", "equity", "long", 30.0, "2026-08-10", "2026-08-30")
    b = _twin(store, sid, "SH", "inverse_etf", "short", 20.0, "2026-08-20", "2026-09-30")   # not matured
    c = _twin(store, sid, "NOPX", "equity", "long", 10.0, "2026-08-10", "2026-08-30")      # matured, no price
    assert [r["id"] for r in store.matured_study_positions("2026-09-07")] == [a, c]
    n = study_eval.mark_matured(store, lambda syms: {"X": 33.0}, "2026-09-07")
    assert n == 1
    rows = {r["id"]: r for r in store.list_study_positions()}
    assert rows[a]["exit_price"] == 33.0 and rows[a]["exit_date"] == "2026-09-07" and rows[a]["exit_reason"] == "horizon"
    assert rows[b]["exit_date"] is None and rows[c]["exit_date"] is None
    assert [r["id"] for r in store.matured_study_positions("2026-09-07")] == [c]


def test_family_gates_defaults_and_overrides(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    assert store.family_live("policy_shock") is True
    store.set_family_gate("policy_shock", False, n=25, mean_abn=-0.01, hit_rate=0.4, reason="auto")
    assert store.family_live("policy_shock") is False
    assert store.family_gates()["policy_shock"]["n"] == 25
    assert store.family_live("policy_shock", {"policy_shock": {"live": True}}) is True   # operator wins
    assert store.family_live("macro_flow", {"macro_flow": {"live": False}}) is False
    store.set_family_gate("policy_shock", True, n=30, mean_abn=0.02, hit_rate=0.6, reason="recovered")
    assert store.family_live("policy_shock") is True


def test_returns_and_stats(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.1)
    ids = [
        _twin(store, sid, "X", "equity", "long", 100.0, "2026-08-01", "2026-08-21"),          # +10%
        _twin(store, sid, "SH", "inverse_etf", "short", 20.0, "2026-08-01", "2026-08-21"),   # -5% (ETF fell)
        _twin(store, sid, "NVDA", "put", "short", 200.0, "2026-08-01", "2026-08-21"),        # underlying -10% -> +10%
        _twin(store, sid, "Z", "equity", "long", 10.0, "2026-08-01", "2026-08-21", family="supply_chain", level=2),
    ]
    prices = {"X": 110.0, "SH": 19.0, "NVDA": 180.0, "Z": 9.0}
    study_eval.mark_matured(store, lambda syms: prices, "2026-08-21")
    store.snapshot_prices({"SPY": 500.0}, "2026-08-01")
    store.snapshot_prices({"SPY": 510.0}, "2026-08-21")           # +2% benchmark
    rets = study_eval.position_returns(store)
    by = {r["id"]: r for r in rets}
    assert abs(by[ids[0]]["ret"] - 0.10) < 1e-9 and abs(by[ids[0]]["abn"] - 0.08) < 1e-9
    assert abs(by[ids[1]]["ret"] + 0.05) < 1e-9
    assert abs(by[ids[2]]["ret"] - 0.10) < 1e-9                     # short proxy on the underlying
    stats = study_eval.evaluate(store)
    fam = {s["family"]: s for s in stats["by_family"]}
    assert fam["policy_shock"]["n"] == 3 and abs(fam["policy_shock"]["mean_ret"] - 0.05) < 1e-9
    assert abs(fam["policy_shock"]["mean_abn"] - 0.03) < 1e-9 and fam["policy_shock"]["hit_rate"] == 2 / 3
    assert fam["supply_chain"]["n"] == 1 and fam["supply_chain"]["t_stat"] is None
    lvl = {s["level"]: s for s in stats["by_level"]}
    assert lvl[3]["n"] == 3 and lvl[2]["n"] == 1
    assert stats["closed"] == 4 and stats["open"] == 0


def test_apply_gates_demotes_only_with_evidence(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.1)
    for i in range(20):
        _twin(store, sid, f"T{i}", "equity", "long", 100.0, "2026-08-01", "2026-08-21")
    for i in range(5):
        _twin(store, sid, f"U{i}", "equity", "long", 100.0, "2026-08-01", "2026-08-21", family="macro_flow")
    prices = {**{f"T{i}": 99.0 for i in range(20)}, **{f"U{i}": 90.0 for i in range(5)}}
    study_eval.mark_matured(store, lambda syms: prices, "2026-08-21")
    alerts = []
    stats = study_eval.evaluate(store)
    demoted = study_eval.apply_gates(store, stats, min_n=20, alert=lambda s, b="": alerts.append(s))
    assert demoted == ["policy_shock"] and store.family_live("policy_shock") is False
    assert store.family_live("macro_flow") is True                   # n=5 < 20, no verdict
    assert alerts and "policy_shock" in alerts[0]
    # operator override keeps it live for execution even though the gate is stored
    assert store.family_live("policy_shock", {"policy_shock": {"live": True}}) is True
    # a family that recovers is re-enabled by the next evaluation
    for i in range(20):
        _twin(store, sid, f"V{i}", "equity", "long", 100.0, "2026-08-01", "2026-08-21")
    study_eval.mark_matured(store, lambda syms: {f"V{i}": 130.0 for i in range(20)}, "2026-08-21")
    demoted = study_eval.apply_gates(store, study_eval.evaluate(store), min_n=20, alert=lambda *a: None)
    assert demoted == [] and store.family_live("policy_shock") is True


def test_report_and_run(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.1)
    _twin(store, sid, "X", "equity", "long", 100.0, "2026-08-01", "2026-08-21")
    out = study_eval.run(store, lambda syms: {"X": 105.0}, "2026-09-07", report_path=tmp_path / "eval.md",
                         min_n=20, alert=lambda *a: None)
    assert out["marked"] == 1 and out["demoted"] == [] and out["stats"]["closed"] == 1
    md = (tmp_path / "eval.md").read_text()
    assert "policy_shock" in md and "Study evaluation" in md and "short proxy" in md.lower()
