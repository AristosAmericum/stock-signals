"""ActionStudy schema, validation against the tradable universe, and
conversion to guardrail-ready TradeProposals (src/research/action_study.py)."""
import json

from src.research.action_study import (ActionStudy, Albatross, ChainLink, StudyPosition,
                                       StudySell, to_proposals, validate_study)
from src.strategy.decide import TradeProposal


def _study(**over):
    base = dict(
        event_summary="New tariffs on imported steel",
        hypothesis_family="policy_shock",
        consequence_chain=[ChainLink(actor="US steelmakers", mechanism="import substitution",
                                     direction="up", lag_days=10, confidence=0.7)],
        positions=[
            StudyPosition(ticker="X", instrument="equity", direction="long", conviction=0.8,
                          horizon_days=20, invalidation="tariff reversed", why_unseen="second-order"),
            StudyPosition(ticker="SH", instrument="inverse_etf", direction="short", conviction=0.5,
                          horizon_days=10, invalidation="rally", why_unseen="index drag"),
            StudyPosition(ticker="NVDA", instrument="put", direction="short", conviction=0.6,
                          horizon_days=30, invalidation="exemption", why_unseen="input costs"),
        ],
        sells=[StudySell(ticker="OLD", reason="margin squeeze"), StudySell(ticker="MANUAL", reason="x")],
        albatross=Albatross(idea="rail carriers", ticker="UNP", instrument="equity",
                            why_market_misses_it="volume shift", payoff_multiple_guess=3.0),
        data_gaps=["import volumes"], sources=["https://example.com"],
    )
    base.update(over)
    return ActionStudy(**base)


def test_schema_roundtrip():
    s = _study()
    j = json.loads(s.model_dump_json())
    assert j["hypothesis_family"] == "policy_shock" and len(j["positions"]) == 3
    assert ActionStudy.model_validate(j) == s


def test_validate_drops_unknown_and_disallowed():
    s = _study(positions=[
        StudyPosition(ticker="X", instrument="equity", direction="long", conviction=0.8, horizon_days=20,
                      invalidation="i", why_unseen="w"),
        StudyPosition(ticker="ZZZZ", instrument="equity", direction="long", conviction=0.9, horizon_days=20,
                      invalidation="i", why_unseen="w"),                   # not in universe
        StudyPosition(ticker="SQQQ", instrument="inverse_etf", direction="short", conviction=0.9,
                      horizon_days=20, invalidation="i", why_unseen="w"),  # not allowlisted
        StudyPosition(ticker="SH", instrument="inverse_etf", direction="long", conviction=0.9,
                      horizon_days=20, invalidation="i", why_unseen="w"),  # inverse must be 'short'
        StudyPosition(ticker="X", instrument="equity", direction="short", conviction=0.9,
                      horizon_days=20, invalidation="i", why_unseen="w"),  # equity short impossible
        StudyPosition(ticker="AAPL", instrument="equity", direction="long", conviction=0.2,
                      horizon_days=20, invalidation="i", why_unseen="w"),  # below conviction floor
    ])
    v, notes = validate_study(s, universe={"X", "AAPL", "SH", "SQQQ", "OLD", "UNP", "NVDA"},
                              inverse_etfs={"SH"}, max_positions=3, min_conviction=0.4)
    assert [p.ticker for p in v.positions] == ["X"]
    assert len(notes) == 5 and any("ZZZZ" in n for n in notes)


def test_validate_caps_positions_by_conviction():
    ps = [StudyPosition(ticker=t, instrument="equity", direction="long", conviction=c, horizon_days=20,
                        invalidation="i", why_unseen="w") for t, c in (("A", 0.5), ("B", 0.9), ("C", 0.7), ("D", 0.6))]
    v, notes = validate_study(_study(positions=ps, sells=[]), universe={"A", "B", "C", "D"},
                              inverse_etfs=set(), max_positions=2, min_conviction=0.4)
    assert [p.ticker for p in v.positions] == ["B", "C"]
    assert any("capped" in n for n in notes)


def test_to_proposals_sizing_and_sells():
    v, _ = validate_study(_study(), universe={"X", "SH", "NVDA", "OLD", "MANUAL", "UNP"},
                          inverse_etfs={"SH"}, max_positions=3, min_conviction=0.4)
    props = to_proposals(v, study_id=9, level=3, prices={"X": 30.0, "SH": 20.0, "OLD": 10.0},
                         positions={"OLD": {"quantity": 2.0}, "MANUAL": {"quantity": 5.0}},
                         manageable={"OLD"}, max_position_usd=50.0)
    by = {(p.ticker, p.side): p for p in props}
    assert set(by) == {("X", "buy"), ("SH", "buy"), ("OLD", "sell")}   # put -> no proposal; MANUAL untouched
    x = by[("X", "buy")]
    assert isinstance(x, TradeProposal) and x.target_usd == 40.0 and x.est_price == 30.0
    assert x.study_id == 9 and x.instrument == "equity" and x.family == "policy_shock"
    assert "study #9" in x.reason and "L3" in x.reason
    sh = by[("SH", "buy")]
    assert sh.target_usd == 25.0 and sh.instrument == "inverse_etf"
    old = by[("OLD", "sell")]
    assert old.quantity == 2.0 and old.est_price == 10.0 and "margin squeeze" in old.reason


def test_to_proposals_skips_unpriced():
    v, _ = validate_study(_study(sells=[]), universe={"X", "SH", "NVDA"}, inverse_etfs={"SH"},
                          max_positions=3, min_conviction=0.4)
    props = to_proposals(v, study_id=1, level=2, prices={"SH": 20.0}, positions={}, manageable=set(),
                         max_position_usd=50.0)
    assert [p.ticker for p in props] == ["SH"]


def test_trade_proposal_defaults():
    p = TradeProposal(ticker="X", side="buy", composite=0.0)
    assert p.instrument == "equity" and p.study_id is None and p.family == "" and p.option_id is None
