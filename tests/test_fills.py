"""Fill sync: broker order-state READ mirrored into the audit `orders` rows.

Covers spec section 7 (docs/superpowers/specs/2026-09-08-account-state-and-
dissect-dashboard-design.md). No network: the broker is a stub returning canned
paginated payloads, and `orders_by_id` pagination is exercised against a
stubbed `_call`. Nothing here places or cancels an order — sync_fills is
audit-only.
"""
from src.config import Secrets
from src.execution.fills import CANCELLED_STATES, FILLED_STATES, sync_fills
from src.execution.robinhood import RobinhoodBroker
from src.storage.db import Store


# --------------------------------------------------------------------- stubs
class StubBroker:
    """Answers orders_by_id / option_orders_by_id from canned maps and records
    which ids were asked for. Has no write methods at all — a sync that tried
    to place or cancel would AttributeError."""

    def __init__(self, equity: dict | None = None, options: dict | None = None):
        self.equity = equity or {}
        self.options = options or {}
        self.equity_asked: list[list[str]] = []
        self.option_asked: list[list[str]] = []

    def orders_by_id(self, order_ids):
        self.equity_asked.append(list(order_ids))
        return {i: self.equity[i] for i in order_ids if i in self.equity}

    def option_orders_by_id(self, order_ids):
        self.option_asked.append(list(order_ids))
        return {i: self.options[i] for i in order_ids if i in self.options}


def _store(tmp_path) -> Store:
    return Store(tmp_path / "agent.sqlite")


def _order(store: Store, run_id: int, ticker: str, rh_id: str | None,
           *, dry_run: bool = False, side: str = "buy", instrument: str = "equity",
           status: str = "submitted") -> int:
    return store.record_order(
        run_id=run_id, ticker=ticker, side=side, quantity=0.0, est_price=100.0,
        est_cost=20.0, order_type="market", status=status, dry_run=dry_run,
        reason="approved", rh_order_id=rh_id, instrument=instrument,
        option_id="OPT1" if instrument == "put" else None)


def _row(store: Store, order_id: int) -> dict:
    with store._conn() as c:
        return dict(c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone())


# ----------------------------------------------------------------- mapping
def test_filled_order_gets_fill_fields(tmp_path):
    store = _store(tmp_path)
    run_id = store.start_run(False)
    oid = _order(store, run_id, "EXP", "rh-1")
    broker = StubBroker({"rh-1": {"state": "filled", "average_price": 191.3,
                                  "quantity": 0.1096, "symbol": "EXP",
                                  "side": "buy", "updated_at": "2026-09-08T15:42:16Z"}})

    counts = sync_fills(store, broker, dry_run=False)

    assert counts == {"checked": 1, "filled": 1, "cancelled": 0, "pending": 0}
    row = _row(store, oid)
    assert row["status"] == "filled"
    assert row["fill_price"] == 191.3
    assert row["fill_qty"] == 0.1096
    assert row["filled_at"] == "2026-09-08T15:42:16Z"
    assert row["broker_state"] == "filled"
    assert row["synced_at"]


def test_cancelled_order_leaves_fill_fields_null(tmp_path):
    store = _store(tmp_path)
    run_id = store.start_run(False)
    oid = _order(store, run_id, "GM", "rh-2")
    broker = StubBroker({"rh-2": {"state": "rejected", "average_price": 12.0,
                                  "quantity": 3.0, "filled_quantity": 0.0,
                                  "symbol": "GM", "side": "buy",
                                  "updated_at": "2026-09-08T16:00:00Z"}})

    counts = sync_fills(store, broker, dry_run=False)

    assert counts["cancelled"] == 1 and counts["filled"] == 0
    row = _row(store, oid)
    assert row["status"] == "cancelled"
    assert row["fill_price"] is None and row["fill_qty"] is None
    assert row["filled_at"] is None
    assert row["broker_state"] == "rejected"


def test_partial_fill_then_cancel_stays_agent_owned(tmp_path):
    """RH reports a partially filled order that is later cancelled as
    state='cancelled' with a non-zero cumulative quantity: shares were really
    bought, so the row must stay agent-owned (exit engine) and keep counting
    against today's spend."""
    store = _store(tmp_path)
    run_id = store.start_run(False)
    oid = _order(store, run_id, "ABC", "rh-4")
    assert store.agent_opened_tickers(dry_run=False) == {"ABC"}
    spend_before = store.spend_today(dry_run=False)
    broker = StubBroker({"rh-4": {"state": "cancelled", "average_price": 10.0,
                                  "quantity": 4.0, "filled_quantity": 4.0,
                                  "symbol": "ABC", "side": "buy",
                                  "updated_at": "2026-09-08T16:30:00Z"}})

    counts = sync_fills(store, broker, dry_run=False)

    assert counts["filled"] == 1 and counts["cancelled"] == 0
    row = _row(store, oid)
    assert row["status"] == "filled"             # NOT cancelled: 4 shares are live
    assert row["fill_qty"] == 4.0 and row["fill_price"] == 10.0
    assert row["filled_at"] == "2026-09-08T16:30:00Z"
    assert row["broker_state"] == "cancelled"    # the raw truth is preserved
    assert store.agent_opened_tickers(dry_run=False) == {"ABC"}
    assert store.spend_today(dry_run=False) == spend_before


def test_cancel_with_unknown_fill_quantity_keeps_the_claim(tmp_path):
    """No cumulative field at all: the broker didn't say how much executed, so
    fail safe — keep `submitted` (re-checked next sync) rather than orphan a
    position that may be real."""
    store = _store(tmp_path)
    run_id = store.start_run(False)
    oid = _order(store, run_id, "XYZ", "rh-5")
    broker = StubBroker({"rh-5": {"state": "cancelled", "average_price": None,
                                  "quantity": 5.0, "filled_quantity": None,
                                  "symbol": "XYZ", "side": "buy"}})

    counts = sync_fills(store, broker, dry_run=False)

    assert counts["pending"] == 1 and counts["cancelled"] == 0
    row = _row(store, oid)
    assert row["status"] == "submitted"
    assert row["broker_state"] == "cancelled" and row["synced_at"]
    assert store.agent_opened_tickers(dry_run=False) == {"XYZ"}


def test_pending_order_keeps_status_but_records_broker_state(tmp_path):
    store = _store(tmp_path)
    run_id = store.start_run(False)
    oid = _order(store, run_id, "NOEM", "rh-3")
    broker = StubBroker({"rh-3": {"state": "unconfirmed", "average_price": None,
                                  "quantity": None, "symbol": "NOEM", "side": "buy",
                                  "updated_at": None}})

    counts = sync_fills(store, broker, dry_run=False)

    assert counts["pending"] == 1
    row = _row(store, oid)
    assert row["status"] == "submitted"          # unchanged: still a live claim
    assert row["broker_state"] == "unconfirmed"
    assert row["synced_at"]
    assert row["fill_price"] is None


def test_unknown_order_id_is_untouched(tmp_path):
    store = _store(tmp_path)
    run_id = store.start_run(False)
    oid = _order(store, run_id, "AAPL", "rh-missing")
    broker = StubBroker({})

    counts = sync_fills(store, broker, dry_run=False)

    assert counts == {"checked": 1, "filled": 0, "cancelled": 0, "pending": 0}
    row = _row(store, oid)
    assert row["status"] == "submitted"
    assert row["broker_state"] is None and row["synced_at"] is None


def test_dry_run_is_a_noop(tmp_path):
    store = _store(tmp_path)
    run_id = store.start_run(True)
    oid = _order(store, run_id, "EXP", "rh-1", dry_run=True)
    broker = StubBroker({"rh-1": {"state": "filled", "average_price": 1.0,
                                  "quantity": 1.0}})

    counts = sync_fills(store, broker, dry_run=True)

    assert counts == {"checked": 0, "filled": 0, "cancelled": 0, "pending": 0}
    assert broker.equity_asked == []             # the broker was never asked
    assert _row(store, oid)["status"] == "submitted"


def test_put_orders_route_to_option_orders_by_id(tmp_path):
    store = _store(tmp_path)
    run_id = store.start_run(False)
    eq = _order(store, run_id, "EXP", "rh-eq")
    put = _order(store, run_id, "GM", "rh-opt", instrument="put")
    broker = StubBroker(
        {"rh-eq": {"state": "filled", "average_price": 10.0, "quantity": 2.0}},
        {"rh-opt": {"state": "filled", "average_price": 0.45, "quantity": 1.0,
                    "updated_at": "2026-09-08T17:00:00Z"}})

    counts = sync_fills(store, broker, dry_run=False)

    assert counts["checked"] == 2 and counts["filled"] == 2
    assert broker.equity_asked == [["rh-eq"]]
    assert broker.option_asked == [["rh-opt"]]
    assert _row(store, eq)["fill_price"] == 10.0
    assert _row(store, put)["fill_price"] == 0.45


def test_broker_failure_never_raises(tmp_path):
    class Boom(StubBroker):
        def orders_by_id(self, order_ids):
            raise RuntimeError("MCP tool error: boom")

    store = _store(tmp_path)
    run_id = store.start_run(False)
    oid = _order(store, run_id, "EXP", "rh-1")

    counts = sync_fills(store, Boom(), dry_run=False)

    assert counts["filled"] == 0
    assert _row(store, oid)["status"] == "submitted"


def test_state_sets_are_disjoint():
    assert not (FILLED_STATES & CANCELLED_STATES)


# --------------------------------------------------- broker: orders_by_id
class PagingConn:
    """Stubbed MCP connection: two pages of get_equity_orders, then no cursor."""

    def __init__(self, pages, tools=("get_equity_orders", "get_option_orders")):
        self.pages = pages
        self.calls = []
        self.tools = set(tools)

    def connect(self):
        pass

    def close(self):
        pass

    def call(self, name, args):
        self.calls.append((name, dict(args)))
        idx = int(args.get("cursor") or 0)
        return self.pages[idx]


def _live_broker(conn) -> RobinhoodBroker:
    b = RobinhoodBroker(Secrets("", "", "", ""), dry_run=False, order_cfg={})
    b.account_number = "ACCT1"
    b._connected = True
    b.conn = conn
    return b


def test_orders_by_id_walks_pages_and_prefers_cumulative_quantity():
    pages = [
        {"orders": [{"id": "a", "state": "filled", "average_price": "10.5",
                     "quantity": "5", "cumulative_quantity": "4",
                     "symbol": "EXP", "side": "buy",
                     "updated_at": "2026-09-08T15:00:00Z"}],
         "next": "1"},
        {"orders": [{"id": "b", "state": "queued", "quantity": "2",
                     "symbol": "GM", "side": "sell"}]},
    ]
    b = _live_broker(PagingConn(pages))

    out = b.orders_by_id(["a", "b", "c"])

    assert set(out) == {"a", "b"}
    assert out["a"]["state"] == "filled"
    assert out["a"]["average_price"] == 10.5
    assert out["a"]["quantity"] == 4.0          # cumulative wins over quantity
    assert out["a"]["filled_quantity"] == 4.0
    # strictly cumulative: an ordered-size-only payload reports "unknown"
    assert out["b"]["filled_quantity"] is None
    assert out["a"]["symbol"] == "EXP" and out["a"]["side"] == "buy"
    assert out["b"]["quantity"] == 2.0
    assert len(b.conn.calls) == 2               # both pages walked
    assert all(name == "get_equity_orders" for name, _ in b.conn.calls)


def test_orders_by_id_empty_input_makes_no_call():
    b = _live_broker(PagingConn([{}]))
    assert b.orders_by_id([]) == {}
    assert b.conn.calls == []


def test_orders_by_id_returns_empty_on_failure():
    class Boom(PagingConn):
        def call(self, name, args):
            raise RuntimeError("MCP tool error: nope")

    b = _live_broker(Boom([{}]))
    assert b.orders_by_id(["a"]) == {}


def test_option_orders_by_id_absent_tool_degrades():
    b = _live_broker(PagingConn([{}], tools=("get_equity_orders",)))
    assert b.option_orders_by_id(["x"]) == {}
    assert b.conn.calls == []


def test_option_orders_by_id_reads_option_pages():
    pages = [{"orders": [{"id": "o1", "state": "filled", "average_price": "0.45",
                          "filled_quantity": "1", "chain_symbol": "GM",
                          "side": "buy", "updated_at": "2026-09-08T17:00:00Z"}]}]
    b = _live_broker(PagingConn(pages))

    out = b.option_orders_by_id(["o1"])

    assert out["o1"]["quantity"] == 1.0
    assert out["o1"]["symbol"] == "GM"
    assert b.conn.calls[0][0] == "get_option_orders"
