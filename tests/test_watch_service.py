"""WatchService (src/watch/service.py): polling cadence per source, ingestion
(ticker match -> velocity -> triage -> record), conductor wiring, and the
data_landed events emitted by the job recorder. No network."""
from datetime import datetime, timedelta, timezone

from src.storage.db import Store
from src.watch.events import Event
from src.watch.service import WatchService, build_dids
from src.watch.tickers import TickerMatcher

WCFG = {
    "enabled": True, "rss_interval_min": 5, "gdelt_interval_min": 15, "velocity_window_min": 30,
    "user_agent": "UA", "rss_feeds": {"f1": "https://f1"}, "gdelt_terms": ["tariff"],
    "level_rules": {"velocity_min": 3, "gov_keywords": ["tariff", "tariffs"],
                    "gov_actors": ["White House"], "official_patterns": [], "money_patterns": []},
}


class Cfg:
    def section(self, name):
        return WCFG if name == "watch" else {}


class FakeListener:
    def __init__(self, events):
        self.events = list(events)
        self.started = False

    def start(self):
        self.started = True

    def drain(self):
        out, self.events = self.events, []
        return out


def _svc(tmp_path, rss_events, gdelt_events, listener=None):
    store = Store(tmp_path / "a.sqlite")
    calls = {"rss": 0, "gdelt": 0}

    def rss_poll(feeds, ua, fetch_fn=None):
        calls["rss"] += 1
        assert feeds == {"f1": "https://f1"} and ua == "UA"
        return list(rss_events)

    def gdelt_poll(terms, ua, throttle, fetch_fn=None, timespan="15min"):
        calls["gdelt"] += 1
        assert terms == ["tariff"] and throttle.sleep_seconds >= 5
        return list(gdelt_events)

    matcher = TickerMatcher({"NVDA"}, {"nvidia": "NVDA"})
    svc = WatchService(Cfg(), store, matcher, rss_poll=rss_poll, gdelt_poll=gdelt_poll,
                       listener=listener)
    return svc, store, calls


def test_poll_cadence(tmp_path):
    svc, store, calls = _svc(tmp_path, [Event("rss:f1", "article", "A")], [Event("gdelt", "article", "B", url="https://b")])
    t0 = datetime(2026, 9, 8, 14, 0, tzinfo=timezone.utc)
    out = svc.tick(t0)
    assert out == {"rss": 1, "gdelt": 1, "bluesky": 0, "new": 2}
    assert svc.tick(t0 + timedelta(minutes=1)) == {"rss": 0, "gdelt": 0, "bluesky": 0, "new": 0}
    svc.tick(t0 + timedelta(minutes=5))
    assert calls == {"rss": 2, "gdelt": 1}
    svc.tick(t0 + timedelta(minutes=15))
    assert calls == {"rss": 3, "gdelt": 2}
    assert len(store.list_events()) == 2                    # re-polled items deduped


def test_ingest_matches_tickers_velocity_and_level(tmp_path):
    svc, store, _ = _svc(tmp_path, [], [])
    now = datetime(2026, 9, 8, 14, 0, tzinfo=timezone.utc)
    evs = [Event(f"rss:{i}", "article", "White House tariffs hit Nvidia hard", url=f"https://{i}/x")
           for i in range(3)]
    assert svc.ingest(evs[:2], now) == 2
    rows = store.list_events()
    assert all(r["tickers"] == ["NVDA"] and r["level"] == 4 for r in rows)
    assert svc.ingest([evs[2]], now + timedelta(minutes=1)) == 1
    # third copy of the story: velocity would say 2, the gov rung says 4 — max wins
    assert store.list_events()[0]["level"] == 4
    plain = [Event(f"rss:{i}", "article", "Something quite ordinary happened today", url=f"https://p{i}")
             for i in range(3)]
    svc.ingest(plain, now)
    levels = [r["level"] for r in store.list_events(limit=10) if r["title"].startswith("Something")]
    assert levels == [2, 1, 1]                               # velocity rung reached on the 3rd


def test_listener_drained_each_tick_and_started(tmp_path):
    lst = FakeListener([Event("bluesky", "post", "Nvidia tariffs", url="https://bsky.app/p/1",
                              meta={"handle": "reuters.com"})])
    svc, store, _ = _svc(tmp_path, [], [], listener=lst)
    now = datetime(2026, 9, 8, 14, 0, tzinfo=timezone.utc)
    svc.start()
    assert lst.started
    out = svc.tick(now)
    assert out["bluesky"] == 1 and store.list_events()[0]["source"] == "bluesky"
    assert svc.tick(now + timedelta(seconds=30))["bluesky"] == 0


def test_poll_failure_never_raises(tmp_path):
    store = Store(tmp_path / "a.sqlite")

    def boom(*a, **k):
        raise RuntimeError("down")

    svc = WatchService(Cfg(), store, TickerMatcher(set(), {}), rss_poll=boom, gdelt_poll=boom)
    assert svc.tick(datetime(2026, 9, 8, 14, 0, tzinfo=timezone.utc))["new"] == 0


def test_build_dids_merges_config_and_member_handles(tmp_path):
    handles_file = tmp_path / "bluesky_handles.json"
    handles_file.write_text('{"P000197": "pelosi.bsky.social", "X1": ""}')
    cache = tmp_path / "dids.json"
    resolved = {"bloomberg.com": "did:plc:b", "pelosi.bsky.social": "did:plc:p"}

    def get_json(url, ua, headers=None, timeout=45):
        h = url.split("handle=")[1]
        return (200, {"did": resolved[h]}) if h in resolved else (400, {})

    dids = build_dids(["bloomberg.com"], handles_file, cache, get_json, "UA")
    assert dids == {"did:plc:b": "bloomberg.com", "did:plc:p": "pelosi.bsky.social"}
    assert build_dids([], tmp_path / "missing.json", cache, get_json, "UA") == {}


def test_conductor_ticks_watch_and_kill_idles_it(tmp_path):
    from test_conductor_daemon import _mk          # tests/ is on sys.path under pytest
    from zoneinfo import ZoneInfo
    ticks = []

    class W:
        def tick(self, now):
            ticks.append(now)
            return {"new": 0}

    t = datetime(2026, 9, 8, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    c, store, ran, _ = _mk(tmp_path, t)
    c.watch = W()
    c.tick()
    assert len(ticks) == 1
    c.kill_fn = lambda: True
    c.tick()
    assert len(ticks) == 1                                   # idle means idle


def test_job_recorder_emits_data_landed_events(tmp_path):
    from src.conductor.jobs import make_recorder
    store = Store(tmp_path / "a.sqlite")
    rec = make_recorder(store)
    rec("trades", "2026-09-08T10:00:00+00:00", "2026-09-08T10:00:05+00:00", "ok", None, rows=1277)
    rec("members", "2026-09-08T10:00:00+00:00", "2026-09-08T10:00:05+00:00", "ok", None, rows=536)
    rec("contracts", "2026-09-08T10:00:00+00:00", "2026-09-08T10:00:05+00:00", "error", "x", rows=0)
    evs = store.list_events()
    assert [e["source"] for e in evs] == ["data_landed:trades"]
    assert evs[0]["level"] == 2 and evs[0]["kind"] == "data_landed" and evs[0]["meta"]["rows"] == 1277
    assert store.job_durations()["trades"] == [5.0]
    rec("trades", "2026-09-09T10:00:00+00:00", "2026-09-09T10:00:05+00:00", "ok", None, rows=1277)
    assert len(store.list_events()) == 2                     # same rows, different day -> new event
