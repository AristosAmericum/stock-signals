"""Iteration 1 — does the signal predict returns?

Three lenses, all point-in-time (signals built only from data known at the
evaluation date; returns are intentionally forward-looking targets):

  - Information Coefficient: cross-sectional Spearman(score, forward return)
    averaged over weekly rebalance dates, per horizon. Mean IC + t-stat say
    whether the signal ranks winners above losers, and IC-by-horizon says at
    what holding period the edge lives.
  - Decile/quintile spread: top-minus-bottom forward return — the long-only
    proxy for tradeable edge.
  - Congress event study: cumulative abnormal return (vs SPY) after each trade
    is DISCLOSED (report_date — the first date we could act), split by buy/sell,
    dollar size, and disclosure lag.

Scores come from the SAME scorer objects the live engine uses, so IC here is the
IC of production scoring, not a re-derivation.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from src.research import metrics, panel

log = logging.getLogger("agent.research.signal_eval")

HORIZONS = (5, 20, 60)


def _snap_forward(td: pd.DatetimeIndex, ts) -> pd.Timestamp | None:
    """First trading date >= ts (the earliest date we could actually act)."""
    ts = pd.Timestamp(ts)
    later = td[td >= ts]
    return later[0] if len(later) else None


def signal_ic(scorer, sources: dict, close: pd.DataFrame, rebal: pd.DatetimeIndex,
              horizons=HORIZONS) -> dict:
    """Per-horizon IC summary + mean decile spread for one scorer.

    `sources` maps each event-frame name the scorer consumes to its event frame
    (e.g. {'congress': ev} or {'gov': g, 'lobbying': l}); build_frames_asof gates
    them point-in-time per date before the scorer runs."""
    fwd = {h: panel.forward_return_panel(close, h) for h in horizons}
    per_h: dict[int, list] = {h: [] for h in horizons}
    spreads: dict[int, list] = {h: [] for h in horizons}
    for d in rebal:
        frames = panel.build_frames_asof(d, sources)
        score = scorer.score(frames, asof=d.to_pydatetime())
        if score is None or score.empty:
            continue
        for h in horizons:
            if d not in fwd[h].index:
                continue
            r = fwd[h].loc[d]
            per_h[h].append(metrics.spearman_ic(score, r))
            spreads[h].append(metrics.decile_spread(score, r, q=5)["top_minus_bottom"])
    out = {}
    for h in horizons:
        summ = metrics.ic_summary(pd.Series(per_h[h]))
        summ["mean_decile_spread"] = float(np.nanmean(spreads[h])) if spreads[h] else float("nan")
        out[h] = summ
    return out


def congress_event_study(events: pd.DataFrame, close: pd.DataFrame,
                         horizons=HORIZONS) -> dict:
    """Mean abnormal return (asset minus SPY) over +h trading days after a trade
    is disclosed, sign-adjusted so a positive number = the disclosed direction
    was right. Reported overall and split by side / size / disclosure lag.
    """
    td = panel.trading_dates(close)
    fwd_assets = {h: panel.align_forward_returns(close, h) for h in horizons}  # (assets, bench)
    rows = []
    for _, e in events.iterrows():
        entry = _snap_forward(td, e["report_date"])
        if entry is None:
            continue
        tkr = e["ticker"]
        sign = 1.0 if e["value"] > 0 else (-1.0 if e["value"] < 0 else 0.0)
        if sign == 0:
            continue
        rec = {"ticker": tkr, "side": "buy" if sign > 0 else "sell",
               "amount_mid": float(e.get("amount_mid", np.nan)),
               "lag": float(e.get("disclosure_lag_days", np.nan))}
        ok = False
        for h in horizons:
            assets, bench = fwd_assets[h]
            if entry in assets.index and tkr in assets.columns:
                ar = assets.loc[entry, tkr]
                br = bench.loc[entry] if entry in bench.index else np.nan
                if pd.notna(ar) and pd.notna(br):
                    rec[f"abn_{h}"] = sign * (ar - br)  # sign-adjusted abnormal return
                    ok = True
        if ok:
            rows.append(rec)
    if not rows:
        return {"n": 0}
    df = pd.DataFrame(rows)

    def agg(sub: pd.DataFrame) -> dict:
        d = {"n": len(sub)}
        for h in horizons:
            col = f"abn_{h}"
            if col in sub:
                x = sub[col].dropna()
                d[f"mean_abn_{h}"] = float(x.mean()) if len(x) else float("nan")
                # t-stat that the sign-adjusted abnormal return beats 0
                d[f"t_{h}"] = (float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))
                               if len(x) > 1 and x.std(ddof=1) > 0 else float("nan"))
        return d

    out = {"overall": agg(df), "by_side": {}, "by_size": {}, "by_lag": {}}
    for side, sub in df.groupby("side"):
        out["by_side"][side] = agg(sub)
    df["size_bucket"] = pd.cut(df["amount_mid"],
                               bins=[0, 15_000, 100_000, 250_000, np.inf],
                               labels=["<=15k", "15k-100k", "100k-250k", ">250k"])
    for b, sub in df.groupby("size_bucket", observed=True):
        out["by_size"][str(b)] = agg(sub)
    df["lag_bucket"] = pd.cut(df["lag"], bins=[-1, 7, 30, 45, np.inf],
                              labels=["<=7d", "8-30d", "31-45d", ">45d"])
    for b, sub in df.groupby("lag_bucket", observed=True):
        out["by_lag"][str(b)] = agg(sub)
    return out
