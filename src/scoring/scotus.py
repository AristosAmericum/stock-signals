"""SCOTUS litigation signal: recency-weighted net win/loss per ticker.

Consumes the canonical `scotus` frame from `data/courtlistener.py`, where `value`
is already SIGNED (+ favored party, − disfavored). We sum those signed events per
ticker with recency weighting and normalize to [-1, 1] — exactly the shape of the
congress flow signal, just sourced from court decisions instead of trades.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .base import Scorer, recency_weight, tanh_normalize, within_lookback


class ScotusScorer(Scorer):
    name = "scotus"

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        df = frames.get("scotus")
        if df is None or df.empty:
            return self._empty()
        df = within_lookback(df, self.lookback_days, asof)
        if df.empty:
            return self._empty()
        w = recency_weight(df["date"], self.lookback_days, asof)
        net = df.assign(wv=df["value"] * w).groupby("ticker")["wv"].sum()
        return tanh_normalize(net, center=0.0)
