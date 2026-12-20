"""Tests for the Trump-family disclosure router (/api/family/*).

Follows the members/status-router test model: a tmp reference.sqlite seeded
through DatasetStore, the router's reference_db_path + get_config monkeypatched
AS IMPORTED BY the router module, everything read-only via a FastAPI TestClient.
"""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pandas as pd
from fastapi.testclient import TestClient

# padded CIKs exactly as they live in config.yaml (dataset.sec_persons); the
# router must match them against the UNPADDED insider_trades.insider_cik.
SEC_PERSONS = {
    "trump_jr":   {"name": "Donald Trump Jr.", "cik": "0002016181", "principal_id": "trump_jr"},
    "eric_trump": {"name": "Eric Trump",       "cik": "0002057754", "principal_id": "eric_trump"},
}


def _seed(store) -> None:
    store.upsert_frame("principals", pd.DataFrame([
        {"id": "trump",      "name": "Donald J. Trump", "role": "President"},
        {"id": "trump_jr",   "name": "Donald Trump Jr.", "role": "Family"},
        {"id": "eric_trump", "name": "Eric Trump",       "role": "Family"},
    ]))
    store.upsert_frame("principal_social", pd.DataFrame([
        {"principal_id": "trump",    "platform": "truth", "handle": "@realDonaldTrump"},
        {"principal_id": "trump_jr", "platform": "x",     "handle": "@DonaldJTrumpJr"},
    ]))
    store.upsert_frame("principal_filings", pd.DataFrame([
        {"principal_id": "trump", "person": "Donald J. Trump", "cik": None,
         "form": "278", "filed_date": "2025-06-13", "source": "oge",
         "title": "OGE Form 278e (2025 Annual)", "url": "https://oge.gov/278a"},
        {"principal_id": "trump", "person": "Donald J. Trump", "cik": None,
         "form": "278-T", "filed_date": "2025-08-01", "source": "oge",
         "title": "OGE Form 278-T", "url": "https://oge.gov/278t"},
        {"principal_id": "trump", "person": "Donald J. Trump", "cik": None,
         "form": "278", "filed_date": None, "source": "oge",
         "title": "OGE (undated label)", "url": "https://oge.gov/undated"},
        {"principal_id": "trump_jr", "person": "Donald Trump Jr.", "cik": "2016181",
         "form": "4", "filed_date": "2025-09-10", "source": "sec",
         "title": "Form 4 — GNTX", "url": "https://sec.gov/tjr4"},
        {"principal_id": "eric_trump", "person": "Eric Trump", "cik": "2057754",
         "form": "4", "filed_date": "2025-07-20", "source": "sec",
         "title": "Form 4 — DJT", "url": "https://sec.gov/et4"},
    ]))
    store.upsert_frame("principal_trades", pd.DataFrame([
        {"principal_id": "trump", "ticker": "DJT", "txn_type": "buy",
         "date": "2025-05-01", "amount": 1_000_000.0},
        {"principal_id": "trump", "ticker": "AAPL", "txn_type": "sell",
         "date": "2025-04-15", "amount": 50_000.0},
    ]))
    # insider_cik stored UNPADDED — the padded config CIK must still match.
    store.upsert_frame("insider_trades", pd.DataFrame([
        {"ticker": "GNTX", "issuer_cik": "0000355811", "insider_cik": "2016181",
         "insider_name": "Trump Donald Jr", "officer_title": "Director",
         "txn_code": "P", "txn_date": "2025-09-08", "filing_date": "2025-09-10",
         "shares": 100.0, "price": 30.0, "value": 3000.0, "accession": "acc-1",
         "source": "sec"},
        {"ticker": "GNTX", "issuer_cik": "0000355811", "insider_cik": "2016181",
         "insider_name": "Trump Donald Jr", "officer_title": None,
         "txn_code": "S", "txn_date": "2025-09-12", "filing_date": "2025-09-14",
         "shares": 50.0, "price": 32.0, "value": 1600.0, "accession": "acc-2",
         "source": "sec"},
        {"ticker": "DJT", "issuer_cik": "0001849635", "insider_cik": "2057754",
         "insider_name": "Trump Eric", "officer_title": "EVP",
         "txn_code": "P", "txn_date": "2025-07-18", "filing_date": "2025-07-20",
         "shares": 200.0, "price": 20.0, "value": 4000.0, "accession": "acc-3",
         "source": "sec"},
    ]))


def _client(tmp_path, monkeypatch, *, seed=True, sec_persons=SEC_PERSONS,
            db_exists=True) -> TestClient:
    from src.storage.dataset_db import DatasetStore
    from src.api.routers import family as familymod

    p = tmp_path / "ref.sqlite"
    if db_exists:
        store = DatasetStore(p)
        if seed:
            _seed(store)
    monkeypatch.setattr(familymod, "reference_db_path", lambda: p)
    monkeypatch.setattr(familymod, "get_config",
                        lambda: SimpleNamespace(dataset={"sec_persons": sec_persons}))
    from src.api.app import app
    return TestClient(app)


# --------------------------------------------------------------------------- #
# 1. summary
# --------------------------------------------------------------------------- #
def test_summary(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    r = c.get("/api/family/summary")
    assert r.status_code == 200
    members = {m["principal_id"]: m for m in r.json()}
    assert set(members) == {"trump", "trump_jr", "eric_trump"}

    trump = members["trump"]
    assert trump["cik"] is None                      # not in sec_persons config
    assert trump["role"] == "President"
    assert {s["platform"]: s["handle"] for s in trump["socials"]} == \
        {"truth": "@realDonaldTrump"}
    assert trump["filings_count"] == 3
    # latest = newest NON-NULL filed_date; the undated row must not win
    assert trump["latest_filing"]["filed_date"] == "2025-08-01"
    assert trump["latest_filing"]["form"] == "278-T"
    assert trump["trades_count"] == 2                # 2 quiver + 0 insider (no cik)

    jr = members["trump_jr"]
    assert jr["cik"] == "2016181"                    # unpadded from padded config
    assert jr["filings_count"] == 1
    assert jr["latest_filing"]["form"] == "4"
    assert jr["trades_count"] == 2                   # 0 quiver + 2 insider

    eric = members["eric_trump"]
    assert eric["cik"] == "2057754"
    assert eric["socials"] == []
    assert eric["trades_count"] == 1                 # 1 insider


# --------------------------------------------------------------------------- #
# 2. filings
# --------------------------------------------------------------------------- #
def test_filings_pagination_and_filters(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)

    page = c.get("/api/family/filings?limit=2&offset=0").json()
    assert page["total"] == 5 and page["limit"] == 2 and len(page["rows"]) == 2

    rows = c.get("/api/family/filings?limit=200").json()["rows"]
    dates = [row["filed_date"] for row in rows]
    assert dates[0] == "2025-09-10"    # newest non-null first
    assert dates[-1] is None           # NULL filed_date sorts last

    jr = c.get("/api/family/filings?person=trump_jr").json()
    assert jr["total"] == 1 and jr["rows"][0]["principal_id"] == "trump_jr"

    oge = c.get("/api/family/filings?source=oge").json()
    assert oge["total"] == 3 and all(x["source"] == "oge" for x in oge["rows"])
    sec = c.get("/api/family/filings?source=sec").json()
    assert sec["total"] == 2 and all(x["source"] == "sec" for x in sec["rows"])


def test_filings_paging_clamped(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    j = c.get("/api/family/filings?limit=99999&offset=-5").json()
    assert j["limit"] <= 200 and j["offset"] == 0


# --------------------------------------------------------------------------- #
# 3. trades union
# --------------------------------------------------------------------------- #
def test_trades_union(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    j = c.get("/api/family/trades?limit=200").json()
    # 2 quiver (trump) + 3 sec (jr x2, eric x1) = 5, newest-first
    assert j["total"] == 5 and len(j["rows"]) == 5
    dates = [row["date"] for row in j["rows"]]
    assert dates == sorted(dates, reverse=True)
    assert dates[0] == "2025-09-12"                  # jr sell, newest overall

    by = {(row["src"], row["date"]): row for row in j["rows"]}
    jr_buy = by[("sec", "2025-09-08")]
    assert jr_buy["principal_id"] == "trump_jr"      # cik resolved to slug
    assert jr_buy["txn_type"] == "buy"               # P -> buy
    assert jr_buy["ticker"] == "GNTX"
    assert "Director" in jr_buy["detail"]

    jr_sell = by[("sec", "2025-09-12")]
    assert jr_sell["txn_type"] == "sell"             # S -> sell
    assert jr_sell["detail"] == "Trump Donald Jr"    # no officer_title suffix

    quiver = by[("quiver", "2025-05-01")]
    assert quiver["principal_id"] == "trump" and quiver["detail"] is None

    # person filter -> only trump_jr's two SEC legs
    jrp = c.get("/api/family/trades?person=trump_jr").json()
    assert jrp["total"] == 2
    assert all(row["src"] == "sec" and row["principal_id"] == "trump_jr"
               for row in jrp["rows"])

    # person filter on a quiver-only principal -> only quiver legs
    trp = c.get("/api/family/trades?person=trump").json()
    assert trp["total"] == 2
    assert all(row["src"] == "quiver" for row in trp["rows"])


# --------------------------------------------------------------------------- #
# 4. empty tables / missing tables / missing DB
# --------------------------------------------------------------------------- #
def test_empty_tables_ok(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch, seed=False)
    assert c.get("/api/family/summary").json() == []
    assert c.get("/api/family/filings").json() == \
        {"rows": [], "total": 0, "limit": 50, "offset": 0}
    assert c.get("/api/family/trades").json() == \
        {"rows": [], "total": 0, "limit": 50, "offset": 0}


def test_missing_tables_degrade(tmp_path, monkeypatch):
    """A pre-migration DB without the family tables -> 200 + empty, not 500."""
    p = tmp_path / "bare.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE whatever(x INTEGER)")
    con.commit()
    con.close()

    from src.api.routers import family as familymod
    monkeypatch.setattr(familymod, "reference_db_path", lambda: p)
    monkeypatch.setattr(familymod, "get_config",
                        lambda: SimpleNamespace(dataset={"sec_persons": SEC_PERSONS}))
    from src.api.app import app
    c = TestClient(app)
    assert c.get("/api/family/summary").json() == []
    assert c.get("/api/family/filings").json()["total"] == 0
    assert c.get("/api/family/trades").json()["total"] == 0


def test_missing_db_503(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch, db_exists=False)
    assert c.get("/api/family/summary").status_code == 503
    assert c.get("/api/family/filings").status_code == 503
    assert c.get("/api/family/trades").status_code == 503


# --------------------------------------------------------------------------- #
# 5. bad source param
# --------------------------------------------------------------------------- #
def test_bad_source_400(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    assert c.get("/api/family/filings?source=evil").status_code == 400
    # a valid source still works
    assert c.get("/api/family/filings?source=oge").status_code == 200
