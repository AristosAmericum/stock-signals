"""Insider (SEC Form 4) signal: recency-weighted net buy/sell $ per ticker,
with a boost when multiple distinct insider transactions cluster on the buy
side within the window (cluster buys are a stronger bullish tell)."""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from .base import Scorer, recency_weight, tanh_normalize, within_lookback


class InsidersScorer(Scorer):
    name = "insiders"

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        df = frames.get("insiders")
        if df is None or df.empty:
            return self._empty()
        df = within_lookback(df, self.lookback_days, asof)
        if df.empty:
            return self._empty()
        w = recency_weight(df["date"], self.lookback_days, asof)
        weighted = df.assign(wv=df["value"] * w)
        net = weighted.groupby("ticker")["wv"].sum()
        # cluster boost: count of distinct buy transactions per ticker
        buys = df[df["value"] > 0]
        n_buys = buys.groupby("ticker").size().reindex(net.index).fillna(0)
        boost = 1.0 + 0.10 * np.clip(n_buys - 1, 0, 5)  # up to +50%
        return tanh_normalize(net * boost, center=0.0)
