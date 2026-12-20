"""Corruption-score engine (src/analytics/corruption.py).

All price/trade data here is synthetic: a flat SPY so a ticker's raw return IS
its market excess, plus deterministic up/down tickers. Excess columns store the
DIRECTED excess (sign flipped for sells), i.e. "good for the member" is positive.
"""
import pandas as pd
import pytest

from src.analytics import corruption
from src.storage.dataset_db import DatasetStore

BDATES = pd.bdate_range("2025-01-02", periods=150)


def _prices() -> pd.DataFrame:
    """Flat SPY @100; WIN rises 1/day; LOSE falls 1/day; HOLEY starts 30 days late."""
    rows = []
    for i, d in enumerate(BDATES):
        ds = d.strftime("%Y-%m-%d")
        rows.append({"ticker": "SPY", "date": ds, "close": 100.0})
        rows.append({"ticker": "WIN", "date": ds, "close": 100.0 + i})
        rows.append({"ticker": "LOSE", "date": ds, "close": 300.0 - i})
        if i >= 30:
            rows.append({"ticker": "HOLEY", "date": ds, "close": 50.0})
    return pd.DataFrame(rows)


def _trade(uid, bio, ticker, txn_type, txn_date, lo=1000.0, hi=15000.0):
    return {"uid": uid, "bioguide_id": bio, "ticker": ticker, "txn_type": txn_type,
            "txn_date": txn_date, "amount_min": lo, "amount_max": hi}


def _returns(trades):
    return corruption.trade_returns_frame(pd.DataFrame(trades), _prices())


def test_buy_that_beats_spy_scores_positive_excess():
    tr = _returns([_trade("t1", "A000001", "WIN", "buy", "2025-01-02")])
    row = tr.iloc[0]
    assert row["entry_date"] == "2025-01-02"
    assert row["exit_date_30"] == "2025-01-31"  # last trading day <= entry+30d
    assert row["ret_30"] > 0
    assert row["spy_30"] == pytest.approx(0.0)
    assert row["excess_30"] == pytest.approx(row["ret_30"])  # flat SPY, buy
    assert row["mature_30"] == 1 and row["mature_90"] == 1
    assert row["weight"] == pytest.approx(8000.0)  # (1000+15000)/2


def test_sell_before_drop_counts_as_positive_directed_excess():
    tr = _returns([_trade("t1", "A000001", "LOSE", "sell", "2025-01-02")])
    row = tr.iloc[0]
    assert row["ret_30"] < 0          # the stock fell
    assert row["excess_30"] > 0       # ...which is skill for a seller
    assert row["excess_30"] == pytest.approx(-row["ret_30"])


def test_weekend_txn_date_snaps_to_next_trading_day():
    tr = _returns([_trade("t1", "A000001", "WIN", "buy", "2025-01-04")])  # Saturday
    assert tr.iloc[0]["entry_date"] == "2025-01-06"  # Monday


def test_entry_gap_over_limit_is_unscored_but_kept():
    trades = [_trade("t1", "A000001", "HOLEY", "buy", "2025-01-02"),   # first px 30 bdays later
              _trade("t2", "A000001", "WIN", "buy", "2026-01-01")]     # after all prices
    tr = _returns(trades)
    assert len(tr) == 2  # unscoreable trades still land in trade_returns
    for _, row in tr.iterrows():
        assert pd.isna(row["entry_date"]) and pd.isna(row["ret_30"])
        assert row["mature_30"] == 0 and row["mature_90"] == 0


def test_late_trade_is_immature_but_stored():
    txn = BDATES[-3].strftime("%Y-%m-%d")  # 3 trading days before prices end
    tr = _returns([_trade("t1", "A000001", "WIN", "buy", txn)])
    row = tr.iloc[0]
    assert row["mature_30"] == 0 and row["mature_90"] == 0
    assert not pd.isna(row["ret_30"])  # computed and stored, just not aggregated


def test_missing_amount_range_uses_default_midpoint():
    t = _trade("t1", "A000001", "WIN", "buy", "2025-01-02")
    t["amount_min"] = t["amount_max"] = None
    tr = _returns([t])
    assert tr.iloc[0]["weight"] == pytest.approx(corruption.DEFAULTS["default_amount_mid"])


def _tr_row(uid, bio, excess, weight=1000.0, mature=1, ticker="WIN"):
    """Hand-built trade_returns row with identical 30/90 legs."""
    return {"uid": uid, "bioguide_id": bio, "ticker": ticker, "txn_type": "buy",
            "txn_date": "2025-01-02", "entry_date": "2025-01-02", "weight": weight,
            "exit_date_30": "2025-02-01", "ret_30": excess, "spy_30": 0.0,
            "excess_30": excess, "mature_30": mature,
            "exit_date_90": "2025-04-01", "ret_90": excess, "spy_90": 0.0,
            "excess_90": excess, "mature_90": mature}


def test_member_mean_is_dollar_weighted_and_skips_immature():
    tr = pd.DataFrame([
        _tr_row("t1", "A", 0.10, weight=1000.0),
        _tr_row("t2", "A", -0.10, weight=9000.0),
        _tr_row("t3", "A", 5.0, mature=0),  # immature: excluded from the mean
    ])
    ms = corruption.member_scores_frame(tr).set_index("bioguide_id")
    a = ms.loc["A"]
    assert a["excess_90"] == pytest.approx((0.10 * 1000 - 0.10 * 9000) / 10000)
    assert a["trades_total"] == 3 and a["trades_scored"] == 2
    assert a["coverage"] == pytest.approx(2 / 3)
    assert a["hit_rate"] == pytest.approx(0.5)  # one winner of two mature legs


def test_shrinkage_ranks_consistency_over_one_lucky_trade():
    rows = [_tr_row("l1", "LUCKY", 0.50)]
    rows += [_tr_row(f"c{i}", "CONSIST", 0.20) for i in range(10)]
    ms = corruption.member_scores_frame(pd.DataFrame(rows)).set_index("bioguide_id")
    # raw means: LUCKY 0.5 > CONSIST 0.2, but shrinkage n/(n+5) flips the order
    assert ms.loc["CONSIST", "trading_raw"] > ms.loc["LUCKY", "trading_raw"]
    assert ms.loc["CONSIST", "trading_score"] > ms.loc["LUCKY", "trading_score"]


def test_donation_percentile_and_composite_blend():
    tr = pd.DataFrame([_tr_row("t1", "A", 0.10), _tr_row("t2", "B", 0.10)])
    fec = pd.DataFrame([
        {"bioguide_id": "A", "cycle": 2024, "receipts": 1_000_000.0},
        {"bioguide_id": "A", "cycle": 2026, "receipts": 500_000.0},
        {"bioguide_id": "B", "cycle": 2024, "receipts": 1_000.0},
    ])
    ms = corruption.member_scores_frame(tr, fec).set_index("bioguide_id")
    assert ms.loc["A", "total_receipts"] == pytest.approx(1_500_000.0)  # summed cycles
    assert ms.loc["A", "donation_score"] > ms.loc["B", "donation_score"]
    for bio in ("A", "B"):
        w = corruption.DEFAULTS["weights"]
        want = w["trading"] * ms.loc[bio, "trading_score"] + w["donation"] * ms.loc[bio, "donation_score"]
        assert ms.loc[bio, "composite"] == pytest.approx(want)


def test_member_without_fec_data_renormalizes_composite_to_trading():
    tr = pd.DataFrame([_tr_row("t1", "A", 0.10), _tr_row("t2", "B", 0.20)])
    fec = pd.DataFrame([{"bioguide_id": "A", "cycle": 2024, "receipts": 5000.0}])
    ms = corruption.member_scores_frame(tr, fec).set_index("bioguide_id")
    assert pd.isna(ms.loc["B", "donation_score"])
    assert ms.loc["B", "composite"] == pytest.approx(ms.loc["B", "trading_score"])


def test_clear_table_validates_and_clears(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    store.upsert_frame("member_scores", pd.DataFrame([{"bioguide_id": "A", "composite": 1.0}]))
    assert store.counts()["member_scores"] == 1
    store.clear_table("member_scores")
    assert store.counts()["member_scores"] == 0
    with pytest.raises(KeyError):
        store.clear_table("no_such_table")


def test_rebuild_end_to_end(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    store.upsert_frame("trades", pd.DataFrame([
        {"bioguide_id": "A000001", "ticker": "WIN", "txn_type": "buy",
         "txn_date": "2025-01-02", "raw_amount": "$1,001 - $15,000",
         "amount_min": 1000.0, "amount_max": 15000.0},
        {"bioguide_id": "B000002", "ticker": "LOSE", "txn_type": "buy",
         "txn_date": "2025-01-02", "raw_amount": "$1,001 - $15,000",
         "amount_min": 1000.0, "amount_max": 15000.0},
    ]))
    store.upsert_frame("security_prices", _prices())
    store.upsert_frame("fec_totals", pd.DataFrame([
        {"bioguide_id": "A000001", "fec_candidate_id": "H0XX00001",
         "cycle": 2024, "receipts": 250_000.0},
    ]))
    summary = corruption.rebuild(store)
    assert summary == {"trade_returns": 2, "member_scores": 2}
    counts = store.counts()
    assert counts["trade_returns"] == 2 and counts["member_scores"] == 2

    import sqlite3
    c = sqlite3.connect(tmp_path / "ref.sqlite")
    c.row_factory = sqlite3.Row
    rows = {r["bioguide_id"]: dict(r)
            for r in c.execute("SELECT * FROM member_scores").fetchall()}
    assert rows["A000001"]["trading_score"] > rows["B000002"]["trading_score"]  # WIN beat LOSE
    assert rows["A000001"]["donation_score"] is not None
    assert rows["B000002"]["donation_score"] is None  # no FEC row -> renormalized
    assert rows["B000002"]["composite"] == pytest.approx(rows["B000002"]["trading_score"])

    # authoritative rebuild: re-run replaces, never accretes
    summary2 = corruption.rebuild(store)
    assert summary2 == summary
    assert store.counts()["trade_returns"] == 2
