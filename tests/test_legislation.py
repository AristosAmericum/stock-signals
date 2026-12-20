"""Offline tests for bill-event parsing, sector expansion, and scorer."""
from datetime import datetime

import pandas as pd

from src.data.congress_gov import bills_to_events, legislation_canonical
from src.scoring.legislation import LegislationScorer

ASOF = datetime(2026, 6, 17)


def test_bills_to_events_keeps_only_advanced():
    bills = [
        {"latestAction": {"actionDate": "2026-06-01", "text": "Passed House"},
         "policyArea": {"name": "Health"}},
        {"latestAction": {"actionDate": "2026-06-02", "text": "Introduced in House"},
         "policyArea": {"name": "Health"}},
        {"latestAction": {"actionDate": "2026-06-03", "text": "Became Public Law No: 119-1"},
         "policyArea": {"name": "Energy"}},
    ]
    ev = bills_to_events(bills)
    assert list(ev["policy_area"]) == ["Health", "Energy"]  # introduced one dropped
    assert pd.api.types.is_datetime64_any_dtype(ev["date"])


def test_legislation_canonical_tilts_matching_sector():
    events = pd.DataFrame([{"date": pd.Timestamp("2026-06-01"), "policy_area": "Health"}])
    policy_sectors = {"Health": {"sectors": ["healthcare", "pharma"], "sign": 1}}
    ticker_sectors = {"PFE": "Healthcare", "XOM": "Energy"}
    out = legislation_canonical(events, policy_sectors, ticker_sectors)
    assert set(out["ticker"]) == {"PFE"}
    assert out["value"].iloc[0] == 1.0


def test_legislation_canonical_empty_inputs():
    assert legislation_canonical(pd.DataFrame(), {}, {}).empty
    events = pd.DataFrame([{"date": pd.Timestamp("2026-06-01"), "policy_area": "Health"}])
    assert legislation_canonical(events, {}, {"PFE": "Healthcare"}).empty


def test_legislation_scorer_signs():
    df = pd.DataFrame([
        ("PFE", "2026-06-10", 1.0),
        ("PFE", "2026-06-12", 1.0),
        ("XOM", "2026-06-10", -1.0),
    ], columns=["ticker", "date", "value"])
    s = LegislationScorer(90).score({"legislation": df}, ASOF)
    assert s["PFE"] > 0 and s["XOM"] < 0
