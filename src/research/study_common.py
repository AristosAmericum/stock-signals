"""Shared event-study machinery for the sliced-event studies (T3/T4/sell).

Generic over the event source: an event frame needs [ticker, entry, bench2].
Everything here is pure pandas over a wide close panel — no network, no DB —
so the study runners stay thin and the sell/buy/insider studies share one
implementation of abnormal returns, ticker-week collapse, and the tradeable
basket simulation. Spec: docs/superpowers/specs/
2026-07-09-strategy-catalog-and-insider-study-design.md §6.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from src.research import metrics

log = logging.getLogger("agent.research.study_common")

HORIZONS = (5, 20, 60, 125, 250)


def first_trading_on_or_after(td: pd.DatetimeIndex, when: pd.Series) -> pd.Series:
    """Per element: first trading date >= when; NaT when past the panel end."""
    when = pd.to_datetime(pd.Series(when))
    pos = td.searchsorted(when.values, side="left")
    out = pd.Series(pd.NaT, index=when.index, dtype="datetime64[ns]")
    ok = pos < len(td)
    out.loc[ok] = td[pos[ok]]
    return out


def first_trading_after(td: pd.DatetimeIndex, when: pd.Series) -> pd.Series:
    """Per element: first trading date STRICTLY > when (T+1 entry — an
    after-close filing cannot be bought at that day's close); NaT past the
    panel end. T4b spec §2."""
    when = pd.to_datetime(pd.Series(when))
    pos = td.searchsorted(when.values, side="right")
    out = pd.Series(pd.NaT, index=when.index, dtype="datetime64[ns]")
    ok = pos < len(td)
    out.loc[ok] = td[pos[ok]]
    return out


def newey_west_t(x, lags: int = 5) -> float:
    """t-stat of the mean with Newey–West (Bartlett) HAC standard errors.
    NaN on n<2, zero long-run variance, or a nonpositive HAC estimate."""
    arr = pd.Series(x).dropna().astype(float).to_numpy()
    n = len(arr)
    if n < 2:
        return float("nan")
    xc = arr - arr.mean()
    s = float(xc @ xc) / n
    for lag in range(1, min(lags, n - 1) + 1):
        w = 1.0 - lag / (lags + 1.0)
        s += 2.0 * w * float(xc[lag:] @ xc[:-lag]) / n
    if s <= 0:
        return float("nan")
    return float(arr.mean() / np.sqrt(s / n))


def calendar_time_stats(ev: pd.DataFrame, close: pd.DataFrame, horizon: int,
                        bench: str = "SPY", lags: int = 5) -> dict:
    """Calendar-time portfolio (Fama 1998 / Mitchell–Stafford 2001): each day
    hold equal-weight every event with entry < day <= entry+horizon (row
    offsets, same active rule as basket_sim, no costs). Returns daily-series
    stats for the SPY leg (mean r_i − r_bench) and sector leg
    (mean r_i − r_bench2(i)), t = Newey–West. Zero-active days are dropped.
    Overlapping windows and cross-sectional correlation are absorbed by
    construction — this is the T4b verdict statistic."""
    empty = {"n_days": 0, "mean": float("nan"), "t": float("nan")}
    td = pd.DatetimeIndex(close.index)
    rets = close.pct_change()
    ok = ev.dropna(subset=["entry"])
    ok = ok[ok["ticker"].isin(close.columns) & ok["entry"].isin(td)]
    if ok.empty:
        return {"spy": dict(empty), "sector": dict(empty)}
    bench2 = (ok["bench2"] if "bench2" in ok else pd.Series(bench, index=ok.index))
    bench2 = bench2.where(bench2.isin(close.columns), bench)
    e0 = td.get_indexer(ok["entry"])
    e1 = np.minimum(e0 + horizon, len(td) - 1)
    tickers = ok["ticker"].to_numpy()
    b2 = bench2.to_numpy()
    spy_daily, sec_daily = [], []
    for pos in range(int(e0.min()) + 1, int(e1.max()) + 1):
        active = (e0 < pos) & (pos <= e1)
        if not active.any():
            continue
        row = rets.iloc[pos]
        r = np.nan_to_num(row[tickers[active]].to_numpy(dtype=float), nan=0.0)
        r2 = np.nan_to_num(row[b2[active]].to_numpy(dtype=float), nan=0.0)
        rb = row.get(bench, 0.0)
        rb = 0.0 if pd.isna(rb) else float(rb)
        spy_daily.append(float(np.mean(r)) - rb)
        sec_daily.append(float(np.mean(r - r2)))

    def _stats(daily: list[float]) -> dict:
        s = pd.Series(daily, dtype=float)
        return {"n_days": int(len(s)),
                "mean": float(s.mean()) if len(s) else float("nan"),
                "t": newey_west_t(s, lags)}

    return {"spy": _stats(spy_daily), "sector": _stats(sec_daily)}


def _fwd_return(close: pd.DataFrame, h: int) -> pd.DataFrame:
    """close_{t+h}/close_t - 1 on trading-row offsets (NaN past the end)."""
    return close.shift(-h) / close - 1.0


def event_abnormal(ev: pd.DataFrame, close: pd.DataFrame,
                   horizons=HORIZONS, bench: str = "SPY") -> pd.DataFrame:
    """Add abn_{h} (vs `bench`) and abn2_{h} (vs row bench2, fallback bench).

    Rows whose ticker/entry is missing from the panel, or whose forward window
    is truncated, get NaN — they are excluded from stats, never zero-filled.
    """
    out = ev.copy()
    bench2 = out["bench2"] if "bench2" in out else pd.Series(bench, index=out.index)
    bench2 = bench2.where(bench2.isin(close.columns), bench)
    for h in horizons:
        fwd = _fwd_return(close, h)
        a = np.full(len(out), np.nan)
        b = np.full(len(out), np.nan)
        b2 = np.full(len(out), np.nan)
        for i, (tkr, entry, b2t) in enumerate(zip(out["ticker"], out["entry"], bench2)):
            if pd.isna(entry) or entry not in fwd.index:
                continue
            if tkr in fwd.columns:
                a[i] = fwd.at[entry, tkr]
            if bench in fwd.columns:
                b[i] = fwd.at[entry, bench]
            if b2t in fwd.columns:
                b2[i] = fwd.at[entry, b2t]
        out[f"abn_{h}"] = a - b
        out[f"abn2_{h}"] = a - b2
    return out


def collapse_ticker_week(ev: pd.DataFrame) -> pd.DataFrame:
    """One event per (ticker, ISO week of entry): earliest row kept, value
    summed, n_raw = raw count. Correlated same-week filings otherwise inflate
    naive t-stats (T2 gap; sell-study spec §4)."""
    if ev.empty:
        out = ev.copy()
        out["n_raw"] = pd.Series(dtype=int)
        return out
    sorted_ev = ev.sort_values("entry", kind="mergesort").reset_index(drop=True)
    iso = sorted_ev["entry"].dt.isocalendar()
    key = [sorted_ev["ticker"], iso["year"], iso["week"]]
    grouped = sorted_ev.groupby(key, sort=False)
    first = grouped.head(1).copy()
    sizes = grouped.size()
    # `sizes` is indexed by the group key in first-occurrence order of
    # `sorted_ev` (sort=False); `first` (grouped.head(1)) preserves the same
    # first-occurrence row order, so a positional (.values) join lines up.
    first["n_raw"] = sizes.values
    if "value" in sorted_ev.columns:
        first["value"] = grouped["value"].sum().values
    return first.reset_index(drop=True)


def slice_stats(ev: pd.DataFrame, horizons=HORIZONS, prefix: str = "abn") -> dict:
    """{h: {n, mean, t}} over the f'{prefix}_{h}' columns; NaN-safe."""
    out = {}
    for h in horizons:
        col = f"{prefix}_{h}"
        x = ev[col].dropna() if col in ev else pd.Series(dtype=float)
        t = (float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))
             if len(x) > 1 and x.std(ddof=1) > 0 else float("nan"))
        out[h] = {"n": int(len(x)),
                  "mean": float(x.mean()) if len(x) else float("nan"),
                  "t": t}
    return out


def basket_sim(ev: pd.DataFrame, close: pd.DataFrame, horizon: int,
               cost_bps: float = 15.0, bench: str = "SPY") -> dict:
    """Equal-weight event-level long basket, hold `horizon` trading rows from
    entry, daily rebalanced; per-side cost charged on entry and exit days."""
    td = pd.DatetimeIndex(close.index)
    rets = close.pct_change()
    cost = cost_bps / 1e4
    ok = ev.dropna(subset=["entry"])
    ok = ok[ok["ticker"].isin(close.columns) & ok["entry"].isin(td)]
    if ok.empty:
        return {"equity": pd.Series(dtype=float), "bench_equity": pd.Series(dtype=float),
                "sharpe": float("nan"), "excess_return": float("nan"), "n_events": 0}
    e0 = td.get_indexer(ok["entry"])                       # entry row (position)
    e1 = np.minimum(e0 + horizon, len(td) - 1)             # exit row
    lo, hi = int(e0.min()) + 1, int(e1.max())              # first/last active row
    daily = []
    for pos in range(lo, hi + 1):
        active = (e0 < pos) & (pos <= e1)
        n = int(active.sum())
        if n == 0:
            daily.append(0.0)
            continue
        r = rets.iloc[pos][ok.loc[active, "ticker"]].fillna(0.0).mean()
        charged = ((e0[active] == pos - 1).sum() + (e1[active] == pos).sum())
        daily.append(float(r) - cost * charged / n)
    idx = td[lo:hi + 1]
    port = pd.Series(daily, index=idx)
    equity = (1.0 + port).cumprod()
    bser = rets[bench].reindex(idx).fillna(0.0) if bench in rets.columns else \
        pd.Series(0.0, index=idx)
    bench_eq = (1.0 + bser).cumprod()
    return {"equity": equity, "bench_equity": bench_eq,
            "sharpe": metrics.sharpe(port, periods_per_year=252),
            "excess_return": float(equity.iloc[-1] - bench_eq.iloc[-1]),
            "n_events": int(len(ok))}


def era_split(ev: pd.DataFrame, boundary: pd.Timestamp):
    """(before, on-or-after) by entry date."""
    return ev[ev["entry"] < boundary], ev[ev["entry"] >= boundary]
