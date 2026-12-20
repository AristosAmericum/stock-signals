"""API + service tests — network-free.

Covers the pipeline seam (propose vets WITHOUT executing; execute then places),
the proposals/annotations store, the sell-only manual-order path (buys are
disabled now that the conductor trades autonomously; sells are never blocked),
the account/dissect read-only routers, and the read-only SQL guard on the
reference explorer. A FakeBroker stands in for the MCP broker so nothing
touches the network.
"""
import sqlite3
from datetime import datetime
from types import SimpleNamespace as NS

import pandas as pd

from src.agent.run import execute_decisions, propose_cycle
from src.api import service
from src.config import load_config
from src.storage.db import Store

TODAY = datetime.now().strftime("%Y-%m-%d")


def canon(rows):
    return pd.DataFrame(rows, columns=["ticker", "date", "value"])


class FakeBroker:
    """Duck-typed dry-run broker: canned reads, stubbed writes, no network."""
    def __init__(self):
        self.placed = []

    def reset_cycle_cache(self): pass
    def login(self): pass
    def open_orders(self): return {}

    def account_summary(self):
        return {"portfolio_value": 1000.0, "buying_power": 1000.0}

    def positions(self):
        return {"OLD": {"quantity": 2.0, "price": 10.0,
                        "average_buy_price": 10.0, "equity": 20.0}}

    def latest_prices(self, syms):
        return {str(s).upper(): 50.0 for s in syms}

    def place_buy(self, ticker, usd):
        self.placed.append(("buy", ticker, usd))
        return {"status": "dry_run", "id": None}

    def place_sell(self, ticker, qty):
        self.placed.append(("sell", ticker, qty))
        return {"status": "dry_run", "id": None}


def test_propose_vets_without_executing_then_execute_places(tmp_path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    assert cfg.dry_run is True
    # Pin scoring to the congress signal so the test is independent of whatever
    # weights config.yaml currently ships.
    cfg.raw["scoring"]["weights"] = {"congress": 1.0}
    cfg.raw["scoring"]["lookback_days"] = {"congress": 365}
    # Single-signal fixture: the shipped min_signals=2 cross-confirmation floor
    # would zero it (covered in test_scoring). Post exit-engine merge the OLD
    # manual holding is never sold (agent-opened only), so the AAPL buy must
    # carry this test on its own.
    cfg.raw["scoring"]["min_signals"] = 1
    store = Store(tmp_path / "a.sqlite")
    broker = FakeBroker()
    run_id = store.start_run(cfg.dry_run)

    frames = {"congress": canon([("AAPL", TODAY, 90000), ("OLD", TODAY, -90000)])}
    acct, positions = broker.account_summary(), broker.positions()

    decisions = propose_cycle(cfg, store, run_id, broker, acct, positions,
                              frames, broker.latest_prices)
    # The human gate: propose scores + vets, but executes NOTHING.
    assert decisions
    assert broker.placed == []
    assert store.list_scores(run_id)
    assert store.list_orders(run_id) == []

    summary = execute_decisions(cfg, store, run_id, broker, decisions)
    assert summary["executed"] >= 1
    assert broker.placed
    assert store.list_orders(run_id)


def test_open_orders_endpoint(monkeypatch):
    """GET /api/orders/open flattens the broker map and sorts newest-first."""
    class OrdBroker:
        def reset_cycle_cache(self): pass
        def open_orders(self):
            return {"NOEM": {"side": "buy", "state": "queued", "notional_usd": 20.91,
                             "quantity": None, "order_id": "o-1",
                             "created_at": "2026-07-08T09:00:00Z"},
                    "AAPL": {"side": "buy", "state": "new", "notional_usd": 5.0,
                             "quantity": None, "order_id": "o-2",
                             "created_at": "2026-07-08T11:00:00Z"}}

    from fastapi.testclient import TestClient

    from src.api.routers import portfolio as portmod
    monkeypatch.setattr(portmod, "get_broker", lambda: OrdBroker())
    from src.api.app import app
    j = TestClient(app).get("/api/orders/open").json()
    assert [o["ticker"] for o in j["orders"]] == ["AAPL", "NOEM"]  # newest-first
    assert j["orders"][0]["notional_usd"] == 5.0


def test_open_orders_endpoint_502_on_failure(monkeypatch):
    class BadBroker:
        def reset_cycle_cache(self): pass
        def open_orders(self): raise RuntimeError("boom")

    from fastapi.testclient import TestClient

    from src.api.routers import portfolio as portmod
    monkeypatch.setattr(portmod, "get_broker", lambda: BadBroker())
    from src.api.app import app
    r = TestClient(app).get("/api/orders/open")
    assert r.status_code == 502 and "RuntimeError" in r.json()["detail"]


def test_propose_dedups_queued_buy(tmp_path, monkeypatch):
    """A ticker with a live queued buy on Robinhood is auto-rejected by
    guardrails during the propose cycle (double-buy guard)."""
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    cfg.raw["scoring"]["weights"] = {"congress": 1.0}
    cfg.raw["scoring"]["lookback_days"] = {"congress": 365}
    cfg.raw["scoring"]["min_signals"] = 1  # single-signal fixture (see test_scoring)
    store = Store(tmp_path / "dedup.sqlite")

    class QueuedBroker(FakeBroker):
        def open_orders(self):
            return {"AAPL": {"side": "buy", "state": "queued", "notional_usd": 20.91,
                             "quantity": None, "order_id": "o-1", "created_at": TODAY}}

    broker = QueuedBroker()
    run_id = store.start_run(cfg.dry_run)
    frames = {"congress": canon([("AAPL", TODAY, 90000), ("OLD", TODAY, -90000)])}
    acct, positions = broker.account_summary(), broker.positions()

    decisions = propose_cycle(cfg, store, run_id, broker, acct, positions,
                              frames, broker.latest_prices)
    by = {d.proposal.ticker: d for d in decisions}
    assert "AAPL" in by and not by["AAPL"].approved
    assert "already queued" in by["AAPL"].reason


def test_store_proposals_and_annotations_roundtrip(tmp_path):
    store = Store(tmp_path / "b.sqlite")
    rid = store.start_run(True)
    pid = store.record_proposal(rid, "AAPL", "buy", 0.8, 42.0, 0.0, 50.0,
                                "approved", "proposed")
    assert store.list_proposals(rid, status="proposed")[0]["ticker"] == "AAPL"

    store.update_proposal(pid, status="approved", approved_usd=30.0, note="ok")
    p = store.get_proposal(pid)
    assert p["status"] == "approved" and p["approved_usd"] == 30.0 and p["decided_at"]

    store.add_annotation("looks good", run_id=rid, proposal_id=pid, ticker="AAPL")
    notes = store.list_annotations(run_id=rid)
    assert notes and notes[0]["text"] == "looks good"


def test_manual_buy_rejected_before_any_broker_call(tmp_path, monkeypatch):
    """Manual buys are disabled (the conductor trades autonomously). The
    rejection must land BEFORE the broker is touched — no login, no reads."""
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    store = Store(tmp_path / "c.sqlite")

    class ExplodingBroker:
        def __getattr__(self, name):
            raise AssertionError(f"broker.{name} must not be called for a manual buy")

    try:
        service.manual_order(cfg, store, ExplodingBroker(), "MSFT", "buy")
        raise AssertionError("manual buy should raise")
    except ValueError as e:
        assert "manual buys are disabled" in str(e)
    assert store.list_orders() == []


def test_manual_sell_never_blocked(tmp_path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    store = Store(tmp_path / "d.sqlite")
    broker = FakeBroker()

    res = service.manual_order(cfg, store, broker, "OLD", "sell")
    assert res["approved"] is True
    sells = [o for o in store.list_orders() if o["side"] == "sell"]
    assert sells and sells[0]["status"] == "submitted"


def _security_client(tmp_path, monkeypatch, broker):
    """Build a TestClient with a temp securities table + a fake broker."""
    p = tmp_path / "ref.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE securities(ticker, name, sector, industry, "
                "market_cap, num_employees, pe_ratio, in_sp500, in_nasdaq100)")
    con.execute("INSERT INTO securities VALUES "
                "('NVDA','NVIDIA CORP','Electronic Technology','Semiconductors',"
                "5e12, 42000, 31.3, 1, 1)")
    con.commit()
    con.close()

    from fastapi.testclient import TestClient

    from src.api.routers import security as secmod
    monkeypatch.setattr(secmod, "reference_db_path", lambda: p)
    monkeypatch.setattr(secmod, "get_broker", lambda: broker)
    secmod._PROFILE_CACHE.clear()
    from src.api.app import app
    return TestClient(app)


class _ProfileBroker:
    """Fake broker exposing fundamentals() with the live-only profile fields."""
    def __init__(self, raise_on_call=False):
        self.raise_on_call = raise_on_call
        self.calls = 0

    def fundamentals(self, symbols):
        self.calls += 1
        if self.raise_on_call:
            raise RuntimeError("no token")
        return {"NVDA": {"name": "NVIDIA CORP", "sector": "Electronic Technology",
                         "industry": "Semiconductors",
                         "description": "Designs GPUs and AI compute.",
                         "ceo": "Jensen Huang", "headquarters_city": "Santa Clara",
                         "headquarters_state": "California", "year_founded": 1993}}


def test_security_merges_kb_and_live_description(tmp_path, monkeypatch):
    b = _ProfileBroker()
    c = _security_client(tmp_path, monkeypatch, b)
    r = c.get("/api/security/nvda")
    assert r.status_code == 200
    body = r.json()
    assert body["ticker"] == "NVDA"
    assert body["name"] == "NVIDIA CORP"
    assert body["sector"] == "Electronic Technology"
    assert body["industry"] == "Semiconductors"
    assert body["description"] == "Designs GPUs and AI compute."
    assert body["ceo"] == "Jensen Huang"
    assert body["headquarters_city"] == "Santa Clara"
    assert body["year_founded"] == 1993
    # second hit is served from the server-side cache (no extra broker call)
    c.get("/api/security/NVDA")
    assert b.calls == 1


def test_security_degrades_when_broker_unavailable(tmp_path, monkeypatch):
    b = _ProfileBroker(raise_on_call=True)
    c = _security_client(tmp_path, monkeypatch, b)
    body = c.get("/api/security/NVDA").json()
    # KB fields still present; live-only fields null, never a crash
    assert body["name"] == "NVIDIA CORP"
    assert body["sector"] == "Electronic Technology"
    assert body["description"] is None
    assert body["ceo"] is None


def test_reference_sql_readonly_guard(tmp_path, monkeypatch):
    p = tmp_path / "ref.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE t(a, b)")
    con.execute("INSERT INTO t VALUES (1, 2)")
    con.commit()
    con.close()

    from fastapi.testclient import TestClient

    from src.api.routers import reference as refmod
    monkeypatch.setattr(refmod, "reference_db_path", lambda: p)
    from src.api.app import app
    c = TestClient(app)

    assert c.post("/api/reference/sql", json={"sql": "SELECT * FROM t"}).status_code == 200
    assert c.post("/api/reference/sql", json={"sql": "DELETE FROM t"}).status_code == 400
    assert c.post("/api/reference/sql",
                  json={"sql": "SELECT 1; DROP TABLE t"}).status_code == 400
    assert c.get("/api/reference/tables").json()["tables"][0]["name"] == "t"


# --------------------------------------------------------------------------- #
# members router (corruption leaderboard + detail + posts stream)
# --------------------------------------------------------------------------- #
def _members_client(tmp_path, monkeypatch):
    """TestClient over a tmp reference.sqlite seeded with two scored members."""
    from src.storage.dataset_db import DatasetStore, make_uid

    p = tmp_path / "ref.sqlite"
    store = DatasetStore(p)
    store.upsert_frame("members", pd.DataFrame([
        {"bioguide_id": "A000001", "full_name": "Alice Alpha", "party": "D",
         "chamber": "H", "state": "CA"},
        {"bioguide_id": "B000002", "full_name": "Bob Beta", "party": "R",
         "chamber": "S", "state": "TX"},
    ]))
    store.upsert_frame("member_scores", pd.DataFrame([
        {"bioguide_id": "A000001", "trades_total": 2, "trades_scored": 2,
         "coverage": 1.0, "excess_90": 0.2, "trading_raw": 0.05,
         "trading_score": 100.0, "hit_rate": 1.0, "total_receipts": 1e6,
         "donation_score": 100.0, "composite": 100.0},
        {"bioguide_id": "B000002", "trades_total": 1, "trades_scored": 1,
         "coverage": 1.0, "excess_90": -0.1, "trading_raw": -0.01,
         "trading_score": 50.0, "hit_rate": 0.0, "total_receipts": None,
         "donation_score": None, "composite": 50.0},
    ]))
    store.upsert_frame("member_committees", pd.DataFrame([
        {"bioguide_id": "A000001", "committee": "House Armed Services"}]))
    trade = {"bioguide_id": "A000001", "ticker": "NVDA", "txn_type": "buy",
             "txn_date": "2025-05-01", "raw_amount": "$1,001 - $15,000",
             "amount_min": 1000.0, "amount_max": 15000.0}
    store.upsert_frame("trades", pd.DataFrame([trade]))
    uid = make_uid([trade["bioguide_id"], trade["ticker"], trade["txn_type"],
                    trade["txn_date"], trade["raw_amount"]])
    store.upsert_frame("trade_returns", pd.DataFrame([
        {"uid": uid, "bioguide_id": "A000001", "ticker": "NVDA", "txn_type": "buy",
         "txn_date": "2025-05-01", "entry_date": "2025-05-01", "weight": 8000.0,
         "excess_30": 0.05, "mature_30": 1, "excess_90": 0.2, "mature_90": 1}]))

    from fastapi.testclient import TestClient

    from src.api.routers import members as memmod
    monkeypatch.setattr(memmod, "reference_db_path", lambda: p)
    from src.api.app import app
    return TestClient(app), store


def test_members_leaderboard_sorted_and_filtered(tmp_path, monkeypatch):
    c, _ = _members_client(tmp_path, monkeypatch)
    j = c.get("/api/members").json()
    assert j["total"] == 2 and [r["bioguide_id"] for r in j["rows"]] == ["A000001", "B000002"]
    assert j["rows"][0]["full_name"] == "Alice Alpha"
    assert j["rows"][0]["composite"] == 100.0
    assert j["rows"][1]["donation_score"] is None

    j = c.get("/api/members?party=R").json()
    assert j["total"] == 1 and j["rows"][0]["bioguide_id"] == "B000002"
    j = c.get("/api/members?q=alice").json()
    assert j["total"] == 1 and j["rows"][0]["bioguide_id"] == "A000001"
    assert c.get("/api/members?sort=evil_column").status_code == 400


def test_member_detail_joins_trade_returns(tmp_path, monkeypatch):
    c, _ = _members_client(tmp_path, monkeypatch)
    j = c.get("/api/members/A000001").json()
    assert j["member"]["full_name"] == "Alice Alpha"
    assert j["score"]["composite"] == 100.0
    assert j["sectors"] == ["aerospace", "defense", "industrial"]
    t = j["trades"][0]
    assert t["ticker"] == "NVDA" and t["excess_90"] == 0.2 and t["mature_90"] == 1
    assert c.get("/api/members/Z999999").status_code == 404


def _seed_posts(store):
    posts = [
        {"bioguide_id": "A000001", "handle": "alice.test", "author_did": "did:plc:a",
         "author_handle": "alice.test", "uri": f"at://did:plc:a/app.bsky.feed.post/p{i}",
         "text": f"post {i}", "created_at": f"2026-06-0{i}T10:00:00Z", "is_repost": 0,
         "reply_count": i, "repost_count": 0, "like_count": i * 10, "quote_count": 0}
        for i in (1, 2, 3)
    ] + [
        {"bioguide_id": "B000002", "handle": "bob.test", "author_did": "did:plc:x",
         "author_handle": "someone.else", "uri": "at://did:plc:x/app.bsky.feed.post/r1",
         "text": "reposted thing", "created_at": "2026-06-09T10:00:00Z", "is_repost": 1},
    ]
    store.upsert_frame("member_posts", pd.DataFrame(posts))


def test_posts_stream_newest_first_and_filtered(tmp_path, monkeypatch):
    c, store = _members_client(tmp_path, monkeypatch)
    _seed_posts(store)
    j = c.get("/api/posts").json()
    assert j["total"] == 4
    assert [p["created_at"][:10] for p in j["posts"]] == [
        "2026-06-09", "2026-06-03", "2026-06-02", "2026-06-01"]
    assert j["posts"][0]["full_name"] == "Bob Beta" and j["posts"][0]["is_repost"] == 1
    j = c.get("/api/posts?bioguide=A000001").json()
    assert j["total"] == 3 and all(p["bioguide_id"] == "A000001" for p in j["posts"])
    j = c.get("/api/posts?limit=2&offset=2").json()
    assert [p["text"] for p in j["posts"]] == ["post 2", "post 1"]
    # per-member alias route
    j = c.get("/api/members/B000002/posts").json()
    assert j["total"] == 1 and j["posts"][0]["text"] == "reposted thing"


def test_posts_authors_for_filter_dropdown(tmp_path, monkeypatch):
    c, store = _members_client(tmp_path, monkeypatch)
    _seed_posts(store)
    j = c.get("/api/posts/authors").json()
    assert {(a["bioguide_id"], a["post_count"]) for a in j["authors"]} == {
        ("A000001", 3), ("B000002", 1)}
    assert all(a["full_name"] for a in j["authors"])


def test_posts_degrade_when_table_missing(tmp_path, monkeypatch):
    """A reference.sqlite from before the member_posts migration must 200-empty,
    not 500 — the router can't assume every deployed DB has run the new DDL."""
    p = tmp_path / "ref.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE members(bioguide_id TEXT PRIMARY KEY, full_name TEXT)")
    con.commit()
    con.close()

    from fastapi.testclient import TestClient

    from src.api.routers import members as memmod
    monkeypatch.setattr(memmod, "reference_db_path", lambda: p)
    from src.api.app import app
    c = TestClient(app)
    assert c.get("/api/posts").json() == {"posts": [], "total": 0, "limit": 50, "offset": 0}
    assert c.get("/api/posts/authors").json() == {"authors": []}


def test_live_pending_order_state_is_recorded_as_submitted(tmp_path):
    """A broker result in one of Robinhood's live-pending states ("unconfirmed",
    "new", ...) means the order EXISTS and will fill; it must be recorded as
    `submitted` so the position is agent-owned (exit engine), not as an audit
    `error`. 2026-09-08: five filled buys were logged as errors and orphaned."""
    from types import SimpleNamespace as NS

    from src.agent.run import execute_decision
    from src.risk.guardrails import Decision
    from src.strategy.decide import TradeProposal

    class PendingBroker(FakeBroker):
        def __init__(self, state):
            super().__init__()
            self.state = state

        def place_buy(self, ticker, usd):
            self.placed.append(("buy", ticker, usd))
            return {"status": self.state, "id": f"rh-{ticker}"}

    cfg = NS(dry_run=False, execution={"order_type": "market"})
    store = Store(tmp_path / "pending.sqlite")
    run_id = store.start_run(False)
    for state, expect in (("unconfirmed", "submitted"), ("new", "submitted"),
                          ("partially_filled", "submitted"), ("filled", "submitted"),
                          ("rejected", "error"), ("failed", "error"), ("bogus", "error")):
        summary = {"approved": 0, "rejected": 0, "executed": 0, "errors": 0, "spend": 0.0}
        d = Decision(TradeProposal(ticker=state.upper()[:4], side="buy", composite=0.9,
                                   target_usd=20.0, est_price=10.0), True, "approved")
        oid = execute_decision(cfg, store, run_id, PendingBroker(state), d, summary)
        row = next(o for o in store.list_orders(run_id) if o["id"] == oid)
        assert row["status"] == expect, (state, row["status"])
        assert (summary["executed"], summary["errors"]) == ((1, 0) if expect == "submitted" else (0, 1))
    # only the placed ones are agent-owned for the exit engine
    assert store.agent_opened_tickers(dry_run=False) == {"UNCO", "NEW", "PART", "FILL"}


# --------------------------------------------------------------------------- #
# account + dissect routers (the read-only trial dashboard)
# --------------------------------------------------------------------------- #
RISK_CFG = {"max_trades_per_day": 5, "max_daily_spend_usd": 200,
            "max_open_positions": 15}

LIVE_POSITIONS = {"AAPL": {"quantity": 0.2, "price": 110.0,
                           "average_buy_price": 100.0, "equity": 22.0}}


class _AcctBroker:
    """Live account reads only — the account view never writes."""
    def __init__(self, fail: bool = False):
        self.fail = fail

    def reset_cycle_cache(self): pass

    def account_summary(self):
        if self.fail:
            raise RuntimeError("no token")
        return {"portfolio_value": 1100.0, "buying_power": 400.0}

    def positions(self):
        if self.fail:
            raise RuntimeError("no token")
        return {t: dict(v) for t, v in LIVE_POSITIONS.items()}


class _ExplodingBroker:
    """Any attribute access is a test failure (used where no broker call may happen)."""
    def __getattr__(self, name):
        raise AssertionError(f"broker.{name} must not be called")


def _seed_trial_db(tmp_path):
    """A Store carrying one row of each ledger kind plus the SPY month series."""
    store = Store(tmp_path / "trial.sqlite")
    run_id = store.start_run(False)
    # the snapshot precedes the orders, as it does in a real cycle, so
    # `account_then` on a decision resolves to the state it was made under
    store.snapshot_account(run_id, "cycle",
                           {"portfolio_value": 1000.0, "buying_power": 500.0},
                           LIVE_POSITIONS, False)
    store.record_score(run_id, "AAPL", 0.71, {"congress": 0.5})
    store.record_score(run_id, "TSLA", 0.20, {"congress": 0.1})
    buy_id = store.record_order(run_id, "AAPL", "buy", 0.0, 100.0, 20.0, "market",
                                "submitted", False, reason="approved",
                                rh_order_id="rh-1")
    store.record_order(run_id, "MSFT", "buy", 0.0, 300.0, 20.0, "market",
                       "rejected", False, reason="max_open_positions 15 reached")
    store.record_skips(run_id, [{"ticker": "TSLA", "composite": 0.20, "rank": 2,
                                 "reason": "below_threshold",
                                 "detail": "0.20 <= 0.30", "price": 200.0}])
    store.record_exit_checks(run_id, [{"ticker": "AAPL", "price": 110.0,
                                       "avg_price": 100.0, "quantity": 0.2,
                                       "hwm": 112.0, "pnl_pct": 0.10,
                                       "dd_from_hwm_pct": -0.018, "held_days": 3,
                                       "tiers_fired": 0, "rule": None,
                                       "dist_stop_pct": -0.13}], intraday=False)
    store.finish_run(run_id, "executed", {"executed": 1})
    store.snapshot_prices({"SPY": 500.0}, day="2026-09-08")
    store.snapshot_prices({"SPY": 515.0}, day="2026-09-30")
    return store, run_id, buy_id


def _seed_ref_prices(tmp_path):
    """A tiny security_prices table — the forward-return source."""
    p = tmp_path / "ref.sqlite"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE security_prices(ticker TEXT, date TEXT, close REAL)")
    rows = ([("AAPL", f"2026-09-{d:02d}", 100.0 + d) for d in range(1, 29)]
            + [("TSLA", f"2026-09-{d:02d}", 200.0 + d) for d in range(1, 29)])
    con.executemany("INSERT INTO security_prices VALUES (?, ?, ?)", rows)
    con.commit()
    con.close()
    return p


def _trial_client(tmp_path, monkeypatch, broker=None, cfg_dry_run=False):
    """TestClient with the account/dissect routers pointed at the seeded DBs."""
    store, run_id, buy_id = _seed_trial_db(tmp_path)
    ref = _seed_ref_prices(tmp_path)
    cfg = NS(dry_run=cfg_dry_run, risk=dict(RISK_CFG))
    b = broker or _AcctBroker()

    from fastapi.testclient import TestClient

    from src.api.routers import account as accmod
    from src.api.routers import dissect as dismod
    for mod in (accmod, dismod):
        monkeypatch.setattr(mod, "get_store", lambda: store)
        monkeypatch.setattr(mod, "reference_db_path", lambda: ref)
        if hasattr(mod, "get_config"):
            monkeypatch.setattr(mod, "get_config", lambda: cfg)
        if hasattr(mod, "get_broker"):
            monkeypatch.setattr(mod, "get_broker", lambda: b)
    from src.api.app import app
    return TestClient(app), store, run_id, buy_id


def test_account_summary_live_read(tmp_path, monkeypatch):
    c, _, _, _ = _trial_client(tmp_path, monkeypatch)
    j = c.get("/api/account/summary").json()
    assert j["source"] == "live" and j["dry_run"] is False
    assert j["portfolio_value"] == 1100.0 and j["buying_power"] == 400.0
    assert j["n_positions"] == 1 and j["exposure_usd"] == 22.0
    assert abs(j["unrealized_usd"] - 2.0) < 1e-9          # (110 - 100) * 0.2
    assert abs(j["month_pnl_usd"] - 100.0) < 1e-9         # vs the 1000 base snapshot
    assert abs(j["month_pnl_pct"] - 0.1) < 1e-9
    assert abs(j["spy_month_pct"] - 0.03) < 1e-9          # 515 / 500 - 1
    g = j["guardrails"]
    assert (g["trades_today"], g["max_trades"]) == (1, 5)
    assert (g["spent_today"], g["max_daily_spend"]) == (20.0, 200)
    assert (g["open_positions"], g["max_open_positions"]) == (1, 15)


def test_account_summary_falls_back_to_snapshot(tmp_path, monkeypatch):
    c, store, _, _ = _trial_client(tmp_path, monkeypatch, broker=_AcctBroker(fail=True))
    j = c.get("/api/account/summary").json()
    assert j["source"] == "snapshot"
    assert j["portfolio_value"] == 1000.0 and j["buying_power"] == 500.0
    assert j["as_of"] == store.latest_account_snapshot(False)["ts"]
    assert j["n_positions"] == 1                          # positions come from the snapshot


def test_account_curve_and_positions(tmp_path, monkeypatch):
    c, _, _, buy_id = _trial_client(tmp_path, monkeypatch)
    j = c.get("/api/account/curve?since=2026-09-01").json()
    assert [p["portfolio_value"] for p in j["points"]] == [1000.0]
    assert [s["date"] for s in j["spy"]] == ["2026-09-08", "2026-09-30"]
    assert [(m["ticker"], m["side"], m["order_id"]) for m in j["markers"]] == \
        [("AAPL", "buy", buy_id)]

    rows = c.get("/api/account/positions").json()["positions"]
    assert len(rows) == 1
    r = rows[0]
    assert r["ticker"] == "AAPL" and r["agent_opened"] is True
    assert r["source"] == "score" and r["entry_order_id"] == buy_id
    assert r["hwm"] == 112.0 and r["dist_stop_pct"] == -0.13
    assert abs(r["pnl_pct"] - 0.1) < 1e-9


def test_account_positions_marks_manual_holdings(tmp_path, monkeypatch):
    class ManualBroker(_AcctBroker):
        def positions(self):
            return {"GM": {"quantity": 3.0, "price": 50.0,
                           "average_buy_price": 40.0, "equity": 150.0}}

    c, _, _, _ = _trial_client(tmp_path, monkeypatch, broker=ManualBroker())
    r = c.get("/api/account/positions").json()["positions"][0]
    assert r["ticker"] == "GM" and r["agent_opened"] is False
    assert r["source"] == "manual" and r["entry_ts"] is None and r["hwm"] is None


def test_account_reads_the_mode_from_an_overridden_db(tmp_path, monkeypatch):
    """The laptop dev workflow (spec 12): AGENT_DB_PATH points at a pulled copy
    of the mini's LIVE database while this box's config says dry-run. Filtering
    the rows by the local config would blank the whole Account tab, so the mode
    comes from the data instead."""
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "trial.sqlite"))
    monkeypatch.delenv("AGENT_DRY_RUN", raising=False)
    c, _, _, buy_id = _trial_client(tmp_path, monkeypatch, cfg_dry_run=True)

    j = c.get("/api/account/curve?since=2026-09-01").json()
    assert [m["order_id"] for m in j["markers"]] == [buy_id]
    assert [p["portfolio_value"] for p in j["points"]] == [1000.0]

    rows = c.get("/api/account/positions").json()["positions"]
    assert [r["ticker"] for r in rows] == ["AAPL"] and rows[0]["agent_opened"] is True

    summary = c.get("/api/account/summary").json()
    assert summary["dry_run"] is False            # the DATA's mode, not the box's
    assert summary["guardrails"]["trades_today"] == 1
    assert summary["month_pnl_usd"] == 100.0      # the live-mode base snapshot


def test_account_mode_override_env_wins(tmp_path, monkeypatch):
    """AGENT_DRY_RUN is the operator's explicit answer either way."""
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "trial.sqlite"))
    monkeypatch.setenv("AGENT_DRY_RUN", "true")
    c, _, _, _ = _trial_client(tmp_path, monkeypatch, cfg_dry_run=False)
    assert c.get("/api/account/curve").json()["markers"] == []
    assert c.get("/api/account/summary").json()["dry_run"] is True


def test_dissect_ledger_rows_and_filters(tmp_path, monkeypatch):
    c, _, _, buy_id = _trial_client(tmp_path, monkeypatch)
    j = c.get("/api/dissect/ledger?from=2000-01-01").json()
    assert j["from"] == "2000-01-01" and j["to"] is None
    assert j["total"] == len(j["rows"])
    assert {"buy", "reject", "skip", "hold"} <= {r["kind"] for r in j["rows"]}
    assert all(r["annotated"] is False for r in j["rows"])

    j = c.get("/api/dissect/ledger?from=2000-01-01&kinds=skip").json()
    assert [(r["kind"], r["ticker"]) for r in j["rows"]] == [("skip", "TSLA")]
    assert j["rows"][0]["source"] == "score"

    j = c.get("/api/dissect/ledger?from=2000-01-01&ticker=AAPL&kinds=buy,hold").json()
    assert {r["kind"] for r in j["rows"]} == {"buy", "hold"}
    assert any(r["key"] == f"order:{buy_id}" for r in j["rows"])

    j = c.get("/api/dissect/ledger?from=2000-01-01&sources=exit").json()
    assert [r["kind"] for r in j["rows"]] == ["hold"]

    page = c.get("/api/dissect/ledger?from=2000-01-01&limit=1&offset=0").json()
    nxt = c.get("/api/dissect/ledger?from=2000-01-01&limit=1&offset=1").json()
    assert len(page["rows"]) == 1 and len(nxt["rows"]) == 1
    assert page["rows"][0]["key"] != nxt["rows"][0]["key"]
    assert page["total"] == nxt["total"] > 1

    # a day window that excludes everything still answers
    assert c.get("/api/dissect/ledger?from=2000-01-01&to=2000-01-02").json()["total"] == 0
    # limit is capped server-side (spec: <= 500) and never 500s
    assert c.get("/api/dissect/ledger?from=2000-01-01&limit=9999").status_code == 200


def test_dissect_decision_detail_and_unknown_key(tmp_path, monkeypatch):
    c, _, run_id, buy_id = _trial_client(tmp_path, monkeypatch)
    j = c.get(f"/api/dissect/decision/order:{buy_id}").json()
    assert j["row"]["kind"] == "buy" and j["row"]["ticker"] == "AAPL"
    assert j["evidence"]["order"]["id"] == buy_id
    assert j["evidence"]["rank"] == 1 and j["evidence"]["composite"] == 0.71
    assert j["account_then"]["portfolio_value"] == 1000.0
    assert j["price_path"]["daily"]
    assert j["annotations"] == []

    skip_key = c.get("/api/dissect/ledger?from=2000-01-01&kinds=skip").json()["rows"][0]["key"]
    ev = c.get(f"/api/dissect/decision/{skip_key}").json()["evidence"]
    assert ev["skip"]["reason"] == "below_threshold" and ev["rank"] == 2

    assert c.get("/api/dissect/decision/order:99999").status_code == 404
    assert c.get("/api/dissect/decision/bogus:1").status_code == 404
    assert c.get("/api/dissect/decision/nocolon").status_code == 404


def test_dissect_attribution(tmp_path, monkeypatch):
    c, _, _, _ = _trial_client(tmp_path, monkeypatch)
    j = c.get("/api/dissect/attribution?from=2000-01-01").json()
    assert j["from"] == "2000-01-01" and j["to"]
    score = next(b for b in j["buckets"] if b["source"] == "score")
    assert score["n_buys"] == 1 and score["n_open"] == 1
    assert score["would_be"]["n"] == 1                    # the guardrail reject
    assert j["skips"]["n"] == 1
    assert j["llm_spend_usd"] == 0.0


def test_dissect_annotate_roundtrip_and_verdict_validation(tmp_path, monkeypatch):
    c, _, _, buy_id = _trial_client(tmp_path, monkeypatch)
    r = c.post("/api/dissect/annotate",
               json={"ref_kind": "order", "ref_id": buy_id,
                     "verdict": "sound", "text": "good fill"})
    assert r.status_code == 200 and r.json()["id"]

    j = c.get(f"/api/dissect/annotations?ref_kind=order&ref_id={buy_id}").json()
    assert j["annotations"][0]["verdict"] == "sound"
    assert j["annotations"][0]["text"] == "good fill"

    # a note with no verdict is fine; an invented verdict is not
    assert c.post("/api/dissect/annotate",
                  json={"ref_kind": "order", "ref_id": buy_id,
                        "text": "no call yet"}).status_code == 200
    bad = c.post("/api/dissect/annotate",
                 json={"ref_kind": "order", "ref_id": buy_id,
                       "verdict": "maybe", "text": "x"})
    assert bad.status_code == 400 and "verdict" in bad.json()["detail"]

    j = c.get("/api/dissect/ledger?from=2000-01-01&annotated=true").json()
    assert [r_["key"] for r_ in j["rows"]] == [f"order:{buy_id}"]
    assert j["rows"][0]["verdict"] is None                # newest annotation wins
    j = c.get("/api/dissect/ledger?from=2000-01-01&annotated=false").json()
    assert all(r_["key"] != f"order:{buy_id}" for r_ in j["rows"])


def test_removed_human_gate_endpoints_are_gone(tmp_path, monkeypatch):
    """The approve/reject queue, the propose/execute buttons, the weight tuner
    and the old journal are dead paths now that the conductor trades alone."""
    c, _, _, _ = _trial_client(tmp_path, monkeypatch)
    for method, path in (("POST", "/api/cycle/propose"),
                         ("POST", "/api/cycle/execute"),
                         ("POST", "/api/proposals/1/approve"),
                         ("POST", "/api/proposals/1/reject"),
                         ("POST", "/api/proposals/1/edit"),
                         ("POST", "/api/score"),
                         ("POST", "/api/annotations"),
                         ("GET", "/api/annotations")):
        r = c.request(method, path)
        assert r.status_code in (404, 405), (path, r.status_code)


def test_kept_read_endpoints_still_served(tmp_path, monkeypatch):
    store = Store(tmp_path / "keep.sqlite")
    rid = store.start_run(True)
    store.record_proposal(rid, "AAPL", "buy", 0.8, 42.0, 0.0, 50.0, "approved", "proposed")
    store.record_score(rid, "AAPL", 0.8, {"congress": 0.5})

    from fastapi.testclient import TestClient

    from src.api.routers import decisions as decmod
    from src.api.routers import signals as sigmod
    monkeypatch.setattr(decmod, "get_store", lambda: store)
    monkeypatch.setattr(sigmod, "get_store", lambda: store)
    from src.api.app import app
    c = TestClient(app)
    assert c.get("/api/proposals").json()["proposals"][0]["ticker"] == "AAPL"
    assert c.get("/api/scores").json()["scores"][0]["ticker"] == "AAPL"


def test_manual_order_endpoint_rejects_buy_and_gates_sell(tmp_path, monkeypatch):
    store = Store(tmp_path / "manual.sqlite")
    cfg = NS(dry_run=False, risk=dict(RISK_CFG), execution={})

    from fastapi.testclient import TestClient

    from src.api.routers import decisions as decmod
    monkeypatch.setattr(decmod, "get_store", lambda: store)
    monkeypatch.setattr(decmod, "get_config", lambda: cfg)
    monkeypatch.setattr(decmod, "get_broker", lambda: _ExplodingBroker())
    from src.api.app import app
    c = TestClient(app)

    r = c.post("/api/orders/manual", json={"ticker": "AAPL", "side": "buy"})
    assert r.status_code == 400
    assert "manual buys are disabled" in r.json()["detail"]

    # a live sell still needs ARM-LIVE + an explicit confirm, and that gate also
    # closes before any broker call
    r = c.post("/api/orders/manual", json={"ticker": "AAPL", "side": "sell"})
    assert r.status_code == 403
    assert store.list_orders() == []


def test_get_store_honours_agent_db_path_env(tmp_path, monkeypatch):
    """The laptop points the API at a pulled copy of the mini's audit DB."""
    from src.api import deps

    seen: dict = {}

    class RecordingStore:
        def __init__(self, p):
            seen["path"] = p

    monkeypatch.setattr(deps, "Store", RecordingStore)

    monkeypatch.setattr(deps, "_store", None)
    monkeypatch.delenv("AGENT_DB_PATH", raising=False)
    deps.get_store()
    cfg = deps.get_config()
    assert seen["path"] == cfg.path(cfg.storage.get("db_path", "data/agent.sqlite"))

    monkeypatch.setattr(deps, "_store", None)
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "mini.sqlite"))
    deps.get_store()
    assert seen["path"] == tmp_path / "mini.sqlite"

    monkeypatch.setattr(deps, "_store", None)
    monkeypatch.setenv("AGENT_DB_PATH", "data/agent.mini.sqlite")
    deps.get_store()
    assert seen["path"] == cfg.path("data/agent.mini.sqlite")
