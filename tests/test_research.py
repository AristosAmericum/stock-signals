"""Research-harness tests: no network, no DB required (synthetic fixtures).

Covers the invariants that make the study trustworthy: point-in-time gating
(no lookahead), metric correctness, decision-method weight validity, and a
guard that nothing under src/research can reach the broker write path.
"""
import numpy as np
import pandas as pd
import pytest

from src.research import backtest, metrics, panel


# --------------------------------------------------------------- metrics
def test_spearman_ic_perfect_and_inverse():
    s = pd.Series({"A": 1.0, "B": 2.0, "C": 3.0, "D": 4.0})
    assert metrics.spearman_ic(s, s) == pytest.approx(1.0)
    assert metrics.spearman_ic(s, -s) == pytest.approx(-1.0)
    assert np.isnan(metrics.spearman_ic(s.head(2), s.head(2)))  # < 3 pairs


def test_ic_summary_tstat():
    out = metrics.ic_summary(pd.Series([0.08, 0.12, 0.09, 0.11]))  # noisy positive
    assert out["mean_ic"] == pytest.approx(0.10)
    assert out["hit_rate"] == 1.0
    assert out["t_stat"] > 0  # consistently positive IC -> positive t


def test_sharpe_and_drawdown_known():
    rng = np.random.default_rng(0)
    rets = pd.Series(0.001 + 0.01 * rng.standard_normal(252))  # positive drift
    assert metrics.sharpe(rets) > 0
    eq = pd.Series([1.0, 1.2, 0.9, 1.5])  # peak 1.2 -> trough 0.9 = -25%
    assert metrics.max_drawdown(eq) == pytest.approx(-0.25)


def test_decile_spread_monotone():
    sig = pd.Series({c: i for i, c in enumerate("ABCDEFGHIJ")})
    out = metrics.decile_spread(sig, sig.astype(float), q=5)
    assert out["top_minus_bottom"] > 0


# --------------------------------------------------------------- panels / gating
def _events():
    return pd.DataFrame({
        "ticker": ["AAA", "BBB", "CCC"],
        "txn_date": pd.to_datetime(["2026-01-01", "2026-01-10", "2026-02-01"]),
        "report_date": pd.to_datetime(["2026-01-20", "2026-02-15", "2026-02-05"]),
        "value": [100.0, -50.0, 200.0],
        "amount_mid": [100.0, 50.0, 200.0],
        "disclosure_lag_days": [19, 36, 4],
    })


def test_congress_asof_no_lookahead():
    ev = _events()
    # As of 2026-01-25: only AAA (reported 01-20) is public; BBB/CCC not yet.
    f = panel.congress_asof(ev, "2026-01-25")
    assert set(f["ticker"]) == {"AAA"}
    # the frame's date is the TRANSACTION date, not the report date
    assert f.loc[f["ticker"] == "AAA", "date"].iloc[0] == pd.Timestamp("2026-01-01")
    # As of 2026-02-20 everything reported-by-then is present
    assert set(panel.congress_asof(ev, "2026-02-20")["ticker"]) == {"AAA", "BBB", "CCC"}


def test_flow_asof_gating():
    fe = pd.DataFrame({"ticker": ["X", "Y"],
                       "date": pd.to_datetime(["2026-01-01", "2026-03-01"]),
                       "value": [1.0, 2.0]})
    assert set(panel.flow_asof(fe, "2026-02-01")["ticker"]) == {"X"}


def test_forward_return_panel_math():
    close = pd.DataFrame({"A": [10.0, 11.0, 12.0, 13.0]},
                         index=pd.date_range("2026-01-01", periods=4))
    fwd = panel.forward_return_panel(close, 1)
    assert fwd["A"].iloc[0] == pytest.approx(0.1)        # 11/10 - 1
    assert np.isnan(fwd["A"].iloc[-1])                    # no future bar


def test_load_prices_nullifies_zero_close(tmp_path):
    """RH pads pre-listing days with close=0 (real KB data, e.g. NBIS). A zero
    close must come back NaN — otherwise x/0 forward returns go inf and poison
    every downstream mean/t (observed in the first T4 real-data run)."""
    import sqlite3

    db = tmp_path / "kb.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE security_prices "
                "(ticker TEXT, date TEXT, open REAL, high REAL, low REAL, "
                "close REAL, volume REAL)")
    con.executemany(
        "INSERT INTO security_prices VALUES (?,?,?,?,?,?,?)",
        [("ZRO", "2026-01-01", 0.0, 0.0, 0.0, 0.0, 0.0),    # pre-listing pad
         ("ZRO", "2026-01-02", 1.0, 1.0, 1.0, 1.0, 10.0),
         ("ZRO", "2026-01-05", 2.0, 2.0, 2.0, 2.0, 10.0),
         ("SPY", "2026-01-01", 5.0, 5.0, 5.0, -1.0, 10.0)])  # negative = bad too
    con.commit()
    con.close()

    prices = panel.load_prices(db, tickers=["ZRO"])
    zro = prices[prices["ticker"] == "ZRO"].sort_values("date")
    assert np.isnan(zro["close"].iloc[0])                 # 0 -> NaN
    assert zro["close"].iloc[1] == pytest.approx(1.0)     # real closes intact
    assert np.isnan(prices.loc[prices["ticker"] == "SPY", "close"]).all()

    close = panel.price_panel(prices, "close")
    fwd = panel.forward_return_panel(close, 1)
    assert not np.isinf(fwd.to_numpy()).any()             # the actual regression


def test_load_prices_nullifies_corrupt_bar(tmp_path):
    """Single-bar data corruption (e.g. ADTX-style $0.002 -> $1e9) must come
    back NaN, same reasoning as the zero-close guard: a >50x day-over-day
    jump on a sub-$1 stock is a corrupt tick, not a real move. A legitimate
    large move (e.g. +40% in a day) on a normal-priced stock must survive."""
    import sqlite3

    db = tmp_path / "kb.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE security_prices "
                "(ticker TEXT, date TEXT, open REAL, high REAL, low REAL, "
                "close REAL, volume REAL)")
    con.executemany(
        "INSERT INTO security_prices VALUES (?,?,?,?,?,?,?)",
        [("CORRUPT", "2026-01-01", 0.50, 0.50, 0.50, 0.50, 10.0),
         ("CORRUPT", "2026-01-02", 1e9, 1e9, 1e9, 1e9, 10.0),   # corrupt spike
         ("NORM", "2026-01-01", 10.0, 10.0, 10.0, 10.0, 10.0),
         ("NORM", "2026-01-02", 14.0, 14.0, 14.0, 14.0, 10.0)])  # legit +40%
    con.commit()
    con.close()

    prices = panel.load_prices(db, tickers=["CORRUPT", "NORM"])

    corrupt = prices[prices["ticker"] == "CORRUPT"].sort_values("date")
    assert corrupt["close"].iloc[0] == pytest.approx(0.50)   # prior bar intact
    assert np.isnan(corrupt["close"].iloc[1])                # spike -> NaN

    norm = prices[prices["ticker"] == "NORM"].sort_values("date")
    assert norm["close"].iloc[0] == pytest.approx(10.0)
    assert norm["close"].iloc[1] == pytest.approx(14.0)       # legit move survives


def test_rebalance_dates_are_trading_dates():
    close = pd.DataFrame({"A": range(40)},
                         index=pd.bdate_range("2026-01-01", periods=40))
    rb = panel.rebalance_dates(close, "W-FRI")
    assert len(rb) > 0
    assert set(rb).issubset(set(close.index))  # never a non-trading date


# --------------------------------------------------------------- methods
def _score_frame():
    idx = [f"T{i}" for i in range(20)]
    comp = pd.Series(np.linspace(-1, 1, 20), index=idx)
    df = pd.DataFrame({"congress": comp, "composite": comp})
    return df.sort_values("composite", ascending=False)


@pytest.mark.parametrize("name,fn", [
    ("m0", backtest.m0_baseline),
    ("m1", backtest.m1_rank_topk),
    ("mc", backtest.mc_contrarian),
])
def test_methods_produce_valid_long_only_weights(name, fn):
    from src.config import load_config
    cfg = load_config()
    w = fn(_score_frame(), {"d": pd.Timestamp("2026-06-01")}, cfg)
    assert all(v >= 0 for v in w.values())              # long only
    assert sum(w.values()) <= 1.0 + 1e-9                # fully invested at most
    if name == "mc":  # contrarian buys the most-bearish names (T0 == composite -1)
        assert "T0" in w


def test_m2_ic_weighted_flips_sign_with_negative_ic():
    # negative congress IC => the blend ranks the MOST-BEARISH names on top
    m2 = backtest.make_m2_ic_weighted({"congress": -0.05})
    from src.config import load_config
    w = m2(_score_frame(), {"d": pd.Timestamp("2026-06-01")}, load_config(), k=3)
    assert "T0" in w  # most negative composite gets positive blended weight


# --------------------------------------------------------------- safety guard
def test_research_never_touches_broker_writes():
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "research"
    bad = re.compile(r"place_buy|place_sell|place_equity_order|DRY_RUN\s*=")
    hits = [p.name for p in root.glob("*.py") if bad.search(p.read_text())]
    assert hits == [], f"research must not reach the trade-write path: {hits}"
