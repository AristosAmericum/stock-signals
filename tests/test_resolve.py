"""Offline tests for the SEC EDGAR name->ticker resolver (no network)."""
import pandas as pd

from src.data.resolve import TickerResolver, normalize_name


def _resolver(tmp_path, monkeypatch):
    df = pd.DataFrame([
        {"ticker": "AAPL", "title": "Apple Inc."},
        {"ticker": "META", "title": "Meta Platforms, Inc."},
        {"ticker": "PEP", "title": "PepsiCo, Inc."},
        {"ticker": "JPM", "title": "JPMorgan Chase & Co."},
    ])
    r = TickerResolver(cache_dir=tmp_path, threshold=85)
    monkeypatch.setattr(r, "_download", lambda: df)  # no network
    return r


def test_normalize_strips_suffixes_and_punctuation():
    assert normalize_name("Meta Platforms, Inc.") == "meta platforms"
    assert normalize_name("Apple Inc.") == "apple"
    assert normalize_name("JPMorgan Chase & Co.") == "jpmorgan chase"
    assert normalize_name("") == ""


def test_resolve_exact_matches(tmp_path, monkeypatch):
    r = _resolver(tmp_path, monkeypatch)
    assert r.resolve("Apple Inc.") == "AAPL"
    assert r.resolve("Apple") == "AAPL"              # suffix-stripped exact
    assert r.resolve("Meta Platforms, Inc.") == "META"
    assert r.resolve("PepsiCo") == "PEP"


def test_resolve_rejects_unknown(tmp_path, monkeypatch):
    r = _resolver(tmp_path, monkeypatch)
    assert r.resolve("Totally Unrelated Person") is None
    assert r.resolve("") is None


def test_resolve_many_drops_misses(tmp_path, monkeypatch):
    r = _resolver(tmp_path, monkeypatch)
    out = r.resolve_many(["Apple Inc.", "Nobody At All", "PepsiCo"])
    assert out == {"Apple Inc.": "AAPL", "PepsiCo": "PEP"}
