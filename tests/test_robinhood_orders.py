"""Order-result parsing + review-gate behavior for RobinhoodBroker.

No network: the parser is a pure staticmethod, and _submit is exercised with a
fake conn that records calls and returns canned MCP payloads.
"""
from src.config import Secrets
from src.execution.robinhood import RobinhoodBroker


def _broker():
    return RobinhoodBroker(Secrets("", "", "", ""), dry_run=False, order_cfg={})


class FakeConn:
    """Minimal stand-in for McpConnection: canned per-tool responses + call log."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []
        self.tools = set(responses)

    def call(self, name, args):
        self.calls.append((name, args))
        r = self.responses[name]
        return r(args) if callable(r) else r


def test_parse_unwraps_nested_order_object():
    # place_equity_order's data envelope nests the order under "order".
    res = {"order": {"id": "abc-123", "state": "queued", "symbol": "NOEM"}}
    out = RobinhoodBroker._parse_order_result(res)
    assert out["id"] == "abc-123"
    assert out["status"] == "queued"


def test_parse_flat_order_still_works():
    res = {"id": "flat-1", "state": "filled"}
    out = RobinhoodBroker._parse_order_result(res)
    assert out["id"] == "flat-1"
    assert out["status"] == "filled"


def test_parse_error_detail():
    res = {"order": None, "detail": "insufficient buying power"}
    out = RobinhoodBroker._parse_order_result(res)
    assert out["status"] == "error"
    assert "insufficient" in out["reason"]


class DyingConn(FakeConn):
    """Raises a transport-death error on the first call to each named tool,
    then behaves like FakeConn. Mimics a wedged long-lived MCP session."""

    def __init__(self, responses, die_on):
        super().__init__(responses)
        self.die_on = set(die_on)
        self.connect_count = 0

    def connect(self):
        self.connect_count += 1

    def close(self):
        pass

    def call(self, name, args):
        self.calls.append((name, args))
        if name in self.die_on:
            self.die_on.discard(name)
            import asyncio
            raise asyncio.CancelledError()
        r = self.responses[name]
        return r(args) if callable(r) else r


def test_call_reconnects_after_transport_death():
    """A dead MCP session self-heals: reconnect once, retry, succeed."""
    b = _broker()
    b.account_number = "ACCT1"
    b._connected = True
    b.conn = DyingConn({"get_portfolio": {"data": {"x": 1}, "guide": "."}},
                       die_on={"get_portfolio"})
    out = b._call("get_portfolio", {"account_number": "ACCT1"})
    assert out == {"x": 1}
    assert b.conn.connect_count == 1  # reconnected exactly once
    # two attempts hit the wire: the dying one + the retry
    assert [c[0] for c in b.conn.calls] == ["get_portfolio", "get_portfolio"]


def test_place_order_never_retried_on_transport_death():
    """Order placement must NOT blind-retry: an in-flight death is ambiguous
    (the order may have landed), so surface the error instead."""
    b = _broker()
    b.account_number = "ACCT1"
    b._connected = True
    b.conn = DyingConn({"place_equity_order": {"data": {}, "guide": "."}},
                       die_on={"place_equity_order"})
    import pytest
    with pytest.raises(BaseException):
        b._call("place_equity_order", {"symbol": "NOEM"})
    assert [c[0] for c in b.conn.calls] == ["place_equity_order"]  # one attempt
    assert b.conn.connect_count == 0


def test_tool_error_not_retried():
    """A tool-reported error (server said no) is not a transport failure."""
    b = _broker()
    b.account_number = "ACCT1"
    b._connected = True

    class ToolErrConn(FakeConn):
        def connect(self):
            raise AssertionError("must not reconnect on tool error")

        def call(self, name, args):
            self.calls.append((name, args))
            raise RuntimeError("MCP tool error: API error 400")

    b.conn = ToolErrConn({"get_portfolio": None})
    import pytest
    with pytest.raises(RuntimeError, match="MCP tool error"):
        b._call("get_portfolio", {})
    assert len(b.conn.calls) == 1


# --------------------------------------------------------------------------- #
# open_orders(): paginated read of live Robinhood orders (queue-dedup source).
# No network — FakeConn returns canned {data, guide} envelopes.
# --------------------------------------------------------------------------- #
def _orders_broker(responses):
    b = _broker()
    b.account_number = "ACCT1"
    b._connected = True
    b.conn = FakeConn(responses)
    return b


def _env(orders, extra=None):
    """Wrap a list of order rows in the {data:{orders:[...]}, guide} envelope."""
    data = {"orders": orders}
    if extra:
        data.update(extra)
    return {"data": data, "guide": "."}


def test_open_orders_parses_dollar_amount():
    b = _orders_broker({"get_equity_orders": _env([
        {"symbol": "NOEM", "side": "buy", "state": "queued", "id": "o-1",
         "dollar_based_amount": {"amount": "20.91"},
         "created_at": "2026-07-08T10:00:00Z"}])})
    out = b.open_orders()
    assert set(out) == {"NOEM"}
    e = out["NOEM"]
    assert e["side"] == "buy" and e["state"] == "queued"
    assert e["notional_usd"] == 20.91 and e["order_id"] == "o-1"
    assert e["created_at"] == "2026-07-08T10:00:00Z"


def test_open_orders_filters_non_live_states():
    b = _orders_broker({"get_equity_orders": _env([
        {"symbol": "AAA", "side": "buy", "state": "filled", "id": "1"},
        {"symbol": "BBB", "side": "buy", "state": "cancelled", "id": "2"},
        {"symbol": "CCC", "side": "buy", "state": "queued", "id": "3",
         "dollar_based_amount": {"amount": "5"}}])})
    assert set(b.open_orders()) == {"CCC"}


def test_open_orders_paginates():
    def resp(args):
        if not args.get("cursor"):
            return _env([{"symbol": "AAA", "side": "buy", "state": "queued",
                          "id": "1", "dollar_based_amount": {"amount": "10"}}],
                        extra={"next": "CUR2"})
        return _env([{"symbol": "BBB", "side": "buy", "state": "queued",
                      "id": "2", "dollar_based_amount": {"amount": "20"}}])
    b = _orders_broker({"get_equity_orders": resp})
    out = b.open_orders()
    assert set(out) == {"AAA", "BBB"}
    assert sum(c[0] == "get_equity_orders" for c in b.conn.calls) == 2


def test_open_orders_quantity_notional_fallback():
    b = _orders_broker({"get_equity_orders": _env([
        {"symbol": "DDD", "side": "buy", "state": "queued", "id": "4",
         "quantity": "2", "average_price": "50"}])})
    out = b.open_orders()
    assert out["DDD"]["notional_usd"] == 100.0 and out["DDD"]["quantity"] == 2.0


def test_open_orders_notional_none_when_unknown():
    b = _orders_broker({"get_equity_orders": _env([
        {"symbol": "EEE", "side": "buy", "state": "queued", "id": "5"}])})
    assert b.open_orders()["EEE"]["notional_usd"] is None


def test_open_orders_collapses_same_ticker():
    # multiple live orders on one ticker: sum notional, keep the newest state
    b = _orders_broker({"get_equity_orders": _env([
        {"symbol": "FFF", "side": "buy", "state": "queued", "id": "a",
         "dollar_based_amount": {"amount": "10"},
         "created_at": "2026-07-08T09:00:00Z"},
        {"symbol": "FFF", "side": "buy", "state": "partially_filled", "id": "b",
         "dollar_based_amount": {"amount": "5"},
         "created_at": "2026-07-08T11:00:00Z"}])})
    e = b.open_orders()["FFF"]
    assert e["notional_usd"] == 15.0
    assert e["state"] == "partially_filled" and e["order_id"] == "b"


def test_open_orders_results_envelope():
    # rows may arrive under "results" instead of "orders"
    b = _orders_broker({"get_equity_orders": {"data": {"results": [
        {"symbol": "GGG", "side": "buy", "state": "new", "id": "7",
         "dollar_based_amount": {"amount": "3"}}]}, "guide": "."}})
    assert set(b.open_orders()) == {"GGG"}


def test_open_orders_exception_returns_empty():
    def boom(args):
        raise RuntimeError("MCP tool error: 500")
    b = _orders_broker({"get_equity_orders": boom})
    assert b.open_orders() == {}


def test_open_orders_cached_and_reset():
    calls = {"n": 0}

    def resp(args):
        calls["n"] += 1
        return _env([{"symbol": "HHH", "side": "buy", "state": "queued",
                      "id": "9", "dollar_based_amount": {"amount": "1"}}])
    b = _orders_broker({"get_equity_orders": resp})
    b.open_orders()
    b.open_orders()
    assert calls["n"] == 1  # second call served from the per-cycle cache
    b.reset_cycle_cache()
    b.open_orders()
    assert calls["n"] == 2


def test_review_alert_does_not_block_order():
    """A non-empty order_checks alert is advisory: the order still places."""
    b = _broker()
    b.account_number = "ACCT1"
    placed = {"data": {"order": {"id": "ok-9", "state": "queued"}}, "guide": "..."}
    review = {"data": {"order_checks": {"alertType": "EQUITY_SUITABILITY"}}, "guide": "."}
    b.conn = FakeConn({"review_equity_order": review, "place_equity_order": placed})
    b._connected = True
    b.order_cfg = {"review_before_order": True}

    out = b._submit("buy", "NOEM", dollar_amount=20.91)

    assert out["id"] == "ok-9"
    assert out["status"] == "queued"
    # place must actually have been called despite the alert
    assert any(c[0] == "place_equity_order" for c in b.conn.calls)
