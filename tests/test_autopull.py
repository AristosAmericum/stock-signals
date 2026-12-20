"""Tests for the nightly autopull scheduler (src/dataset/autopull.py) and its
store/lock helpers. No network: pure-logic functions take injected maps, and
loaders are faked where execution paths are exercised."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from src.storage.dataset_db import DatasetStore


def _iso(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _seed_ingest(db_path, source: str, run_at: str, status: str = "ok") -> None:
    con = sqlite3.connect(db_path)
    con.execute(
        "INSERT INTO ingest_log (source, run_at, status, http_status, rows, notes) "
        "VALUES (?, ?, ?, NULL, 1, NULL)", (source, run_at, status))
    con.commit()
    con.close()


# --------------------------------------------------------------------------- #
# DatasetStore.last_ingest_dates
# --------------------------------------------------------------------------- #
def test_error_and_gated_do_not_count_as_ran(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    p = store.db_path
    _seed_ingest(p, "trades", _iso(10), "ok")
    _seed_ingest(p, "trades", _iso(1), "error")     # newer, but not a run
    _seed_ingest(p, "prices", _iso(2), "partial")   # partial counts as ran
    _seed_ingest(p, "fec_donations", _iso(1), "gated")
    _seed_ingest(p, "donors", _iso(3), "empty")

    last = store.last_ingest_dates()
    assert last["trades"].startswith(_iso(10)[:10])   # the ok row, not the error
    assert last["prices"].startswith(_iso(2)[:10])
    assert "fec_donations" not in last                # gated-only -> never ran
    assert last["donors"].startswith(_iso(3)[:10])


# --------------------------------------------------------------------------- #
# base.acquire_lock
# --------------------------------------------------------------------------- #
def test_lock_exclusion(tmp_path):
    from src.dataset.base import acquire_lock

    lock = tmp_path / "autopull.lock"
    ex = acquire_lock(lock, exclusive=True)
    assert ex is not None
    assert acquire_lock(lock, exclusive=True) is None    # second exclusive fails
    assert acquire_lock(lock, exclusive=False) is None   # shared fails under exclusive
    ex.close()

    sh1 = acquire_lock(lock, exclusive=False)
    sh2 = acquire_lock(lock, exclusive=False)
    assert sh1 is not None and sh2 is not None           # shared+shared coexist
    assert acquire_lock(lock, exclusive=True) is None    # exclusive fails under shared
    sh1.close()
    sh2.close()


# --------------------------------------------------------------------------- #
# autopull scheduling logic
# --------------------------------------------------------------------------- #
def _mkcfg(tmp_path, schedule: dict | None = None):
    from src.config import Config, Secrets

    raw = {
        "dataset": {
            "staging_dir": str(tmp_path / "staging"),
            "raw_cache_dir": str(tmp_path / "cache"),
            "reference_db_path": str(tmp_path / "ref.sqlite"),
            "price_history_span": "5y",
        },
    }
    if schedule is not None:
        raw["schedule"] = schedule
    return Config(raw=raw, secrets=Secrets("", "", "", ""))


def test_cadence_registry_matches_loaders():
    from src.dataset import autopull
    from src.dataset.build import LOADERS

    known = set(LOADERS) | {autopull.PRICES_FULL}
    for name in autopull.DEFAULT_CADENCE_DAYS:
        assert name in known, f"unknown job {name!r} in DEFAULT_CADENCE_DAYS"
    # every loader is either scheduled or pinned manual — a new loader forces
    # an explicit cadence decision
    for name in LOADERS:
        assert name in autopull.DEFAULT_CADENCE_DAYS or name in autopull.MANUAL_ONLY, \
            f"loader {name!r} has no cadence and is not MANUAL_ONLY"


def test_due_jobs_age_based():
    from src.dataset import autopull

    today = datetime(2026, 7, 9, tzinfo=timezone.utc).date()
    cad = {"prices": 1, "trades": 1, "members": 30}
    last = {
        "prices": "2026-07-09T02:00:00+00:00",   # ran today -> not due
        "trades": "2026-07-08T23:59:00+00:00",   # yesterday -> due
        "members": "2026-06-10T00:00:00+00:00",  # 29 days -> not due
    }
    assert autopull.due_jobs(cad, last, today) == ["trades"]
    last["members"] = "2026-06-09T00:00:00+00:00"  # 30 days -> due
    assert set(autopull.due_jobs(cad, last, today)) == {"trades", "members"}
    # never-ran -> due; null cadence disables
    assert "prices" in autopull.due_jobs(cad, {}, today)
    assert autopull.due_jobs({"prices": None}, {}, today) == []


def test_prices_full_collapses_daily():
    from src.dataset import autopull

    names, full = autopull.resolve_prices(["trades", "prices", autopull.PRICES_FULL])
    assert names.count("prices") == 1 and full is True
    # prices_full due even when daily prices isn't -> still one prices run
    names, full = autopull.resolve_prices([autopull.PRICES_FULL])
    assert names == ["prices"] and full is True
    names, full = autopull.resolve_prices(["prices", "trades"])
    assert full is False and set(names) == {"prices", "trades"}


def test_apply_price_span_in_process_only(tmp_path):
    from src.dataset import autopull

    cfg = _mkcfg(tmp_path)
    autopull.apply_price_span(cfg, "10d")
    assert cfg.dataset["price_history_span"] == "10d"   # live view updated
    # nothing was written anywhere on disk
    assert not (tmp_path / "config.yaml").exists()


def test_cleanup_price_shards_only_shard_dirs(tmp_path):
    from src.dataset import autopull

    staging = tmp_path / "staging"
    (staging / "prices" / "shard_0").mkdir(parents=True)
    (staging / "prices" / "shard_0" / "security_prices.parquet").touch()
    (staging / "prices").joinpath("security_prices.parquet").touch()
    (staging / "trades").mkdir(parents=True)
    (staging / "trades" / "trades.parquet").touch()

    removed = autopull.cleanup_price_shards(staging)
    assert removed == 1
    assert not (staging / "prices" / "shard_0").exists()
    assert (staging / "prices" / "security_prices.parquet").exists()
    assert (staging / "trades" / "trades.parquet").exists()


def _fake_loader(source: str, status: str = "ok", rows: int = 5):
    from src.dataset.base import LoaderResult

    def load(cfg, *, limit=None, shard=None):
        res = LoaderResult(source=source)
        res.status = status
        res.staged("t", rows)
        return res
    return load


def _boom(cfg, *, limit=None, shard=None):
    raise RuntimeError("loader exploded")


def test_error_loader_continues_and_exit_code(tmp_path, monkeypatch):
    from src.dataset import autopull

    cfg = _mkcfg(tmp_path)
    store = DatasetStore(tmp_path / "ref.sqlite")
    merged = []
    monkeypatch.setattr(autopull, "run_merge", lambda c, s: merged.append(1) or {"t": 5})

    rc = autopull.run(cfg, store, loaders={"trades": _fake_loader("trades"),
                                           "contracts": _boom})
    assert rc == 1
    assert merged == [1]                                  # merge still ran
    con = sqlite3.connect(store.db_path)
    rows = {r[0]: r[1] for r in con.execute(
        "SELECT source, status FROM ingest_log")}
    con.close()
    assert rows["trades"] == "ok"
    assert rows["contracts"] == "error"
    assert rows["autopull"] == "partial"
    assert rows["scores"] == "ok"                         # test 10: scores row after merge


def test_nothing_due_skips_merge(tmp_path, monkeypatch):
    from src.dataset import autopull

    cfg = _mkcfg(tmp_path, schedule={"cadence_days": {"trades": 1}})
    store = DatasetStore(tmp_path / "ref.sqlite")
    _seed_ingest(store.db_path, "trades", _iso(0.1), "ok")  # fresh
    # disable everything else
    cfg.raw["schedule"]["cadence_days"] = {
        name: None for name in autopull.DEFAULT_CADENCE_DAYS} | {"trades": 1}
    merged = []
    monkeypatch.setattr(autopull, "run_merge", lambda c, s: merged.append(1))

    rc = autopull.run(cfg, store)
    assert rc == 0 and merged == []
    con = sqlite3.connect(store.db_path)
    row = con.execute("SELECT status FROM ingest_log WHERE source='autopull'").fetchone()
    con.close()
    assert row[0] == "empty"


def test_merge_failure_skips_cleanup_and_exits_1(tmp_path, monkeypatch):
    from src.dataset import autopull

    cfg = _mkcfg(tmp_path)
    staging = tmp_path / "staging"
    (staging / "prices" / "shard_0").mkdir(parents=True)
    (staging / "prices" / "shard_0" / "security_prices.parquet").touch()
    store = DatasetStore(tmp_path / "ref.sqlite")

    def bad_merge(c, s):
        raise RuntimeError("merge exploded")
    monkeypatch.setattr(autopull, "run_merge", bad_merge)

    rc = autopull.run(cfg, store, loaders={"trades": _fake_loader("trades")})
    assert rc == 1
    assert (staging / "prices" / "shard_0").exists()      # cleanup skipped
    con = sqlite3.connect(store.db_path)
    rows = {r[0]: r[1] for r in con.execute("SELECT source, status FROM ingest_log")}
    con.close()
    assert rows["autopull"] == "error"
    assert "scores" not in rows


def test_prices_full_logs_bookkeeping_row(tmp_path, monkeypatch):
    from src.dataset import autopull

    cfg = _mkcfg(tmp_path)
    store = DatasetStore(tmp_path / "ref.sqlite")
    monkeypatch.setattr(autopull, "run_merge", lambda c, s: {})
    # only prices_full due (fresh rows for everything else incl. daily prices)
    for name in autopull.DEFAULT_CADENCE_DAYS:
        if name != autopull.PRICES_FULL:
            _seed_ingest(store.db_path, name, _iso(0.1), "ok")

    spans_seen = []

    def prices_loader(cfg, *, limit=None, shard=None):
        spans_seen.append(cfg.dataset["price_history_span"])
        return _fake_loader("prices")(cfg)
    rc = autopull.run(cfg, store, loaders={"prices": prices_loader})
    assert rc == 0
    assert spans_seen == ["5y"]                           # full span, not 10d
    con = sqlite3.connect(store.db_path)
    srcs = [r[0] for r in con.execute(
        "SELECT source FROM ingest_log ORDER BY id")]
    con.close()
    assert "prices_full" in srcs

    # conversely: only daily prices due -> short span applied
    store2 = DatasetStore(tmp_path / "ref2.sqlite")
    cfg2 = _mkcfg(tmp_path)
    cfg2.raw["schedule"] = {"cadence_days": {
        name: None for name in autopull.DEFAULT_CADENCE_DAYS} | {"prices": 1}}
    monkeypatch.setattr(autopull, "run_merge", lambda c, s: {})
    spans_seen.clear()
    rc = autopull.run(cfg2, store2, loaders={"prices": prices_loader})
    assert rc == 0 and spans_seen == ["10d"]


# --------------------------------------------------------------------------- #
# job_recorder + force (conductor integration)
# --------------------------------------------------------------------------- #
def test_run_calls_job_recorder_and_force(tmp_path, monkeypatch):
    """Every loader + the merge report (name, started, finished, status, notes)
    to the injected recorder, and `force` runs a loader that is NOT cadence-due."""
    from src.dataset import autopull
    from src.dataset.base import LoaderResult

    store = DatasetStore(tmp_path / "ref.sqlite")
    calls = []

    def fake_loader(cfg, limit=None, shard=None):
        return LoaderResult(source="trades", status="ok", rows=3)

    monkeypatch.setattr(autopull, "run_merge", lambda cfg, store: None)
    monkeypatch.setattr(autopull, "cleanup_price_shards", lambda staging: 0)
    monkeypatch.setattr(autopull, "acquire_lock", lambda p, exclusive=True: object())

    class Cfg:
        raw = {}
        dataset = {"reference_db_path": str(tmp_path / "ref.sqlite"),
                   "staging_dir": str(tmp_path / "staging"),
                   "raw_cache_dir": str(tmp_path / "cache")}

        def section(self, name):
            return {}

        def path(self, p):
            return tmp_path / p

    _seed_ingest(store.db_path, "trades", _iso(0), "ok")   # ran today -> NOT due
    rc = autopull.run(Cfg(), store, loaders={"trades": fake_loader},
                      job_recorder=lambda *a, **k: calls.append(a + (k.get('rows'),)), force=["trades"])
    assert rc == 0
    assert [c[0] for c in calls] == ["trades", "merge"]
    assert calls[0][3] == "ok" and calls[0][1] <= calls[0][2]
    assert calls[1][3] == "ok"
    assert calls[0][5] == 3          # rows passed through


def test_run_without_force_still_skips_not_due(tmp_path, monkeypatch):
    from src.dataset import autopull
    store = DatasetStore(tmp_path / "ref.sqlite")
    calls = []

    class Cfg:
        raw = {}
        dataset = {"reference_db_path": str(tmp_path / "ref.sqlite")}

        def section(self, name):
            return {}

        def path(self, p):
            return tmp_path / p

    _seed_ingest(store.db_path, "trades", _iso(0), "ok")
    rc = autopull.run(Cfg(), store, loaders={"trades": lambda cfg, limit=None, shard=None: None},
                      job_recorder=lambda *a, **k: calls.append(a))
    assert rc == 0 and calls == []
