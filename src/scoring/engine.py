"""Scoring engine: run all configured scorers, blend into a weighted composite,
rank tickers. Weights and per-signal lookbacks come from config.yaml so the
scoring logic can be tuned without code changes.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from .attention import AttentionScorer
from .congress import CongressScorer
from .gov import GovScorer
from .gov_calendar import GovCalendarScorer
from .insiders import InsidersScorer
from .legislation import LegislationScorer
from .offexchange import OffExchangeScorer
from .scotus import ScotusScorer

# Every available scorer, by config name. A scorer only RUNS if it has a
# non-zero weight in config.yaml (see build_scorers), so gated/unavailable
# signals are disabled simply by leaving their weight at 0 — the class stays
# registered and ready to re-enable.
SCORER_CLASSES = {
    "congress": CongressScorer,
    "insiders": InsidersScorer,        # plan-gated — disabled via weight 0
    "gov": GovScorer,
    "offexchange": OffExchangeScorer,
    "attention": AttentionScorer,      # plan-gated (wsb+wiki) — disabled via weight 0
    "scotus": ScotusScorer,            # NEW (CourtListener) — disabled via weight 0
    "legislation": LegislationScorer,  # NEW (Congress.gov) — disabled via weight 0
    "gov_calendar": GovCalendarScorer, # NEW (Congress.gov meetings/hearings) — weight 0
}


def build_scorers(scoring_cfg: dict) -> dict[str, object]:
    """Instantiate scorers that have a non-zero weight, with their lookbacks."""
    weights = scoring_cfg.get("weights", {}) or {}
    lookbacks = scoring_cfg.get("lookback_days", {}) or {}
    scorers = {}
    for name, cls in SCORER_CLASSES.items():
        if float(weights.get(name, 0)) != 0:
            scorers[name] = cls(lookback_days=int(lookbacks.get(name, 90)))
    return scorers


def score_universe(
    frames: dict[str, pd.DataFrame],
    scoring_cfg: dict,
    asof: datetime | None = None,
) -> pd.DataFrame:
    """Return a DataFrame indexed by ticker: one column per signal + 'composite',
    sorted by composite descending."""
    weights = scoring_cfg.get("weights", {}) or {}
    scorers = build_scorers(scoring_cfg)

    sub: dict[str, pd.Series] = {}
    for name, scorer in scorers.items():
        s = scorer.score(frames, asof)
        if s is not None and not s.empty:
            sub[name] = s

    if not sub:
        return pd.DataFrame(columns=["composite"])

    mat = pd.DataFrame(sub)  # ticker index, signal columns; missing = NaN
    # weighted average over signals PRESENT for each ticker (missing signal !=
    # bearish — it just doesn't vote). Weight renormalized per row.
    w = pd.Series({k: float(weights.get(k, 0)) for k in mat.columns})
    present = mat.notna()
    wsum = (present * w).sum(axis=1)
    composite = (mat.fillna(0.0) * w).sum(axis=1) / wsum.replace(0, pd.NA)
    # Cross-confirmation floor: per-row renormalization means a ticker carrying
    # ONE saturated signal scores composite == that signal's raw value — which
    # put tanh-saturated single-signal microcaps at the top of every run. With
    # fewer than min_signals contributing there is no confirmation, so the
    # composite is zero conviction (subscores stay visible for inspection).
    min_signals = int(scoring_cfg.get("min_signals", 1))
    if min_signals > 1:
        composite = composite.where(present.sum(axis=1) >= min_signals, 0.0)
    out = mat.copy()
    out["composite"] = composite.fillna(0.0)
    return out.sort_values("composite", ascending=False)
