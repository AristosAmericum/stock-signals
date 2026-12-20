"""Legislation signal: recency-weighted policy-area sector tilt per ticker.

Consumes the canonical `legislation` frame from `data/congress_gov.py`
(`legislation_canonical`), where each row is a small SIGNED tilt applied to a
ticker because a bill in its sector's policy area advanced. We sum those signed
tilts per ticker with recency weighting and normalize to [-1, 1].

This is the noisiest of the new signals (the bill -> sector -> ticker link is
coarse), which is why it ships at weight 0 until validated.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .base import Scorer, recency_weight, tanh_normalize, within_lookback


class LegislationScorer(Scorer):
    name = "legislation"

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        df = frames.get("legislation")
        if df is None or df.empty:
            return self._empty()
        df = within_lookback(df, self.lookback_days, asof)
        if df.empty:
            return self._empty()
        w = recency_weight(df["date"], self.lookback_days, asof)
        net = df.assign(wv=df["value"] * w).groupby("ticker")["wv"].sum()
        return tanh_normalize(net, center=0.0)
