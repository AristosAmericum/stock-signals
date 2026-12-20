"""Decision-dissection analytics (spec section 8).

Everything here runs against a seeded `Store` plus a tiny `reference.sqlite`
(`security_prices`) in tmp_path: no broker, no network, no real data. The point
of the fixture is coverage of the KIND/SOURCE derivation table — one row of
every ledger kind — so a change to the union SQL cannot silently drop a
decision class from the audit.
"""
import json
import sqlite3

import pytest

from src.analytics import decisions as D
from src.storage.db import Store

# --- fixture ---------------------------------------------------------------
# Trial-window timestamps (TRIAL_START = 2026-09-08). One older order proves the
# default day_from keeps the June-July dry-run era out of the ledger.
T = "2026-09-08T"
PRICES = {
    # ticker -> {date: close}. Trading days only (weekends absent), which is
    # exactly how `security_prices` looks and how r_n counts forward days.
    "EXP": {"2026-09-04": 99.0, "2026-09-08": 100.0, "2026-09-09": 101.0,
            "2026-09-10": 102.0, "2026-09-11": 103.0, "2026-09-14": 104.0,
            "2026-09-15": 105.0},
    "GM":  {"2026-09-08": 50.0, "2026-09-09": 50.5, "2026-09-10": 51.0,
            "2026-09-11": 52.0, "2026-09-14": 53.0, "2026-09-15": 55.0},
    "AAPL": {"2026-09-08": 200.0, "2026-09-09": 202.0, "2026-09-10": 204.0,
             "2026-09-11": 206.0, "2026-09-14": 208.0, "2026-09-15": 220.0},
    # put row: the UNDERLYING falls, so the put's reported number must be > 0
    "NKE": {"2026-09-08": 50.0, "2026-09-09": 49.0, "2026-09-10": 48.0,
            "2026-09-11": 47.0, "2026-09-14": 46.0, "2026-09-15": 45.0},
    # only one later close -> r1 exists, r5/r20 stay None
    "TSLA": {"2026-09-08": 300.0, "2026-09-09": 303.0},
    "SKIPT": {"2026-09-08": 10.0, "2026-09-09": 10.1, "2026-09-10": 10.2,
              "2026-09-11": 10.3, "2026-09-14": 10.4, "2026-09-15": 11.0},
    "ZZZ": {"2026-09-08": 20.0, "2026-09-09": 19.0, "2026-09-10": 19.0,
            "2026-09-11": 19.0, "2026-09-14": 19.0, "2026-09-15": 18.0},
}

ORDER_COLS = ("run_id", "ticker", "side", "quantity", "est_price", "est_cost",
              "order_type", "status", "reason", "dry_run", "rh_order_id",
              "created_at", "study_id", "instrument", "family", "option_id",
              "fill_price", "fill_qty")


def _order(c, **kw):
    kw.setdefault("run_id", 1)
    kw.setdefault("order_type", "market")
    kw.setdefault("dry_run", 0)
    kw.setdefault("quantity", 0.0)
    vals = [kw.get(k) for k in ORDER_COLS]
    marks = ", ".join("?" for _ in ORDER_COLS)
    return c.execute(f"INSERT INTO orders ({', '.join(ORDER_COLS)}) VALUES ({marks})",
                     vals).lastrowid


@pytest.fixture
def seeded(tmp_path):
    """(store, ref_db_path) with one row of every ledger kind."""
    ref = tmp_path / "reference.sqlite"
    con = sqlite3.connect(ref)
    con.execute("CREATE TABLE security_prices (ticker TEXT NOT NULL, date TEXT NOT NULL,"
                " open REAL, high REAL, low REAL, close REAL, volume REAL,"
                " PRIMARY KEY (ticker, date))")
    con.executemany("INSERT INTO security_prices (ticker, date, close) VALUES (?, ?, ?)",
                    [(t, d, p) for t, days in PRICES.items() for d, p in days.items()])
    con.commit()
    con.close()

    store = Store(tmp_path / "agent.sqlite")
    with store._conn() as c:
        c.execute("INSERT INTO runs (id, started_at, finished_at, dry_run, status, summary)"
                  " VALUES (1, ?, ?, 0, 'ok', ?)",
                  (T + "09:00:00Z", T + "09:45:00Z", json.dumps({"approved": 4})))
        c.execute("INSERT INTO runs (id, started_at, dry_run, status) VALUES (2, ?, 0, 'error')",
                  (T + "14:00:00Z",))
        for tkr, comp in (("EXP", 0.55), ("GM", 0.44), ("SKIPT", 0.29)):
            c.execute("INSERT INTO scores (run_id, ticker, composite, subscores, created_at)"
                      " VALUES (1, ?, ?, ?, ?)",
                      (tkr, comp, json.dumps({"congress": comp}), T + "09:10:00Z"))
        # orders: buy / sell / reject / error / study buy / put buy / manual sell
        ids = {}
        ids["buy"] = _order(c, ticker="EXP", side="buy", quantity=0.2, est_price=100.0,
                            est_cost=20.0, status="submitted", reason="approved",
                            created_at=T + "09:30:00Z", fill_price=100.0, fill_qty=0.2,
                            rh_order_id="rh-1")
        ids["sell"] = _order(c, ticker="EXP", side="sell", quantity=0.2, est_price=90.0,
                             status="submitted",
                             reason="stop_loss: 90.0 <= 100.0*(1-0.1)",
                             created_at="2026-09-10T15:00:00Z")
        # notional buy (quantity 0): FIFO qty must come from est_cost / est_price
        ids["buy_gm"] = _order(c, ticker="GM", side="buy", quantity=0.0, est_price=50.0,
                               est_cost=25.0, status="submitted",
                               reason="approved (capped from 27.50)",
                               created_at=T + "09:31:00Z")
        ids["sell_gm"] = _order(c, ticker="GM", side="sell", quantity=0.5, est_price=55.0,
                                status="submitted", reason="trailing_stop: 55.0 <= hwm",
                                created_at="2026-09-11T15:00:00Z", fill_price=55.0,
                                fill_qty=0.5)
        ids["reject"] = _order(c, ticker="ZZZ", side="buy", quantity=0.0, est_price=20.0,
                               est_cost=20.0, status="rejected",
                               reason="daily spend cap reached",
                               created_at=T + "09:32:00Z")
        ids["error"] = _order(c, ticker="TSLA", side="buy", quantity=0.0, est_price=300.0,
                              est_cost=20.0, status="error", reason="broker error: timeout",
                              created_at=T + "09:33:00Z")
        ids["study_buy"] = _order(c, ticker="AAPL", side="buy", quantity=0.1,
                                  est_price=200.0, est_cost=20.0, status="submitted",
                                  reason="study policy_shock", created_at=T + "09:40:00Z",
                                  study_id=1, family="policy_shock", instrument="equity")
        ids["put"] = _order(c, ticker="NKE", side="buy", quantity=1.0, est_price=0.4,
                            est_cost=40.0, status="submitted", reason="study put",
                            created_at=T + "09:41:00Z", study_id=1, family="policy_shock",
                            instrument="put", option_id="opt-1")
        ids["manual"] = _order(c, ticker="MSFT", side="sell", quantity=1.0, est_price=400.0,
                               status="submitted", reason="manual order",
                               created_at="2026-09-12T15:00:00Z")
        ids["old"] = _order(c, ticker="OLDT", side="buy", quantity=1.0, est_price=10.0,
                            est_cost=10.0, status="submitted", reason="approved",
                            created_at="2026-07-01T09:30:00Z")
        c.execute("INSERT INTO proposals (run_id, ticker, side, composite, target_usd,"
                  " est_price, vet_reason, status, order_id, created_at)"
                  " VALUES (1, 'EXP', 'buy', 0.55, 20.0, 100.0, 'approved', 'executed', ?, ?)",
                  (ids["buy"], T + "09:29:00Z"))
        c.execute("INSERT INTO skips (run_id, ticker, composite, rank, reason, detail,"
                  " price, backfilled, created_at) VALUES (1, 'SKIPT', 0.29, 3,"
                  " 'below_threshold', '0.29 <= 0.30', 10.0, 0, ?)", (T + "09:20:00Z",))
        # holds are ledger rows; a fired rule is not (its sell order is)
        c.execute("INSERT INTO exit_checks (run_id, ts, ticker, intraday, price, avg_price,"
                  " quantity, hwm, pnl_pct, dd_from_hwm_pct, held_days, tiers_fired,"
                  " rule_fired, dist_stop_pct) VALUES (1, ?, 'EXP', 0, 101.0, 100.0, 0.2,"
                  " 101.0, 0.01, 0.0, 1, 0, NULL, -0.09)", ("2026-09-09T14:00:00Z",))
        c.execute("INSERT INTO exit_checks (run_id, ts, ticker, intraday, price, rule_fired)"
                  " VALUES (1, ?, 'GM', 1, 55.0, 'trailing_stop')", ("2026-09-11T14:55:00Z",))
        c.execute("INSERT INTO action_studies (id, event_id, level, family, thesis,"
                  " study_json, memo, model, cost_usd, status, created_at, notes)"
                  " VALUES (1, 7, 3, 'policy_shock', 'tariff shock hits footwear',"
                  " ?, 'memo body', 'opus', 0.42, 'executed', ?, ?)",
                  (json.dumps({"positions": [{"ticker": "AAPL"}]}), T + "09:20:00Z",
                   json.dumps(["dropped BADT: not tradable"])))
        c.execute("INSERT INTO events (source, kind, level, title, text_hash, seen_at, id)"
                  " VALUES ('rss:test', 'article', 3, 'Tariffs', 'h1', ?, 7)",
                  (T + "09:00:00Z",))
        c.execute("INSERT INTO study_positions (study_id, family, level, ticker, instrument,"
                  " direction, conviction, entry_date, entry_price, horizon_days, horizon_end,"
                  " executed, exit_date, exit_price, created_at)"
                  " VALUES (1, 'policy_shock', 3, 'AAPL', 'equity', 'long', 0.6, '2026-09-08',"
                  " 200.0, 5, '2026-09-15', 1, '2026-09-15', 220.0, ?)", (T + "09:20:00Z",))
        c.execute("INSERT INTO job_runs (job, started_at, finished_at, duration_s, status,"
                  " notes, slot_day) VALUES ('cycle', ?, ?, 12.0, 'error', 'boom', ?)",
                  (T + "10:00:00Z", T + "10:00:12Z", "2026-09-08"))
        c.execute("INSERT INTO account_snapshots (run_id, ts, kind, dry_run, portfolio_value,"
                  " buying_power, n_positions, positions_json) VALUES (1, ?, 'cycle', 0,"
                  " 1000.0, 400.0, 1, ?)",
                  (T + "09:29:00Z", json.dumps({"EXP": {"quantity": 0.2, "price": 100.0}})))
        c.execute("INSERT INTO position_state (ticker, opened_at, high_water_mark, hwm_date,"
                  " tp_tiers_fired, missed_score_runs, updated_at)"
                  " VALUES ('EXP', '2026-09-08', 102.0, '2026-09-10', 0, 0, ?)",
                  ("2026-09-10T15:00:00Z",))
        c.execute("INSERT INTO llm_spend (day, level, model, usd, study_id, created_at)"
                  " VALUES ('2026-09-08', 3, 'opus', 0.42, 1, ?)", (T + "09:20:00Z",))
        c.execute("INSERT INTO price_snapshots (date, ticker, close) VALUES"
                  " ('2026-09-08', 'SPY', 600.0), ('2026-09-09', 'SPY', 606.0)")
    store.add_annotation("looked sound", ref_kind="order", ref_id=ids["buy"], verdict="sound")
    return store, str(ref), ids


def _rows(store, ref, **kw):
    rows, total = D.ledger(store, ref, limit=500, **kw)
    return rows, total


# --- ledger: one row of every kind, right source ---------------------------
def test_ledger_covers_every_kind_and_source(seeded):
    store, ref, ids = seeded
    rows, total = _rows(store, ref)
    by_key = {r["key"]: r for r in rows}
    assert total == len(rows)

    assert by_key[f"order:{ids['buy']}"]["kind"] == "buy"
    assert by_key[f"order:{ids['buy']}"]["source"] == "score"
    assert by_key[f"order:{ids['sell']}"]["kind"] == "sell"
    assert by_key[f"order:{ids['sell']}"]["source"] == "exit"
    assert by_key[f"order:{ids['reject']}"]["kind"] == "reject"
    assert by_key[f"order:{ids['reject']}"]["source"] == "score"
    assert by_key[f"order:{ids['error']}"]["kind"] == "error"
    assert by_key[f"order:{ids['study_buy']}"]["source"] == "study"
    assert by_key[f"order:{ids['study_buy']}"]["family"] == "policy_shock"
    assert by_key[f"order:{ids['put']}"]["instrument"] == "put"
    assert by_key[f"order:{ids['manual']}"]["source"] == "manual"

    assert by_key["skip:1"]["kind"] == "skip" and by_key["skip:1"]["source"] == "score"
    assert by_key["exit_check:1"]["kind"] == "hold"
    assert by_key["exit_check:1"]["source"] == "exit"
    assert by_key["study:1"]["kind"] == "study"
    assert by_key["study:1"]["ticker"] == "AAPL"
    assert by_key["job_run:1"]["kind"] == "cycle"
    assert by_key["job_run:1"]["source"] == "conductor"
    assert by_key["run:2"]["kind"] == "cycle"

    # a fired exit check is NOT a ledger row (its sell order is)
    assert "exit_check:2" not in by_key
    # ordering is newest first
    assert [r["ts"] for r in rows] == sorted((r["ts"] for r in rows), reverse=True)


def test_trial_start_excludes_older_rows(seeded):
    store, ref, ids = seeded
    rows, _ = _rows(store, ref)
    assert f"order:{ids['old']}" not in {r["key"] for r in rows}
    rows, _ = _rows(store, ref, day_from="2026-01-01")
    assert f"order:{ids['old']}" in {r["key"] for r in rows}
    assert D.TRIAL_START == "2026-09-08"


def test_ledger_filters(seeded):
    store, ref, ids = seeded
    rows, _ = _rows(store, ref, kinds=["buy"])
    assert {r["kind"] for r in rows} == {"buy"}
    rows, _ = _rows(store, ref, sources=["study"])
    assert {r["source"] for r in rows} == {"study"}
    rows, _ = _rows(store, ref, ticker="exp")
    assert {r["ticker"] for r in rows} == {"EXP"}
    rows, _ = _rows(store, ref, day_to="2026-09-08")
    assert {r["day"] for r in rows} == {"2026-09-08"}
    rows, _ = _rows(store, ref, annotated=True)
    assert [r["key"] for r in rows] == [f"order:{ids['buy']}"]
    assert rows[0]["verdict"] == "sound" and rows[0]["annotated"] is True
    rows, _ = _rows(store, ref, annotated=False)
    assert f"order:{ids['buy']}" not in {r["key"] for r in rows}
    rows, _ = _rows(store, ref, dry_run=True)
    assert rows == []


def test_day_is_the_conductors_local_day(seeded):
    """00:30 UTC on the 9th is 17:30 PT on the 8th: an evening study belongs to
    the 8th's page and anchors on the 8th's close. The from/to filter must
    agree with the `day` it reports."""
    from zoneinfo import ZoneInfo
    store, ref, _ = seeded
    tz = ZoneInfo("America/Los_Angeles")
    with store._conn() as c:
        oid = _order(c, ticker="GM", side="buy", status="submitted", est_price=50.0,
                     est_cost=20.0, reason="approved", rh_order_id="late",
                     created_at="2026-09-09T00:30:00+00:00")
    key = f"order:{oid}"
    rows, _ = D.ledger(store, ref, limit=500, tz=tz)
    row = {r["key"]: r for r in rows}[key]
    assert row["day"] == "2026-09-08"
    on_8th, _ = D.ledger(store, ref, limit=500, day_from="2026-09-08",
                         day_to="2026-09-08", tz=tz)
    on_9th, _ = D.ledger(store, ref, limit=500, day_from="2026-09-09",
                         day_to="2026-09-09", tz=tz)
    assert key in {r["key"] for r in on_8th}
    assert key not in {r["key"] for r in on_9th}
    # UTC callers still get the UTC day
    utc_rows, _ = D.ledger(store, ref, limit=500, tz=ZoneInfo("UTC"))
    assert {r["key"]: r for r in utc_rows}[key]["day"] == "2026-09-09"


def test_backfilled_skip_is_dated_by_its_run(seeded):
    """scripts/backfill_dissect.py reconstructs skips days after the cycle, so
    `created_at` is the backfill time. The ledger must date the row by the run
    it explains, or the skip falls outside its own trading day and its forward
    returns are anchored on the wrong date."""
    store, ref, _ = seeded
    with store._conn() as c:
        c.execute("INSERT INTO skips (run_id, ticker, composite, rank, reason, detail,"
                  " price, backfilled, created_at) VALUES (1, 'GM', 0.31, 4,"
                  " 'not_top_n', 'cand #12 > top_n 10', 50.0, 1, ?)",
                  ("2026-09-10T18:00:00Z",))
    rows, _ = _rows(store, ref, kinds=["skip"])
    row = {r["key"]: r for r in rows}["skip:2"]
    assert row["day"] == "2026-09-08"            # the run's day, not the backfill's
    assert row["ts"].startswith("2026-09-08T09:00")
    # and the forward return is anchored on the decision day (50 -> 55 by +5d)
    assert row["outcome"]["r5"] == pytest.approx(0.10)
    day_rows, _ = _rows(store, ref, kinds=["skip"], day_from="2026-09-08",
                        day_to="2026-09-08")
    assert "skip:2" in {r["key"] for r in day_rows}


def test_ledger_qty_uses_the_fill_or_the_implied_size(seeded):
    """Notional buys store quantity=0; the ledger must not report that as the
    size traded (spec 8.1 shows the implied share count)."""
    store, ref, ids = seeded
    rows, _ = _rows(store, ref)
    by_key = {r["key"]: r for r in rows}
    assert by_key[f"order:{ids['buy']}"]["qty"] == pytest.approx(0.2)     # fill_qty
    assert by_key[f"order:{ids['buy_gm']}"]["qty"] == pytest.approx(0.5)  # 25 / 50
    assert by_key[f"order:{ids['sell']}"]["qty"] == pytest.approx(0.2)    # ordered size


def test_ledger_paging_total(seeded):
    store, ref, _ = seeded
    all_rows, total = _rows(store, ref)
    page, page_total = D.ledger(store, ref, limit=3, offset=0)
    assert len(page) == 3 and page_total == total
    page2, _ = D.ledger(store, ref, limit=3, offset=3)
    assert [r["key"] for r in page2] == [r["key"] for r in all_rows[3:6]]


# --- outcomes ---------------------------------------------------------------
def test_forward_returns_null_until_elapsed(seeded):
    store, ref, ids = seeded
    rows, _ = _rows(store, ref)
    by_key = {r["key"]: r for r in rows}
    buy = by_key[f"order:{ids['buy']}"]["outcome"]
    assert buy["r1"] == pytest.approx(0.01)      # 101 / 100 (row price anchor)
    assert buy["r5"] == pytest.approx(0.05)      # 105 / 100, 5 trading days on
    assert buy["r20"] is None                    # not enough later closes yet
    err = by_key[f"order:{ids['error']}"]["outcome"]
    assert err["r1"] == pytest.approx(303.0 / 300.0 - 1)
    assert err["r5"] is None and err["r20"] is None


def test_put_rows_flip_the_sign(seeded):
    store, ref, ids = seeded
    rows, _ = _rows(store, ref)
    put = {r["key"]: r for r in rows}[f"order:{ids['put']}"]["outcome"]
    # underlying 50 -> 49 is -2%; the put row reports the short view, +2%
    assert put["r1"] == pytest.approx(0.02)
    assert put["r5"] == pytest.approx(0.10)


def test_price_path_window(seeded):
    _, ref, _ = seeded
    path = D.price_path(ref, "EXP", "2026-09-08", before=1, after=2)
    assert [p["date"] for p in path] == ["2026-09-04", "2026-09-08", "2026-09-09",
                                         "2026-09-10"]
    assert D.price_path(ref, "NOPE", "2026-09-08") == []


# --- round trips ------------------------------------------------------------
def test_round_trips_fifo_and_est_flag(seeded):
    store, ref, ids = seeded
    trips = D.round_trips(store, dry_run=False)
    by_ticker = {t["ticker"]: t for t in trips}
    assert set(by_ticker) == {"EXP", "GM"}       # MSFT sell has no open lot

    exp = by_ticker["EXP"]
    assert exp["entry_order_id"] == ids["buy"] and exp["exit_order_id"] == ids["sell"]
    assert exp["qty"] == pytest.approx(0.2)
    assert exp["realized_usd"] == pytest.approx((90.0 - 100.0) * 0.2)
    assert exp["est"] is True                   # the sell had no fill fields
    assert exp["source"] == "score"

    gm = by_ticker["GM"]
    assert gm["qty"] == pytest.approx(0.5)      # est_cost 25 / est_price 50
    assert gm["realized_usd"] == pytest.approx((55.0 - 50.0) * 0.5)
    assert gm["est"] is True                    # notional buy -> estimated qty


def test_realized_on_sell_and_closed_buy_rows(seeded):
    store, ref, ids = seeded
    rows, _ = _rows(store, ref)
    by_key = {r["key"]: r for r in rows}
    assert by_key[f"order:{ids['sell']}"]["outcome"]["realized_usd"] == pytest.approx(-2.0)
    assert by_key[f"order:{ids['buy']}"]["outcome"]["realized_usd"] == pytest.approx(-2.0)
    # a still-open buy has no realized number
    assert by_key[f"order:{ids['study_buy']}"]["outcome"]["realized_usd"] is None


# --- attribution ------------------------------------------------------------
def test_attribution_buckets(seeded):
    store, ref, _ = seeded
    # day_to spans the sells (they land on later trading days)
    out = D.attribution(store, ref, day_to="2026-09-30", dry_run=False)
    assert out["from"] == D.TRIAL_START and out["to"] == "2026-09-30"
    buckets = {(b["source"], b["family"]): b for b in out["buckets"]}
    score = buckets[("score", None)]
    assert score["n_buys"] == 2 and score["n_closed"] == 2
    assert score["realized_usd"] == pytest.approx(-2.0 + 2.5)
    assert score["mean_r5"] is not None
    assert 0.0 <= score["hit_rate_r5"] <= 1.0
    assert score["would_be"]["n"] == 2          # the reject + the broker error
    study = buckets[("study", "policy_shock")]
    assert study["n_buys"] == 2 and study["n_open"] == 2
    assert buckets[("exit", None)]["n_sells"] == 2
    assert out["skips"]["n"] == 1
    assert out["skips"]["best"]["ticker"] == "SKIPT"
    assert out["llm_spend_usd"] == pytest.approx(0.42)
    assert isinstance(out["twins"], (list, dict))


def test_attribution_twins_is_a_list_even_when_eval_fails(seeded, monkeypatch):
    """The API types `twins` as a list of per-family stats; an unavailable
    study_eval (offline laptop) must not change the response's shape."""
    store, ref, _ = seeded
    from src.research import study_eval

    def boom(*a, **k):
        raise RuntimeError("schema mismatch")

    monkeypatch.setattr(study_eval, "evaluate", boom)
    assert D.attribution(store, ref, dry_run=False)["twins"] == []


# --- decision detail --------------------------------------------------------
def test_decision_detail_score_buy(seeded):
    store, ref, ids = seeded
    d = D.decision_detail(store, ref, f"order:{ids['buy']}")
    assert d["row"]["kind"] == "buy"
    ev = d["evidence"]
    assert ev["order"]["ticker"] == "EXP"
    assert ev["proposal"]["vet_reason"] == "approved"
    assert ev["rank"] == 1 and ev["composite"] == pytest.approx(0.55)
    assert ev["subscores"] == {"congress": 0.55}
    assert ev["run_summary"]["approved"] == 4
    assert d["account_then"]["portfolio_value"] == 1000.0
    assert d["price_path"]["daily"][0]["date"] == "2026-09-04"
    assert [a["verdict"] for a in d["annotations"]] == ["sound"]


def test_decision_detail_study_sell_hold_skip_study_cycle(seeded):
    store, ref, ids = seeded
    study_buy = D.decision_detail(store, ref, f"order:{ids['study_buy']}")["evidence"]
    assert study_buy["study"]["family"] == "policy_shock"
    assert study_buy["study"]["notes"] == ["dropped BADT: not tradable"]
    assert study_buy["event"]["title"] == "Tariffs"
    assert len(study_buy["twins"]) == 1

    sell = D.decision_detail(store, ref, f"order:{ids['sell']}")["evidence"]
    assert sell["exit_rule"] == "stop_loss"
    assert sell["last_exit_check"]["ticker"] == "EXP"
    assert sell["position_state"]["high_water_mark"] == 102.0

    hold = D.decision_detail(store, ref, "exit_check:1")
    assert hold["evidence"]["exit_check"]["ticker"] == "EXP"
    assert hold["evidence"]["entry_order"]["id"] == ids["buy"]
    assert hold["price_path"]["intraday"] == []   # EXP's only check is daily

    skip = D.decision_detail(store, ref, "skip:1")["evidence"]
    assert skip["skip"]["reason"] == "below_threshold"
    assert skip["rank"] == 3 and skip["composite"] == pytest.approx(0.29)

    study = D.decision_detail(store, ref, "study:1")["evidence"]
    assert study["study"]["thesis"].startswith("tariff")
    assert [o["id"] for o in study["orders"]] == [ids["study_buy"], ids["put"]]

    cycle = D.decision_detail(store, ref, "job_run:1")["evidence"]
    assert cycle["job_run"]["status"] == "error"
    assert D.decision_detail(store, ref, "run:2")["evidence"]["run"]["status"] == "error"


def test_decision_detail_unknown_key_raises(seeded):
    store, ref, _ = seeded
    with pytest.raises(KeyError):
        D.decision_detail(store, ref, "order:9999")
    with pytest.raises(KeyError):
        D.decision_detail(store, ref, "nonsense")


# --- positions + curve ------------------------------------------------------
def test_positions_lifecycle(seeded):
    store, ref, ids = seeded
    positions = {
        "EXP": {"quantity": 0.2, "price": 101.0, "average_buy_price": 100.0, "equity": 20.2},
        "IBM": {"quantity": 3.0, "price": 50.0, "average_buy_price": 40.0, "equity": 150.0},
    }
    rows = {r["ticker"]: r for r in
            D.positions_lifecycle(store, ref, positions, dry_run=False)}
    exp = rows["EXP"]
    assert exp["agent_opened"] is True
    assert exp["source"] == "score" and exp["entry_order_id"] == ids["buy"]
    assert exp["hwm"] == 102.0 and exp["dist_stop_pct"] == pytest.approx(-0.09)
    assert exp["last_check_ts"] == "2026-09-09T14:00:00Z"
    assert exp["pnl_pct"] == pytest.approx(0.01)
    ibm = rows["IBM"]
    assert ibm["agent_opened"] is False and ibm["source"] == "manual"
    assert ibm["hwm"] is None and ibm["entry_ts"] is None


def test_account_curve(seeded):
    store, ref, ids = seeded
    out = D.account_curve(store, since="2026-09-08", dry_run=False)
    assert out["points"] == [{"ts": T + "09:29:00Z", "portfolio_value": 1000.0,
                              "buying_power": 400.0}]
    assert out["spy"] == [{"date": "2026-09-08", "close": 600.0},
                          {"date": "2026-09-09", "close": 606.0}]
    keys = {(m["ticker"], m["side"]) for m in out["markers"]}
    assert ("EXP", "buy") in keys and ("EXP", "sell") in keys
    assert all(m["ts"] >= "2026-09-08" for m in out["markers"])
    assert {m["order_id"] for m in out["markers"]} >= {ids["buy"], ids["sell"]}
