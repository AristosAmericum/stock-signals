"""Offline tests for SCOTUS party/disposition parsing + scorer (no network)."""
from datetime import datetime

import pandas as pd

from src.data.courtlistener import (_infer_direction, _split_parties,
                                     clusters_to_canonical)
from src.scoring.scotus import ScotusScorer

ASOF = datetime(2026, 6, 17)


class FakeResolver:
    """Resolve a name to a ticker if any mapped key is a substring of it."""
    def __init__(self, mapping):
        self.mapping = mapping

    def resolve(self, name):
        for key, tkr in self.mapping.items():
            if key.lower() in (name or "").lower():
                return tkr
        return None


def test_split_parties():
    assert _split_parties("Apple Inc. v. Pepper") == ("Apple Inc.", "Pepper")
    assert _split_parties("No separator here") == (None, None)


def test_infer_direction():
    assert _infer_direction("Judgment reversed and remanded") == 1
    assert _infer_direction("affirmed") == -1
    assert _infer_direction("petition dismissed") == 0


def test_reversed_favors_petitioner_affirmed_favors_respondent():
    results = [
        {"case_name": "Apple Inc. v. Epic Games", "date_filed": "2026-05-01",
         "disposition": "reversed"},
        {"case_name": "Doe v. Tesla Inc.", "date_filed": "2026-05-02",
         "disposition": "affirmed"},
    ]
    resolver = FakeResolver({"Apple": "AAPL", "Epic": "EPIC", "Tesla": "TSLA"})
    out = clusters_to_canonical(results, resolver)
    vals = dict(zip(out["ticker"], out["value"]))
    assert vals["AAPL"] == 1.0    # reversed -> petitioner favored
    assert vals["EPIC"] == -1.0   # reversed -> respondent disfavored
    assert vals["TSLA"] == 1.0    # affirmed -> respondent favored


def test_unknown_disposition_or_party_yields_nothing():
    results = [{"case_name": "Smith v. Jones", "date_filed": "2026-05-01",
                "disposition": "dismissed"}]
    out = clusters_to_canonical(results, FakeResolver({"Apple": "AAPL"}))
    assert out.empty


def test_disposition_fn_only_called_for_resolvable_parties():
    # In production the disposition (win/loss) text comes from a per-opinion
    # fetch; that fetch must happen ONLY for cases with a public-company party.
    calls = []

    def fake_disp(cluster):
        calls.append(cluster.get("case_name"))
        return "the judgment below is reversed"

    results = [
        {"case_name": "Apple Inc. v. Smith", "date_filed": "2026-05-01"},  # resolves
        {"case_name": "Doe v. Roe", "date_filed": "2026-05-02"},           # neither resolves
    ]
    out = clusters_to_canonical(results, FakeResolver({"Apple": "AAPL"}),
                                disposition_fn=fake_disp)
    assert calls == ["Apple Inc. v. Smith"]          # no fetch wasted on Doe v. Roe
    assert dict(zip(out["ticker"], out["value"]))["AAPL"] == 1.0  # reversed -> petitioner


def test_scotus_scorer_signs():
    df = pd.DataFrame([
        ("AAPL", "2026-06-10", 1.0),
        ("AAPL", "2026-06-12", 1.0),
        ("BADCO", "2026-06-10", -1.0),
    ], columns=["ticker", "date", "value"])
    s = ScotusScorer(180).score({"scotus": df}, ASOF)
    assert s["AAPL"] > 0 and s["BADCO"] < 0
    assert s.between(-1, 1).all()
