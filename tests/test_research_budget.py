"""Research schema (action_studies / llm_spend / study_positions, study columns
on proposals+orders) and the LLM budget ledger (src/research/budget.py)."""
import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from src.config import load_config
from src.research.budget import PRICING, Budget, usage_cost
from src.storage.db import Store

RCFG = {"budget": {"daily_usd": 5, "weekend_pool_usd": 15},
        "level_caps": {2: {"max_usd": 0.10}, 3: {"max_usd": 1.5}, 4: {"max_usd": 5}, 5: {"max_usd": 15}},
        "local_tz": "America/Los_Angeles"}
PT = ZoneInfo("America/Los_Angeles")


def test_usage_cost_math():
    u = {"input_tokens": 10_000, "output_tokens": 2_000, "cache_read_input_tokens": 5_000,
         "cache_creation_input_tokens": 0, "web_search_requests": 3}
    # opus: 10k*5/1M = 0.05 ; 2k*25/1M = 0.05 ; cache read 5k*0.5/1M = 0.0025 ; 3 searches = 0.03
    assert abs(usage_cost("claude-opus-5", u) - 0.1325) < 1e-9
    assert abs(usage_cost("claude-sonnet-5", {"input_tokens": 1_000_000}) - 2.0) < 1e-9
    assert usage_cost("unknown-model", {"input_tokens": 1_000_000}) == usage_cost("claude-opus-5", {"input_tokens": 1_000_000})  # conservative default
    assert usage_cost("claude-opus-5", {}) == 0.0
    assert "claude-haiku-4-5" in PRICING


def test_remaining_weekday_and_weekend(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    b = Budget(store, RCFG)
    tue = datetime(2026, 9, 8, 10, 0, tzinfo=PT)
    assert b.remaining(tue) == 5.0
    b.charge("claude-sonnet-5", {"input_tokens": 500_000}, level=2, now=tue)      # $1
    assert abs(b.remaining(tue) - 4.0) < 1e-9
    sat = datetime(2026, 9, 12, 10, 0, tzinfo=PT)
    assert abs(b.remaining(sat) - 20.0) < 1e-9                                     # 5 + 15 pool
    b.charge("claude-opus-5", {"input_tokens": 1_000_000}, level=4, now=sat)      # $5
    assert abs(b.remaining(sat) - 15.0) < 1e-9
    sun = datetime(2026, 9, 13, 10, 0, tzinfo=PT)
    assert abs(b.remaining(sun) - 15.0) < 1e-9                                     # pool shared Sat+Sun, daily reset
    mon = datetime(2026, 9, 14, 10, 0, tzinfo=PT)
    assert b.remaining(mon) == 5.0


def test_affordable_level_walks_down(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    b = Budget(store, RCFG)
    tue = datetime(2026, 9, 8, 10, 0, tzinfo=PT)
    assert b.affordable_level(3, tue) == 3
    assert b.affordable_level(5, tue) == 4          # $15 cap > $5 remaining -> 4 ($5 <= 5)
    b.charge("claude-opus-5", {"input_tokens": 800_000}, level=3, now=tue)   # $4 -> remaining 1
    assert b.affordable_level(3, tue) == 2
    b.charge("claude-opus-5", {"input_tokens": 190_000}, level=2, now=tue)   # -> remaining 0.05
    assert b.affordable_level(3, tue) == 1
    assert b.affordable_level(1, tue) == 1


def test_charge_records_row(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    b = Budget(store, RCFG)
    tue = datetime(2026, 9, 8, 10, 0, tzinfo=PT)
    usd = b.charge("claude-opus-5", {"input_tokens": 1000, "output_tokens": 100, "web_search_requests": 2},
                   level=3, now=tue, study_id=7)
    assert abs(usd - (0.005 + 0.0025 + 0.02)) < 1e-9
    row = sqlite3.connect(store.db_path).execute("SELECT day, level, model, web_searches, usd, study_id FROM llm_spend").fetchone()
    assert row == ("2026-09-08", 3, "claude-opus-5", 2, usd, 7)
    assert abs(store.llm_spend_between("2026-09-08", "2026-09-08") - usd) < 1e-9
    assert store.llm_spend_between("2026-09-09", "2026-09-09") == 0.0


def test_study_and_position_roundtrip(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    sid = store.record_study(event_id=3, level=3, family="policy_shock", thesis="Tariffs lift domestic steel",
                             study_json='{"x": 1}', memo="memo text", model="claude-opus-5", cost_usd=0.4)
    s = store.get_study(sid)
    assert s["thesis"].startswith("Tariffs") and s["status"] == "new" and s["study"] == {"x": 1}
    store.update_study(sid, status="executed", cost_usd=0.55)
    assert store.list_studies()[0]["status"] == "executed" and store.list_studies()[0]["cost_usd"] == 0.55
    pid = store.record_study_position(study_id=sid, family="policy_shock", level=3, ticker="X",
                                      instrument="equity", direction="long", conviction=0.7,
                                      entry_date="2026-09-08", entry_price=30.0, horizon_days=20,
                                      horizon_end="2026-09-28", invalidation="tariff reversed",
                                      executed=1, order_id=11)
    opens = store.open_study_positions()
    assert len(opens) == 1 and opens[0]["id"] == pid and opens[0]["ticker"] == "X"
    store.close_study_position(pid, "2026-09-28", 33.0, "horizon")
    assert store.open_study_positions() == []
    assert store.list_study_positions(study_id=sid)[0]["exit_price"] == 33.0


def test_proposals_and_orders_carry_study_fields(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    rid = store.start_run(True)
    pid = store.record_proposal(rid, "X", "buy", 0.0, 25.0, 0.0, 30.0, "approved", "approved",
                                study_id=4, instrument="equity", family="policy_shock")
    assert store.get_proposal(pid)["study_id"] == 4 and store.get_proposal(pid)["family"] == "policy_shock"
    oid = store.record_order(rid, "X", "buy", 0.8, 30.0, 25.0, "market", "submitted", True,
                             study_id=4, instrument="inverse_etf", family="policy_shock")
    o = store.list_orders(rid)[0]
    assert o["id"] == oid and o["study_id"] == 4 and o["instrument"] == "inverse_etf"


def test_migration_adds_study_columns_to_old_db(tmp_path):
    db = tmp_path / "old.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, ticker TEXT NOT NULL,"
                " side TEXT NOT NULL, quantity REAL NOT NULL, est_price REAL, est_cost REAL, order_type TEXT NOT NULL,"
                " status TEXT NOT NULL, reason TEXT, dry_run INTEGER NOT NULL, rh_order_id TEXT, created_at TEXT NOT NULL)")
    con.execute("CREATE TABLE proposals (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, ticker TEXT NOT NULL,"
                " side TEXT NOT NULL, composite REAL, target_usd REAL, quantity REAL, est_price REAL, vet_reason TEXT,"
                " status TEXT NOT NULL, approved_usd REAL, note TEXT, order_id INTEGER, decided_at TEXT, created_at TEXT NOT NULL)")
    con.commit(); con.close()
    Store(db)
    for t in ("orders", "proposals"):
        cols = {r[1] for r in sqlite3.connect(db).execute(f"PRAGMA table_info({t})")}
        assert {"study_id", "instrument", "family"} <= cols


def test_real_config_budget_keeps_l3_on_weekdays(tmp_path):
    """Pins the operator decision: the L3 cap stays <= daily budget so weekday L3 survives, and L4 fits the weekend window."""
    cfg = load_config()
    rcfg = cfg.section("research")
    tz = ZoneInfo(str((cfg.section("conductor") or {}).get("local_tz", "America/Los_Angeles")))
    budget = Budget(Store(tmp_path / "real.sqlite"), {**rcfg, "local_tz": str(tz)})
    tue = datetime(2026, 9, 8, 10, 0, tzinfo=tz)
    assert budget.affordable_level(3, tue) == 3        # L3 cap <= daily_usd
    assert budget.affordable_level(4, tue) == 3        # L4 cap > daily_usd -> walks down to 3
    sat = datetime(2026, 9, 12, 10, 0, tzinfo=tz)
    assert budget.affordable_level(4, sat) == 4        # daily + weekend pool covers L4
    assert budget.affordable_level(5, sat) == 4        # L5 cap still out of reach
