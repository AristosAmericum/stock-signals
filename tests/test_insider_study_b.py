"""T4b robustness re-test — network-free unit tests.

Spec: docs/superpowers/specs/2026-07-09-t4b-insider-robustness.md §5.
Covers the new study_common statistics (Newey–West t, calendar-time
portfolio, strictly-after entry) and the insider_study_b pure helpers
(break-even bound, uncovered counting, judge wiring).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.research import study_common as sc
from src.research import insider_study_b as isb


# ------------------------------------------------------------ newey_west_t
def test_newey_west_close_to_naive_on_iid():
    rng = np.random.default_rng(7)
    x = pd.Series(rng.normal(0.2, 1.0, 800))
    naive = float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))
    nw = sc.newey_west_t(x, lags=5)
    assert abs(nw - naive) / abs(naive) < 0.15


def test_newey_west_shrinks_t_on_autocorrelated_series():
    rng = np.random.default_rng(11)
    eps = rng.normal(0, 1.0, 1000)
    ar = np.zeros(1000)
    for i in range(1, 1000):
        ar[i] = 0.8 * ar[i - 1] + eps[i]
    x = pd.Series(ar + 0.3)
    naive = float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))
    nw = sc.newey_west_t(x, lags=5)
    assert nw < naive


def test_newey_west_nan_safe_on_degenerate_input():
    assert sc.newey_west_t(pd.Series([0.1]), lags=5) != sc.newey_west_t(
        pd.Series([0.1]), lags=5) or np.isnan(sc.newey_west_t(pd.Series([0.1]), lags=5))
    assert np.isnan(sc.newey_west_t(pd.Series([0.5, 0.5, 0.5]), lags=5))
    assert np.isnan(sc.newey_west_t(pd.Series(dtype=float), lags=5))


# ------------------------------------------------------ first_trading_after
def test_first_trading_after_is_strictly_after():
    td = pd.DatetimeIndex(pd.bdate_range("2024-01-01", periods=10))  # Mon..Fri
    when = pd.Series([pd.Timestamp("2024-01-03"),   # Wed (trading day)
                      pd.Timestamp("2024-01-05"),   # Fri -> Mon
                      pd.Timestamp("2024-01-06")])  # Sat -> Mon
    out = sc.first_trading_after(td, when)
    assert out.iloc[0] == pd.Timestamp("2024-01-04")
    assert out.iloc[1] == pd.Timestamp("2024-01-08")
    assert out.iloc[2] == pd.Timestamp("2024-01-08")


def test_first_trading_after_past_panel_end_is_nat():
    td = pd.DatetimeIndex(pd.bdate_range("2024-01-01", periods=5))
    out = sc.first_trading_after(td, pd.Series([td[-1]]))
    assert pd.isna(out.iloc[0])


# --------------------------------------------------- calendar_time_stats
def _tiny_panel():
    """6 trading days; A moves +1%/+2% on days 2-3, SPY flat, XLK +1%/day."""
    idx = pd.DatetimeIndex(pd.bdate_range("2024-01-01", periods=6))
    a = [100.0, 100.0, 101.0, 103.02, 103.02, 103.02]
    spy = [100.0] * 6
    xlk = [100.0 * (1.01 ** i) for i in range(6)]
    return pd.DataFrame({"A": a, "SPY": spy, "XLK": xlk}, index=idx)


def test_calendar_time_stats_hand_computed():
    close = _tiny_panel()
    ev = pd.DataFrame({"ticker": ["A"], "entry": [close.index[1]],
                       "bench2": ["XLK"]})
    out = sc.calendar_time_stats(ev, close, horizon=2)
    # active positions: 2 and 3 -> A daily returns 1%, 2%; SPY flat
    assert out["spy"]["n_days"] == 2
    assert out["spy"]["mean"] == pytest.approx((0.01 + 0.02) / 2, abs=1e-9)
    # sector leg: A minus XLK (+1%/day) -> [0.0, 0.01]
    assert out["sector"]["mean"] == pytest.approx(0.005, abs=1e-6)


def test_calendar_time_stats_drops_inactive_days():
    close = _tiny_panel()
    ev = pd.DataFrame({"ticker": ["A"], "entry": [close.index[1]],
                       "bench2": ["SPY"]})
    out = sc.calendar_time_stats(ev, close, horizon=1)
    assert out["spy"]["n_days"] == 1        # only position 2 active


def test_calendar_time_stats_empty_events():
    close = _tiny_panel()
    ev = pd.DataFrame({"ticker": [], "entry": [], "bench2": []})
    out = sc.calendar_time_stats(ev, close, horizon=2)
    assert out["spy"]["n_days"] == 0
    assert np.isnan(out["spy"]["mean"])


# ------------------------------------------------------------ break-even
def test_break_even_x_hand_computed():
    assert isb.break_even_x(0.02, 100, 25) == pytest.approx(-0.08)
    assert isb.break_even_x(0.10, 90, 3) == pytest.approx(-3.0)


def test_break_even_no_uncovered_is_neg_inf():
    assert isb.break_even_x(0.02, 100, 0) == float("-inf")


def test_break_even_robust_threshold():
    assert not isb.is_survivorship_robust(-0.08)     # -8% > -30%
    assert isb.is_survivorship_robust(-3.0)          # <= -30%
    assert isb.is_survivorship_robust(float("-inf"))


# -------------------------------------------------- uncovered event count
def test_uncovered_collapsed_n_truncates_horizon():
    td = pd.DatetimeIndex(pd.bdate_range("2024-01-01", periods=10))
    ev = pd.DataFrame({
        "ticker": ["X", "Y"],
        "entry": [td[3], td[7]],   # h=5: td[7] has <5 rows left -> excluded
    })
    assert isb.uncovered_collapsed_n(ev, td, horizon=5) == 1


def test_uncovered_collapsed_n_collapses_ticker_week():
    td = pd.DatetimeIndex(pd.bdate_range("2024-01-01", periods=30))
    ev = pd.DataFrame({
        "ticker": ["X", "X"],
        "entry": [td[1], td[2]],   # same ISO week, same ticker -> 1
    })
    assert isb.uncovered_collapsed_n(ev, td, horizon=5) == 1


# ------------------------------------------------------------ judge wiring
def _passing_inputs():
    cal = {h: {"spy": {"n_days": 400, "mean": 0.0005, "t": 3.0},
               "sector": {"n_days": 400, "mean": 0.0003, "t": 1.5}}
           for h in (20, 60)}
    era = {h: {"n": 50, "mean": 0.01, "t": 2.0} for h in (5, 20, 60, 125, 250)}
    baskets = {h: {"excess_return": 0.10} for h in (20, 60)}
    xstar = {20: -0.50, 60: -0.45}
    return cal, era, baskets, xstar


def test_judge_b_all_pass():
    cal, era, baskets, xstar = _passing_inputs()
    v = isb._judge_b("I1", cal, n20=100, era_a=era, era_b=era,
                     baskets=baskets, xstar=xstar)
    assert v["pass"] is True and v["best_h"] == 20
    assert v["c5_survivorship"] is True


def test_judge_b_fails_on_calendar_time_t():
    cal, era, baskets, xstar = _passing_inputs()
    for h in cal:
        cal[h]["spy"]["t"] = 1.5
    v = isb._judge_b("I1", cal, n20=100, era_a=era, era_b=era,
                     baskets=baskets, xstar=xstar)
    assert v["pass"] is False and v["best_h"] is None


def test_judge_b_c5_only_failure_labelled_not_survivorship_robust():
    cal, era, baskets, xstar = _passing_inputs()
    xstar = {20: -0.08, 60: -0.08}
    v = isb._judge_b("I1", cal, n20=100, era_a=era, era_b=era,
                     baskets=baskets, xstar=xstar)
    assert v["pass"] is False
    assert v["c1_stat"] and v["c2_n"] and v["era_ok"] and v["c4_basket"]
    assert v["c5_survivorship"] is False
    assert "survivorship" in v["reason"].lower()


def test_judge_b_fails_on_min_n():
    cal, era, baskets, xstar = _passing_inputs()
    v = isb._judge_b("I1", cal, n20=50, era_a=era, era_b=era,
                     baskets=baskets, xstar=xstar)
    assert v["pass"] is False and v["c2_n"] is False
