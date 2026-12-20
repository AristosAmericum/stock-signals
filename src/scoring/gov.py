"""Government signal: federal contract awards (primary) + lobbying spend (minor).

Both are positive-only flows (more spending toward a company = mildly bullish).
Each is normalized independently so their differing dollar scales stay
comparable, then blended with lobbying down-weighted.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .base import Scorer, recency_weight, tanh_normalize, within_lookback

LOBBYING_WEIGHT = 0.3


class GovScorer(Scorer):
    name = "gov"

    def _flow_score(self, df: pd.DataFrame, asof) -> pd.Series:
        if df is None or df.empty:
            return self._empty()
        df = within_lookback(df, self.lookback_days, asof)
        if df.empty:
            return self._empty()
        w = recency_weight(df["date"], self.lookback_days, asof)
        net = df.assign(wv=df["value"] * w).groupby("ticker")["wv"].sum()
        return tanh_normalize(net, center=0.0)

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        gov = self._flow_score(frames.get("gov"), asof)
        lob = self._flow_score(frames.get("lobbying"), asof)
        if gov.empty and lob.empty:
            return self._empty()
        idx = gov.index.union(lob.index)
        gov = gov.reindex(idx).fillna(0.0)
        lob = lob.reindex(idx).fillna(0.0)
        combined = (gov + LOBBYING_WEIGHT * lob) / (1.0 + LOBBYING_WEIGHT)
        return combined.clip(-1, 1)
