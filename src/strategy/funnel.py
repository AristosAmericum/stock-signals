"""Anticipatory funnel — candidate selection.

The funnel narrows the universe stage by stage: (1) gov-calendar picks the hot
SECTORS, then later phases add news -> social-mention -> sentiment gates that whittle
to specific names. Phase 1 implements the selection contract used by the paper book:
rank the scored universe and take the names that clear the bar.

`rank_candidates` is the single, pure entry point so the paper book, the live
`decide()` path, and tests all narrow the universe the same way. Phases 2-4 add
their gates as filters over the same candidate list (a `gates=[...]` hook), keeping
this the one place "what do we consider buying" is defined.
"""
from __future__ import annotations

import pandas as pd


def rank_candidates(scores: pd.DataFrame, top_n: int = 10,
                    min_composite: float = 0.0, gates=None) -> list[str]:
    """Ordered buy candidates: composite > min_composite, top_n, best first.

    `gates` (optional) is a list of callables `set[str] -> set[str]` applied in
    order to progressively narrow the candidate set — the hook Phases 2-4
    (news/social/sentiment) plug into. None = Stage-1 selection only.
    """
    if scores is None or scores.empty or "composite" not in scores.columns:
        return []
    c = scores["composite"]
    ranked = c[c > float(min_composite)].sort_values(ascending=False)
    cands = list(ranked.head(int(top_n)).index)
    for gate in (gates or []):
        kept = set(gate(set(cands)))
        cands = [t for t in cands if t in kept]  # preserve rank order
    return [str(t).upper() for t in cands]
