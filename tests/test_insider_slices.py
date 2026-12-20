"""Insider slice-builder tests: pure functions on synthetic event frames."""
import pandas as pd

from src.research import insider_slices as sl


def _ev(rows):
    df = pd.DataFrame(rows)
    for c in ("txn_date", "filing_date"):
        df[c] = pd.to_datetime(df[c])
    defaults = {"is_officer": 0, "is_director": 0, "is_ten_pct": 0,
                "officer_title": None, "txn_code": "P", "value": 10_000.0,
                "insider_name": "X"}
    for c, v in defaults.items():
        if c not in df:
            df[c] = v
    return df


def test_i1_cluster_two_insiders_within_window():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01", "filing_date": "2024-03-02"},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-15", "filing_date": "2024-03-16"},
        {"ticker": "AAA", "insider_cik": "3", "txn_date": "2024-06-01", "filing_date": "2024-06-02"},
        {"ticker": "BBB", "insider_cik": "1", "txn_date": "2024-03-15", "filing_date": "2024-03-16"},
    ])
    m = sl.i1_cluster(ev)
    # second AAA buy sees insider 1's filing 14d earlier -> clustered
    assert m.tolist() == [False, True, False, False]


def test_i1_cluster_is_backward_looking_only():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01", "filing_date": "2024-03-02"},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-05", "filing_date": "2024-03-06"},
    ])
    m = sl.i1_cluster(ev)
    assert m.tolist() == [False, True]     # earlier event can't see the later one


def test_i2_officer_and_i3_size():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01",
         "filing_date": "2024-03-02", "is_officer": 1, "value": 60_000.0},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-01",
         "filing_date": "2024-03-02", "is_officer": 0, "value": 40_000.0},
    ])
    assert sl.i2_officer(ev).tolist() == [True, False]
    assert sl.i3_size(ev).tolist() == [True, False]


def test_i4_opportunistic_excludes_routine_and_is_point_in_time():
    rows = []
    # insider 9 buys AAA every March 2021-2024 -> 2024 event is routine
    for y in (2021, 2022, 2023, 2024):
        rows.append({"ticker": "AAA", "insider_cik": "9",
                     "txn_date": f"{y}-03-10", "filing_date": f"{y}-03-11"})
    # insider 7 buys once -> opportunistic
    rows.append({"ticker": "BBB", "insider_cik": "7",
                 "txn_date": "2024-03-10", "filing_date": "2024-03-11"})
    ev = _ev(rows)
    m = sl.i4_opportunistic(ev)
    assert m.iloc[4]                       # single buyer kept
    assert not m.iloc[3]                   # 2024 event routine (2021-23 history)
    assert m.iloc[0] and m.iloc[1]         # 2021/2022 events lack 3y history -> kept


def test_i4_leak_free_same_result_without_future_rows():
    rows = [{"ticker": "AAA", "insider_cik": "9",
             "txn_date": f"{y}-03-10", "filing_date": f"{y}-03-11"}
            for y in (2021, 2022, 2023, 2024)]
    full = _ev(rows + [{"ticker": "AAA", "insider_cik": "9",
                        "txn_date": "2025-03-10", "filing_date": "2025-03-11"}])
    part = _ev(rows)
    m_full = sl.i4_opportunistic(full).iloc[:4].tolist()
    m_part = sl.i4_opportunistic(part).tolist()
    assert m_full == m_part


def test_i5_smallcap_median_within_year_and_missing_is_false():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01", "filing_date": "2024-03-02"},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-10", "filing_date": "2024-03-11"},
        {"ticker": "BBB", "insider_cik": "1", "txn_date": "2024-03-10", "filing_date": "2024-03-11"},
        {"ticker": "BBB", "insider_cik": "2", "txn_date": "2024-03-15", "filing_date": "2024-03-16"},
        {"ticker": "CCC", "insider_cik": "1", "txn_date": "2024-04-01", "filing_date": "2024-04-02"},
        {"ticker": "CCC", "insider_cik": "2", "txn_date": "2024-04-05", "filing_date": "2024-04-06"},
    ])
    mktcap = pd.DataFrame({
        "ticker": ["AAA", "BBB"],
        "date": pd.to_datetime(["2024-01-01", "2024-01-01"]),
        "mktcap": [1e9, 100e9],           # AAA small, BBB big, CCC unknown
    })
    m = sl.i5_smallcap(ev, mktcap)
    assert m.tolist() == [False, True, False, False, False, False]
    # row 0: clustered? no (first filing has no prior) -> False even though small
    # row 1: clustered + below-median -> True; BBB rows big-cap; CCC no mktcap
