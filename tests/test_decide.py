"""Skip explanation for src/strategy/decide.py — the decisions NOT made.

`explain_skips` is pure and runs AFTER decide(); these tests pin it to
decide()'s own branches so the audit trail can never claim a reason the buy
logic did not actually use.
"""
import pandas as pd

from src.strategy.decide import decide, explain_skips

STRAT = {"buy_threshold": 0.3, "top_n": 2}
RISK = {"max_position_usd": 50}

# rank order = scores order; A held, B buyable, C in-slice w/o price,
# D past top_n, E below threshold.
SCORES = pd.DataFrame({"composite": [0.9, 0.8, 0.7, 0.5, 0.2]},
                      index=["A", "B", "C", "D", "E"])
POSITIONS = {"A": {"quantity": 3.0, "price": 10.0,
                   "average_buy_price": 10.0, "equity": 30.0}}
PRICES = {"A": 10.0, "B": 20.0, "D": 40.0, "E": 50.0}   # C has no price


def _by_ticker(rows):
    return {r["ticker"]: r for r in rows}


def test_one_row_per_reason():
    rows = _by_ticker(explain_skips(SCORES, POSITIONS, PRICES, STRAT,
                                    proposed={"B"}))
    assert set(rows) == {"A", "C", "D", "E"}
    assert rows["A"]["reason"] == "already_held"
    assert rows["C"]["reason"] == "no_price"
    assert rows["D"]["reason"] == "not_top_n"
    assert rows["E"]["reason"] == "below_threshold"


def test_reasons_mirror_decide():
    """Every name decide() did not propose gets a skip row, and nothing decide()
    DID propose does."""
    proposals = decide(SCORES, POSITIONS, 1000.0, PRICES, STRAT, RISK)
    proposed = {p.ticker for p in proposals if p.side == "buy"}
    assert proposed == {"B"}
    rows = explain_skips(SCORES, POSITIONS, PRICES, STRAT, proposed=proposed)
    assert proposed & {r["ticker"] for r in rows} == set()
    assert len(rows) == len(SCORES) - len(proposed)


def test_rank_is_one_based_position_in_scores():
    rows = explain_skips(SCORES, POSITIONS, PRICES, STRAT, proposed={"B"})
    assert [(r["ticker"], r["rank"]) for r in rows] == \
           [("A", 1), ("C", 3), ("D", 4), ("E", 5)]


def test_below_threshold_detail_and_price():
    rows = _by_ticker(explain_skips(SCORES, POSITIONS, PRICES, STRAT,
                                    proposed={"B"}))
    assert rows["E"]["detail"] == "0.20 <= 0.30"
    assert rows["E"]["price"] == 50.0
    assert rows["E"]["composite"] == 0.2


def test_not_top_n_detail_uses_candidate_rank():
    rows = _by_ticker(explain_skips(SCORES, POSITIONS, PRICES, STRAT,
                                    proposed={"B"}))
    # candidates (over threshold, unheld) are B(#1), C(#2), D(#3); top_n = 2
    assert rows["D"]["detail"] == "cand #3 > top_n 2"


def test_no_price_only_inside_the_top_n_slice():
    """D sits past top_n; even with no price the reason stays not_top_n,
    because decide() never looked at its price."""
    prices = {"A": 10.0, "B": 20.0}            # C and D both priceless
    rows = _by_ticker(explain_skips(SCORES, POSITIONS, prices, STRAT,
                                    proposed={"B"}))
    assert rows["C"]["reason"] == "no_price"
    assert rows["D"]["reason"] == "not_top_n"
    assert rows["C"]["price"] is None


def test_zero_price_counts_as_no_price():
    prices = dict(PRICES, C=0.0)
    rows = _by_ticker(explain_skips(SCORES, POSITIONS, prices, STRAT,
                                    proposed={"B"}))
    assert rows["C"]["reason"] == "no_price"


def test_held_wins_over_threshold_and_rank():
    scores = pd.DataFrame({"composite": [0.1]}, index=["A"])
    rows = explain_skips(scores, POSITIONS, PRICES, STRAT, proposed=set())
    assert rows[0]["reason"] == "already_held"


def test_limit_caps_the_walked_universe():
    rows = explain_skips(SCORES, POSITIONS, PRICES, STRAT, proposed=set(),
                         limit=2)
    assert [r["ticker"] for r in rows] == ["A", "B"]


def test_empty_or_missing_scores_returns_nothing():
    assert explain_skips(None, {}, {}, STRAT, proposed=set()) == []
    assert explain_skips(pd.DataFrame(columns=["composite"]), {}, {}, STRAT,
                         proposed=set()) == []
