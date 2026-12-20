"""Dissect-dashboard data model: new tables, additive migrations, Store methods.

Covers spec section 4 (docs/superpowers/specs/2026-09-08-account-state-and-
dissect-dashboard-design.md). These are pure-SQLite tests: no broker, no network.
"""
import json
import sqlite3

import pytest

from src.storage.db import Store


# --- old-schema fixture -------------------------------------------------------
# The pre-dissect CREATE TABLE bodies, verbatim enough to prove the migration
# adds the new columns to a DB that predates them.
OLD_SCHEMA = """
CREATE TABLE runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    dry_run     INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'running',
    summary     TEXT
);
CREATE TABLE orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL,
    ticker      TEXT NOT NULL,
    side        TEXT NOT NULL,
    quantity    REAL NOT NULL,
    est_price   REAL,
    est_cost    REAL,
    order_type  TEXT NOT NULL,
    status      TEXT NOT NULL,
    reason      TEXT,
    dry_run     INTEGER NOT NULL,
    rh_order_id TEXT,
    created_at  TEXT NOT NULL
);
CREATE TABLE annotations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER,
    proposal_id INTEGER,
    ticker      TEXT,
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE action_studies (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER,
    level       INTEGER NOT NULL,
    family      TEXT NOT NULL,
    thesis      TEXT NOT NULL,
    study_json  TEXT NOT NULL,
    memo        TEXT,
    model       TEXT,
    cost_usd    REAL NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'new',
    created_at  TEXT NOT NULL
);
"""


def cols(db_path, table):
    conn = sqlite3.connect(db_path)
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "agent.sqlite")


# --- schema -------------------------------------------------------------------

def test_fresh_db_has_new_tables_and_columns(store, tmp_path):
    db = tmp_path / "agent.sqlite"
    with store._conn() as c:
        names = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        idx = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"account_snapshots", "exit_checks", "skips"} <= names
    assert {"idx_account_snapshots_ts", "idx_exit_checks_ticker_ts",
            "idx_exit_checks_run", "idx_skips_run"} <= idx
    assert {"fill_price", "fill_qty", "filled_at", "broker_state",
            "synced_at"} <= cols(db, "orders")
    assert "notes" in cols(db, "action_studies")
    assert {"ref_kind", "ref_id", "verdict"} <= cols(db, "annotations")


def test_migration_adds_columns_to_old_db(tmp_path):
    """A DB created before the dissect columns gets them (and its rows survive)."""
    db = tmp_path / "old.sqlite"
    conn = sqlite3.connect(db)
    conn.executescript(OLD_SCHEMA)
    conn.execute("INSERT INTO runs (started_at, dry_run, status) VALUES "
                 "('2026-09-08T09:00:00+00:00', 0, 'ok')")
    conn.execute(
        "INSERT INTO orders (run_id, ticker, side, quantity, est_price, est_cost, "
        "order_type, status, dry_run, rh_order_id, created_at) VALUES "
        "(1, 'EXP', 'buy', 0, 191.3, 20.97, 'market', 'submitted', 0, 'rh-1', "
        "'2026-09-08T13:42:00+00:00')")
    conn.execute("INSERT INTO annotations (text, created_at) VALUES "
                 "('old note', '2026-09-08T14:00:00+00:00')")
    conn.commit()
    conn.close()

    Store(db)  # opening runs _migrate then executescript(SCHEMA)

    assert {"fill_price", "fill_qty", "filled_at", "broker_state",
            "synced_at", "study_id", "instrument", "family",
            "option_id"} <= cols(db, "orders")
    assert "notes" in cols(db, "action_studies")
    assert {"ref_kind", "ref_id", "verdict"} <= cols(db, "annotations")
    # existing rows untouched
    st = Store(db)
    assert [o["ticker"] for o in st.list_orders()] == ["EXP"]
    assert st.list_annotations()[0]["text"] == "old note"
    # and the new tables were created alongside
    assert st.list_skips() == []


# --- account snapshots --------------------------------------------------------

def test_account_snapshot_round_trip(store):
    run_id = store.start_run(False)
    positions = {"EXP": {"quantity": 0.1, "price": 191.3,
                         "average_buy_price": 190.0, "equity": 19.13}}
    sid = store.snapshot_account(
        run_id, "cycle", {"portfolio_value": 1234.5, "buying_power": 100.25},
        positions, dry_run=False)
    assert sid > 0
    snap = store.latest_account_snapshot()
    assert snap["run_id"] == run_id
    assert snap["kind"] == "cycle"
    assert snap["dry_run"] == 0
    assert snap["portfolio_value"] == 1234.5
    assert snap["buying_power"] == 100.25
    assert snap["n_positions"] == 1
    assert snap["positions"]["EXP"]["quantity"] == 0.1
    # serialised as-is
    with store._conn() as c:
        raw = c.execute("SELECT positions_json FROM account_snapshots").fetchone()[0]
    assert json.loads(raw) == positions


def test_account_snapshots_filter_and_order(store):
    store.snapshot_account(None, "backfill", {"portfolio_value": 1, "buying_power": 0},
                           {}, dry_run=True)
    store.snapshot_account(None, "cycle", {"portfolio_value": 2, "buying_power": 0},
                           {}, dry_run=False)
    store.snapshot_account(None, "risk_check", {"portfolio_value": 3, "buying_power": 0},
                           {}, dry_run=False)
    assert store.latest_account_snapshot(dry_run=True)["portfolio_value"] == 1
    assert store.latest_account_snapshot(dry_run=False)["portfolio_value"] == 3
    live = store.list_account_snapshots(dry_run=False)
    assert [r["portfolio_value"] for r in live] == [2, 3]      # oldest first (a curve)
    assert store.list_account_snapshots() == store.list_account_snapshots(limit=5000)
    assert store.list_account_snapshots(since="2099-01-01") == []
    assert store.latest_account_snapshot() is not None


def test_latest_account_snapshot_empty(store):
    assert store.latest_account_snapshot() is None


# --- exit checks --------------------------------------------------------------

def _check(ticker, **kw):
    row = {"ticker": ticker, "price": 10.0, "avg_price": 9.0, "quantity": 2.0,
           "hwm": 11.0, "pnl_pct": 0.111, "dd_from_hwm_pct": -0.09,
           "held_days": 3, "composite": 0.2, "missed_runs": 0, "tiers_fired": 1,
           "rule_fired": None, "dist_stop_pct": -0.1, "dist_trail_pct": -0.02,
           "dist_tp_pct": 0.05, "days_to_max_age": 27}
    row.update(kw)
    return row


def test_record_exit_checks_round_trip(store):
    run_id = store.start_run(False)
    n = store.record_exit_checks(run_id, [_check("EXP"), _check("GM", rule_fired="stop_loss")],
                                 intraday=True, ts="2026-09-08T18:00:00+00:00")
    assert n == 2
    rows = store.list_exit_checks()
    assert {r["ticker"] for r in rows} == {"EXP", "GM"}
    exp = [r for r in rows if r["ticker"] == "EXP"][0]
    assert exp["run_id"] == run_id
    assert exp["intraday"] == 1
    assert exp["ts"] == "2026-09-08T18:00:00+00:00"
    assert exp["rule_fired"] is None
    assert exp["days_to_max_age"] == 27
    assert exp["dist_tp_pct"] == 0.05
    holds = store.list_exit_checks(holds_only=True)
    assert [r["ticker"] for r in holds] == ["EXP"]
    assert [r["ticker"] for r in store.list_exit_checks(ticker="gm")] == ["GM"]
    assert store.list_exit_checks(since="2099-01-01") == []
    assert store.record_exit_checks(run_id, [], intraday=False) == 0


def test_latest_exit_checks_newest_per_ticker(store):
    run_id = store.start_run(False)
    store.record_exit_checks(run_id, [_check("EXP", price=10.0), _check("GM", price=30.0)],
                             intraday=False, ts="2026-09-08T14:00:00+00:00")
    store.record_exit_checks(run_id, [_check("EXP", price=12.0)],
                             intraday=True, ts="2026-09-08T18:00:00+00:00")
    latest = store.latest_exit_checks()
    assert set(latest) == {"EXP", "GM"}
    assert latest["EXP"]["price"] == 12.0
    assert latest["EXP"]["intraday"] == 1
    assert latest["GM"]["price"] == 30.0


def test_exit_check_accepts_rule_key(store):
    """PositionCheck.as_row() may name the column 'rule'; both are stored."""
    run_id = store.start_run(False)
    row = _check("GM")
    row.pop("rule_fired")
    row["rule"] = "trailing_stop"
    store.record_exit_checks(run_id, [row], intraday=False)
    assert store.latest_exit_checks()["GM"]["rule_fired"] == "trailing_stop"


# --- skips --------------------------------------------------------------------

def test_record_and_list_skips(store):
    run_id = store.start_run(False)
    n = store.record_skips(run_id, [
        {"ticker": "AAA", "composite": 0.29, "rank": 1, "reason": "below_threshold",
         "detail": "0.29 <= 0.30", "price": 12.0},
        {"ticker": "BBB", "composite": 0.41, "rank": 2, "reason": "already_held",
         "detail": None, "price": None},
    ])
    assert n == 2
    rows = store.list_skips(run_id=run_id)
    assert [r["ticker"] for r in rows] == ["AAA", "BBB"]
    assert rows[0]["detail"] == "0.29 <= 0.30"
    assert rows[0]["backfilled"] == 0
    assert rows[0]["created_at"]
    assert rows[1]["price"] is None
    assert store.record_skips(run_id, [], backfilled=True) == 0
    store.record_skips(run_id, [{"ticker": "CCC", "composite": 0.1, "rank": 9,
                                 "reason": "not_top_n"}], backfilled=True)
    assert [r["backfilled"] for r in store.list_skips(run_id=run_id)] == [0, 0, 1]
    assert store.list_skips(since="2099-01-01") == []


def test_runs_without_skips(store):
    scored_no_skips = store.start_run(False)
    store.record_score(scored_no_skips, "AAA", 0.5, {})
    scored_with_skips = store.start_run(False)
    store.record_score(scored_with_skips, "BBB", 0.4, {})
    store.record_skips(scored_with_skips, [{"ticker": "BBB", "composite": 0.4,
                                            "rank": 1, "reason": "already_held"}])
    store.start_run(False)  # no scores at all -> not reconstructable
    assert store.runs_without_skips("2000-01-01") == [scored_no_skips]
    assert store.runs_without_skips("2099-01-01") == []


# --- fills --------------------------------------------------------------------

def test_unsynced_orders_filters(store):
    run_id = store.start_run(False)
    live = store.record_order(run_id, "EXP", "buy", 0, 191.3, 20.0, "market",
                              "submitted", False, rh_order_id="rh-1")
    store.record_order(run_id, "NOID", "buy", 0, 1.0, 1.0, "market",
                       "submitted", False)                          # no broker id
    store.record_order(run_id, "DONE", "buy", 0, 1.0, 1.0, "market",
                       "filled", False, rh_order_id="rh-2")         # already synced
    dry = store.record_order(run_id, "DRY", "buy", 0, 1.0, 1.0, "market",
                             "submitted", True, rh_order_id="rh-3")
    assert [o["id"] for o in store.unsynced_orders(dry_run=False)] == [live]
    assert [o["id"] for o in store.unsynced_orders(dry_run=True)] == [dry]


def test_update_order_fill(store):
    run_id = store.start_run(False)
    oid = store.record_order(run_id, "EXP", "buy", 0, 191.3, 20.0, "market",
                             "submitted", False, rh_order_id="rh-1")
    store.update_order_fill(oid, status="filled", fill_price=191.42, fill_qty=0.1096,
                            filled_at="2026-09-08T13:45:00+00:00", broker_state="filled")
    row = store.list_orders(run_id=run_id)[0]
    assert row["status"] == "filled"
    assert row["fill_price"] == 191.42
    assert row["fill_qty"] == 0.1096
    assert row["filled_at"] == "2026-09-08T13:45:00+00:00"
    assert row["broker_state"] == "filled"
    assert row["synced_at"]
    assert store.unsynced_orders(dry_run=False) == []

    store.update_order_fill(oid, status="cancelled", fill_price=None, fill_qty=None,
                            filled_at=None, broker_state="canceled")
    row = store.list_orders(run_id=run_id)[0]
    assert (row["status"], row["fill_price"], row["broker_state"]) == \
        ("cancelled", None, "canceled")


# --- studies / annotations ----------------------------------------------------

def test_update_study_notes_is_backward_compatible(store):
    sid = store.record_study(None, 3, "policy_shock", "thesis", "{}", None, "opus", 0.4)
    store.update_study(sid, status="executed")               # today's kwargs still work
    assert store.get_study(sid)["status"] == "executed"
    store.update_study(sid, cost_usd=0.55,
                       notes=json.dumps(["dropped XYZ: not tradable"]))
    s = store.get_study(sid)
    assert s["cost_usd"] == 0.55
    assert json.loads(s["notes"]) == ["dropped XYZ: not tradable"]


def test_annotations_ref_and_verdict(store):
    run_id = store.start_run(False)
    old = store.add_annotation("journal", run_id=run_id, ticker="EXP")  # old signature
    new = store.add_annotation("looks sound", ref_kind="order", ref_id=23,
                               verdict="sound")
    assert new > old
    assert [a["id"] for a in store.list_annotations(run_id=run_id)] == [old]
    assert [a["id"] for a in store.list_annotations(ticker="EXP")] == [old]
    got = store.list_annotations(ref_kind="order", ref_id=23)
    assert len(got) == 1 and got[0]["verdict"] == "sound"
    assert store.list_annotations(ref_kind="order", ref_id=99) == []


def test_annotated_keys_newest_per_key(store):
    store.add_annotation("first", ref_kind="order", ref_id=23, verdict="lucky")
    store.add_annotation("second", ref_kind="order", ref_id=23, verdict="wrong")
    store.add_annotation("skip note", ref_kind="skip", ref_id=7)
    store.add_annotation("plain journal")           # no ref -> not a key
    keys = store.annotated_keys()
    assert set(keys) == {"order:23", "skip:7"}
    assert keys["order:23"]["verdict"] == "wrong"
    assert keys["order:23"]["text"] == "second"
    assert keys["order:23"]["created_at"]
    assert keys["skip:7"]["verdict"] is None
