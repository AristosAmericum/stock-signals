"""Off-exchange short-volume signal — CONTRARIAN.

A high off-exchange short ratio means a lot of selling pressure / bets against a
name. We treat that contrarian: heavy short pressure is scored BEARISH (the raw
ratio is normalized and then NEGATED).

This used to live inside the AttentionScorer, blended with WSB + Wikipedia
"retail attention". It was split out because off-exchange short volume is the
only one of those three datasets this subscription can actually query — keeping
it separate means the live composite is built from a clean, fully-available
signal instead of an attention score silently reduced to just this component.
The WSB/Wikipedia momentum still lives in AttentionScorer for when those
datasets become available again.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .base import Scorer, tanh_normalize, within_lookback


class OffExchangeScorer(Scorer):
    name = "offexchange"

    def score(self, frames: dict[str, pd.DataFrame], asof: datetime | None = None) -> pd.Series:
        offex = frames.get("offexchange")
        if offex is None or offex.empty:
            return self._empty()
        o = within_lookback(offex, self.lookback_days, asof)
        if o.empty:
            return self._empty()
        # Mean short ratio per ticker over the window, normalized around the
        # cross-sectional median (so "more short than the typical name" is what
        # registers), then negated so HIGH short pressure -> NEGATIVE score.
        mean_ratio = o.groupby("ticker")["value"].mean()
        return (-tanh_normalize(mean_ratio, center=float(mean_ratio.median()))).clip(-1, 1)
