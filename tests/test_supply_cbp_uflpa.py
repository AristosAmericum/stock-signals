"""Network-free transform tests for the `cbp_uflpa` loader.

The CBP UFLPA stats source is a JS Tableau dashboard with no CSV/JSON feed, so the
loader's tested core is the pure transform `to_sentiment` (CBP enforcement records
-> security_sentiment rows) plus `extract_records_from_html` (best-effort sector
scrape). Both run with zero network, mirroring tests/test_dataset.py. Asserts:
  - tidy frame has EXACTLY the 5 security_sentiment columns, signed -1 (bearish)
  - a record fans out to one row per pure-play ticker mapped to its sector
  - loose sector matching ("Apparel/Textiles/Footwear" -> map key "apparel")
  - unmapped sectors contribute nothing; period date normalized to ISO
  - extract_records_from_html finds named high-priority sectors; empty -> []
"""
from src.dataset import cbp_uflpa as cu

SECTOR_MAP = {"apparel": ["NKE", "LULU"], "polysilicon": ["FSLR"]}


def test_tidy_has_exactly_five_columns_and_bearish_sign():
    df = cu.to_sentiment(
        [{"sector": "Apparel", "period": "2026-03-01", "shipment_value": 1000}],
        SECTOR_MAP)
    assert list(df.columns) == ["ticker", "date", "source", "signed_value", "detail"]
    assert set(df["ticker"]) == {"NKE", "LULU"}          # fans out per mapped ticker
    assert (df["signed_value"] == -1).all()              # every record is bearish
    assert (df["source"] == "cbp_uflpa").all()
    assert (df["date"] == "2026-03-01").all()            # period -> ISO
    assert df["detail"].str.contains("shipment_value=1000").all()


def test_loose_sector_substring_match():
    # A combined label still matches the "apparel" map key.
    df = cu.to_sentiment([{"sector": "Apparel/Textiles/Footwear"}], SECTOR_MAP)
    assert set(df["ticker"]) == {"NKE", "LULU"}


def test_unmapped_sector_contributes_nothing():
    df = cu.to_sentiment([{"sector": "Red Dates"}], SECTOR_MAP)
    assert df.empty
    assert list(df.columns) == cu.SENT_COLS


def test_multiple_records_and_sectors():
    df = cu.to_sentiment([
        {"sector": "Apparel", "period": "2026-01-15"},
        {"sector": "Polysilicon", "period": "2026-02-20"},
    ], SECTOR_MAP)
    by_tic = dict(zip(df["ticker"], df["date"]))
    assert by_tic["FSLR"] == "2026-02-20"
    assert by_tic["NKE"] == "2026-01-15"


def test_extract_records_from_html_finds_named_sectors():
    html = "<p>CBP detained cotton and polysilicon shipments this quarter.</p>"
    recs = cu.extract_records_from_html(html)
    sectors = {r["sector"] for r in recs}
    assert sectors == {"cotton", "polysilicon"}
    # empty / no-match HTML degrades to [] (loader then stages empty, no crash)
    assert cu.extract_records_from_html("") == []
    assert cu.extract_records_from_html("nothing relevant here") == []


def test_empty_and_garbage_input_is_safe():
    import pandas as pd
    empty = cu.to_sentiment([], SECTOR_MAP)
    assert list(empty.columns) == cu.SENT_COLS and empty.empty
    # records with no sector key are skipped, never fatal
    junk = cu.to_sentiment([{"period": "2026-01-01"}, {}], SECTOR_MAP)
    assert junk.empty
    assert isinstance(empty, pd.DataFrame)
