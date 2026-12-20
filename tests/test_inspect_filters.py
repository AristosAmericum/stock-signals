"""Tests for the inspect CLI's smart-filter engine (`src.inspect.filters`).

No network: this is pure string/param construction over the in-process schema
(`src.storage.dataset_db.TABLES`). We assert on the exact clause text and the
bound-param list so a regression in operator parsing or column quoting is caught.
"""
from __future__ import annotations

import pytest

from src.inspect.filters import FilterError, allowed_keys, build_where


# ---- allowed_keys -----------------------------------------------------------

def test_allowed_keys_drops_id_and_uid_adds_virtuals_when_dated():
    keys = allowed_keys("trades")
    assert "uid" not in keys
    assert "id" not in keys
    assert "ticker" in keys and "txn_date" in keys
    # trades has a primary date column -> since/until are filterable.
    assert "since" in keys and "until" in keys


def test_allowed_keys_no_virtuals_when_table_undated():
    # member_committees has no date column in the primary-date map.
    keys = allowed_keys("member_committees")
    assert "since" not in keys and "until" not in keys
    assert "committee" in keys and "role" in keys


def test_allowed_keys_unknown_table_raises():
    with pytest.raises(FilterError):
        allowed_keys("nope_table")


# ---- empty / trivial --------------------------------------------------------

def test_empty_filters_returns_empty_clause():
    assert build_where("trades", {}) == ("", [])


# ---- text columns -----------------------------------------------------------

def test_text_contains_uses_like_collate_nocase():
    clause, params = build_where("securities", {"sector": "Tech"})
    assert clause == '"sector" LIKE ? COLLATE NOCASE'
    assert params == ["%Tech%"]


def test_text_exact_with_leading_equals():
    clause, params = build_where("trades", {"ticker": "=AAPL"})
    assert clause == '"ticker" = ? COLLATE NOCASE'
    assert params == ["AAPL"]


def test_raw_amount_is_text_not_numeric():
    # raw_amount must be treated as TEXT despite containing "amount".
    clause, params = build_where("trades", {"raw_amount": "1001"})
    assert clause == '"raw_amount" LIKE ? COLLATE NOCASE'
    assert params == ["%1001%"]


def test_txn_type_is_text_not_numeric():
    # `txn_type` must not be mistaken for numeric via the `pe` keyword substring.
    clause, params = build_where("trades", {"txn_type": "buy"})
    assert clause == '"txn_type" LIKE ? COLLATE NOCASE'
    assert params == ["%buy%"]


# ---- numeric columns --------------------------------------------------------

def test_numeric_greater_than_binds_a_number():
    clause, params = build_where("securities", {"market_cap": ">50000"})
    assert clause == '"market_cap" > ?'
    assert params == [50000]
    assert isinstance(params[0], int)


def test_numeric_gte_and_float():
    clause, params = build_where("securities", {"pe_ratio": ">=12.5"})
    assert clause == '"pe_ratio" >= ?'
    assert params == [12.5]
    assert isinstance(params[0], float)


def test_numeric_bare_value_is_equality():
    clause, params = build_where("trades", {"amount_min": "1000"})
    assert clause == '"amount_min" = ?'
    assert params == [1000]


def test_numeric_range_yields_two_params():
    clause, params = build_where("trades", {"amount_min": "10..20"})
    assert clause == '"amount_min" >= ? AND "amount_min" <= ?'
    assert params == [10, 20]


def test_numeric_less_than_equal():
    clause, params = build_where("securities", {"market_cap": "<=1000000"})
    assert clause == '"market_cap" <= ?'
    assert params == [1000000]


# ---- date columns -----------------------------------------------------------

def test_date_column_operator_binds_string():
    clause, params = build_where("security_prices", {"date": ">=2024-01-01"})
    assert clause == '"date" >= ?'
    assert params == ["2024-01-01"]
    assert isinstance(params[0], str)


def test_date_range_two_string_params():
    clause, params = build_where("trades", {"txn_date": "2024-01-01..2024-12-31"})
    assert clause == '"txn_date" >= ? AND "txn_date" <= ?'
    assert params == ["2024-01-01", "2024-12-31"]


# ---- virtual since/until ----------------------------------------------------

def test_since_until_map_to_trades_txn_date():
    clause, params = build_where("trades", {"since": "2024-01-01", "until": "2024-06-30"})
    assert clause == '"txn_date" >= ? AND "txn_date" <= ?'
    assert params == ["2024-01-01", "2024-06-30"]


def test_since_maps_to_security_prices_date():
    clause, params = build_where("security_prices", {"since": "2023-01-01"})
    assert clause == '"date" >= ?'
    assert params == ["2023-01-01"]


def test_since_on_undated_table_raises():
    with pytest.raises(FilterError):
        build_where("member_committees", {"since": "2024-01-01"})


# ---- errors -----------------------------------------------------------------

def test_unknown_key_raises_with_allowed_listed():
    with pytest.raises(FilterError) as exc:
        build_where("trades", {"bogus": "x"})
    msg = str(exc.value)
    # message must name the real allowed keys so the user can self-correct.
    assert "ticker" in msg


def test_unknown_table_raises():
    with pytest.raises(FilterError):
        build_where("nope_table", {"x": "1"})


# ---- composition ------------------------------------------------------------

def test_multiple_filters_and_join_in_order():
    clause, params = build_where(
        "trades",
        {"ticker": "=AAPL", "amount_min": ">1000", "since": "2024-01-01"},
    )
    assert clause == (
        '"ticker" = ? COLLATE NOCASE AND "amount_min" > ? AND "txn_date" >= ?'
    )
    assert params == ["AAPL", 1000, "2024-01-01"]
