"""Gov-calendar signal — Stage 1 of the anticipatory funnel.

Congress.gov committee meetings + hearings form a FORWARD calendar of where
government attention is heading. `build_external_signals` (run.py) turns that
calendar into a canonical {ticker,date,value} frame (sector attention mapped onto
the tickers in each sector); this scorer just aggregates it per ticker into the
usual [-1, 1] score.

Unlike the disclosed-trade signals (which the T2 study showed have no edge), this
is anticipatory and meant to NARROW the universe to sectors worth researching —
the news/social/sentiment stages refine direction on specific names. Ships at
weight 0 until the daily forward-eval pipeline shows it earns weight.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .base import Scorer, recency_weight, within_lookback


class GovCalendarScorer(Scorer):
    name = "gov_calendar"

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        df = frames.get("gov_calendar")
        if df is None or df.empty:
            return self._empty()
        df = within_lookback(df, self.lookback_days, asof)
        if df.empty:
            return self._empty()
        # recency-weighted mean attention per ticker, already in ~[-1,1] from the
        # sector squash; clip to be safe.
        w = recency_weight(df["date"], self.lookback_days, asof)
        weighted = df.assign(wv=df["value"] * w, w=w)
        g = weighted.groupby("ticker").agg(num=("wv", "sum"), den=("w", "sum"))
        return (g["num"] / g["den"].replace(0, pd.NA)).fillna(0.0).clip(-1, 1)
