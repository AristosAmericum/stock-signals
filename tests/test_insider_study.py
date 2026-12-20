"""Insider study runner tests: pure `analyze` on synthetic frames. No DB/network."""
import numpy as np
import pandas as pd

from src.research import insider_study as st


def _close(days=1100):
    # 1100 business days (~4.3y) so the collapsed ticker-week count clears the
    # pre-registered MIN_N["I0"]=200 floor and both eras clear MIN_ERA_N=20.
    idx = pd.bdate_range("2023-01-02", periods=days)
    rates = {"WIN": 0.004, "LOSE": -0.002, "SPY": 0.0002, "XLK": 0.0003}
    return pd.DataFrame({t: 100 * (1 + r) ** np.arange(days)
                         for t, r in rates.items()}, index=idx)


def _events(close, n=440):
    """n cluster-ish buys on WIN, one pair every 5 trading days (~220 distinct
    ISO weeks): two insiders file together."""
    rows = []
    dates = close.index[::5][:n // 2]
    for d in dates:
        for cik in ("1", "2"):
            rows.append({"ticker": "WIN", "insider_cik": cik,
                         "insider_name": "X", "is_officer": 1, "is_director": 0,
                         "is_ten_pct": 0, "officer_title": "CEO",
                         "txn_code": "P", "txn_date": d, "filing_date": d,
                         "value": 100_000.0})
    ev = pd.DataFrame(rows)
    ev["txn_date"] = pd.to_datetime(ev["txn_date"])
    ev["filing_date"] = pd.to_datetime(ev["filing_date"])
    return ev


def test_analyze_structure_and_slice_pass():
    close = _close()
    res = st.analyze(_events(close), close, mktcap=None)
    assert set(res["slices"]) == {"I0", "I1", "I2", "I3", "I4", "I5"}
    i0 = res["slices"]["I0"]
    assert i0["collapsed"][20]["n"] > 0
    assert "verdict" in i0 and i0["verdict"]["pass"] in (True, False)
    # WIN outruns SPY massively and persistently -> I0 must pass on this fixture
    assert i0["verdict"]["pass"] is True
    assert res["slices"]["I5"]["verdict"]["skipped"] is True   # no mktcap


def test_analyze_sector_bench_mapping():
    ev = _events(_close(), n=8)
    sectors = {"WIN": "Technology Services"}
    ev2 = st.attach_bench2(ev, sectors)
    assert (ev2["bench2"] == "XLK").all()
    ev3 = st.attach_bench2(ev, {"WIN": "Something Unmapped"})
    assert (ev3["bench2"] == "SPY").all()


def test_analyze_era_split_present():
    close = _close()
    res = st.analyze(_events(close), close, mktcap=None)
    v = res["slices"]["I0"]["verdict"]
    assert "era_ok" in v and "n_era_a" in v and "n_era_b" in v


def test_sells_reported_but_not_judged():
    close = _close()
    ev = _events(close)
    sells = ev.copy()
    sells["txn_code"] = "S"
    res = st.analyze(pd.concat([ev, sells], ignore_index=True), close, mktcap=None)
    assert res["n_sells"] == len(sells)
    # slices operate on buys only
    assert res["slices"]["I0"]["n_raw"] == len(ev)
