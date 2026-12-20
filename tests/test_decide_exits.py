import pandas as pd

from src.strategy.decide import decide

STRAT = {
    "buy_threshold": 0.3, "exit_threshold": -0.1, "top_n": 5,
    "exits": {"stop_loss_pct": 0.15, "trailing_stop_pct": 0.10,
              "trailing_arm_gain_pct": 0.10,
              "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5},
                           {"gain": 0.40, "sell_frac": 1.0}],
              "max_holding_days": 45, "signal_loss_runs": 10},
}
RISK = {"max_position_usd": 50}
EMPTY = pd.DataFrame(columns=["composite"])


def _pos(qty=10.0, avg=100.0, price=100.0):
    return {"quantity": qty, "price": price, "average_buy_price": avg,
            "equity": qty * price}


def test_stop_loss_sell_proposed_with_exit_rule():
    props = decide(EMPTY, {"AAA": _pos(price=80.0)}, 1000.0, {"AAA": 80.0},
                   STRAT, RISK)
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1 and sells[0].exit_rule == "stop_loss"


def test_manageable_filter_blocks_manual_holdings():
    props = decide(EMPTY, {"AAA": _pos(price=80.0)}, 1000.0, {"AAA": 80.0},
                   STRAT, RISK, states={}, manageable=set())
    assert [p for p in props if p.side == "sell"] == []


def test_composite_exit_still_works():
    scores = pd.DataFrame({"composite": [-0.5]}, index=["AAA"])
    props = decide(scores, {"AAA": _pos()}, 1000.0, {"AAA": 100.0},
                   STRAT, RISK)
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1 and sells[0].exit_rule == "composite_exit"


def test_trailing_stop_uses_state_hwm():
    st = {"AAA": {"opened_at": "2026-06-01", "high_water_mark": 130.0,
                  "hwm_date": "2026-07-01", "tp_tiers_fired": 2,
                  "missed_score_runs": 0}}
    props = decide(EMPTY, {"AAA": _pos(price=116.0)}, 1000.0, {"AAA": 116.0},
                   STRAT, RISK, states=st, manageable={"AAA"})
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1 and sells[0].exit_rule == "trailing_stop"


def test_legacy_flat_keys_still_drive_exits():
    strat = {"buy_threshold": 0.3, "exit_threshold": -0.1, "top_n": 5,
             "stop_loss_pct": 0.15, "take_profit_pct": 0.30}
    props = decide(EMPTY, {"AAA": _pos(price=131.0)}, 1000.0, {"AAA": 131.0},
                   strat, RISK)
    sells = [p for p in props if p.side == "sell"]
    assert len(sells) == 1
    assert sells[0].exit_rule == "tp_tier:1" and sells[0].quantity == 10.0
