"""Network-free transform tests for the openfda_enforcement loader.

Mirrors the split-transform discipline of test_dataset.py: the fetch is separated
from `records_to_sentiment`, so the transform tests on a synthetic openFDA
enforcement JSON ({"results": [...]}) with no API access. Asserts the tidy frame
has exactly the 5 security_sentiment columns, that recalling_firm -> ticker
mapping works (and unmapped firms are dropped), and that every event is signed
bearish (-1).
"""
import pandas as pd

from src.dataset import openfda_enforcement as ofe


# Synthetic openFDA enforcement payload: two mappable firms (one drug, one with a
# corporate suffix), and one firm absent from the map (must be dropped).
_RESULTS = [
    {
        "recalling_firm": "Pfizer Inc.",
        "report_date": "20260115",
        "reason_for_recall": "Subpotent product",
        "classification": "Class II",
        "product_description": "Tablets",
    },
    {
        "recalling_firm": "General Mills Sales, Inc.",
        "report_date": "20260203",
        "reason_for_recall": "Undeclared allergen (milk)",
        "classification": "Class I",
    },
    {
        "recalling_firm": "Some Private Generic Co",  # not in the map -> dropped
        "report_date": "20260210",
        "reason_for_recall": "Mislabeling",
        "classification": "Class III",
    },
]


def test_records_to_sentiment_shape_mapping_and_sign():
    df = ofe.records_to_sentiment(_RESULTS, "openfda_drug",
                                  ofe.DEFAULT_FIRM_TICKER_MAP)

    # exactly the 5 security_sentiment columns, in order
    assert list(df.columns) == ["ticker", "date", "source", "signed_value", "detail"]
    assert list(df.columns) == ofe.SENT_COLS

    # unmapped firm dropped -> only the two mappable recalls survive
    assert len(df) == 2
    assert set(df["ticker"]) == {"PFE", "GIS"}

    # every recall is bearish
    assert (df["signed_value"] == -1).all()

    # report_date parsed YYYYMMDD -> YYYY-MM-DD
    pfe = df[df["ticker"] == "PFE"].iloc[0]
    assert pfe["date"] == "2026-01-15"
    assert pfe["source"] == "openfda_drug"
    # detail = reason | classification
    assert pfe["detail"] == "Subpotent product | Class II"


def test_map_firm_substring_and_misses():
    m = ofe.DEFAULT_FIRM_TICKER_MAP
    assert ofe.map_firm("PFIZER INC.", m) == "PFE"
    assert ofe.map_firm("baxter healthcare corporation", m) == "BAX"  # case-insensitive
    assert ofe.map_firm("Johnson & Johnson Consumer Inc.", m) == "JNJ"
    assert ofe.map_firm("Nobody Pharma LLC", m) is None
    assert ofe.map_firm("", m) is None
    assert ofe.map_firm(None, m) is None


def test_empty_results_yields_empty_typed_frame():
    df = ofe.records_to_sentiment([], "openfda_food", ofe.DEFAULT_FIRM_TICKER_MAP)
    assert df.empty
    assert list(df.columns) == ofe.SENT_COLS


def test_custom_firm_map_overrides_and_extends():
    results = [{"recalling_firm": "Acme Foods Co", "report_date": "20260301",
                "reason_for_recall": "Foreign material", "classification": "Class II"}]
    df = ofe.records_to_sentiment(results, "openfda_food", {"ACME FOODS": "ACME"})
    assert len(df) == 1 and df.iloc[0]["ticker"] == "ACME"
    assert df.iloc[0]["date"] == "2026-03-01"


def test_handles_missing_fields_gracefully():
    results = [{"recalling_firm": "Tyson Fresh Meats"}]  # no date/reason/class
    df = ofe.records_to_sentiment(results, "openfda_food", ofe.DEFAULT_FIRM_TICKER_MAP)
    assert len(df) == 1
    row = df.iloc[0]
    assert row["ticker"] == "TSN" and row["signed_value"] == -1
    assert pd.isna(row["date"]) or row["date"] is None
    assert pd.isna(row["detail"]) or row["detail"] is None
