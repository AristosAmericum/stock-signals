"""Offline tests for committee mapping + committee-tagging enrichment."""
import pandas as pd
import pytest

from src.data.congress_gov import build_committee_map
from src.signals.congress_committee import apply_committee_weights, sectors_for_committees


def test_build_committee_map_keys_by_bioguide():
    committees = [{
        "thomas_id": "HSBA",
        "name": "House Committee on Financial Services",
        "subcommittees": [{"thomas_id": "01", "name": "Capital Markets"}],
    }]
    membership = {
        "HSBA": [{"bioguide": "A000001"}, {"bioguide": "B000002"}],
        "HSBA01": [{"bioguide": "A000001"}],
    }
    m = build_committee_map(membership, committees)
    assert "House Committee on Financial Services" in m["A000001"]
    assert "B000002" in m and "A000001" in m
    # subcommittee resolves to a name that still carries the parent committee
    assert any("Capital Markets" in c for c in m["A000001"])


def _raw(rows):
    return pd.DataFrame(rows)


def test_committee_member_trade_is_boosted():
    raw = _raw([
        {"Ticker": "JPM", "TransactionDate": "2026-06-10", "Transaction": "Purchase",
         "Amount": "10000", "BioGuideID": "A000001"},
        {"Ticker": "XOM", "TransactionDate": "2026-06-10", "Transaction": "Purchase",
         "Amount": "10000", "BioGuideID": "A000001"},
    ])
    member_committees = {"A000001": {"House Committee on Financial Services"}}
    committee_sectors = {"Financial Services": ["financial", "bank"]}
    ticker_sectors = {"JPM": "Financials", "XOM": "Energy"}
    out = apply_committee_weights(raw, member_committees, committee_sectors,
                                  ticker_sectors, multiplier=3.0)
    vals = dict(zip(out["ticker"], out["value"]))
    # JPM is in the member's committee jurisdiction (financial) -> 3x; XOM is not.
    assert vals["JPM"] == pytest.approx(3 * vals["XOM"])
    assert vals["JPM"] > 0 and vals["XOM"] > 0


def test_no_committee_context_falls_back_to_plain():
    raw = _raw([
        {"Ticker": "JPM", "TransactionDate": "2026-06-10", "Transaction": "Purchase",
         "Amount": "10000", "BioGuideID": "A000001"},
        {"Ticker": "XOM", "TransactionDate": "2026-06-10", "Transaction": "Sale",
         "Amount": "10000", "BioGuideID": "A000001"},
    ])
    out = apply_committee_weights(raw, {}, {}, {}, multiplier=3.0)
    vals = dict(zip(out["ticker"], out["value"]))
    assert vals["JPM"] == 10000.0   # buy, no boost
    assert vals["XOM"] == -10000.0  # sale, signed negative, no boost


def test_empty_raw_returns_empty():
    assert apply_committee_weights(pd.DataFrame(), {}, {}, {}).empty


# ----- sectors_for_committees -------------------------------------------

_COMMITTEE_SECTORS = {
    "Financial Services": ["financial", "bank", "insurance", "real estate"],
    "Armed Services": ["defense", "industrial", "aerospace"],
    "Health, Education, Labor, and Pensions": ["healthcare", "pharmaceutical", "biotech"],
    "Appropriations": ["defense", "aerospace", "healthcare", "industrial"],
}


def test_sectors_for_committees_financial_services():
    # Full committee name with subcommittee suffix; "Financial Services" is a substring
    result = sectors_for_committees(
        ["House Committee on Financial Services — Capital Markets"],
        _COMMITTEE_SECTORS)
    assert result == sorted(["financial", "bank", "insurance", "real estate"])


def test_sectors_for_committees_comma_key():
    # Key with commas — must be matched case-insensitively via substring
    result = sectors_for_committees(
        ["Senate Committee on Health, Education, Labor, and Pensions"],
        _COMMITTEE_SECTORS)
    assert result == sorted(["healthcare", "pharmaceutical", "biotech"])


def test_sectors_for_committees_unmapped():
    result = sectors_for_committees(
        ["House Committee on Rules"],
        _COMMITTEE_SECTORS)
    assert result == []


def test_sectors_for_committees_empty_input():
    assert sectors_for_committees([], _COMMITTEE_SECTORS) == []
    assert sectors_for_committees(None, _COMMITTEE_SECTORS) == []
