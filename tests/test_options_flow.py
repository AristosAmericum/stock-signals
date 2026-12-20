"""Put flow end to end: study position -> put proposal (priced from find_put),
option guardrails, execute_decision routing, order rows with option_id,
option exits, and the risk_check option pass. Network-free."""
from datetime import date

from src.config import load_config
from src.research.action_study import ActionStudy, StudyPosition, to_proposals, validate_study
from src.risk.guardrails import Guardrails, RiskContext
from src.storage.db import Store
from src.strategy.decide import TradeProposal
from src.strategy.exits import evaluate_option_exits

OPT = {"max_premium_usd": 50, "max_daily_premium_usd": 100, "min_dte": 30, "moneyness": 0.97,
       "max_spread_pct": 0.25, "exit": {"loss_pct": 0.5, "gain_pct": 1.0, "min_dte_close": 5}}


def _study(conv=0.8):
    return ActionStudy(event_summary="x", hypothesis_family="policy_shock", consequence_chain=[],
                       positions=[StudyPosition(ticker="NUE", instrument="put", direction="short",
                                                conviction=conv, horizon_days=30, invalidation="i",
                                                why_unseen="w")], sells=[])


def _quote(ask, bid, dte=39):
    return {"option_id": "id-130", "symbol": "NUE", "strike": 130.0, "expiration": "2026-10-16",
            "dte": dte, "multiplier": 100.0, "ask": ask, "bid": bid, "mark": (ask + bid) / 2,
            "open_interest": 11, "volume": 3}


def test_put_proposal_math_and_liquidity():
    v, _ = validate_study(_study(), universe={"NUE"}, inverse_etfs=set(), max_positions=3, min_conviction=0.4)
    # cap 50 * 0.8 = 40 -> ask 1.20 x 100 = 120 per contract -> 0 contracts -> no proposal, note
    props, notes = to_proposals(v, study_id=1, level=3, prices={"NUE": 135.0}, positions={}, manageable=set(),
                                max_position_usd=50.0, put_quotes={"NUE": _quote(1.20, 1.00)}, options_cfg=OPT,
                                return_notes=True)
    assert props == [] and any("0 contracts" in n for n in notes)
    props, notes = to_proposals(v, study_id=1, level=3, prices={"NUE": 135.0}, positions={}, manageable=set(),
                                max_position_usd=50.0, put_quotes={"NUE": _quote(0.35, 0.30)}, options_cfg=OPT,
                                return_notes=True)
    p = props[0]
    assert p.instrument == "put" and p.side == "buy" and p.option_id == "id-130"
    assert p.quantity == 1 and p.est_price == 0.35 and p.target_usd == 35.0
    assert "130" in p.reason and "2026-10-16" in p.reason
    # illiquid: bid 0 or spread > 25% -> dropped with a note
    props, notes = to_proposals(v, study_id=1, level=3, prices={"NUE": 135.0}, positions={}, manageable=set(),
                                max_position_usd=50.0, put_quotes={"NUE": _quote(0.35, 0.0)}, options_cfg=OPT,
                                return_notes=True)
    assert props == [] and any("liquid" in n.lower() for n in notes)
    # no quote at all (find_put returned None) -> dropped
    props, notes = to_proposals(v, study_id=1, level=3, prices={"NUE": 135.0}, positions={}, manageable=set(),
                                max_position_usd=50.0, put_quotes={}, options_cfg=OPT, return_notes=True)
    assert props == [] and any("no put" in n.lower() for n in notes)


def _ctx(**over):
    base = dict(portfolio_value=1000.0, buying_power=1000.0, open_positions=0, spent_today=0.0,
                trades_today=0, held_value={}, held_tickers=set(), option_spent_today=0.0)
    base.update(over)
    return RiskContext(**base)


def _put(target=35.0, qty=1, ask=0.35):
    return TradeProposal(ticker="NUE", side="buy", composite=0.8, target_usd=target, quantity=qty,
                         est_price=ask, reason="study #1", instrument="put", option_id="id-130", study_id=1)


def test_option_guardrails():
    risk = {"max_position_usd": 50, "max_daily_spend_usd": 200, "max_trades_per_day": 5,
            "blocklist": ["BAD"], "options": OPT}
    d = Guardrails(risk, _ctx()).vet([_put()])[0]
    assert d.approved and d.proposal.instrument == "put" and d.proposal.option_id == "id-130"
    d = Guardrails(risk, _ctx()).vet([_put(target=60.0, qty=2, ask=0.30)])[0]
    assert not d.approved and "premium" in d.reason
    d = Guardrails(risk, _ctx(option_spent_today=80.0)).vet([_put()])[0]
    assert not d.approved and "daily" in d.reason
    d = Guardrails(risk, _ctx(trades_today=5)).vet([_put()])[0]
    assert not d.approved
    d = Guardrails(risk, _ctx(buying_power=10.0)).vet([_put()])[0]
    assert not d.approved and "buying power" in d.reason
    bad = _put(); bad.ticker = "BAD"
    assert not Guardrails(risk, _ctx()).vet([bad])[0].approved
    close = TradeProposal(ticker="NUE", side="sell", composite=0.0, quantity=1, est_price=0.7,
                          instrument="put", option_id="id-130", exit_rule="option_loss")
    assert Guardrails(risk, _ctx()).vet([close])[0].approved              # closes never blocked


class FakeBroker:
    def __init__(self):
        self.calls = []

    def buy_put(self, symbol, option_id, contracts, limit_price):
        self.calls.append(("buy_put", symbol, option_id, contracts, limit_price))
        return {"status": "dry_run", "id": None}

    def close_option(self, symbol, option_id, contracts, limit_price):
        self.calls.append(("close_option", symbol, option_id, contracts, limit_price))
        return {"status": "dry_run", "id": None}

    def place_buy(self, *a):
        raise AssertionError("equity path must not be used for puts")

    def place_sell(self, *a):
        raise AssertionError("equity path must not be used for puts")


def test_execute_decision_routes_puts(tmp_path, monkeypatch):
    from src.agent.run import execute_decision
    from src.risk.guardrails import Decision
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    store = Store(tmp_path / "a.sqlite")
    rid = store.start_run(True)
    broker = FakeBroker()
    summary = {"approved": 0, "rejected": 0, "executed": 0, "errors": 0, "spend": 0.0}
    oid = execute_decision(cfg, store, rid, broker, Decision(_put(), True, "approved"), summary)
    assert broker.calls == [("buy_put", "NUE", "id-130", 1, 0.35)] and summary["executed"] == 1
    row = store.list_orders(rid)[0]
    assert row["id"] == oid and row["instrument"] == "put" and row["option_id"] == "id-130"
    assert row["quantity"] == 1 and row["est_price"] == 0.35 and row["est_cost"] == 35.0
    assert store.option_spend_today(True) == 35.0
    assert store.agent_opened_options(True) == {"id-130": {"ticker": "NUE", "quantity": 1.0}}
    close = TradeProposal(ticker="NUE", side="sell", composite=0.0, quantity=1, est_price=0.7,
                          instrument="put", option_id="id-130", exit_rule="option_gain")
    execute_decision(cfg, store, rid, broker, Decision(close, True, "exit"), summary)
    assert broker.calls[-1] == ("close_option", "NUE", "id-130", 1, 0.7)


def test_evaluate_option_exits():
    today = date(2026, 9, 7)
    pos = {"id-130": {"option_id": "id-130", "symbol": "NUE", "quantity": 1.0, "average_price": 100.0,
                      "expiration": "2026-10-16"},
           "id-200": {"option_id": "id-200", "symbol": "XYZ", "quantity": 2.0, "average_price": 50.0,
                      "expiration": "2026-09-10"}}
    quotes = {"id-130": {"bid": 0.45, "ask": 0.55, "mark": 0.50},      # avg 1.00/contract -> -50%
              "id-200": {"bid": 0.60, "ask": 0.70, "mark": 0.65}}      # +30% but 3 DTE
    out = evaluate_option_exits(pos, quotes, OPT["exit"], today=today)
    by = {p.option_id: p for p in out}
    assert by["id-130"].exit_rule == "option_loss" and by["id-130"].quantity == 1 and by["id-130"].est_price == 0.45
    assert by["id-200"].exit_rule == "option_expiry" and by["id-200"].quantity == 2
    assert all(p.side == "sell" and p.instrument == "put" for p in out)
    quotes["id-130"]["mark"] = 2.10; quotes["id-130"]["bid"] = 2.0          # +110%
    out = evaluate_option_exits({"id-130": pos["id-130"]}, quotes, OPT["exit"], today=today)
    assert out[0].exit_rule == "option_gain"
    quotes["id-130"]["mark"] = 1.0; quotes["id-130"]["bid"] = 0.9
    assert evaluate_option_exits({"id-130": pos["id-130"]}, quotes, OPT["exit"], today=today) == []
    assert evaluate_option_exits(pos, {}, OPT["exit"], today=today) == []   # no quotes -> no action


def test_risk_cycle_closes_agent_opened_put(tmp_path, monkeypatch):
    from src.agent.risk_check import risk_cycle
    monkeypatch.delenv("DRY_RUN", raising=False)
    cfg = load_config()
    cfg.raw["risk"]["options"] = OPT
    store = Store(tmp_path / "a.sqlite")
    rid = store.start_run(True)
    store.record_order(rid, "NUE", "buy", 1.0, 1.0, 100.0, "limit", "submitted", True,
                       instrument="put", option_id="id-130")

    class B(FakeBroker):
        def option_positions(self):
            return {"id-130": {"option_id": "id-130", "symbol": "NUE", "quantity": 1.0,
                               "average_price": 100.0, "expiration": "2026-10-16"},
                    "id-manual": {"option_id": "id-manual", "symbol": "AAPL", "quantity": 1.0,
                                  "average_price": 100.0, "expiration": "2026-10-16"}}

        def option_quotes(self, ids):
            return {i: {"bid": 0.40, "ask": 0.50, "mark": 0.45} for i in ids}

    broker = B()
    summary = risk_cycle(cfg, store, store.start_run(True), broker,
                         {"portfolio_value": 1000.0, "buying_power": 1000.0}, {}, {})
    assert broker.calls == [("close_option", "NUE", "id-130", 1, 0.4)]     # manual AAPL put untouched
    assert summary["executed"] == 1
