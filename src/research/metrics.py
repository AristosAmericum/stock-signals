"""Performance + predictive-power metrics for the research harness.

Pure functions over pandas/numpy — no I/O, no scipy (Spearman is done via rank
+ Pearson so the only deps are the ones the project already ships). Everything
here is unit-tested on synthetic series in tests/test_research.py.

Two families:
  - return/equity metrics (CAGR, Sharpe, Sortino, max drawdown, hit rate,
    turnover) for the Iteration-2 portfolio backtest.
  - predictive metrics (information coefficient, decile spread) for the
    Iteration-1 signal validation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


# --------------------------------------------------------------- predictive
def spearman_ic(signal: pd.Series, fwd_return: pd.Series) -> float:
    """Cross-sectional rank correlation (Spearman) between a signal and the
    forward return, computed on the tickers present in BOTH. NaN if < 3 pairs
    or no rank spread. Implemented as Pearson-on-ranks (no scipy)."""
    s, r = signal.align(fwd_return, join="inner")
    mask = s.notna() & r.notna()
    s, r = s[mask], r[mask]
    if len(s) < 3:
        return float("nan")
    rs, rr = s.rank(), r.rank()
    if rs.std(ddof=0) == 0 or rr.std(ddof=0) == 0:
        return float("nan")
    return float(np.corrcoef(rs, rr)[0, 1])


def ic_summary(ics: pd.Series) -> dict:
    """Summarize a time series of per-date ICs: mean, std, t-stat, hit rate,
    information ratio (mean/std). The t-stat tests mean IC != 0."""
    x = pd.Series(ics, dtype=float).dropna()
    n = len(x)
    if n == 0:
        return {"n": 0, "mean_ic": float("nan"), "std_ic": float("nan"),
                "t_stat": float("nan"), "ir": float("nan"), "hit_rate": float("nan")}
    mean, std = float(x.mean()), float(x.std(ddof=1)) if n > 1 else 0.0
    t = mean / (std / np.sqrt(n)) if std > 0 else float("nan")
    return {
        "n": n, "mean_ic": mean, "std_ic": std, "t_stat": float(t),
        "ir": float(mean / std) if std > 0 else float("nan"),
        "hit_rate": float((x > 0).mean()),
    }


def decile_spread(signal: pd.Series, fwd_return: pd.Series, q: int = 5) -> dict:
    """Quantile-bucket tickers by signal; mean forward return per bucket and the
    top-minus-bottom spread (long-only edge proxy). q=5 -> quintiles."""
    s, r = signal.align(fwd_return, join="inner")
    df = pd.DataFrame({"s": s, "r": r}).dropna()
    if len(df) < q:
        return {"buckets": {}, "top_minus_bottom": float("nan"), "n": len(df)}
    try:
        df["bucket"] = pd.qcut(df["s"].rank(method="first"), q, labels=False)
    except ValueError:
        return {"buckets": {}, "top_minus_bottom": float("nan"), "n": len(df)}
    means = df.groupby("bucket")["r"].mean()
    return {
        "buckets": {int(k): float(v) for k, v in means.items()},
        "top_minus_bottom": float(means.iloc[-1] - means.iloc[0]),
        "n": len(df),
    }


# --------------------------------------------------------------- return/equity
def to_returns(equity: pd.Series) -> pd.Series:
    """Equity curve -> simple period returns."""
    return pd.Series(equity, dtype=float).pct_change().dropna()


def cagr(equity: pd.Series, periods_per_year: int = TRADING_DAYS) -> float:
    e = pd.Series(equity, dtype=float).dropna()
    if len(e) < 2 or e.iloc[0] <= 0:
        return float("nan")
    years = len(e) / periods_per_year
    if years <= 0:
        return float("nan")
    return float((e.iloc[-1] / e.iloc[0]) ** (1 / years) - 1)


def sharpe(returns: pd.Series, rf: float = 0.0, periods_per_year: int = TRADING_DAYS) -> float:
    r = pd.Series(returns, dtype=float).dropna() - rf / periods_per_year
    if len(r) < 2 or r.std(ddof=1) == 0:
        return float("nan")
    return float(np.sqrt(periods_per_year) * r.mean() / r.std(ddof=1))


def sortino(returns: pd.Series, rf: float = 0.0, periods_per_year: int = TRADING_DAYS) -> float:
    r = pd.Series(returns, dtype=float).dropna() - rf / periods_per_year
    downside = r[r < 0]
    dd = downside.std(ddof=1) if len(downside) > 1 else 0.0
    if len(r) < 2 or dd == 0:
        return float("nan")
    return float(np.sqrt(periods_per_year) * r.mean() / dd)


def max_drawdown(equity: pd.Series) -> float:
    """Most negative peak-to-trough decline of the equity curve (<= 0)."""
    e = pd.Series(equity, dtype=float).dropna()
    if e.empty:
        return float("nan")
    peak = e.cummax()
    return float((e / peak - 1.0).min())


def hit_rate(trade_pnls) -> float:
    p = pd.Series(list(trade_pnls), dtype=float).dropna()
    return float((p > 0).mean()) if len(p) else float("nan")


def avg_win_loss(trade_pnls) -> dict:
    p = pd.Series(list(trade_pnls), dtype=float).dropna()
    wins, losses = p[p > 0], p[p < 0]
    return {
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "win_loss_ratio": float(wins.mean() / -losses.mean())
        if len(wins) and len(losses) and losses.mean() != 0 else float("nan"),
    }


def perf_summary(equity: pd.Series, benchmark_equity: pd.Series | None = None,
                 periods_per_year: int = TRADING_DAYS) -> dict:
    """One-stop performance dict for a backtest equity curve, optionally vs a
    benchmark (e.g. SPY) aligned on the same dates."""
    eq = pd.Series(equity, dtype=float).dropna()
    rets = to_returns(eq)
    out = {
        "total_return": float(eq.iloc[-1] / eq.iloc[0] - 1) if len(eq) >= 2 else float("nan"),
        "cagr": cagr(eq, periods_per_year),
        "sharpe": sharpe(rets, periods_per_year=periods_per_year),
        "sortino": sortino(rets, periods_per_year=periods_per_year),
        "max_drawdown": max_drawdown(eq),
        "vol_annual": float(rets.std(ddof=1) * np.sqrt(periods_per_year)) if len(rets) > 1 else float("nan"),
        "n_periods": len(eq),
    }
    if benchmark_equity is not None:
        b = pd.Series(benchmark_equity, dtype=float).reindex(eq.index).dropna()
        if len(b) >= 2:
            out["benchmark_total_return"] = float(b.iloc[-1] / b.iloc[0] - 1)
            out["excess_return"] = out["total_return"] - out["benchmark_total_return"]
    return out
