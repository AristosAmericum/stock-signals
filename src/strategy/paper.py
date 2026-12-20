"""Paper book — the shadow portfolio for paper-first go-live.

Every market day the daily run hands the funnel's ranked candidates + today's
prices to `PaperBook.rebalance`, which "trades" a fixed-dollar sleeve per name
(no real money, no broker), then marks the whole book to market and records a
`paper_equity` point vs the benchmark. Over weeks this produces a clean FORWARD
equity curve that `src/research/forward_eval.py` uses to decide whether the
funnel earns real capital — the lookahead-free validation the shallow historical
backtest couldn't give.

Persistence lives in storage/db.py (`paper_positions`/`paper_orders`/
`paper_equity`); this class is the pure-ish accounting on top. It NEVER calls a
broker — paper trades only touch the audit tables (enforced by a test).

Sizing: fixed sleeve = `paper_capital / top_n` dollars per new name (stable
position sizes, low churn). Held names that stay in the candidate set ride; names
that drop out are sold; cash bounds new buys.
"""
from __future__ import annotations

import logging

log = logging.getLogger("agent.paper")

BENCHMARK = "SPY"


class PaperBook:
    def __init__(self, store, paper_capital: float = 10_000.0, top_n: int = 10):
        self.store = store
        self.capital = float(paper_capital)
        self.top_n = int(top_n)
        self.sleeve = self.capital / max(self.top_n, 1)  # $ per new name

    def _cash(self, positions: dict, marked: float) -> float:
        """Derive current cash from the last equity mark: cash = last_equity -
        invested_at_last_mark; bootstrapped to full capital on the first run."""
        last = self.store.latest_paper_equity()
        return float(last["cash"]) if last else self.capital

    def rebalance(self, day: str, candidates: list[str], prices: dict,
                  reasons: dict | None = None) -> dict:
        """One paper trading day. `candidates` = funnel-ranked tickers to hold,
        `prices` = {ticker: close} covering candidates + held + benchmark.
        Returns the recorded equity summary."""
        reasons = reasons or {}
        positions = self.store.get_paper_positions()
        cash = self._cash(positions, 0.0)
        target = set(candidates[: self.top_n])

        # SELL: held names no longer wanted (or with no price -> can't mark, hold).
        for tkr, pos in list(positions.items()):
            px = prices.get(tkr)
            if tkr not in target and px:
                cash += pos["quantity"] * px
                self.store.record_paper_order(day, tkr, "sell", pos["quantity"], px,
                                              reason="dropped from candidates")
                self.store.delete_paper_position(tkr)
                positions.pop(tkr, None)

        # BUY: new target names, fixed sleeve, while cash allows.
        for tkr in candidates[: self.top_n]:
            px = prices.get(tkr)
            if tkr in positions or not px or px <= 0:
                continue
            if cash < min(self.sleeve, px):
                continue
            budget = min(self.sleeve, cash)
            qty = budget / px
            cash -= qty * px
            self.store.save_paper_position(tkr, qty, px, opened_at=day)
            self.store.record_paper_order(day, tkr, "buy", qty, px,
                                          reason=reasons.get(tkr, "funnel candidate"))
            positions[tkr] = {"quantity": qty, "avg_price": px, "opened_at": day}

        # MARK the book to today's prices.
        invested = sum(p["quantity"] * prices.get(t, p["avg_price"])
                       for t, p in positions.items())
        equity = cash + invested
        self.store.record_paper_equity(day, equity, cash, invested,
                                       benchmark=prices.get(BENCHMARK))
        log.info("Paper book [%s]: equity=$%.2f cash=$%.2f invested=$%.2f (%d positions)",
                 day, equity, cash, invested, len(positions))
        return {"date": day, "equity": equity, "cash": cash, "invested": invested,
                "positions": len(positions)}
