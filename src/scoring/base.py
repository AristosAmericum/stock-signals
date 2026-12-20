"""Scorer interface + shared normalization utilities.

Each Scorer turns one or more canonical Quiver frames (ticker/date/value) into a
per-ticker score in [-1, 1], where positive is bullish. Scores are decoupled
from raw API shapes and are pure functions of their input frames, which makes
them straightforward to unit-test on fixtures.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd


def recency_weight(dates: pd.Series, lookback_days: int, asof: datetime | None = None) -> pd.Series:
    """Exponential-decay weight in (0, 1]; full weight today, ~1/e at lookback."""
    asof = asof or datetime.now(timezone.utc).replace(tzinfo=None)
    age = (pd.Timestamp(asof) - pd.to_datetime(dates)).dt.total_seconds() / 86400.0
    age = age.clip(lower=0)
    tau = max(lookback_days, 1)
    return np.exp(-age / tau)


def within_lookback(df: pd.DataFrame, lookback_days: int, asof: datetime | None = None) -> pd.DataFrame:
    if df.empty:
        return df
    asof = asof or datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = pd.Timestamp(asof) - pd.Timedelta(days=lookback_days)
    return df[pd.to_datetime(df["date"]) >= cutoff]


def tanh_normalize(s: pd.Series, center: float = 0.0) -> pd.Series:
    """Map a per-ticker raw Series to [-1, 1] via tanh of a robust z-score.

    Centered at `center` (0 keeps sign meaningful — e.g. net selling stays
    negative even if every name is selling). Scale uses MAD (fallback std);
    if there is no spread, returns all zeros.
    """
    if s is None or len(s) == 0:
        return pd.Series(dtype=float)
    x = s.astype(float)
    centered = x - center
    mad = (x - x.median()).abs().median()
    scale = mad * 1.4826 if mad and mad > 0 else x.std(ddof=0)
    if not scale or scale <= 0 or np.isnan(scale):
        return pd.Series(0.0, index=x.index)
    return pd.Series(np.tanh(centered / scale), index=x.index)


class Scorer:
    name: str = "base"

    def __init__(self, lookback_days: int = 90):
        self.lookback_days = lookback_days

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        """Return Series indexed by ticker, values in [-1, 1]. Empty if no data."""
        raise NotImplementedError

    @staticmethod
    def _empty() -> pd.Series:
        return pd.Series(dtype=float)
