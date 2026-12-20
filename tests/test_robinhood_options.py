"""Option reads + dry-run-gated put orders on RobinhoodBroker, over a fake MCP
connection with the response shapes verified live on 2026-09-07."""
from datetime import date

from src.config import Secrets
from src.execution.robinhood import RobinhoodBroker

CHAIN = "12cccb73-f9c8-411a-a253-7cf4aedcee55"
IDS = {130: "id-130", 135: "id-135", 140: "id-140"}


def _instr(strike, exp="2026-10-16"):
    return {"id": IDS[strike], "chain_id": CHAIN, "chain_symbol": "NUE", "underlying_type": "equity",
            "expiration_date": exp, "strike_price": f"{strike:.4f}", "type": "put", "state": "active",
            "tradability": "tradable", "trade_value_multiplier": "100.0000"}


def _quote(iid, ask, bid, mark):
    return {"quote": {"instrument_id": iid, "ask_price": f"{ask:.6f}", "bid_price": f"{bid:.6f}",
                      "mark_price": f"{mark:.6f}", "delta": "-0.30", "implied_volatility": "0.55",
                      "open_interest": 11, "volume": 3, "updated_at": "2026-09-04T19:59:26Z"},
            "close": {"instrument_id": iid, "symbol": "NUE", "date": "2026-09-03", "price": "0.9"}}


class FakeConn:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []
        self.tools = set(responses)

    def call(self, name, args):
        self.calls.append((name, args))
        r = self.responses[name]
        return r(args) if callable(r) else r


def _responses():
    return {
        "get_option_chains": {"chains": [{"id": CHAIN, "symbol": "NUE", "can_open_position": True,
                                          "expiration_dates": ["2026-09-18", "2026-10-16", "2026-12-18"],
                                          "trade_value_multiplier": "100.0000"}]},
        "get_option_instruments": lambda a: {"instruments": [_instr(130), _instr(135), _instr(140)]},
        "get_option_quotes": lambda a: {"results": [_quote(i, 1.20, 1.00, 1.10) if i == "id-130" else
                                                   _quote(i, 2.00, 0.0, 1.0) for i in a["instrument_ids"]]},
        "get_option_positions": {"positions": [{"option_id": "id-130", "chain_symbol": "NUE", "type": "long",
                                                "quantity": "1.0000", "average_price": "110.0000",
                                                "expiration_date": "2026-10-16", "option_type": "put"}]},
        "review_option_order": {"order_checks": {}},
        "place_option_order": {"order": {"id": "opt-order-1", "state": "queued"}},
    }


def _broker(dry_run, responses=None):
    b = RobinhoodBroker(Secrets("", "", "", ""), dry_run=dry_run, order_cfg={})
    b.conn = FakeConn(responses or _responses())
    b._connected = True
    b.account_number = "698194610"
    return b


def test_reads_parse_verified_shapes():
    b = _broker(True)
    chain = b.option_chain("NUE")
    assert chain["id"] == CHAIN and chain["expirations"][1] == "2026-10-16" and chain["multiplier"] == 100.0
    instr = b.option_instruments(CHAIN, "2026-10-16", "put")
    assert [i["strike"] for i in instr] == [130.0, 135.0, 140.0] and instr[0]["id"] == "id-130"
    q = b.option_quotes(["id-130"])["id-130"]
    assert q["ask"] == 1.2 and q["bid"] == 1.0 and q["mark"] == 1.1 and q["open_interest"] == 11
    pos = b.option_positions()
    assert pos["id-130"]["symbol"] == "NUE" and pos["id-130"]["quantity"] == 1.0
    assert pos["id-130"]["average_price"] == 110.0 and pos["id-130"]["expiration"] == "2026-10-16"


def test_find_put_picks_expiry_and_strike():
    b = _broker(True)
    put = b.find_put("NUE", spot=135.0, min_dte=30, moneyness=0.97, today=date(2026, 9, 7))
    assert put["expiration"] == "2026-10-16"                # first expiry >= 30 days out
    assert put["strike"] == 130.0 and put["option_id"] == "id-130"   # highest strike <= 130.95
    assert put["ask"] == 1.2 and put["bid"] == 1.0 and put["dte"] == 39
    assert b.find_put("NUE", spot=135.0, min_dte=200, today=date(2026, 9, 7)) is None   # no expiry far enough


def test_buy_put_dry_run_never_places():
    b = _broker(True)
    res = b.buy_put("NUE", "id-130", contracts=1, limit_price=1.2)
    assert res["status"] == "dry_run" and res["id"] is None
    assert [c[0] for c in b.conn.calls] == []


def test_buy_put_live_reviews_then_places_with_ref_id():
    b = _broker(False)
    res = b.buy_put("NUE", "id-130", contracts=2, limit_price=1.2)
    names = [c[0] for c in b.conn.calls]
    assert names == ["review_option_order", "place_option_order"]
    args = b.conn.calls[1][1]
    assert args["account_number"] == "698194610" and args["quantity"] == "2" and args["price"] == "1.20"
    assert args["type"] == "limit" and args["time_in_force"] == "gfd"
    assert args["legs"] == [{"option_id": "id-130", "side": "buy", "position_effect": "open", "ratio_quantity": 1}]
    assert len(args["ref_id"]) >= 32
    assert res["status"] == "queued" and res["id"] == "opt-order-1"


def test_close_option_live_sells_to_close():
    b = _broker(False)
    res = b.close_option("NUE", "id-130", contracts=1, limit_price=1.0)
    args = b.conn.calls[-1][1]
    assert args["legs"][0] == {"option_id": "id-130", "side": "sell", "position_effect": "close", "ratio_quantity": 1}
    assert res["status"] == "queued"


def test_review_error_blocks_placement():
    r = _responses()
    r["review_option_order"] = lambda a: (_ for _ in ()).throw(RuntimeError("MCP tool error: option level"))
    b = _broker(False, r)
    res = b.buy_put("NUE", "id-130", contracts=1, limit_price=1.2)
    assert res["status"] == "error" and "option level" in res["reason"]
    assert [c[0] for c in b.conn.calls] == ["review_option_order"]
