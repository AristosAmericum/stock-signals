"""Deterministic scorer + engine tests on canonical fixtures (no network)."""
from datetime import datetime

import pandas as pd

from src.scoring.attention import AttentionScorer
from src.scoring.congress import CongressScorer
from src.scoring.engine import score_universe
from src.scoring.gov import GovScorer
from src.scoring.insiders import InsidersScorer
from src.scoring.offexchange import OffExchangeScorer

ASOF = datetime(2026, 6, 17)


def canon(rows):
    return pd.DataFrame(rows, columns=["ticker", "date", "value"])


def test_congress_buyers_positive_sellers_negative():
    df = canon([
        ("AAPL", "2026-06-10", 50000),
        ("AAPL", "2026-06-12", 30000),
        ("TSLA", "2026-06-11", -60000),
        ("TSLA", "2026-06-13", -20000),
    ])
    s = CongressScorer(90).score({"congress": df}, ASOF)
    assert s["AAPL"] > 0
    assert s["TSLA"] < 0
    assert -1 <= s.min() and s.max() <= 1


def test_congress_empty_returns_empty():
    assert CongressScorer(90).score({"congress": canon([])}, ASOF).empty
    assert CongressScorer(90).score({}, ASOF).empty


def test_insiders_cluster_buys_score_higher():
    # Same net buy $, but MSFT is a cluster of many distinct buys -> boosted.
    df = canon([
        ("AAPL", "2026-06-10", 10000),
        ("MSFT", "2026-06-10", 2000),
        ("MSFT", "2026-06-10", 2000),
        ("MSFT", "2026-06-11", 2000),
        ("MSFT", "2026-06-11", 2000),
        ("MSFT", "2026-06-12", 2000),
    ])
    s = InsidersScorer(90).score({"insiders": df}, ASOF)
    assert s["MSFT"] > s["AAPL"]
    assert s["AAPL"] > 0 and s["MSFT"] > 0


def test_gov_more_contracts_score_higher():
    gov = canon([
        ("AAPL", "2026-05-01", 1_000_000),
        ("BA", "2026-05-01", 50_000),
    ])
    s = GovScorer(180).score({"gov": gov}, ASOF)
    assert s["AAPL"] > s["BA"]


def test_gov_lobbying_blends_without_error():
    gov = canon([("AAPL", "2026-05-01", 1_000_000), ("BA", "2026-05-01", 100_000)])
    lob = canon([("AAPL", "2026-05-15", 200_000), ("BA", "2026-05-15", 10_000)])
    s = GovScorer(180).score({"gov": gov, "lobbying": lob}, ASOF)
    assert set(["AAPL", "BA"]).issubset(set(s.index))
    assert s.between(-1, 1).all()


def test_attention_rising_mentions_beats_falling():
    wsb = canon([
        # AAPL mentions ramp UP across the window
        ("AAPL", "2026-05-01", 10),
        ("AAPL", "2026-05-05", 12),
        ("AAPL", "2026-06-10", 80),
        ("AAPL", "2026-06-14", 100),
        # MSFT mentions fade DOWN
        ("MSFT", "2026-05-01", 100),
        ("MSFT", "2026-05-05", 90),
        ("MSFT", "2026-06-10", 20),
        ("MSFT", "2026-06-14", 10),
    ])
    s = AttentionScorer(60).score({"wsb": wsb}, ASOF)
    assert s["AAPL"] > s["MSFT"]


def test_offexchange_is_contrarian():
    # Higher short ratio should pull score DOWN (contrarian).
    off = canon([
        ("AAPL", "2026-06-10", 0.20),
        ("AAPL", "2026-06-12", 0.22),
        ("HEAVYSHORT", "2026-06-10", 0.70),
        ("HEAVYSHORT", "2026-06-12", 0.72),
    ])
    s = OffExchangeScorer(60).score({"offexchange": off}, ASOF)
    assert s["HEAVYSHORT"] < s["AAPL"]


def test_offexchange_empty_returns_empty():
    assert OffExchangeScorer(60).score({}, ASOF).empty
    assert OffExchangeScorer(60).score({"offexchange": canon([])}, ASOF).empty


def test_engine_composite_ranks_and_renormalizes():
    cfg = {
        "weights": {"congress": 1.0, "insiders": 1.0, "gov": 0.5, "attention": 0.5},
        "lookback_days": {"congress": 90, "insiders": 90, "gov": 180, "attention": 30},
    }
    frames = {
        "congress": canon([("AAPL", "2026-06-10", 90000), ("TSLA", "2026-06-10", -90000)]),
        "insiders": canon([("AAPL", "2026-06-10", 50000), ("TSLA", "2026-06-10", -50000)]),
    }
    out = score_universe(frames, cfg, ASOF)
    assert "composite" in out.columns
    # AAPL (bullish on both signals) ranks above TSLA (bearish)
    assert out.index[0] == "AAPL"
    assert out.loc["AAPL", "composite"] > out.loc["TSLA", "composite"]
    # only present signals vote: gov/attention columns absent, no crash
    assert out["composite"].between(-1, 1).all()


def test_engine_empty_frames_returns_empty():
    cfg = {"weights": {"congress": 1.0}, "lookback_days": {"congress": 90}}
    out = score_universe({"congress": canon([])}, cfg, ASOF)
    assert out.empty or out["composite"].empty


def test_min_signals_zeroes_unconfirmed_composites():
    """Cross-confirmation floor: a lone saturated signal must not top the tape."""
    import pandas as pd
    from src.scoring.engine import score_universe

    class _Fake:
        def __init__(self, series):
            self._s = series

        def score(self, frames, asof=None):
            return self._s

    from src.scoring import engine as eng
    lone = pd.Series({"AAA": 0.99})                      # one signal only
    both = pd.Series({"BBB": 0.4, "AAA": float("nan")})  # second signal, BBB only
    both2 = pd.Series({"BBB": 0.6})
    orig = eng.SCORER_CLASSES
    eng.SCORER_CLASSES = {
        "gov": lambda lookback_days=90: _Fake(lone),
        "offexchange": lambda lookback_days=90: _Fake(pd.concat([both.dropna(), both2]).groupby(level=0).mean()),
    }
    try:
        cfg = {"weights": {"gov": 0.5, "offexchange": 0.5}, "min_signals": 2}
        out = score_universe({}, cfg)
        assert out.loc["AAA", "composite"] == 0.0      # lone signal -> no conviction
        assert out.loc["BBB", "composite"] == 0.0      # also lone (offexchange only)
        # and with the floor at 1 the old behavior is preserved
        cfg1 = {"weights": {"gov": 0.5, "offexchange": 0.5}, "min_signals": 1}
        out1 = score_universe({}, cfg1)
        assert out1.loc["AAA", "composite"] != 0.0
    finally:
        eng.SCORER_CLASSES = orig
