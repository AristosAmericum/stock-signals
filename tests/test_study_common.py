"""study_common tests: synthetic panels, no network, no DB."""
import numpy as np
import pandas as pd

from src.research import study_common as sc


def _close(days=300, tickers=("AAA", "BBB", "SPY", "XLK")):
    """Deterministic wide close panel: AAA +1%/day, BBB -1%/day, SPY flat,
    XLK +0.5%/day."""
    idx = pd.bdate_range("2024-01-02", periods=days)
    rates = {"AAA": 0.01, "BBB": -0.01, "SPY": 0.0, "XLK": 0.005}
    data = {t: 100.0 * (1.0 + rates[t]) ** np.arange(days) for t in tickers}
    return pd.DataFrame(data, index=idx)


def _events(close, n=30, ticker="AAA", bench2="XLK"):
    entries = close.index[5:5 + n]
    return pd.DataFrame({"ticker": ticker, "entry": entries, "bench2": bench2,
                         "value": 10_000.0})


def test_first_trading_on_or_after_snaps_and_nat():
    close = _close()
    td = pd.DatetimeIndex(close.index)
    got = sc.first_trading_on_or_after(
        td, pd.Series([close.index[0], close.index[0] + pd.Timedelta(days=1000)]))
    assert got.iloc[0] == close.index[0]
    assert pd.isna(got.iloc[1])


def test_event_abnormal_positive_for_winner_vs_spy():
    close = _close()
    ev = sc.event_abnormal(_events(close), close, horizons=(5, 20))
    # AAA compounds +1%/day vs flat SPY: 5d abnormal ~ 1.01^5 - 1
    assert np.allclose(ev["abn_5"], 1.01 ** 5 - 1, atol=1e-9)
    # vs XLK (bench2, +0.5%/day) the abnormal is smaller but still positive
    assert (ev["abn2_5"] < ev["abn_5"]).all() and (ev["abn2_5"] > 0).all()


def test_event_abnormal_nan_when_window_truncated():
    close = _close(days=40)
    ev = pd.DataFrame({"ticker": ["AAA"], "entry": [close.index[-3]],
                       "bench2": ["SPY"]})
    out = sc.event_abnormal(ev, close, horizons=(5, 20))
    assert pd.isna(out["abn_5"].iloc[0]) and pd.isna(out["abn_20"].iloc[0])


def test_event_abnormal_bench2_falls_back_to_spy():
    close = _close(tickers=("AAA", "SPY"))
    ev = pd.DataFrame({"ticker": ["AAA"], "entry": [close.index[5]],
                       "bench2": ["XLQQ"]})           # not in panel
    out = sc.event_abnormal(ev, close, horizons=(5,))
    assert np.isclose(out["abn2_5"].iloc[0], out["abn_5"].iloc[0])


def test_collapse_ticker_week():
    close = _close()
    ev = pd.DataFrame({
        "ticker": ["AAA", "AAA", "AAA", "BBB"],
        "entry": [pd.Timestamp("2024-02-05"), pd.Timestamp("2024-02-07"),
                  pd.Timestamp("2024-02-19"), pd.Timestamp("2024-02-05")],
        "bench2": "SPY", "value": [1.0, 2.0, 4.0, 8.0]})
    got = sc.collapse_ticker_week(ev)
    assert len(got) == 3                                   # AAA wk1, AAA wk3, BBB wk1
    wk1 = got[(got["ticker"] == "AAA") & (got["entry"] == "2024-02-05")]
    assert wk1["value"].iloc[0] == 3.0 and wk1["n_raw"].iloc[0] == 2


def test_slice_stats_t_and_n():
    df = pd.DataFrame({"abn_5": [0.01, 0.02, 0.03, np.nan]})
    got = sc.slice_stats(df, horizons=(5,))
    assert got[5]["n"] == 3
    assert np.isclose(got[5]["mean"], 0.02)
    assert got[5]["t"] > 0


def test_basket_sim_winner_beats_flat_bench():
    close = _close()
    out = sc.basket_sim(_events(close), close, horizon=20, cost_bps=15.0)
    assert out["n_events"] == 30
    assert out["excess_return"] > 0
    assert out["equity"].iloc[-1] > 1.0


def test_basket_sim_costs_reduce_return():
    close = _close()
    cheap = sc.basket_sim(_events(close), close, horizon=20, cost_bps=0.0)
    dear = sc.basket_sim(_events(close), close, horizon=20, cost_bps=100.0)
    assert dear["equity"].iloc[-1] < cheap["equity"].iloc[-1]


def test_era_split():
    ev = pd.DataFrame({"entry": pd.to_datetime(["2023-06-01", "2024-06-01"])})
    a, b = sc.era_split(ev, pd.Timestamp("2024-01-01"))
    assert len(a) == 1 and len(b) == 1
