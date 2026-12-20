"""Events stream endpoints (src/api/routers/events.py) over a tmp audit Store."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.storage.db import Store
from src.watch.events import Event


@pytest.fixture
def client(tmp_path, monkeypatch):
    store = Store(tmp_path / "a.sqlite")
    now = datetime.now(timezone.utc)          # the router's 24h window uses the real clock
    store.record_event(Event("rss:cnbc_top", "article", "Tariffs hit Nvidia", url="https://a",
                             tickers=["NVDA"], level=3), seen_at=(now - timedelta(hours=2)).isoformat())
    store.record_event(Event("bluesky", "post", "Reuters: sanctions", url="https://b", level=1,
                             meta={"handle": "reuters.com"}), seen_at=(now - timedelta(hours=30)).isoformat())
    store.record_event(Event("data_landed:trades", "data_landed", "trades: 12 rows", level=2),
                       seen_at=now.isoformat())
    from src.api import deps
    monkeypatch.setattr(deps, "get_store", lambda: store)
    from src.api.routers import events as events_router
    monkeypatch.setattr(events_router, "get_store", lambda: store)
    from src.api.app import app
    return TestClient(app)


def test_list_events_newest_first_and_filters(client):
    r = client.get("/api/events?limit=10")
    assert r.status_code == 200
    evs = r.json()["events"]
    assert [e["source"] for e in evs] == ["data_landed:trades", "rss:cnbc_top", "bluesky"]
    assert evs[1]["tickers"] == ["NVDA"] and evs[1]["level"] == 3
    r = client.get("/api/events?level_min=3")
    assert [e["source"] for e in r.json()["events"]] == ["rss:cnbc_top"]
    r = client.get("/api/events?status=studied")
    assert r.json()["events"] == []


def test_summary(client):
    r = client.get("/api/events/summary")
    assert r.status_code == 200
    j = r.json()
    assert j["by_level"] == {"1": 1, "2": 1, "3": 1}
    assert j["total"] == 3 and j["latest_seen_at"][:16] == datetime.now(timezone.utc).isoformat()[:16]
    assert j["last_24h"] == 2


# --------------------------------------------------------------------------- #
# studies + spend
# --------------------------------------------------------------------------- #
@pytest.fixture
def client_with_studies(tmp_path, monkeypatch):
    store = Store(tmp_path / "b.sqlite")
    eid = store.record_event(Event("rss:x", "article", "Tariffs hit", url="https://a", level=3))
    sid = store.record_study(eid, 3, "policy_shock", "Domestic steel benefits",
                             '{"event_summary": "t", "positions": []}', "memo", "claude-opus-5", 0.42)
    store.update_event(eid, status="studied", study_id=sid)
    store.update_study(sid, status="executed")
    store.record_study_position(study_id=sid, family="policy_shock", level=3, ticker="X",
                                instrument="equity", direction="long", conviction=0.7,
                                entry_date="2026-09-08", entry_price=30.0, horizon_days=20,
                                horizon_end="2026-09-28", invalidation="reversal", executed=1, order_id=1)
    failed = store.record_study(None, 2, "none", "(no study)", "{}", None, "claude-sonnet-5", 0.03)
    store.update_study(failed, status="failed")
    today = datetime.now(timezone.utc).date().isoformat()
    store.record_llm_spend(today, 3, "claude-opus-5", {"input_tokens": 10}, 0.42, sid)
    store.record_llm_spend(today, 2, "claude-sonnet-5", {"input_tokens": 10}, 0.03, failed)
    from src.api import deps
    monkeypatch.setattr(deps, "get_store", lambda: store)
    from src.api.routers import events as events_router
    monkeypatch.setattr(events_router, "get_store", lambda: store)
    monkeypatch.setattr(events_router, "get_config", lambda: SimpleNamespace(
        section=lambda name: {"budget": {"daily_usd": 5, "weekend_pool_usd": 15},
                              "level_caps": {2: {"max_usd": 0.1}, 3: {"max_usd": 1.5}}} if name == "research" else {}))
    from src.api.app import app
    return TestClient(app), sid


def test_studies_list_and_detail(client_with_studies):
    client, sid = client_with_studies
    r = client.get("/api/studies")
    assert r.status_code == 200
    studies = r.json()["studies"]
    assert [s["status"] for s in studies] == ["failed", "executed"]
    s = next(x for x in studies if x["id"] == sid)
    assert s["family"] == "policy_shock" and s["cost_usd"] == 0.42 and s["study"]["event_summary"] == "t"
    assert s["positions"][0]["ticker"] == "X" and s["positions"][0]["executed"] == 1
    assert "memo" not in s or s["memo"] is None          # list omits the memo
    r = client.get(f"/api/studies/{sid}")
    assert r.json()["memo"] == "memo" and r.json()["event"]["title"] == "Tariffs hit"
    assert client.get("/api/studies/9999").status_code == 404
    assert [x["status"] for x in client.get("/api/studies?status=executed").json()["studies"]] == ["executed"]


def test_research_spend(client_with_studies):
    client, _ = client_with_studies
    r = client.get("/api/research/spend")
    assert r.status_code == 200
    j = r.json()
    assert abs(j["today_usd"] - 0.45) < 1e-9 and j["daily_cap_usd"] == 5
    assert abs(j["remaining_usd"] - (5 - 0.45)) < 1e-9 or j["remaining_usd"] >= 5 - 0.45  # weekend adds the pool
    assert j["by_level"] == {"2": 0.03, "3": 0.42}
    assert j["studies"] == {"executed": 1, "failed": 1}
