"""Integration tests for the read-only inspection CLI (`src.inspect`).

The agent-built leaf modules (filters/picker/alias) have their own focused unit
tests; this file exercises the coupled spine — db, fuzzy, queries, render, and the
__main__ dispatch — against a temp reference.sqlite seeded through the real
`DatasetStore` schema (so the test DB can never drift from production's).
"""
from __future__ import annotations

import json
import sqlite3

import pandas as pd
import pytest

from src.inspect import db as dbmod
from src.inspect import filters, fuzzy, queries, render
from src.inspect.__main__ import main
from src.storage.dataset_db import DatasetStore


@pytest.fixture
def ref_db(tmp_path):
    """A tiny but real reference.sqlite: two members, two securities, trades,
    committees/holdings/contacts/interactions, a price series, and lobbying."""
    path = tmp_path / "reference.sqlite"
    store = DatasetStore(path)
    store.upsert_frame("members", pd.DataFrame([
        {"bioguide_id": "B001236", "full_name": "John Boozman", "last_name": "Boozman",
         "party": "R", "chamber": "S", "state": "AR", "years_serving": 25},
        {"bioguide_id": "P000197", "full_name": "Nancy Pelosi", "last_name": "Pelosi",
         "party": "D", "chamber": "H", "state": "CA", "district": "11"},
    ]))
    store.upsert_frame("securities", pd.DataFrame([
        {"ticker": "NVDA", "name": "NVIDIA CORP", "sector": "Electronic Technology",
         "industry": "Semiconductors", "market_cap": 5e12, "in_sp500": 1, "in_nasdaq100": 1},
        {"ticker": "AAPL", "name": "Apple Inc.", "sector": "Electronic Technology",
         "industry": "Telecom Equipment", "market_cap": 4e12, "in_sp500": 1},
    ]))
    store.upsert_frame("trades", pd.DataFrame([
        {"bioguide_id": "B001236", "ticker": "NVDA", "txn_type": "buy", "txn_date": "2026-01-05",
         "amount_min": 1001, "amount_max": 15000, "raw_amount": "$1,001 - $15,000",
         "disclosure_lag_days": 3},
        {"bioguide_id": "P000197", "ticker": "NVDA", "txn_type": "buy", "txn_date": "2025-06-01",
         "amount_min": 100001, "amount_max": 250000, "raw_amount": "$100,001 - $250,000",
         "disclosure_lag_days": 30},
        {"bioguide_id": "B001236", "ticker": "AAPL", "txn_type": "sell", "txn_date": "2026-02-01",
         "amount_min": 1001, "amount_max": 15000, "raw_amount": "$1,001 - $15,000",
         "disclosure_lag_days": 10},
    ]))
    store.upsert_frame("member_committees", pd.DataFrame([
        {"bioguide_id": "B001236", "committee": "Senate Committee on Appropriations", "role": None},
    ]))
    store.upsert_frame("member_holdings", pd.DataFrame([
        {"bioguide_id": "B001236", "ticker": "NVDA", "shares": 100, "value_usd": 50000,
         "as_of": "2026-01-01"},
    ]))
    store.upsert_frame("member_contacts", pd.DataFrame([
        {"bioguide_id": "B001236", "counterparty_type": "member", "counterparty_id": "M000934",
         "counterparty_name": "Sen. Moran, Jerry [R-KS]", "source": "cosponsor",
         "first_seen": "2025-01-16", "last_seen": "2026-06-11", "interaction_count": 11},
    ]))
    store.upsert_frame("member_interactions", pd.DataFrame([
        {"bioguide_id": "B001236", "source": "cosponsor", "kind": "cosponsor",
         "counterparty_type": "member", "counterparty_id": "M000934",
         "counterparty_name": "Sen. Moran, Jerry [R-KS]", "date": "2025-01-16"},
        {"bioguide_id": "B001236", "source": "lobbying", "kind": "lobby_contact",
         "counterparty_type": "org", "counterparty_id": "acme", "counterparty_name": "Acme",
         "date": "2024-03-01", "ticker": "NVDA"},
    ]))
    store.upsert_frame("security_prices", pd.DataFrame([
        {"ticker": "NVDA", "date": d, "open": o, "high": o + 2, "low": o - 2, "close": o + 1,
         "volume": 1000 + i}
        for i, (d, o) in enumerate([("2026-06-15", 200), ("2026-06-16", 201),
                                    ("2026-06-17", 203), ("2026-06-18", 204)])
    ]))
    store.upsert_frame("lobbying", pd.DataFrame([
        {"ticker": "NVDA", "date": "2026-04-20", "amount": 60000, "client": "NVIDIA",
         "registrant": "THE VOGEL GROUP", "source": "quiver_hist"},
    ]))
    # Fold the WAL back into the main db so a read-only opener sees everything.
    rw = sqlite3.connect(path)
    rw.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    rw.close()
    return path


@pytest.fixture
def conn(ref_db):
    c = dbmod.connect(ref_db)
    yield c
    c.close()


# ----- db: read-only enforcement ---------------------------------------
def test_connect_is_read_only(conn):
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO trades (ticker) VALUES ('X')")


def test_connect_missing_db_is_friendly(tmp_path):
    with pytest.raises(dbmod.InspectError) as e:
        dbmod.connect(tmp_path / "nope.sqlite")
    assert "src.dataset.build" in str(e.value)


# ----- fuzzy ------------------------------------------------------------
def test_resolve_member_exact_bioguide(conn):
    hits = fuzzy.resolve_member(conn, "b001236")
    assert hits[0].id == "B001236" and hits[0].score == 100.0


def test_resolve_member_surname_typo(conn):
    assert fuzzy.resolve_member(conn, "boozman")[0].id == "B001236"
    assert fuzzy.resolve_member(conn, "pelosi")[0].id == "P000197"


def test_resolve_ticker_exact_and_fuzzy(conn):
    assert fuzzy.resolve_ticker(conn, "nvda")[0].id == "NVDA"
    assert fuzzy.resolve_ticker(conn, "nvidia")[0].id == "NVDA"


def test_search_is_typed(conn):
    hits = fuzzy.search(conn, "boozman", limit=5)
    top = hits[0]
    assert top.type == "member" and top.id == "B001236"


# ----- queries ----------------------------------------------------------
def test_member_card_aggregates(conn):
    card = queries.member_card(
        conn, "B001236",
        committee_sectors={"Appropriations": ["defense", "industrial"]})
    assert card.member["full_name"] == "John Boozman"
    assert card.trade_count == 2
    assert card.sectors == ["defense", "industrial"]
    assert card.holdings[0]["ticker"] == "NVDA"
    assert card.contacts[0]["counterparty_name"].startswith("Sen. Moran")


def test_ticker_card_price_and_traders(conn):
    card = queries.ticker_card(conn, "NVDA")
    assert card.trader_count == 2
    assert card.lobby_count == 1
    assert card.price["last_close"] == 205  # last day's close = open+1 = 204+1
    assert card.price["rows"] == 4


def test_sphere_view_edges_by_source(conn):
    view = queries.sphere_view(conn, "B001236")
    assert view.total_edges == 2
    by = {r["source"]: r["n"] for r in view.edges_by_source}
    assert by == {"cosponsor": 1, "lobbying": 1}


def test_browse_with_filter_and_count(conn):
    where, params = filters.build_where("trades", {"ticker": "NVDA"})
    cols, rows = queries.browse(conn, "trades", where, params, limit=10)
    assert "ticker" in cols
    assert len(rows) == 2
    assert queries.count(conn, "trades", where, params) == 2


def test_browse_unknown_table(conn):
    with pytest.raises(dbmod.InspectError):
        queries.browse(conn, "not_a_table", "", [])


# ----- render -----------------------------------------------------------
def test_emit_json_roundtrip(capsys):
    render.emit_json({"a": 1, "b": [1, 2]})
    assert json.loads(capsys.readouterr().out) == {"a": 1, "b": [1, 2]}


def test_emit_csv_shape(capsys):
    render.emit_csv(["x", "y"], [{"x": 1, "y": None}, {"x": 2, "y": "z"}])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "x,y" and lines[1] == "1," and lines[2] == "2,z"


# ----- __main__ dispatch ------------------------------------------------
def test_main_ticker_json(ref_db, capsys):
    rc = main(["--db", str(ref_db), "ticker", "NVDA", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["security"]["ticker"] == "NVDA"


def test_main_table_shorthand_csv(ref_db, capsys):
    rc = main(["--db", str(ref_db), "table", "trades", "--ticker", "NVDA", "--csv"])
    out = capsys.readouterr().out
    assert rc == 0 and out.count("NVDA") == 2  # two NVDA trades, header has no NVDA


def test_main_query_rejects_writes(ref_db, capsys):
    assert main(["--db", str(ref_db), "query", "DELETE FROM trades"]) == 1


def test_main_query_select_ok(ref_db, capsys):
    rc = main(["--db", str(ref_db), "query", "SELECT COUNT(*) n FROM trades", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out[0]["n"] == 3


def test_main_bad_filter_key(ref_db, capsys):
    assert main(["--db", str(ref_db), "table", "trades", "--nope", "x"]) == 1
