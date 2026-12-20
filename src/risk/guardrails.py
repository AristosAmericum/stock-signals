"""Hard risk limits enforced on EVERY order before execution.

This is the last line of defense before real money moves. Buys are vetted
against per-position, per-portfolio, daily-spend, trade-count, open-position,
buying-power, allow/block, and min-price limits, and are CAPPED down to fit
rather than silently over-spending. Cumulative limits (daily spend, trade
count, open positions) are tracked across the whole batch as proposals are
approved.

Sells are treated as risk-reducing and are never blocked by these limits — we
must always be able to exit a position (stop-loss, take-profit, downgrade).
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from src.strategy.decide import TradeProposal


@dataclass
class RiskContext:
    portfolio_value: float
    buying_power: float
    open_positions: int          # current count of held positions
    spent_today: float           # buy notional already committed today
    trades_today: int
    held_value: dict             # ticker -> current position $ value
    held_tickers: set
    # ticker -> live Robinhood order ({side,state,notional_usd,...}); a buy on
    # a ticker already queued there is rejected to avoid a double-buy.
    pending_orders: dict = field(default_factory=dict)
    option_spent_today: float = 0.0   # premium already committed today (puts)


@dataclass
class Decision:
    proposal: TradeProposal      # possibly capped (target_usd adjusted)
    approved: bool
    reason: str


class Guardrails:
    def __init__(self, risk_cfg: dict, ctx: RiskContext):
        self.cfg = risk_cfg or {}
        self.ctx = ctx
        # running tallies, seeded from current state
        self._spent = float(ctx.spent_today)
        self._trades = int(ctx.trades_today)
        self._open = int(ctx.open_positions)
        self._buying_power = float(ctx.buying_power)
        self._option_spent = float(getattr(ctx, "option_spent_today", 0.0) or 0.0)
        self._blocklist = {t.upper() for t in (self.cfg.get("blocklist") or [])}
        self._allowlist = {t.upper() for t in (self.cfg.get("allowlist") or [])}

    def vet(self, proposals: list[TradeProposal]) -> list[Decision]:
        return [self._vet_one(p) for p in proposals]

    def _vet_one(self, p: TradeProposal) -> Decision:
        if p.side == "sell":
            if p.quantity and p.quantity > 0:
                return Decision(p, True, "exit (sells never blocked)")
            return Decision(p, False, "sell quantity <= 0")
        if getattr(p, "instrument", "equity") == "put":
            return self._vet_option_buy(p)
        return self._vet_buy(p)

    def _vet_option_buy(self, p: TradeProposal) -> Decision:
        """Long put (buy to open): premium caps instead of position caps.
        target_usd = contracts * ask * multiplier (the max loss)."""
        tkr = p.ticker.upper()
        ocfg = self.cfg.get("options") or {}
        if tkr in self._blocklist:
            return Decision(p, False, "ticker in blocklist")
        if self._allowlist and tkr not in self._allowlist:
            return Decision(p, False, "ticker not in allowlist")
        if not p.option_id or not p.quantity or p.quantity < 1:
            return Decision(p, False, "no option contract / quantity")
        if p.est_price is None or p.est_price <= 0:
            return Decision(p, False, "no/invalid premium")
        premium = float(p.target_usd)
        cap = float(ocfg.get("max_premium_usd", self.cfg.get("max_position_usd", 50)))
        if premium > cap + 1e-9:
            return Decision(p, False, f"premium ${premium:.2f} exceeds max_premium_usd ${cap:.2f}")
        daily = ocfg.get("max_daily_premium_usd")
        if daily is not None and self._option_spent + premium > float(daily) + 1e-9:
            return Decision(p, False, f"daily premium cap ${float(daily):.2f} reached "
                                      f"(${self._option_spent:.2f} used)")
        max_trades = self.cfg.get("max_trades_per_day")
        if max_trades is not None and self._trades >= int(max_trades):
            return Decision(p, False, f"max_trades_per_day {max_trades} reached")
        if premium > self._buying_power:
            return Decision(p, False, f"insufficient buying power for ${premium:.2f} premium")
        self._option_spent += premium
        self._trades += 1
        self._buying_power -= premium
        return Decision(p, True, "approved (put)")

    def _vet_buy(self, p: TradeProposal) -> Decision:
        tkr = p.ticker.upper()
        cfg = self.cfg

        if tkr in self._blocklist:
            return Decision(p, False, "ticker in blocklist")
        if self._allowlist and tkr not in self._allowlist:
            return Decision(p, False, "ticker not in allowlist")
        if p.est_price is None or p.est_price <= 0:
            return Decision(p, False, "no/invalid price")
        min_price = float(cfg.get("min_price", 0) or 0)
        if min_price and p.est_price < min_price:
            return Decision(p, False, f"price {p.est_price} below min_price {min_price}")

        # queued-order dedup: an unfilled BUY already sitting in Robinhood's
        # queue (e.g. placed while the market was closed) is invisible to
        # decide(), so re-proposing it would double-buy. Reject instead. Sells
        # never reach here (they're approved in _vet_one).
        pend = self.ctx.pending_orders.get(tkr)
        if pend and str(pend.get("side", "")).lower() == "buy":
            notional = pend.get("notional_usd")
            amt = f"${notional:.2f}" if isinstance(notional, (int, float)) else f"${notional}"
            return Decision(p, False,
                            f"order already queued on Robinhood ({pend.get('state')}, {amt})")

        target = float(p.target_usd)

        # per-position + per-portfolio cap (account for existing holding)
        cap = float(cfg.get("max_position_usd", target))
        max_pct = cfg.get("max_portfolio_pct")
        if max_pct is not None:
            cap = min(cap, float(max_pct) * self.ctx.portfolio_value)
        existing = float(self.ctx.held_value.get(tkr, 0.0))
        room_pos = cap - existing
        if room_pos <= 0:
            return Decision(p, False, f"position cap reached ({existing:.2f}/{cap:.2f})")
        target = min(target, room_pos)

        # new-name open-position limit
        is_new = tkr not in self.ctx.held_tickers
        max_open = cfg.get("max_open_positions")
        if is_new and max_open is not None and self._open >= int(max_open):
            return Decision(p, False, f"max_open_positions {max_open} reached")

        # daily spend cap
        max_daily = cfg.get("max_daily_spend_usd")
        if max_daily is not None:
            room_daily = float(max_daily) - self._spent
            if room_daily <= 0:
                return Decision(p, False, "max_daily_spend reached")
            target = min(target, room_daily)

        # trades-per-day cap
        max_trades = cfg.get("max_trades_per_day")
        if max_trades is not None and self._trades >= int(max_trades):
            return Decision(p, False, f"max_trades_per_day {max_trades} reached")

        # buying power
        target = min(target, self._buying_power)
        if target < 1.0:
            return Decision(p, False, f"insufficient room/notional (${target:.2f})")

        # approve + update running tallies
        # Copy ALL fields (instrument/study_id/family provenance included) —
        # only the notional changes when a buy is capped.
        capped = dataclasses.replace(p, side="buy", target_usd=round(target, 2))
        self._spent += target
        self._trades += 1
        self._buying_power -= target
        if is_new:
            self._open += 1
        note = "approved" + ("" if abs(target - p.target_usd) < 1e-6
                             else f" (capped from {p.target_usd:.2f})")
        return Decision(capped, True, note)
