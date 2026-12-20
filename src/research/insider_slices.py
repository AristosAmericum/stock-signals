"""T4 insider-study slice builders (spec §5) — pure event-frame -> mask.

Every function takes a BUYS-ONLY event frame (see the plan's event-frame
contract) and returns a boolean Series aligned to its index. Point-in-time
discipline: cluster looks backward on filing_date; the routine filter uses
only trades from years strictly before the event; nothing here may read a
full-sample aggregate (that's how leaks happen — see T2 post-mortem).
"""
from __future__ import annotations

import pandas as pd


def i0_baseline(ev: pd.DataFrame) -> pd.Series:
    return pd.Series(True, index=ev.index)


def i1_cluster(ev: pd.DataFrame, window_days: int = 21,
               min_insiders: int = 2) -> pd.Series:
    win = pd.Timedelta(days=window_days)
    out = pd.Series(False, index=ev.index)
    for _, grp in ev.groupby("ticker"):
        g = grp.sort_values("filing_date")
        for idx, row in g.iterrows():
            prior = g[(g["filing_date"] >= row["filing_date"] - win)
                      & (g["filing_date"] <= row["filing_date"])]
            out.at[idx] = prior["insider_cik"].nunique() >= min_insiders
    return out


def i2_officer(ev: pd.DataFrame) -> pd.Series:
    return ev["is_officer"].astype(int) == 1


def i3_size(ev: pd.DataFrame, min_value: float = 50_000.0) -> pd.Series:
    return pd.to_numeric(ev["value"], errors="coerce") >= min_value


def i4_opportunistic(ev: pd.DataFrame, min_years: int = 3) -> pd.Series:
    """True = keep (opportunistic). Routine = same insider bought in the same
    calendar month in each of the min_years immediately preceding years,
    judged on txn_date years strictly before the event's year."""
    months = {(cik, d.year, d.month)
              for cik, d in zip(ev["insider_cik"], ev["txn_date"])}
    keep = []
    for cik, d in zip(ev["insider_cik"], ev["txn_date"]):
        routine = all((cik, d.year - k, d.month) in months
                      for k in range(1, min_years + 1))
        keep.append(not routine)
    return pd.Series(keep, index=ev.index)


def i5_smallcap(ev: pd.DataFrame, mktcap: pd.DataFrame,
                 window_days: int = 21, min_insiders: int = 2) -> pd.Series:
    """I1 cluster AND below-median point-in-time market cap; the median is per
    filing-calendar-year over events with known mktcap. Unknown mktcap -> False."""
    clustered = i1_cluster(ev, window_days, min_insiders)
    if mktcap is None or mktcap.empty:
        return pd.Series(False, index=ev.index)
    mc = mktcap.sort_values("date")
    caps = pd.Series(float("nan"), index=ev.index)
    for idx, row in ev.iterrows():
        hist = mc[(mc["ticker"] == row["ticker"]) & (mc["date"] <= row["filing_date"])]
        if not hist.empty:
            caps.at[idx] = float(hist["mktcap"].iloc[-1])
    years = ev["filing_date"].dt.year
    med = caps.groupby(years).transform("median")
    small = caps.notna() & med.notna() & (caps < med)
    return clustered & small
