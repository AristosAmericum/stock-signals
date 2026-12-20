"""Event model + events table (src/watch/events.py, Store.record_event & co)."""
import sqlite3
from datetime import datetime, timedelta, timezone

from src.storage.db import Store
from src.watch.events import Event, cluster_key, normalize_title, normalize_url, text_hash


def test_normalize_title():
    assert normalize_title("  Tariffs   Hit!! (Again) ") == "tariffs hit again"


def test_hash_prefers_url_and_normalizes():
    a = Event("rss:cnn", "article", "Tariffs Hit!", url="https://X.com/a/?utm_source=rss&fbclid=1")
    b = Event("rss:fox", "article", "tariffs   hit", url="https://x.com/a")
    assert normalize_url(a.url) == normalize_url(b.url) == "https://x.com/a"
    assert text_hash(a) == text_hash(b)                     # url wins, tracking stripped
    c = Event("gdelt", "article", "Tariffs hit!")
    d = Event("rss:nbc", "article", "tariffs HIT")
    assert text_hash(c) == text_hash(d)                     # title fallback normalized
    assert text_hash(a) != text_hash(c)


def test_cluster_key_is_order_insensitive_and_bounded():
    k1 = cluster_key("White House announces new tariffs on Chinese semiconductors today")
    k2 = cluster_key("New Chinese semiconductor tariffs announced today by the White House")
    w1, w2 = set(k1.split("|")), set(k2.split("|"))
    assert 1 <= len(w1) <= 6
    assert len(w1 & w2) >= 3
    assert cluster_key("") == ""


def test_store_records_dedupes_and_lists(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    ev = Event("rss:cnn", "article", "Tariffs hit", url="https://x.com/a",
               tickers=["NVDA"], entities=["Nvidia"], level=3, meta={"feed": "cnn"})
    eid = store.record_event(ev)
    assert isinstance(eid, int)
    assert store.record_event(ev) is None                   # duplicate by text_hash
    rows = store.list_events(limit=10)
    r = rows[0]
    assert r["id"] == eid and r["tickers"] == ["NVDA"] and r["entities"] == ["Nvidia"]
    assert r["level"] == 3 and r["status"] == "new" and r["cluster_key"] and r["meta"] == {"feed": "cnn"}
    assert store.list_events(level_min=4) == []
    store.update_event(eid, status="studied", study_id=7, level=4)
    r = store.list_events(status="studied")[0]
    assert r["study_id"] == 7 and r["level"] == 4
    assert store.list_events(status="new") == []


def test_level_defaults_to_one_and_since_filter(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    now = datetime(2026, 9, 8, 14, 0, tzinfo=timezone.utc)
    store.record_event(Event("gdelt", "article", "old"), seen_at=(now - timedelta(hours=5)).isoformat())
    store.record_event(Event("gdelt", "article", "new"), seen_at=now.isoformat())
    rows = store.list_events()
    assert [r["title"] for r in rows] == ["new", "old"] and rows[0]["level"] == 1
    assert [r["title"] for r in store.list_events(since=(now - timedelta(hours=1)).isoformat())] == ["new"]


def test_cluster_count_window(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    now = datetime(2026, 9, 8, 14, 0, tzinfo=timezone.utc)
    for i, src in enumerate(("rss:cnn", "rss:fox", "gdelt")):
        store.record_event(Event(src, "article", "Tariffs hit chips hard", url=f"https://{src}/x{i}"),
                           seen_at=(now - timedelta(minutes=5 * i)).isoformat())
    key = cluster_key("Tariffs hit chips hard")
    assert store.cluster_count(key, (now - timedelta(minutes=30)).isoformat()) == 3
    assert store.cluster_count(key, (now - timedelta(minutes=2)).isoformat()) == 1


def test_job_run_rows_folded_into_notes(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    store.record_job_run("trades", "2026-09-08T10:00:00+00:00", "2026-09-08T10:00:05+00:00",
                         "ok", None, rows=42)
    notes = sqlite3.connect(store.db_path).execute("SELECT notes FROM job_runs").fetchone()[0]
    assert notes == "rows=42"
