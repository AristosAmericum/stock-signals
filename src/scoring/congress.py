"""Congressional-trading signal: recency-weighted net buy/sell $ per ticker."""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .base import Scorer, recency_weight, tanh_normalize, within_lookback


class CongressScorer(Scorer):
    name = "congress"

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        df = frames.get("congress")
        if df is None or df.empty:
            return self._empty()
        df = within_lookback(df, self.lookback_days, asof)
        if df.empty:
            return self._empty()
        w = recency_weight(df["date"], self.lookback_days, asof)
        weighted = df.assign(wv=df["value"] * w)
        net = weighted.groupby("ticker")["wv"].sum()
        return tanh_normalize(net, center=0.0)
