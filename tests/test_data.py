"""Data-layer tests that need no network: status classification + attrs.

These lock in the silent-gating fix — a 403 (no subscription) must classify
differently from a 200-with-no-rows, even though both yield an empty frame.
"""
from src.data.quiver import (
    STATUS_EMPTY,
    STATUS_GATED,
    STATUS_MISSING,
    STATUS_OK,
    STATUS_UNAVAILABLE,
    _classify,
    normalize_offexchange,
)


def test_classify_distinguishes_gated_from_empty():
    assert _classify(200, is_empty=False) == STATUS_OK
    assert _classify(200, is_empty=True) == STATUS_EMPTY      # real, just no rows
    assert _classify(403, is_empty=True) == STATUS_GATED      # no subscription
    assert _classify(401, is_empty=True) == STATUS_GATED
    assert _classify(404, is_empty=True) == STATUS_MISSING    # endpoint gone
    assert _classify(429, is_empty=True) == STATUS_UNAVAILABLE  # throttled
    assert _classify(500, is_empty=True) == STATUS_UNAVAILABLE
    assert _classify(None, is_empty=True) == STATUS_UNAVAILABLE  # non-JSON body


def test_classify_data_wins_over_status():
    # If we actually got rows, it's OK regardless of an odd status code.
    assert _classify(404, is_empty=False) == STATUS_OK


def test_normalizer_on_empty_input_is_safe():
    import pandas as pd
    out = normalize_offexchange(pd.DataFrame())
    assert out.empty and list(out.columns) == ["ticker", "date", "value"]
