"""Conductor job history (job_runs) on the audit Store: durations feed the
pre-market start estimate T; job_ran_on is the daemon's restart-safe
"already ran today" check."""
from datetime import datetime, timedelta, timezone

from src.storage.db import Store


def _iso(dt):
    return dt.isoformat()


def test_record_and_durations(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    t0 = datetime(2026, 9, 8, 10, 0, tzinfo=timezone.utc)
    store.record_job_run("prices", _iso(t0), _iso(t0 + timedelta(seconds=120)), "ok")
    store.record_job_run("prices", _iso(t0 + timedelta(hours=1)),
                         _iso(t0 + timedelta(hours=1, seconds=300)), "ok")
    store.record_job_run("prices", _iso(t0 + timedelta(hours=2)),
                         _iso(t0 + timedelta(hours=2, seconds=999)), "error")  # excluded
    d = store.job_durations(limit=5)
    assert d["prices"] == [300.0, 120.0]          # newest first, error dropped
    assert store.job_ran_on("prices", "2026-09-08") is True
    assert store.job_ran_on("prices", "2026-09-09") is False


def test_durations_limit_and_negative_clamp(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    t0 = datetime(2026, 9, 8, 10, 0, tzinfo=timezone.utc)
    for i in range(4):
        store.record_job_run("merge", _iso(t0 + timedelta(minutes=i)),
                             _iso(t0 + timedelta(minutes=i, seconds=10 + i)), "ok")
    assert store.job_durations(limit=2)["merge"] == [13.0, 12.0]
    # finished_at before started_at (clock skew) never yields a negative duration
    store.record_job_run("odd", _iso(t0), _iso(t0 - timedelta(seconds=5)), "ok")
    assert store.job_durations()["odd"] == [0.0]


def test_error_run_does_not_count_as_ran(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    t0 = datetime(2026, 9, 8, 10, 0, tzinfo=timezone.utc)
    store.record_job_run("weekend_heavy", _iso(t0), _iso(t0 + timedelta(seconds=5)), "error", "boom")
    assert store.job_ran_on("weekend_heavy", "2026-09-08") is False
    assert "weekend_heavy" not in store.job_durations()


def test_slot_day_wins_over_utc_start_date(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    t0 = datetime(2026, 9, 9, 1, 0, tzinfo=timezone.utc)   # 18:00 PT on 09-08
    store.record_job_run("post_close_snapshot", _iso(t0), _iso(t0 + timedelta(seconds=9)),
                         "ok", slot_day="2026-09-08")
    assert store.job_ran_on("post_close_snapshot", "2026-09-08") is True
    assert store.job_ran_on("post_close_snapshot", "2026-09-09") is False


def test_migration_adds_slot_day_to_old_db(tmp_path):
    import sqlite3
    db = tmp_path / "old.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE job_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL,"
                " started_at TEXT NOT NULL, finished_at TEXT NOT NULL, duration_s REAL NOT NULL,"
                " status TEXT NOT NULL, notes TEXT)")
    con.commit(); con.close()
    store = Store(db)                         # _init_schema runs the ALTER
    cols = {r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(job_runs)")}
    assert "slot_day" in cols
    store.record_job_run("x", "2026-09-08T10:00:00+00:00", "2026-09-08T10:00:05+00:00",
                         "ok", slot_day="2026-09-08")
    assert store.job_ran_on("x", "2026-09-08")
