"""Historical panels for the research harness, with point-in-time gating.

Reads the reference knowledge base (data/reference.sqlite) — NEVER the network
in the default path — and produces:
  - a price panel (date x ticker close/open) + forward-return panels, and
  - canonical {ticker,date,value} signal frames identical in shape to the live
    Quiver normalizers, so the SAME scorers (src/scoring) consume them.

Point-in-time correctness is the whole game: a frame "as of" date d contains
only rows that were PUBLICLY KNOWN by d. For congress trades that means
report_date <= d (STOCK Act disclosure lag), while the row's `date` stays the
transaction date so CongressScorer's recency weighting matches production
(value = sign(buy/sell) * dollar midpoint, mirroring quiver.normalize_congress).

The price source here is reference.sqlite's security_prices (RH historicals).
CAVEAT: those closes are not guaranteed dividend-adjusted; over the ~1y deep
congress window the drag is small, but the optional Tiingo loader in
data_sources.py supplies adjusted closes when a token is configured.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from src.config import ROOT

log = logging.getLogger("agent.research.panel")

DEFAULT_DB = ROOT / "data" / "reference.sqlite"
BENCHMARK = "SPY"


# ------------------------------------------------------------------- prices
def load_prices(db_path=DEFAULT_DB, tickers: list[str] | None = None) -> pd.DataFrame:
    """Long price frame [ticker,date,open,high,low,close,volume] (date=datetime).

    Filters to `tickers` (+ the benchmark) when given, so the common case
    (a few hundred traded names) reads a small slice of the 8.5M-row table.
    """
    import sqlite3

    con = sqlite3.connect(str(db_path))
    try:
        if tickers:
            want = sorted({*(t.upper() for t in tickers), BENCHMARK})
            ph = ",".join("?" for _ in want)
            df = pd.read_sql_query(
                f"SELECT ticker,date,open,high,low,close,volume FROM security_prices "
                f"WHERE ticker IN ({ph})", con, params=want)
        else:
            df = pd.read_sql_query(
                "SELECT ticker,date,open,high,low,close,volume FROM security_prices", con)
    finally:
        con.close()
    if df.empty:
        return df
    df["ticker"] = df["ticker"].str.upper()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values(["ticker", "date"])
    # Defensive: RH historicals pad pre-listing / no-data days with close=0
    # (e.g. NBIS before its IPO). A zero close is not a price — left in, it
    # turns forward returns (x/0) and pct_change into +/-inf and poisons every
    # downstream mean/t-stat. NaN closes are excluded from stats instead.
    df.loc[df["close"] <= 0, "close"] = np.nan
    # Defensive: occasional single-bar data corruption (e.g. ADTX-style
    # $0.002 -> $1e12) where one bar is many orders of magnitude off its
    # neighbors. Flag a bar whose close moved >50x from the PRIOR bar (either
    # direction) AND where the smaller of the two closes is sub-$1 — real
    # sub-penny stocks can legitimately jump/crash hard, but not by 50x+ while
    # also having a well-formed neighbor above a dollar; this combination is
    # the corruption signature, not a real move.
    prior = df.groupby("ticker")["close"].shift(1)
    ratio = df["close"] / prior
    smaller = pd.concat([df["close"], prior], axis=1).min(axis=1)
    corrupt = ((ratio >= 50) | (ratio <= 1 / 50)) & (smaller < 1.0)
    df.loc[corrupt.fillna(False), "close"] = np.nan
    return df


def price_panel(prices: pd.DataFrame, field: str = "close") -> pd.DataFrame:
    """Long price frame -> wide date x ticker matrix of `field`."""
    if prices.empty:
        return pd.DataFrame()
    return prices.pivot_table(index="date", columns="ticker", values=field, aggfunc="last").sort_index()


def forward_return_panel(close: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Forward simple return realized over the NEXT `horizon` trading rows:
    r_t = close_{t+h}/close_t - 1. NaN where the future bar is missing."""
    if close.empty:
        return close
    return close.shift(-horizon) / close - 1.0


def trading_dates(close: pd.DataFrame) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(close.index)


def rebalance_dates(close: pd.DataFrame, freq: str = "W-FRI") -> pd.DatetimeIndex:
    """Trading dates on/just-before each period boundary (default weekly Fri).

    Maps each resample-period label to the last actual trading date <= it, so
    we only ever rebalance on a date that exists in the price panel.
    """
    td = trading_dates(close)
    if len(td) == 0:
        return pd.DatetimeIndex([])
    marks = pd.date_range(td.min(), td.max(), freq=freq)
    out = []
    for m in marks:
        prior = td[td <= m]
        if len(prior):
            out.append(prior[-1])
    return pd.DatetimeIndex(pd.unique(pd.DatetimeIndex(out)))


# ------------------------------------------------------------------- signals
def _canon(ticker, date, value) -> pd.DataFrame:
    """Mirror quiver._canon output contract: tidy {ticker,date,value}, numeric
    value, datetime date, bad rows dropped."""
    df = pd.DataFrame({"ticker": pd.Series(ticker, dtype="object"),
                       "date": pd.to_datetime(pd.Series(date), errors="coerce"),
                       "value": pd.to_numeric(pd.Series(value), errors="coerce")})
    df["ticker"] = df["ticker"].astype(str).str.upper().str.strip()
    return df.dropna(subset=["ticker", "value", "date"]).reset_index(drop=True)


def congress_events(db_path=DEFAULT_DB) -> pd.DataFrame:
    """All congress trades as signed events, carrying report_date for gating.

    value = sign(buy:+/sell:-) * midpoint(amount_min,amount_max), matching
    quiver.normalize_congress' (sign * |magnitude|). Columns:
    [ticker, txn_date, report_date, value, amount_mid, txn_type, disclosure_lag_days].
    """
    import sqlite3

    con = sqlite3.connect(str(db_path))
    try:
        t = pd.read_sql_query(
            "SELECT bioguide_id,ticker,txn_type,txn_date,report_date,"
            "amount_min,amount_max,disclosure_lag_days FROM trades", con)
    finally:
        con.close()
    if t.empty:
        return pd.DataFrame(columns=["ticker", "txn_date", "report_date", "value",
                                     "amount_mid", "txn_type", "disclosure_lag_days",
                                     "bioguide_id"])
    t["ticker"] = t["ticker"].astype(str).str.upper().str.strip()
    t["txn_date"] = pd.to_datetime(t["txn_date"], errors="coerce")
    t["report_date"] = pd.to_datetime(t["report_date"], errors="coerce")
    # report_date defaults to txn_date if missing (assume known when traded).
    t["report_date"] = t["report_date"].fillna(t["txn_date"])
    t["amount_mid"] = t[["amount_min", "amount_max"]].astype(float).mean(axis=1)
    sign = t["txn_type"].map({"buy": 1.0, "sell": -1.0}).fillna(0.0)
    t["value"] = sign * t["amount_mid"].abs()
    return t.dropna(subset=["ticker", "txn_date"])


def flow_events(db_path=DEFAULT_DB, table: str = "gov_contracts") -> pd.DataFrame:
    """Positive-flow events (gov_contracts / lobbying): [ticker,date,value].

    These tables carry no separate disclosure date, so the event `date` doubles
    as the as-of gate (caveat: real award/filing disclosure also lags)."""
    import sqlite3

    con = sqlite3.connect(str(db_path))
    try:
        df = pd.read_sql_query(f"SELECT ticker,date,amount FROM {table}", con)
    finally:
        con.close()
    if df.empty:
        return pd.DataFrame(columns=["ticker", "date", "value"])
    df["ticker"] = df["ticker"].astype(str).str.upper().str.strip()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["value"] = pd.to_numeric(df["amount"], errors="coerce")
    return df.dropna(subset=["ticker", "date", "value"])[["ticker", "date", "value"]]


def congress_asof(events: pd.DataFrame, asof) -> pd.DataFrame:
    """Canonical {ticker,date,value} known by `asof` (report_date <= asof);
    date stays txn_date to match CongressScorer recency."""
    asof = pd.Timestamp(asof)
    known = events[events["report_date"] <= asof]
    return _canon(known["ticker"], known["txn_date"], known["value"])


def flow_asof(events: pd.DataFrame, asof) -> pd.DataFrame:
    """Canonical {ticker,date,value} for a positive-flow source known by asof."""
    asof = pd.Timestamp(asof)
    known = events[events["date"] <= asof]
    return _canon(known["ticker"], known["date"], known["value"])


def build_frames_asof(asof, sources: dict) -> dict:
    """Assemble the {signal_name -> canonical frame} dict the scorers expect,
    point-in-time as of `asof`. `sources` maps a signal name to its prebuilt
    event frame, e.g. {"congress": congress_events(), "gov": flow_events(...)}.
    """
    frames: dict[str, pd.DataFrame] = {}
    if "congress" in sources:
        frames["congress"] = congress_asof(sources["congress"], asof)
    for name in ("gov", "lobbying", "offexchange"):
        if name in sources:
            frames[name] = flow_asof(sources[name], asof)
    return frames


# --------------------------------------------------------------- convenience
def signal_universe(events_by_signal: dict) -> list[str]:
    """Union of tickers appearing across all signal event frames."""
    tickers: set[str] = set()
    for df in events_by_signal.values():
        if df is not None and not df.empty:
            tickers.update(df["ticker"].astype(str).str.upper())
    return sorted(tickers)


def align_forward_returns(close: pd.DataFrame, horizon: int, benchmark: str = BENCHMARK):
    """Return (fwd_return_panel, benchmark_fwd_return Series) for excess-return /
    event-study math. Benchmark column dropped from the asset panel."""
    fwd = forward_return_panel(close, horizon)
    bench = fwd[benchmark] if benchmark in fwd.columns else pd.Series(np.nan, index=fwd.index)
    assets = fwd.drop(columns=[benchmark]) if benchmark in fwd.columns else fwd
    return assets, bench
