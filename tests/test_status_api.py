"""Tests for the data-health status router (/api/status*).

Follows the members-router test model: a tmp reference.sqlite seeded through
DatasetStore, reference_db_path monkeypatched, everything read-only.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest


def _iso(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _date(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).date().isoformat()


# --------------------------------------------------------------------------- #
# registries stay in lockstep with the dataset contract
# --------------------------------------------------------------------------- #
def test_registries_match_dataset_contract():
    """DATA_DATE_COLUMN / LOADER_TABLES / budgets can't silently drift from the
    authoritative TABLES dict and LOADERS registry they describe."""
    from src.api.routers import status as statusmod
    from src.dataset.build import LOADERS
    from src.storage.dataset_db import TABLES

    # every table in the freshness registry is a real table, and its date
    # column is a real column of that table
    for table, col in statusmod.DATA_DATE_COLUMN.items():
        assert table in TABLES, f"unknown table {table!r} in DATA_DATE_COLUMN"
        if col is not None:
            assert col in TABLES[table]["columns"], \
                f"{table}.{col} not in dataset contract"

    # every table is covered: anything in TABLES must appear in the registry
    # (value None is fine — count-only) so a new table can't be invisible
    for table in TABLES:
        assert table in statusmod.DATA_DATE_COLUMN, \
            f"table {table!r} missing from DATA_DATE_COLUMN"

    # loader -> tables map: real loaders, real tables
    for loader, tables in statusmod.LOADER_TABLES.items():
        assert loader in LOADERS, f"unknown loader {loader!r} in LOADER_TABLES"
        for t in tables:
            assert t in TABLES, f"unknown table {t!r} for loader {loader!r}"
    for loader in LOADERS:
        assert loader in statusmod.LOADER_TABLES, \
            f"loader {loader!r} missing from LOADER_TABLES"

    # every loader classifies against some budget (explicit or _default)
    assert "_default" in statusmod.DEFAULT_PULL_BUDGET_DAYS
    assert "_default" in statusmod.DEFAULT_DATA_BUDGET_DAYS


def test_classify_states():
    from src.api.routers.status import _classify

    assert _classify(None, 7) == "never"
    assert _classify(0.5, 7) == "ok"
    assert _classify(7.0, 7) == "ok"
    assert _classify(10.0, 7) == "warn"
    assert _classify(14.0, 7) == "warn"
    assert _classify(15.0, 7) == "stale"


# --------------------------------------------------------------------------- #
# summary endpoint
# --------------------------------------------------------------------------- #
class _FakeStore:
    def __init__(self, run: dict | None):
        self._run = run

    def latest_run(self):
        return dict(self._run) if self._run else None


def _status_client(tmp_path, monkeypatch, *, seed=True, run=None,
                   cache_files=()):
    """TestClient over a tmp reference.sqlite + tmp quiver cache dir."""
    from src.storage.dataset_db import DatasetStore

    p = tmp_path / "ref.sqlite"
    store = DatasetStore(p)
    if seed:
        store.upsert_frame("members", pd.DataFrame([
            {"bioguide_id": "A000001", "full_name": "Alice Alpha", "party": "D",
             "chamber": "H", "state": "CA", "in_office": 1,
             "updated_at": _iso(1)},
            {"bioguide_id": "B000002", "full_name": "Bob Beta", "party": "R",
             "chamber": "S", "state": "TX", "in_office": 0,
             "updated_at": _iso(1)},
            {"bioguide_id": "C000003", "full_name": "Carol Gamma", "party": "D",
             "chamber": "S", "state": "WA", "in_office": 1,
             "updated_at": _iso(1)},
        ]))
        store.upsert_frame("securities", pd.DataFrame([
            {"ticker": "NVDA", "name": "NVIDIA", "in_sp500": 1,
             "updated_at": _iso(1)},
            {"ticker": "OLDCO", "name": "Old Co", "in_sp500": 0,
             "updated_at": _iso(1)},
            {"ticker": "NOPX", "name": "Never Priced", "in_sp500": 0,
             "updated_at": _iso(1)},
        ]))
        store.upsert_frame("security_prices", pd.DataFrame([
            {"ticker": "NVDA", "date": _date(1), "close": 100.0},
            {"ticker": "NVDA", "date": _date(2), "close": 99.0},
            {"ticker": "OLDCO", "date": _date(40), "close": 5.0},
        ]))
        store.upsert_frame("trades", pd.DataFrame([
            {"bioguide_id": "A000001", "ticker": "NVDA", "txn_type": "buy",
             "txn_date": _date(10), "raw_amount": "$1,001 - $15,000"},
        ]))
        store.upsert_frame("fec_totals", pd.DataFrame([
            {"bioguide_id": "A000001", "fec_candidate_id": "H0CA00001",
             "cycle": 2026, "receipts": 1e6},
        ]))
        store.log_ingest("prices", "ok", 200, 3, None)          # fresh -> ok
        store.log_ingest("fec_donations", "ok", 200, 1, None)   # fresh -> ok
    # a stale trades ingest regardless of seed: hand-write run_at in the past
    con = sqlite3.connect(p)
    con.execute(
        "INSERT INTO ingest_log (source, run_at, status, http_status, rows, notes) "
        "VALUES ('trades', ?, 'ok', 200, 1, NULL)", (_iso(30),))
    con.commit()
    con.close()

    cache = tmp_path / "cache"
    cache.mkdir()
    for name in cache_files:
        (cache / name).touch()

    from fastapi.testclient import TestClient

    from src.api.routers import status as statusmod
    monkeypatch.setattr(statusmod, "reference_db_path", lambda: p)
    monkeypatch.setattr(statusmod, "_cache_dir", lambda: cache)
    monkeypatch.setattr(statusmod, "get_store", lambda: _FakeStore(run))
    statusmod._CACHE.update(at=0.0, payload=None)
    from src.api.app import app
    return TestClient(app), store


def test_status_summary_happy_path(tmp_path, monkeypatch):
    run = {"id": 42, "started_at": _iso(0.5), "finished_at": _iso(0.5),
           "dry_run": 1, "status": "ok", "summary": '{"proposals": 2}'}
    c, _ = _status_client(tmp_path, monkeypatch, run=run,
                          cache_files=[f"gov_{_date(0)}.parquet"])
    r = c.get("/api/status")
    assert r.status_code == 200
    j = r.json()

    srcs = {s["source"]: s for s in j["reference"]["sources"]}
    # fresh prices ingest -> ok; correlated MAX over securities gives newest date
    prices = srcs["prices"]
    assert prices["pull_state"] == "ok" and prices["last_status"] == "ok"
    pt = {t["table"]: t for t in prices["tables"]}["security_prices"]
    assert pt["rows"] == 3
    assert pt["max_date"] == _date(1)
    assert pt["data_state"] == "ok"     # 1 day old vs 5-day budget
    # 30-day-old trades ingest vs 7-day budget -> stale
    assert srcs["trades"]["pull_state"] == "stale"
    tt = {t["table"]: t for t in srcs["trades"]["tables"]}["trades"]
    assert tt["max_date"] == _date(10)
    assert tt["data_state"] == "ok"     # 10 days old vs 45-day budget

    # agent block: run half a day ago vs 3-day budget -> ok, summary parsed
    assert j["agent"]["state"] == "ok"
    assert j["agent"]["latest_run"]["summary"] == {"proposals": 2}

    # autopull heartbeat surfaces as a pseudo-source (never ran in this seed)
    assert j["reference"]["autopull"]["state"] == "never"

    # totals reconcile with the source list
    states = [s["pull_state"] for s in j["reference"]["sources"]]
    assert j["totals"]["sources_ok"] == states.count("ok")
    assert j["totals"]["sources_stale"] == states.count("stale")
    assert j["totals"]["sources_never"] == states.count("never")
    assert j["totals"]["rows"] >= 3


def test_status_missing_db_503(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from src.api.routers import status as statusmod
    monkeypatch.setattr(statusmod, "reference_db_path",
                        lambda: tmp_path / "nope.sqlite")
    statusmod._CACHE.update(at=0.0, payload=None)
    from src.api.app import app
    c = TestClient(app)
    assert c.get("/api/status").status_code == 503
    assert c.get("/api/status/stale-tickers").status_code == 503
    assert c.get("/api/status/stale-members").status_code == 503


def test_status_every_loader_present_even_unrun(tmp_path, monkeypatch):
    """Sources that never ingested still show up as pull_state 'never', and
    empty tables (live DB has several today) report data_state 'never'."""
    c, _ = _status_client(tmp_path, monkeypatch)
    j = c.get("/api/status").json()
    from src.dataset.build import LOADERS

    srcs = {s["source"]: s for s in j["reference"]["sources"]}
    assert set(srcs) == set(LOADERS)
    assert srcs["fred_series"]["pull_state"] == "never"
    ct = {t["table"]: t for t in srcs["fred_series"]["tables"]}["commodity_series"]
    assert ct["rows"] == 0 and ct["data_state"] == "never"


def test_status_fec_totals_cycle_extra(tmp_path, monkeypatch):
    c, _ = _status_client(tmp_path, monkeypatch)
    j = c.get("/api/status").json()
    srcs = {s["source"]: s for s in j["reference"]["sources"]}
    ft = {t["table"]: t for t in srcs["fec_donations"]["tables"]}["fec_totals"]
    assert ft["date_column"] is None
    assert ft["data_age_days"] is None and ft["data_state"] is None
    assert ft["extra"] == {"max_cycle": 2026}


def test_status_degrades_on_premigration_db(tmp_path, monkeypatch):
    """A reference.sqlite from before the current DDL (missing tables, no
    ingest_log) must degrade per-table, not 500."""
    p = tmp_path / "ref.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE members(bioguide_id TEXT PRIMARY KEY, full_name TEXT)")
    con.commit()
    con.close()

    from fastapi.testclient import TestClient

    from src.api.routers import status as statusmod
    monkeypatch.setattr(statusmod, "reference_db_path", lambda: p)
    monkeypatch.setattr(statusmod, "_cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(statusmod, "get_store", lambda: _FakeStore(None))
    statusmod._CACHE.update(at=0.0, payload=None)
    from src.api.app import app
    c = TestClient(app)
    r = c.get("/api/status")
    assert r.status_code == 200
    j = r.json()
    srcs = {s["source"]: s for s in j["reference"]["sources"]}
    assert all(s["pull_state"] == "never" for s in srcs.values())
    pt = {t["table"]: t for t in srcs["prices"]["tables"]}["security_prices"]
    assert pt.get("error") == "missing"
    # members table exists but lacks updated_at -> degrade too, not 500
    mt = {t["table"]: t for t in srcs["members"]["tables"]}["members"]
    assert mt.get("error") == "missing"
    assert j["agent"]["latest_run"] is None and j["agent"]["state"] == "never"


def test_status_quiver_cache_inference(tmp_path, monkeypatch):
    c, _ = _status_client(tmp_path, monkeypatch, cache_files=[
        f"gov_{_date(0)}.parquet",
        f"gov_{_date(3)}.parquet",                    # older shard kept too
        f"committee_membership_{_date(20)}.parquet",  # multi-underscore, unknown
        "not-a-cache-file.txt",
    ])
    j = c.get("/api/status").json()
    q = j["quiver"]
    ds = {d["name"]: d for d in q["datasets"]}
    # weights from repo config.yaml: gov 0.5 (enabled), congress 0.0 (disabled)
    assert ds["gov"]["enabled"] is True
    assert ds["gov"]["latest_cache_date"] == _date(0)
    assert ds["gov"]["state"] == "ok"
    assert ds["congress"]["enabled"] is False
    assert ds["congress"]["state"] == "disabled"
    # never-pulled but enabled dataset -> never
    assert ds["offexchange"]["latest_cache_date"] is None
    assert ds["offexchange"]["state"] == "never"
    # unknown prefix parsed on the trailing date, lands in other_files
    other = {o["prefix"]: o for o in q["other_files"]}
    assert other["committee_membership"]["latest_cache_date"] == _date(20)


def test_status_quiver_missing_cache_dir_degrades(tmp_path, monkeypatch):
    c, _ = _status_client(tmp_path, monkeypatch)
    from src.api.routers import status as statusmod
    monkeypatch.setattr(statusmod, "_cache_dir", lambda: tmp_path / "gone")
    statusmod._CACHE.update(at=0.0, payload=None)
    j = c.get("/api/status").json()
    assert j["quiver"]["error"] == "cache dir not found"
    assert all(d["latest_cache_date"] is None for d in j["quiver"]["datasets"])


# --------------------------------------------------------------------------- #
# drill-downs
# --------------------------------------------------------------------------- #
def test_stale_tickers_never_priced_first(tmp_path, monkeypatch):
    c, _ = _status_client(tmp_path, monkeypatch)
    j = c.get("/api/status/stale-tickers").json()
    assert [t["ticker"] for t in j["tickers"]] == ["NOPX", "OLDCO", "NVDA"]
    nop = j["tickers"][0]
    assert nop["last_price_date"] is None and nop["price_rows"] == 0
    old = j["tickers"][1]
    assert old["last_price_date"] == _date(40)
    assert old["price_age_days"] == pytest.approx(40, abs=1)
    assert j["universe_size"] == 3

    # universe filter + limit clamp
    j = c.get("/api/status/stale-tickers?universe=sp500").json()
    assert [t["ticker"] for t in j["tickers"]] == ["NVDA"]
    j = c.get("/api/status/stale-tickers?limit=1").json()
    assert len(j["tickers"]) == 1
    j = c.get("/api/status/stale-tickers?limit=99999").json()
    assert j["limit"] <= 200

    assert c.get("/api/status/stale-tickers?sort=evil").status_code == 400
    assert c.get("/api/status/stale-tickers?universe=evil").status_code == 400


def test_stale_members_filters_and_sorts(tmp_path, monkeypatch):
    c, _ = _status_client(tmp_path, monkeypatch)
    j = c.get("/api/status/stale-members").json()
    # only in-office members; never-traded first, then stalest disclosure
    assert [m["bioguide_id"] for m in j["members"]] == ["C000003", "A000001"]
    alice = j["members"][1]
    assert alice["last_trade_date"] == _date(10) and alice["trade_count"] == 1

    j = c.get("/api/status/stale-members?traded_only=true").json()
    assert [m["bioguide_id"] for m in j["members"]] == ["A000001"]

    assert c.get("/api/status/stale-members?sort=evil").status_code == 400


def test_status_ttl_cache_and_refresh(tmp_path, monkeypatch):
    c, store = _status_client(tmp_path, monkeypatch)
    j1 = c.get("/api/status").json()
    store.log_ingest("fred_series", "ok", 200, 5, None)
    # cached payload served within TTL...
    j2 = c.get("/api/status").json()
    assert j2 == j1
    # ...refresh busts it
    j3 = c.get("/api/status?refresh=true").json()
    srcs = {s["source"]: s for s in j3["reference"]["sources"]}
    assert srcs["fred_series"]["pull_state"] == "ok"
