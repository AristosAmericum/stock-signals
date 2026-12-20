"""Network-free transform test for the `census_imports` loader.

The Census International Trade API returns a JSON ARRAY-OF-ARRAYS whose first row
is the header (variable names) and the rest are values. `tidy_census_json` must
turn that into the exact 6-column `import_flow` frame:
    hs_code, country, date, value_usd, qty, source
No network: we feed a synthetic Census response straight to the transform.
"""
import math

import pandas as pd

from src.dataset import census_imports as ci
from src.dataset.census_imports import IMPORT_FLOW_COLS, tidy_census_json


# A realistic Census response shape: header row first, then value rows. Note the
# query-param vars (COMM_LVL, I_COMMODITY, time) are appended to the header by the
# API, and the order is NOT the same as our `get=` order -> the transform must read
# by NAME, not position. Includes a blank/sentinel quantity and a (D) suppressed
# value to exercise the numeric cleaner.
_CENSUS_JSON = [
    ["GEN_VAL_MO", "GEN_QY1_MO", "CTY_CODE", "CTY_NAME", "COMM_LVL", "I_COMMODITY", "time"],
    ["12345678", "1000", "5700", "CHINA", "HS6", "330410", "2024-01"],
    ["987654", "", "4280", "GERMANY", "HS6", "330410", "2024-01"],
    ["55555", "(D)", "5880", "KOREA, SOUTH", "HS6", "330410", "2024-01"],
]


def test_tidy_census_json_shape_and_columns():
    df = tidy_census_json(_CENSUS_JSON)
    # Exactly the 6 target columns, in order.
    assert list(df.columns) == IMPORT_FLOW_COLS
    assert IMPORT_FLOW_COLS == ["hs_code", "country", "date", "value_usd", "qty", "source"]
    assert len(df) == 3


def test_tidy_census_json_values():
    df = tidy_census_json(_CENSUS_JSON).set_index("country")
    cn = df.loc["CHINA"]
    assert cn.hs_code == "330410"          # I_COMMODITY read by name
    assert cn.date == "2024-01-01"         # 'YYYY-MM' -> month-start
    assert cn.value_usd == 12345678.0      # string -> float
    assert cn.qty == 1000.0
    assert cn.source == "census"
    # Country name preferred over code.
    assert df.loc["GERMANY"].country if False else "GERMANY" in df.index


def test_tidy_census_json_blank_and_suppressed_numerics():
    df = tidy_census_json(_CENSUS_JSON).set_index("country")
    # Empty string quantity -> None/NaN, not a crash.
    assert math.isnan(df.loc["GERMANY"].qty)
    # (D) suppressed-disclosure sentinel -> None/NaN.
    assert math.isnan(df.loc["KOREA, SOUTH"].qty)


def test_tidy_census_json_fallback_hs_code_and_country_code():
    # A response WITHOUT I_COMMODITY/CTY_NAME columns -> use passed hs_code +
    # fall back to CTY_CODE for country.
    raw = [
        ["GEN_VAL_MO", "GEN_QY1_MO", "CTY_CODE", "time"],
        ["42", "7", "5700", "2024-02"],
    ]
    df = tidy_census_json(raw, hs_code="61")
    assert len(df) == 1
    row = df.iloc[0]
    assert row.hs_code == "61"             # fell back to the passed code
    assert row.country == "5700"           # fell back to CTY_CODE
    assert row.date == "2024-02-01"
    assert row.value_usd == 42.0 and row.qty == 7.0


def test_tidy_census_json_empty_and_malformed_inputs():
    # Header-only array -> empty, correctly-columned frame.
    header_only = tidy_census_json([["GEN_VAL_MO", "time"]])
    assert list(header_only.columns) == IMPORT_FLOW_COLS and header_only.empty
    # An HTML error page parsed to None (missing key) -> empty, no crash.
    assert tidy_census_json(None).empty
    # A dict (unexpected body) -> empty, no crash.
    assert tidy_census_json({"error": "boom"}).empty
    # An empty list -> empty.
    assert tidy_census_json([]).empty


def test_tidy_census_json_drops_keyless_rows_and_dedupes():
    raw = [
        ["GEN_VAL_MO", "GEN_QY1_MO", "CTY_NAME", "I_COMMODITY", "time"],
        ["10", "1", "CHINA", "330410", "2024-01"],
        ["10", "1", "CHINA", "330410", "2024-01"],  # exact dup on the natural key
        ["99", "9", "CHINA", "330410", ""],          # no date -> dropped
    ]
    df = tidy_census_json(raw)
    # One unique (hs_code, country, date) row survives.
    assert len(df) == 1
    assert df.iloc[0].date == "2024-01-01"


def test_comm_lvl_inference():
    assert ci._comm_lvl("61") == "HS2"
    assert ci._comm_lvl("3304") == "HS4"
    assert ci._comm_lvl("330410") == "HS6"
    assert ci._comm_lvl("3304100000") == "HS10"


def test_months_back():
    ms = ci._months_back(3)
    assert len(ms) == 3
    # All 'YYYY-MM' and strictly descending (most recent first).
    assert all(len(m) == 7 and m[4] == "-" for m in ms)
    assert ms == sorted(ms, reverse=True)
