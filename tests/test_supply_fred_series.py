"""Network-free transform test for the fred_series loader.

Exercises `observations_to_rows` on a synthetic FRED `/series/observations`
JSON body (the exact shape the API returns). The transform is the loader's gate:
it asserts the staged-frame column contract (series_id, source, date, value,
unit), that a missing observation (FRED's literal ".") is dropped, and that a
value round-trips as a float. No API key, no network.
"""
import math

import pandas as pd

from src.dataset.fred_series import COMMODITY_COLS, observations_to_rows


# Synthetic FRED /series/observations body: two real obs + one missing-value
# hole (FRED writes "." for a gap) that must be dropped, plus extra realtime_*
# fields the real API includes and we ignore.
_FRED_JSON = {
    "realtime_start": "2026-06-20",
    "realtime_end": "2026-06-20",
    "observation_start": "2025-01-01",
    "observation_end": "2025-03-01",
    "units": "lin",
    "count": 3,
    "observations": [
        {"realtime_start": "2026-06-20", "realtime_end": "2026-06-20",
         "date": "2025-01-01", "value": "211.345"},
        {"realtime_start": "2026-06-20", "realtime_end": "2026-06-20",
         "date": "2025-02-01", "value": "."},  # missing -> dropped
        {"realtime_start": "2026-06-20", "realtime_end": "2026-06-20",
         "date": "2025-03-01", "value": "213.900"},
    ],
}


def test_observations_to_rows_columns_and_values():
    df = observations_to_rows(_FRED_JSON, "WPU061403997", "index")

    # exact column contract for the commodity_series target table
    assert list(df.columns) == COMMODITY_COLS
    assert COMMODITY_COLS == ["series_id", "source", "date", "value", "unit"]

    # the "." hole is dropped; two real observations survive
    assert len(df) == 2
    assert df["date"].tolist() == ["2025-01-01", "2025-03-01"]

    # constant stamps
    assert (df["series_id"] == "WPU061403997").all()
    assert (df["source"] == "fred").all()
    assert (df["unit"] == "index").all()

    # a value round-trips as a float
    first = df.iloc[0]
    assert isinstance(first["value"], float)
    assert math.isclose(first["value"], 211.345)
    assert math.isclose(df.iloc[1]["value"], 213.900)


def test_observations_to_rows_empty_and_malformed():
    # missing / malformed bodies degrade to an empty schema-carrying frame
    for bad in (None, {}, {"observations": None}, {"observations": []}, []):
        df = observations_to_rows(bad, "X", "index")
        assert df.empty
        assert list(df.columns) == COMMODITY_COLS


def test_observations_to_rows_dedupes_on_series_date():
    payload = {"observations": [
        {"date": "2025-01-01", "value": "1.0"},
        {"date": "2025-01-01", "value": "2.0"},  # same (series, date) -> last wins
    ]}
    df = observations_to_rows(payload, "S1", "usd")
    assert len(df) == 1
    assert df.iloc[0]["value"] == 2.0
