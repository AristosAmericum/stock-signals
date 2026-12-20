"""Phase-1 go-live pipeline tests: gov-calendar signal, market guard, funnel
selection, paper book accounting, forward-eval math. No network, no broker."""
import json

import pandas as pd
import pytest

from src.agent import market_calendar as mc
from src.data import congress_gov as cg
from src.storage.db import Store
from src.strategy.funnel import rank_candidates
from src.strategy.paper import PaperBook


# --------------------------------------------------------------- market calendar
def test_market_calendar():
    import datetime as dt
    assert mc.is_trading_day(dt.date(2026, 6, 22)) is True    # Monday
    assert mc.is_trading_day(dt.date(2026, 6, 20)) is False   # Saturday
    assert mc.is_trading_day(dt.date(2026, 6, 19)) is False   # Juneteenth (holiday)
    assert mc.is_trading_day(dt.date(2026, 12, 25)) is False  # Christmas


# --------------------------------------------------------------- gov-calendar
def test_meetings_frame_parses_defensively():
    raw = [
        {"date": "2026-06-25", "committees": [{"name": "House Committee on Financial Services"}],
         "title": "Markup"},
        {"eventDate": "2026-06-26", "committees": [{"name": "Committee on Armed Services"}]},
        {"junk": True},  # unparseable -> skipped
    ]
    df = cg.meetings_frame(raw)
    assert len(df) == 2
    assert "Financial Services" in df.iloc[0]["committee_name"]


def test_meetings_to_sector_scores_proximity_and_mapping():
    csec = {"Financial Services": ["financial", "bank"], "Armed Services": ["defense"]}
    meetings = pd.DataFrame({
        "date": pd.to_datetime(["2026-06-20", "2026-06-20"]),
        "committee_name": ["House Committee on Financial Services",
                           "Committee on Armed Services"],
        "title": ["", ""], "policy_area": [None, None],
    })
    s = cg.meetings_to_sector_scores(meetings, csec, {}, asof="2026-06-20")
    assert {"financial", "bank", "defense"} <= set(s.index)
    assert s.max() == pytest.approx(1.0)          # squashed: hottest sector ~1
    assert (s >= 0).all()

    # proximity: a meeting today outweighs one three weeks out
    far = meetings.assign(date=pd.to_datetime(["2026-07-11", "2026-07-11"]))
    s_far = cg.meetings_to_sector_scores(
        pd.concat([meetings.iloc[[0]], far.iloc[[1]]]), csec, {}, asof="2026-06-20")
    assert s_far["financial"] > s_far["defense"]  # financial meeting is near


def test_gov_calendar_canonical_maps_sectors_to_tickers():
    scores = pd.Series({"financial": 0.8, "defense": -0.3})
    ticker_sectors = {"JPM": "Financial Services", "LMT": "Defense", "AAPL": "Technology"}
    out = cg.gov_calendar_canonical(scores, ticker_sectors, asof="2026-06-20")
    by = dict(zip(out["ticker"], out["value"]))
    assert by["JPM"] == pytest.approx(0.8)
    assert by["LMT"] == pytest.approx(-0.3)
    assert "AAPL" not in by                        # no scored sector keyword matches


# --------------------------------------------------------------- funnel
def test_rank_candidates_threshold_order_and_gate():
    sc = pd.DataFrame({"composite": [0.9, 0.4, 0.1, -0.2]},
                      index=["A", "B", "C", "D"])
    assert rank_candidates(sc, top_n=10, min_composite=0.3) == ["A", "B"]
    # a gate narrows + preserves rank order
    out = rank_candidates(sc, top_n=10, min_composite=0.0,
                          gates=[lambda s: s - {"B"}])
    assert out == ["A", "C"]


# --------------------------------------------------------------- paper book
def test_paper_book_buys_marks_and_sells(tmp_path):
    store = Store(tmp_path / "p.sqlite")
    book = PaperBook(store, paper_capital=1000.0, top_n=4)   # $250 sleeve

    d1 = book.rebalance("2026-06-22", ["AAA", "BBB"],
                        {"AAA": 10.0, "BBB": 20.0, "SPY": 500.0})
    assert d1["positions"] == 2
    assert d1["invested"] == pytest.approx(500.0)            # 2 * $250 sleeve
    assert d1["cash"] == pytest.approx(500.0)
    assert d1["equity"] == pytest.approx(1000.0)

    # day 2: BBB drops out + AAA rises -> BBB sold, AAA marked up
    d2 = book.rebalance("2026-06-23", ["AAA"],
                        {"AAA": 11.0, "BBB": 20.0, "SPY": 505.0})
    assert d2["positions"] == 1
    assert d2["cash"] == pytest.approx(750.0)                # 500 + 12.5*20
    assert d2["invested"] == pytest.approx(275.0)            # 25 sh * 11
    assert d2["equity"] == pytest.approx(1025.0)
    assert store.price_on("AAA", "2026-06-23") is None        # rebalance != snapshot
    assert list(store.get_paper_positions()) == ["AAA"]


def test_snapshot_prices_immutable_per_day(tmp_path):
    store = Store(tmp_path / "s.sqlite")
    assert store.snapshot_prices({"AAA": 10.0, "BBB": 20.0}, day="2026-06-22") == 2
    store.snapshot_prices({"AAA": 11.0}, day="2026-06-22")   # overwrite same day
    assert store.price_on("AAA", "2026-06-22") == 11.0


# --------------------------------------------------------------- forward eval
def test_forward_ic_detects_predictive_signal():
    from src.research import forward_eval as fe
    dates = pd.date_range("2026-06-01", periods=8, freq="D").strftime("%Y-%m-%d")
    # C always rises most, A least -> a signal ranking C>B>A is predictive
    close = pd.DataFrame({
        "A": [10, 10, 10, 10, 10, 10, 10, 10],
        "B": [10, 11, 12, 13, 14, 15, 16, 17],
        "C": [10, 12, 14, 16, 18, 20, 22, 24],
    }, index=dates)
    rows = []
    for d in dates:
        for t, v in {"A": 0.1, "B": 0.5, "C": 0.9}.items():
            rows.append((d, t, v))
    sig = pd.DataFrame(rows, columns=["date", "ticker", "value"])
    out = fe._forward_ic(sig, close, horizons=(5,))
    assert out[5]["mean_ic"] == pytest.approx(1.0)           # perfect ranking


def test_signal_frames_parses_subscores():
    from src.research import forward_eval as fe
    scores = pd.DataFrame({
        "date": ["2026-06-22", "2026-06-22"],
        "ticker": ["AAA", "BBB"],
        "composite": [0.5, -0.2],
        "subscores": [json.dumps({"gov": 0.5}), json.dumps({"gov": -0.2, "offexchange": 0.1})],
    })
    frames = fe._signal_frames(scores)
    assert set(frames) == {"composite", "gov", "offexchange"}
    assert len(frames["composite"]) == 2


# --------------------------------------------------------------- safety guard
def test_pipeline_modules_never_touch_broker_writes():
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[1] / "src"
    bad = re.compile(r"place_buy|place_sell|place_equity_order")
    for rel in ("strategy/paper.py", "strategy/funnel.py", "scoring/gov_calendar.py",
                "agent/market_calendar.py", "research/forward_eval.py"):
        assert not bad.search((root / rel).read_text()), f"{rel} reaches trade-write path"
