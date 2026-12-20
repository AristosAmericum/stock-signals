"""Retail-attention signal: WSB mention momentum + Wikipedia view momentum.

Rising chatter / page views = bullish. Both datasets measure a raw attention
LEVEL, which the _momentum helper turns into a trend (recent-half mean vs
older-half mean), so it's the change in attention that scores, not the level.

NOTE: off-exchange short volume used to be blended in here (contrarian). It was
split into its own OffExchangeScorer because it's the only one of these signals
the current subscription can query — see src/scoring/offexchange.py. Both WSB
and Wikipedia are presently plan-gated, so this scorer is wired up but disabled
via weight 0 in config.yaml; flip its weight to re-enable once available.
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from .base import Scorer, tanh_normalize, within_lookback


def _momentum(df: pd.DataFrame, lookback_days: int, asof) -> pd.Series:
    """Per-ticker momentum: recent-half mean vs older-half mean, % change."""
    if df is None or df.empty:
        return pd.Series(dtype=float)
    df = within_lookback(df, lookback_days, asof)
    if df.empty:
        return pd.Series(dtype=float)
    asof_ts = pd.Timestamp(asof) if asof else pd.Timestamp.utcnow().tz_localize(None)
    mid = asof_ts - pd.Timedelta(days=lookback_days / 2)
    d = pd.to_datetime(df["date"])
    recent = df[d >= mid].groupby("ticker")["value"].mean()
    older = df[d < mid].groupby("ticker")["value"].mean()
    idx = recent.index.union(older.index)
    recent = recent.reindex(idx).fillna(0.0)
    older = older.reindex(idx)
    # if no older baseline, momentum is neutral (0) rather than infinite
    mom = (recent - older) / (older.abs() + 1.0)
    mom = mom.where(older.notna(), 0.0)
    return tanh_normalize(mom, center=0.0)


class AttentionScorer(Scorer):
    name = "attention"

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        wsb = _momentum(frames.get("wsb"), self.lookback_days, asof)
        wiki = _momentum(frames.get("wikipedia"), self.lookback_days, asof)

        # Average whichever attention components are present (a missing dataset
        # just doesn't vote rather than dragging the score toward 0).
        parts = [p for p in (wsb, wiki) if not p.empty]
        if not parts:
            return self._empty()
        idx = parts[0].index
        for p in parts[1:]:
            idx = idx.union(p.index)
        stacked = pd.concat([p.reindex(idx) for p in parts], axis=1)
        return stacked.mean(axis=1, skipna=True).clip(-1, 1)
