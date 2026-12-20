"""Study execution + the study_cycle job (src/research/execute.py): events ->
ladder -> validate -> guardrails -> execute_decisions (dry-run broker) ->
paper twin rows; budget gating, ARM-LIVE gating, planner slots."""
from datetime import date, datetime, timedelta, timezone

from src.config import load_config
from src.research.action_study import ActionStudy, ChainLink, StudyPosition, StudySell
from src.research.budget import Budget
from src.research.execute import execute_study, run_study_cycle
from src.storage.db import Store
from src.watch.events import Event

NOW = datetime(2026, 9, 8, 15, 0, tzinfo=timezone.utc)
UNIVERSE = {"X", "SH", "NVDA", "OLD", "MANUAL"}


def _cfg(monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    assert cfg.dry_run is True
    cfg.raw["risk"]["inverse_etfs"] = ["SH"]
    cfg.raw["risk"]["max_position_usd"] = 50
    cfg.raw["strategy"]["studies"] = {"max_positions_per_study": 3, "min_conviction": 0.4}
    cfg.raw["research"] = {"enabled": True, "min_level": 2, "max_event_age_h": 24,
                           "max_studies_per_cycle": 3,
                           "budget": {"daily_usd": 5, "weekend_pool_usd": 15},
                           "level_caps": {2: {"max_usd": 0.1}, 3: {"max_usd": 1.5}}}
    return cfg


class FakeBroker:
    def __init__(self):
        self.placed = []

    def reset_cycle_cache(self): pass
    def login(self): pass
    def close(self): pass
    def open_orders(self): return {}

    def account_summary(self):
        return {"portfolio_value": 1000.0, "buying_power": 1000.0}

    def positions(self):
        return {"OLD": {"quantity": 2.0, "price": 10.0, "average_buy_price": 10.0, "equity": 20.0},
                "MANUAL": {"quantity": 5.0, "price": 10.0, "average_buy_price": 10.0, "equity": 50.0}}

    def latest_prices(self, syms):
        return {s: {"X": 30.0, "SH": 20.0, "NVDA": 100.0, "OLD": 10.0, "MANUAL": 10.0}.get(s) for s in syms}

    def place_buy(self, ticker, usd):
        self.placed.append(("buy", ticker, usd))
        return {"status": "dry_run", "id": None}

    def place_sell(self, ticker, qty):
        self.placed.append(("sell", ticker, qty))
        return {"status": "dry_run", "id": None}


def _study():
    return ActionStudy(
        event_summary="tariffs", hypothesis_family="policy_shock",
        consequence_chain=[ChainLink(actor="steel", mechanism="m", direction="up", lag_days=5, confidence=0.6)],
        positions=[StudyPosition(ticker="X", instrument="equity", direction="long", conviction=0.8,
                                 horizon_days=20, invalidation="i", why_unseen="w"),
                   StudyPosition(ticker="SH", instrument="inverse_etf", direction="short", conviction=0.5,
                                 horizon_days=10, invalidation="i", why_unseen="w"),
                   StudyPosition(ticker="NVDA", instrument="put", direction="short", conviction=0.6,
                                 horizon_days=30, invalidation="i", why_unseen="w")],
        sells=[StudySell(ticker="OLD", reason="squeeze"), StudySell(ticker="MANUAL", reason="x")],
        albatross=None, data_gaps=[], sources=[])


def _mark_agent_opened(store, ticker="OLD"):
    rid = store.start_run(True)
    store.record_order(rid, ticker, "buy", 2.0, 10.0, 20.0, "market", "submitted", True)


def test_execute_study_dry_run(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    _mark_agent_opened(store)
    broker = FakeBroker()
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.5)
    res = execute_study(cfg, store, broker, _study(), study_id=sid, level=3, now=NOW,
                        universe=UNIVERSE, live_allowed=True)
    assert res["proposals"] == 3 and res["executed"] == 3 and res["errors"] == 0
    assert sorted(p[:2] for p in broker.placed) == [("buy", "SH"), ("buy", "X"), ("sell", "OLD")]
    orders = store.list_orders()
    assert {o["ticker"]: o["study_id"] for o in orders if o["study_id"]} == {"X": sid, "SH": sid, "OLD": sid}
    assert next(o for o in orders if o["ticker"] == "SH")["instrument"] == "inverse_etf"
    twins = store.list_study_positions(study_id=sid)
    assert {t["ticker"]: (t["instrument"], t["executed"]) for t in twins} == \
        {"X": ("equity", 1), "SH": ("inverse_etf", 1), "NVDA": ("put", 0)}
    x = next(t for t in twins if t["ticker"] == "X")
    assert x["entry_price"] == 30.0 and x["entry_date"] == "2026-09-08" and x["horizon_end"] == "2026-09-28"
    assert x["order_id"] is not None and x["family"] == "policy_shock" and x["level"] == 3
    assert store.get_study(sid)["status"] == "executed"
    props = store.list_proposals(res["run_id"])
    assert len(props) == 3 and all(p["study_id"] == sid for p in props)


def test_execute_study_live_unarmed_records_proposals_only(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    broker = FakeBroker()
    sid = store.record_study(1, 2, "policy_shock", "t", "{}", None, "m", 0.1)
    res = execute_study(cfg, store, broker, _study(), study_id=sid, level=2, now=NOW,
                        universe=UNIVERSE, live_allowed=False)
    assert broker.placed == [] and res["executed"] == 0 and res["proposed"] == 2   # X + SH (OLD not agent-opened)
    assert store.get_study(sid)["status"] == "proposed"
    assert [p["status"] for p in store.list_proposals(res["run_id"])] == ["proposed", "proposed"]
    assert len(store.list_study_positions(study_id=sid)) == 3           # twin recorded regardless


class FakeLadder:
    def __init__(self, study=None, cost=0.05, level_used=None):
        self.study, self.cost, self.level_used = study, cost, level_used
        self.calls = []

    def study_event(self, ev, level):
        self.calls.append((ev["id"], level))
        return self.study, {"level_used": self.level_used or level, "model": "fake", "cost_usd": self.cost,
                            "memo": "memo" if level >= 3 else None, "notes": [], "tickers": ev["tickers"]}


def _seed_events(store, n=2, level=3, age_h=1):
    ids = []
    for i in range(n):
        titles = ("Tariffs hit steel importers", "Chip export controls widen", "Drug recall expands")
        ids.append(store.record_event(Event("rss:x", "article", f"{titles[i % 3]} ({age_h}h)",
                                            url=f"https://s{i}-{age_h}",
                                            tickers=["X"], level=level),
                                      seen_at=(NOW - timedelta(hours=age_h)).isoformat()))
    return ids


def test_run_study_cycle_end_to_end(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    ids = _seed_events(store, 2)
    ladder = FakeLadder(_study())
    budget = Budget(store, cfg.raw["research"])
    out = run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=NOW, max_studies=3,
                          universe=UNIVERSE, live_allowed=True)
    assert out["studied"] == 2 and out["executed"] > 0 and out["queued"] == 0
    evs = {e["id"]: e for e in store.list_events()}
    assert all(evs[i]["status"] == "studied" and evs[i]["study_id"] for i in ids)
    assert len(store.list_studies()) == 2 and store.list_studies()[0]["memo"] == "memo"
    assert ladder.calls == [(ids[1], 3), (ids[0], 3)]                 # newest first


def test_run_study_cycle_budget_queues_and_requeues(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    ids = _seed_events(store, 1)
    budget = Budget(store, cfg.raw["research"])
    budget.charge("claude-opus-5", {"input_tokens": 1_000_000}, level=3, now=NOW)   # $5 -> nothing left
    ladder = FakeLadder(_study())
    out = run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=NOW, max_studies=3,
                          universe=UNIVERSE, live_allowed=True)
    assert out["queued"] == 1 and ladder.calls == []
    assert store.list_events()[0]["status"] == "queued"
    tomorrow = NOW + timedelta(hours=20)          # next local day, event still < 24h old
    out = run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=tomorrow, max_studies=3,
                          universe=UNIVERSE, live_allowed=True)
    assert out["studied"] == 1 and ladder.calls == [(ids[0], 3)]      # queued events are retried


def test_run_study_cycle_ignores_stale_and_failed(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    stale = _seed_events(store, 1, age_h=30)[0]
    fresh = _seed_events(store, 1, age_h=1)[0]
    ladder = FakeLadder(None, cost=0.02)                                # ladder returns no study
    budget = Budget(store, cfg.raw["research"])
    out = run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=NOW, max_studies=3,
                          universe=UNIVERSE, live_allowed=True)
    evs = {e["id"]: e for e in store.list_events()}
    assert evs[stale]["status"] == "ignored" and evs[fresh]["status"] == "ignored"
    assert out["ignored"] >= 1 and ladder.calls == [(fresh, 3)]
    failed = store.list_studies(status="failed")
    assert len(failed) == 1 and failed[0]["cost_usd"] == 0.02           # cost still audited


def test_planner_emits_study_cycle_slots():
    from zoneinfo import ZoneInfo
    from src.conductor.schedule import plan_day
    ccfg = {"weekend": {"heavy_loaders": ["x"]}}
    rcfg = {"enabled": True, "interval_min": 15, "window_local": ["06:00", "20:00"]}
    tue = plan_day(date(2026, 9, 8), {}, [], ccfg, rcfg)
    sat = plan_day(date(2026, 9, 5), {}, [], ccfg, rcfg)
    for tl in (tue, sat):
        sc = [s for s in tl.slots if s.job == "study_cycle"]
        assert len(sc) == 56                                              # 06:00 .. 19:45 PT
        assert sc[0].at == datetime(tl.day.year, tl.day.month, tl.day.day, 6, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
        assert tl.slots == sorted(tl.slots, key=lambda s: s.at)
    assert not [s for s in plan_day(date(2026, 9, 8), {}, [], ccfg, {"enabled": False}).slots if s.job == "study_cycle"]
    assert not [s for s in plan_day(date(2026, 9, 8), {}, [], ccfg).slots if s.job == "study_cycle"]


# --------------------------------------------------------------------------- #
# deep queue aging, story dedupe, priority
# --------------------------------------------------------------------------- #
def test_deep_events_age_slower(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    cfg.raw["research"]["deep_queue_age_h"] = 96
    store = Store(tmp_path / "a.sqlite")
    shallow = store.record_event(Event("rss:x", "article", "old shallow", url="https://os", level=3),
                                 seen_at=(NOW - timedelta(hours=30)).isoformat())
    deep = store.record_event(Event("rss:x", "article", "old deep official money", url="https://od",
                                    tickers=["X"], level=4), seen_at=(NOW - timedelta(hours=30)).isoformat())
    ancient = store.record_event(Event("rss:x", "article", "ancient deep", url="https://ad", level=5),
                                 seen_at=(NOW - timedelta(hours=100)).isoformat())
    ladder = FakeLadder(_study())
    budget = Budget(store, cfg.raw["research"])
    run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=NOW, max_studies=3,
                    universe=UNIVERSE, live_allowed=True)
    evs = {e["id"]: e for e in store.list_events()}
    assert evs[shallow]["status"] == "ignored" and evs[ancient]["status"] == "ignored"
    assert evs[deep]["status"] == "studied" and ladder.calls == [(deep, 4)]


def test_duplicate_story_not_restudied(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    first = store.record_event(Event("rss:a", "article", "White House imposes steel tariffs on imports",
                                     url="https://a", tickers=["X"], level=3),
                               seen_at=(NOW - timedelta(minutes=30)).isoformat())
    second = store.record_event(Event("rss:b", "article", "Steel tariffs imposed on imports by the White House",
                                      url="https://b", tickers=["X"], level=3),
                                seen_at=(NOW - timedelta(minutes=10)).isoformat())
    ladder = FakeLadder(_study())
    budget = Budget(store, cfg.raw["research"])
    out = run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=NOW, max_studies=3,
                          universe=UNIVERSE, live_allowed=True)
    evs = {e["id"]: e for e in store.list_events()}
    studied = [i for i in (first, second) if evs[i]["status"] == "studied"]
    dup = [i for i in (first, second) if evs[i]["status"] == "ignored"]
    assert len(studied) == 1 and len(dup) == 1 and len(ladder.calls) == 1
    assert evs[dup[0]]["study_id"] == evs[studied[0]]["study_id"]     # linked to the study of the same story
    assert out["duplicates"] == 1


def test_priority_prefers_level_velocity_and_tickers(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    newer_low = store.record_event(Event("rss:x", "article", "Something ordinary happened", url="https://n", level=2),
                                   seen_at=(NOW - timedelta(minutes=1)).isoformat())
    older_high = store.record_event(Event("rss:y", "article", "Senator pushes contract for Nucor", url="https://o",
                                          tickers=["X"], level=4), seen_at=(NOW - timedelta(hours=3)).isoformat())
    ladder = FakeLadder(_study())
    budget = Budget(store, cfg.raw["research"])
    run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=NOW, max_studies=1,
                    universe=UNIVERSE, live_allowed=True)
    assert ladder.calls == [(older_high, 4)]
    assert store.list_events(status="new")[0]["id"] == newer_low


def test_execute_study_gated_family_is_paper_only(tmp_path, monkeypatch):
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    store.set_family_gate("policy_shock", False, 25, -0.01, 0.4, "auto")
    broker = FakeBroker()
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.1)
    res = execute_study(cfg, store, broker, _study(), study_id=sid, level=3, now=NOW,
                        universe=UNIVERSE, live_allowed=True)
    assert broker.placed == [] and res["status"] == "paper_only"
    assert store.get_study(sid)["status"] == "paper_only"
    assert len(store.list_study_positions(study_id=sid)) == 3           # twin still recorded
    # operator override re-enables execution for the family
    res = execute_study(cfg, store, broker, _study(), study_id=sid, level=3, now=NOW,
                        universe=UNIVERSE, live_allowed=True, family_overrides={"policy_shock": {"live": True}})
    assert res["status"] == "executed" and broker.placed


def test_api_error_requeues_and_stops_cycle(tmp_path, monkeypatch):
    """A billing/network error must not burn events: requeue and stop the cycle."""
    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    ids = _seed_events(store, 3)

    class ErrLadder:
        def __init__(self):
            self.calls = 0

        def study_event(self, ev, level):
            self.calls += 1
            return None, {"level_used": level, "model": "m", "cost_usd": 0.0, "memo": None,
                          "notes": ["error: BadRequestError: credit balance is too low"], "tickers": []}

    ladder = ErrLadder()
    budget = Budget(store, cfg.raw["research"])
    out = run_study_cycle(cfg, store, FakeBroker(), ladder, budget, now=NOW, max_studies=3,
                          universe=UNIVERSE, live_allowed=True)
    assert ladder.calls == 1 and out["errors"] == 1 and out["ignored"] == 0
    statuses = {e["id"]: e["status"] for e in store.list_events()}
    assert list(statuses.values()).count("queued") == 1 and list(statuses.values()).count("new") == 2
    assert store.list_studies() == []                                  # no failed-study rows for API errors


def test_execute_study_persists_notes_and_account_snapshot(tmp_path, monkeypatch):
    """Dissection hooks: the validation/proposal notes (why positions were
    dropped) land on the study row, and the account the study was vetted under
    is snapshotted."""
    import json

    cfg = _cfg(monkeypatch)
    store = Store(tmp_path / "a.sqlite")
    _mark_agent_opened(store)
    sid = store.record_study(1, 3, "policy_shock", "t", "{}", None, "m", 0.5)
    res = execute_study(cfg, store, FakeBroker(), _study(), study_id=sid, level=3,
                        now=NOW, universe=UNIVERSE, live_allowed=True)

    notes = json.loads(store.get_study(sid)["notes"])
    assert notes == res["notes"] and isinstance(notes, list)
    assert any("NVDA" in n for n in notes)        # put dropped: no chain in the stub

    snap = store.latest_account_snapshot()
    assert snap["kind"] == "study" and snap["run_id"] == res["run_id"]
    assert snap["n_positions"] == 2 and snap["portfolio_value"] == 1000.0
