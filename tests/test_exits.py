"""Pure exit-rule tests for src/strategy/exits.py — no network, dict fixtures.

Covers resolve_exit_cfg resolution, every rule's boundary/fire/hold behavior,
priority ordering, the take-profit tier state machine, the manageable filter,
missing-data handling, and sync_states transitions.
"""
import pandas as pd
import pytest

from src.strategy.exits import evaluate_exits, resolve_exit_cfg, sync_states

CFG = {
    "exit_threshold": -0.10,
    "exits": {
        "stop_loss_pct": 0.15,
        "trailing_stop_pct": 0.10,
        "trailing_arm_gain_pct": 0.10,
        "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5},
                     {"gain": 0.40, "sell_frac": 1.0}],
        "max_holding_days": 45,
        "signal_loss_runs": 10,
    },
}


def _pos(qty=10.0, avg=100.0, price=100.0):
    return {"quantity": qty, "price": price, "average_buy_price": avg,
            "equity": qty * price}


def _state(opened="2026-07-01", hwm=100.0, tiers=0, missed=0):
    return {"opened_at": opened, "high_water_mark": hwm, "hwm_date": opened,
            "tp_tiers_fired": tiers, "missed_score_runs": missed}


def _scores(**kw):
    return pd.DataFrame({"composite": list(kw.values())}, index=list(kw))


# --------------------------------------------------------------------------
# resolve_exit_cfg
# --------------------------------------------------------------------------
def test_resolve_defaults_when_no_exits_block():
    ecfg = resolve_exit_cfg({})
    assert ecfg["stop_loss_pct"] == 0.15
    assert ecfg["trailing_stop_pct"] == 0.10
    assert ecfg["trailing_arm_gain_pct"] == 0.10
    assert ecfg["max_holding_days"] == 45
    assert ecfg["signal_loss_runs"] == 10
    assert ecfg["exit_threshold"] == -0.10
    assert ecfg["tp_tiers"] == [{"gain": 0.20, "sell_frac": 0.5},
                                {"gain": 0.40, "sell_frac": 1.0}]


def test_resolve_uses_block_values():
    ecfg = resolve_exit_cfg({"exits": {"stop_loss_pct": 0.25,
                                       "max_holding_days": 90}})
    assert ecfg["stop_loss_pct"] == 0.25
    assert ecfg["max_holding_days"] == 90


def test_resolve_flat_stop_loss_overrides_block():
    ecfg = resolve_exit_cfg({"exits": {"stop_loss_pct": 0.15},
                             "stop_loss_pct": 0.05})
    assert ecfg["stop_loss_pct"] == 0.05


def test_resolve_flat_take_profit_overrides_tp_tiers():
    ecfg = resolve_exit_cfg({"exits": {"tp_tiers": [{"gain": 0.2,
                                                     "sell_frac": 0.5}]},
                             "take_profit_pct": 0.30})
    assert ecfg["tp_tiers"] == [{"gain": 0.30, "sell_frac": 1.0}]


def test_resolve_exit_threshold_from_flat_key():
    ecfg = resolve_exit_cfg({"exit_threshold": -0.25})
    assert ecfg["exit_threshold"] == -0.25


# --------------------------------------------------------------------------
# hard stop
# --------------------------------------------------------------------------
def test_hard_stop_fires_at_boundary():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 85.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    p = props[0]
    assert (p.side, p.exit_rule, p.quantity) == ("sell", "stop_loss", 10.0)


def test_hard_stop_holds_above_boundary():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 85.01}, ecfg, today="2026-07-08")
    assert props == []


# --------------------------------------------------------------------------
# trailing stop
# --------------------------------------------------------------------------
def test_trailing_not_armed_below_arm_gain():
    # HWM 105 < avg*(1+arm)=110 -> not armed; big drop to 90 must not fire
    # (90 > hard-stop 85 so hard stop doesn't fire either).
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)},
                           {"AAA": _state(hwm=105.0)},
                           {"AAA": 90.0}, ecfg, today="2026-07-08")
    assert props == []


def test_trailing_fires_when_armed_and_below_line():
    # HWM 130 >= 110 armed; 116 <= 130*(1-0.10)=117 -> fire
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)},
                           {"AAA": _state(hwm=130.0)},
                           {"AAA": 116.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "trailing_stop"
    assert props[0].quantity == 10.0


def test_trailing_holds_above_line():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)},
                           {"AAA": _state(hwm=130.0)},
                           {"AAA": 118.0}, ecfg, today="2026-07-08")
    assert props == []


# --------------------------------------------------------------------------
# composite exit
# --------------------------------------------------------------------------
def test_composite_exit_fires_daily():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos()}, {"AAA": _state()},
                           {"AAA": 100.0}, ecfg, scores=_scores(AAA=-0.5),
                           intraday=False, today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "composite_exit"


def test_composite_exit_skipped_intraday():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos()}, {"AAA": _state()},
                           {"AAA": 100.0}, ecfg, scores=_scores(AAA=-0.5),
                           intraday=True, today="2026-07-08")
    assert props == []


def test_composite_exit_skipped_when_scores_none_or_unscored():
    ecfg = resolve_exit_cfg(CFG)
    assert evaluate_exits({"AAA": _pos()}, {"AAA": _state()}, {"AAA": 100.0},
                          ecfg, scores=None, today="2026-07-08") == []
    # scored universe present but AAA absent from it
    assert evaluate_exits({"AAA": _pos()}, {"AAA": _state()}, {"AAA": 100.0},
                          ecfg, scores=_scores(BBB=-0.5),
                          today="2026-07-08") == []


# --------------------------------------------------------------------------
# signal loss
# --------------------------------------------------------------------------
def test_signal_loss_fires_at_threshold():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos()}, {"AAA": _state(missed=10)},
                           {"AAA": 100.0}, ecfg, scores=_scores(BBB=0.5),
                           intraday=False, today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "signal_loss"


def test_signal_loss_skipped_intraday():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos()}, {"AAA": _state(missed=10)},
                           {"AAA": 100.0}, ecfg, intraday=True,
                           today="2026-07-08")
    assert props == []


# --------------------------------------------------------------------------
# max age
# --------------------------------------------------------------------------
def test_max_age_fires():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos()},
                           {"AAA": _state(opened="2026-01-01")},
                           {"AAA": 100.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "max_age"


def test_max_age_fires_with_missing_price():
    ecfg = resolve_exit_cfg(CFG)
    pos = {"quantity": 10.0, "price": None, "average_buy_price": 100.0,
           "equity": 0.0}
    props = evaluate_exits({"AAA": pos},
                           {"AAA": _state(opened="2026-01-01")},
                           {}, ecfg, today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "max_age"
    assert props[0].est_price is None


def test_max_age_fires_intraday():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos()},
                           {"AAA": _state(opened="2026-01-01")},
                           {"AAA": 100.0}, ecfg, intraday=True,
                           today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "max_age"


# --------------------------------------------------------------------------
# priority: full exit beats take-profit tier
# --------------------------------------------------------------------------
def test_priority_stop_loss_beats_tp_tier():
    # Contrived-but-valid config where a low price trips BOTH the hard stop
    # (85 line) and a negative-gain tier (fires at price >= 80): price 82
    # satisfies both. The full-exit rule must win -> single stop_loss sell.
    cfg = {"exits": {"stop_loss_pct": 0.15,
                     "tp_tiers": [{"gain": -0.20, "sell_frac": 0.5}]}}
    ecfg = resolve_exit_cfg(cfg)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 82.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "stop_loss"
    assert props[0].quantity == 10.0


# --------------------------------------------------------------------------
# take-profit tier state machine
# --------------------------------------------------------------------------
def test_tp_tier1_partial_sell():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 125.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    p = props[0]
    assert p.exit_rule == "tp_tier:1"
    assert p.quantity == 5.0


def test_tp_tier2_full_sell_after_tier1_fired():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)},
                           {"AAA": _state(tiers=1)},
                           {"AAA": 145.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    p = props[0]
    assert p.exit_rule == "tp_tier:2"
    assert p.quantity == 10.0


def test_tp_only_highest_met_tier_fires_per_run():
    # Both tiers met, none fired -> only tier 2 (highest) this run, full qty.
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 145.0}, ecfg, today="2026-07-08")
    assert len(props) == 1
    p = props[0]
    assert p.exit_rule == "tp_tier:2"
    assert p.quantity == 10.0


def test_tp_no_tiers_left_fires_nothing():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)},
                           {"AAA": _state(tiers=2)},
                           {"AAA": 145.0}, ecfg, today="2026-07-08")
    assert props == []


# --------------------------------------------------------------------------
# manageable filter
# --------------------------------------------------------------------------
def test_manageable_filter_blocks_non_managed():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 85.0}, ecfg, manageable=set(),
                           today="2026-07-08")
    assert props == []


def test_manageable_none_means_all_eligible():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 85.0}, ecfg, manageable=None,
                           today="2026-07-08")
    assert len(props) == 1
    assert props[0].exit_rule == "stop_loss"


# --------------------------------------------------------------------------
# missing data / degenerate positions
# --------------------------------------------------------------------------
def test_missing_price_and_state_no_crash_no_proposal():
    ecfg = resolve_exit_cfg(CFG)
    pos = {"quantity": 10.0, "price": None, "average_buy_price": 100.0,
           "equity": 0.0}
    props = evaluate_exits({"AAA": pos}, {}, {}, ecfg, today="2026-07-08")
    assert props == []


def test_zero_and_negative_quantity_skipped():
    ecfg = resolve_exit_cfg(CFG)
    props = evaluate_exits(
        {"AAA": _pos(qty=0.0, avg=100.0), "BBB": _pos(qty=-5.0, avg=100.0)},
        {"AAA": _state(), "BBB": _state()},
        {"AAA": 85.0, "BBB": 85.0}, ecfg, today="2026-07-08")
    assert props == []


# --------------------------------------------------------------------------
# sync_states
# --------------------------------------------------------------------------
def test_sync_new_position_creates_state():
    updated, deletions = sync_states(
        {}, {"AAA": _pos(avg=100.0, price=105.0)}, {"AAA": 105.0},
        {"AAA"}, today="2026-07-08")
    assert deletions == []
    st = updated["AAA"]
    assert st["opened_at"] == "2026-07-08"
    assert st["high_water_mark"] == 105.0
    assert st["hwm_date"] == "2026-07-08"
    assert st["tp_tiers_fired"] == 0
    assert st["missed_score_runs"] == 0


def test_sync_hwm_ratchets_up_only():
    # new high -> hwm + hwm_date update
    up, _ = sync_states({"AAA": _state(hwm=100.0)}, {"AAA": _pos(price=120.0)},
                        {"AAA": 120.0}, {"AAA"}, today="2026-07-08")
    assert up["AAA"]["high_water_mark"] == 120.0
    assert up["AAA"]["hwm_date"] == "2026-07-08"
    # lower price -> hwm and hwm_date unchanged
    up2, _ = sync_states({"AAA": _state(hwm=120.0)}, {"AAA": _pos(price=110.0)},
                         {"AAA": 110.0}, {"AAA"}, today="2026-07-08")
    assert up2["AAA"]["high_water_mark"] == 120.0
    assert up2["AAA"]["hwm_date"] == "2026-07-01"


def test_sync_missed_score_runs_with_scored_set():
    # present in scored -> reset to 0
    up, _ = sync_states({"AAA": _state(missed=3)}, {"AAA": _pos()},
                        {"AAA": 100.0}, {"AAA"}, scored={"AAA"},
                        today="2026-07-08")
    assert up["AAA"]["missed_score_runs"] == 0
    # absent from scored -> +1
    up2, _ = sync_states({"AAA": _state(missed=3)}, {"AAA": _pos()},
                         {"AAA": 100.0}, {"AAA"}, scored=set(),
                         today="2026-07-08")
    assert up2["AAA"]["missed_score_runs"] == 4


def test_sync_scored_none_leaves_counter_untouched():
    up, _ = sync_states({"AAA": _state(missed=3)}, {"AAA": _pos()},
                        {"AAA": 100.0}, {"AAA"}, scored=None,
                        today="2026-07-08")
    assert up["AAA"]["missed_score_runs"] == 3


def test_sync_deletions_for_gone_and_zero_qty():
    states = {"OLD": _state(), "ZERO": _state(), "AAA": _state()}
    positions = {"AAA": _pos(), "ZERO": _pos(qty=0.0)}
    up, deletions = sync_states(states, positions, {"AAA": 100.0},
                                {"AAA", "ZERO"}, today="2026-07-08")
    assert set(deletions) == {"OLD", "ZERO"}
    assert set(up) == {"AAA"}


def test_sync_non_manageable_held_gets_no_state():
    up, _ = sync_states({}, {"AAA": _pos()}, {"AAA": 100.0}, set(),
                        today="2026-07-08")
    assert up == {}


# --------------------------------------------------------------------------
# explain_exits / check_position (dissection): parity + distances
# --------------------------------------------------------------------------
PARITY_CASES = [
    # (name, positions, states, prices, scores, intraday)
    ("stop", {"AAA": _pos(avg=100.0)}, {"AAA": _state()}, {"AAA": 85.0}, None, False),
    ("hold", {"AAA": _pos(avg=100.0)}, {"AAA": _state()}, {"AAA": 101.0}, None, False),
    ("trail", {"AAA": _pos(avg=100.0)}, {"AAA": _state(hwm=130.0)},
     {"AAA": 116.0}, None, False),
    ("composite", {"AAA": _pos()}, {"AAA": _state()}, {"AAA": 100.0},
     _scores(AAA=-0.5), False),
    ("signal_loss", {"AAA": _pos()}, {"AAA": _state(missed=10)}, {"AAA": 100.0},
     _scores(BBB=0.5), False),
    ("max_age", {"AAA": _pos()}, {"AAA": _state(opened="2026-01-01")},
     {"AAA": 100.0}, None, False),
    ("tp1", {"AAA": _pos(avg=100.0)}, {"AAA": _state()}, {"AAA": 125.0}, None, False),
    ("tp2", {"AAA": _pos(avg=100.0)}, {"AAA": _state(tiers=1)}, {"AAA": 145.0},
     None, False),
    ("intraday_composite_ignored", {"AAA": _pos()}, {"AAA": _state()},
     {"AAA": 100.0}, _scores(AAA=-0.5), True),
    ("no_price", {"AAA": {"quantity": 10.0, "price": None,
                          "average_buy_price": 100.0, "equity": 0.0}}, {}, {},
     None, False),
    ("multi", {"AAA": _pos(avg=100.0), "BBB": _pos(avg=100.0)},
     {"AAA": _state(), "BBB": _state()}, {"AAA": 85.0, "BBB": 125.0}, None, False),
]


def test_explain_exits_matches_evaluate_exits_on_every_case():
    """The sells-only projection of explain_exits IS evaluate_exits: same rules,
    same reason strings, same quantities — the two can never diverge."""
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    for name, positions, states, prices, scores, intraday in PARITY_CASES:
        props = evaluate_exits(positions, states, prices, ecfg, scores=scores,
                               intraday=intraday, today="2026-07-08")
        checks = [c for c in explain_exits(positions, states, prices, ecfg,
                                           scores=scores, intraday=intraday,
                                           today="2026-07-08") if c.rule]
        assert len(props) == len(checks), name
        for p, c in zip(props, checks):
            assert (p.ticker, p.exit_rule, p.quantity, p.reason, p.est_price) == \
                   (c.ticker, c.rule, c.sell_qty, c.reason, c.price), name


def test_explain_exits_emits_a_row_for_holds():
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    checks = explain_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                           {"AAA": 105.0}, ecfg, today="2026-07-08")
    assert len(checks) == 1
    c = checks[0]
    assert c.rule is None and c.reason is None and c.sell_qty is None
    assert c.pnl_pct == pytest.approx(0.05)
    assert c.held_days == 7 and c.days_to_max_age == 38
    assert c.as_row()["rule_fired"] is None
    assert set(c.as_row()) == {
        "ticker", "price", "avg_price", "quantity", "hwm", "pnl_pct",
        "dd_from_hwm_pct", "held_days", "composite", "missed_runs",
        "tiers_fired", "rule_fired", "dist_stop_pct", "dist_trail_pct",
        "dist_tp_pct", "days_to_max_age"}


def test_explain_exits_skips_unmanageable_and_empty_positions():
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    positions = {"AAA": _pos(), "ZERO": _pos(qty=0.0), "MANUAL": _pos()}
    checks = explain_exits(positions, {}, {"AAA": 100.0}, ecfg,
                           manageable={"AAA", "ZERO"}, today="2026-07-08")
    assert [c.ticker for c in checks] == ["AAA"]


def test_distance_signs_and_stop_distance():
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    c = explain_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state()},
                      {"AAA": 100.0}, ecfg, today="2026-07-08")[0]
    # hard stop sits at 85 -> -15% away; first unfired tier at 120 -> +20%
    assert c.dist_stop_pct == pytest.approx(-0.15)
    assert c.dist_tp_pct == pytest.approx(0.20)
    assert c.dist_stop_pct <= 0 and c.dist_tp_pct >= 0
    assert c.dd_from_hwm_pct == pytest.approx(0.0)


def test_dist_trail_none_until_armed():
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    # HWM 105 < arm line 110 -> not armed -> no trailing distance
    c = explain_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state(hwm=105.0)},
                      {"AAA": 100.0}, ecfg, today="2026-07-08")[0]
    assert c.dist_trail_pct is None
    # HWM 130 >= 110 -> armed; trail line 117, price 130 -> -10%
    c2 = explain_exits({"AAA": _pos(avg=100.0, price=130.0)},
                       {"AAA": _state(hwm=130.0)}, {"AAA": 130.0}, ecfg,
                       today="2026-07-08")[0]
    assert c2.dist_trail_pct == pytest.approx(117.0 / 130.0 - 1)
    assert c2.dist_trail_pct <= 0


def test_dist_tp_skips_fired_tiers_and_is_none_when_exhausted():
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    c = explain_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state(tiers=1)},
                      {"AAA": 125.0}, ecfg, today="2026-07-08")[0]
    assert c.rule is None                       # tier 2 line is 140
    assert c.dist_tp_pct == pytest.approx(140.0 / 125.0 - 1)
    c2 = explain_exits({"AAA": _pos(avg=100.0)}, {"AAA": _state(tiers=2)},
                       {"AAA": 145.0}, ecfg, today="2026-07-08")[0]
    assert c2.dist_tp_pct is None


def test_days_to_max_age_none_without_opened_at_or_max():
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    c = explain_exits({"AAA": _pos()}, {"AAA": _state(opened=None)},
                      {"AAA": 100.0}, ecfg, today="2026-07-08")[0]
    assert c.held_days is None and c.days_to_max_age is None
    no_max = dict(ecfg, max_holding_days=None)
    c2 = explain_exits({"AAA": _pos()}, {"AAA": _state()}, {"AAA": 100.0},
                       no_max, today="2026-07-08")[0]
    assert c2.days_to_max_age is None


def test_check_row_carries_state_counters():
    from src.strategy.exits import explain_exits

    ecfg = resolve_exit_cfg(CFG)
    row = explain_exits({"AAA": _pos(avg=100.0)},
                        {"AAA": _state(hwm=120.0, tiers=1, missed=3)},
                        {"AAA": 110.0}, ecfg, scores=_scores(AAA=0.4),
                        today="2026-07-08")[0].as_row()
    assert row["hwm"] == 120.0 and row["tiers_fired"] == 1
    assert row["missed_runs"] == 3 and row["composite"] == pytest.approx(0.4)
    assert row["quantity"] == 10.0 and row["avg_price"] == 100.0
    assert row["dd_from_hwm_pct"] == pytest.approx(110.0 / 120.0 - 1)
