"""Every hard risk limit must block or cap correctly (no network)."""
from src.risk.guardrails import Guardrails, RiskContext
from src.strategy.decide import TradeProposal


def ctx(**kw):
    base = dict(portfolio_value=1000.0, buying_power=1000.0, open_positions=0,
                spent_today=0.0, trades_today=0, held_value={}, held_tickers=set())
    base.update(kw)
    return RiskContext(**base)


def buy(t, usd, price=10.0, comp=0.5):
    return TradeProposal(ticker=t, side="buy", composite=comp, target_usd=usd, est_price=price)


def sell(t, qty=10.0, price=10.0):
    return TradeProposal(ticker=t, side="sell", composite=-0.5, quantity=qty, est_price=price)


def test_clean_buy_approved():
    g = Guardrails({"max_position_usd": 50}, ctx())
    d = g.vet([buy("AAPL", 40)])[0]
    assert d.approved and d.proposal.target_usd == 40


def test_blocklist_rejects_buy():
    g = Guardrails({"blocklist": ["AAPL"], "max_position_usd": 50}, ctx())
    d = g.vet([buy("AAPL", 40)])[0]
    assert not d.approved and "blocklist" in d.reason


def test_allowlist_blocks_unlisted_allows_listed():
    g = Guardrails({"allowlist": ["MSFT"], "max_position_usd": 50}, ctx())
    res = {d.proposal.ticker: d for d in g.vet([buy("AAPL", 40), buy("MSFT", 40)])}
    assert not res["AAPL"].approved
    assert res["MSFT"].approved


def test_min_price_rejects_penny_stock():
    g = Guardrails({"min_price": 5.0, "max_position_usd": 50}, ctx())
    d = g.vet([buy("PENNY", 40, price=1.0)])[0]
    assert not d.approved and "min_price" in d.reason


def test_max_position_usd_caps():
    g = Guardrails({"max_position_usd": 50}, ctx())
    d = g.vet([buy("AAPL", 200)])[0]
    assert d.approved and d.proposal.target_usd == 50
    assert "capped" in d.reason


def test_max_portfolio_pct_caps():
    g = Guardrails({"max_position_usd": 500, "max_portfolio_pct": 0.10}, ctx(portfolio_value=1000))
    d = g.vet([buy("AAPL", 500)])[0]
    assert d.approved and d.proposal.target_usd == 100  # 10% of 1000


def test_existing_position_reduces_room_then_rejects():
    g = Guardrails({"max_position_usd": 50},
                   ctx(held_value={"AAPL": 50}, held_tickers={"AAPL"}))
    d = g.vet([buy("AAPL", 40)])[0]
    assert not d.approved and "position cap" in d.reason


def test_max_open_positions_blocks_new_name():
    g = Guardrails({"max_position_usd": 50, "max_open_positions": 2},
                   ctx(open_positions=2))
    d = g.vet([buy("NEW", 40)])[0]
    assert not d.approved and "max_open_positions" in d.reason


def test_max_daily_spend_caps_and_exhausts_across_batch():
    g = Guardrails({"max_position_usd": 100, "max_daily_spend_usd": 120}, ctx())
    d1, d2 = g.vet([buy("AAA", 100), buy("BBB", 100)])
    assert d1.approved and d1.proposal.target_usd == 100
    assert d2.approved and d2.proposal.target_usd == 20  # only 20 left in daily budget
    d3 = g.vet([buy("CCC", 50)])[0]
    assert not d3.approved and "max_daily_spend" in d3.reason


def test_max_trades_per_day_rejects():
    g = Guardrails({"max_position_usd": 50, "max_trades_per_day": 1}, ctx())
    d1, d2 = g.vet([buy("AAA", 40), buy("BBB", 40)])
    assert d1.approved
    assert not d2.approved and "max_trades_per_day" in d2.reason


def test_buying_power_caps():
    g = Guardrails({"max_position_usd": 500}, ctx(buying_power=30))
    d = g.vet([buy("AAPL", 100)])[0]
    assert d.approved and d.proposal.target_usd == 30


def test_sells_always_approved_even_blocklisted():
    g = Guardrails({"blocklist": ["AAPL"], "max_trades_per_day": 0}, ctx())
    d = g.vet([sell("AAPL", qty=5)])[0]
    assert d.approved


def test_sell_zero_qty_rejected():
    g = Guardrails({}, ctx())
    d = g.vet([sell("AAPL", qty=0)])[0]
    assert not d.approved


# --------------------------------------------------------------------------- #
# queued-order dedup: a buy whose ticker already has a live Robinhood order is
# auto-rejected (double-buy guard); sells are never gated by this rule.
# --------------------------------------------------------------------------- #
_PENDING_BUY = {"AAPL": {"side": "buy", "state": "queued", "notional_usd": 20.91}}


def test_buy_with_pending_order_rejected():
    g = Guardrails({"max_position_usd": 50}, ctx(pending_orders=dict(_PENDING_BUY)))
    d = g.vet([buy("AAPL", 40)])[0]
    assert not d.approved
    assert "already queued" in d.reason and "queued" in d.reason


def test_sell_with_pending_order_still_approved():
    g = Guardrails({}, ctx(pending_orders=dict(_PENDING_BUY)))
    d = g.vet([sell("AAPL", qty=5)])[0]
    assert d.approved


def test_empty_pending_orders_unchanged():
    g = Guardrails({"max_position_usd": 50}, ctx(pending_orders={}))
    d = g.vet([buy("AAPL", 40)])[0]
    assert d.approved and d.proposal.target_usd == 40


def test_buy_not_blocked_by_pending_sell():
    # a queued SELL on the same ticker must not block a fresh buy
    g = Guardrails({"max_position_usd": 50},
                   ctx(pending_orders={"AAPL": {"side": "sell", "state": "queued",
                                                "notional_usd": 20.0}}))
    d = g.vet([buy("AAPL", 40)])[0]
    assert d.approved
