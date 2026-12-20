"""Position-exit rules: the single source of truth for WHEN we sell.

Pure module — no I/O, no store, no broker. Callers (the daily cycle's
decide() and the intraday risk_check entrypoint) fetch positions/prices/state,
call evaluate_exits, and persist state transitions from sync_states.

One evaluator, two views: `check_position` produces a `PositionCheck` per
position (the decision AND the distance to every line that could have fired);
`explain_exits` maps it over the book for the audit trail, and
`evaluate_exits` is that list's sells-only projection — so a recorded HOLD can
never disagree with what the engine actually did.

Rule table (full-exit rules in priority order, first match wins; scale-out
take-profit tiers are considered only when no full exit fired):

  1. stop_loss       price <= avg_cost * (1 - stop_loss_pct)
  2. trailing_stop   armed once HWM >= avg * (1 + trailing_arm_gain_pct),
                     fires when price <= HWM * (1 - trailing_stop_pct)
  3. composite_exit  composite < exit_threshold      (daily only — needs scores)
  4. signal_loss     unscored for N consecutive daily runs (daily only)
  5. max_age         held longer than max_holding_days
  6. tp_tier:<n>     highest unfired tier whose gain is met; sells
                     sell_frac of current qty (frac >= 1 -> everything);
                     at most one tier per run

`manageable` restricts exits to agent-opened tickers (we never sell manual
holdings); None means "all" (legacy decide() behavior in old tests).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from src.strategy.decide import TradeProposal

DEFAULTS = {
    "stop_loss_pct": 0.15,
    "trailing_stop_pct": 0.10,
    "trailing_arm_gain_pct": 0.10,
    "tp_tiers": [{"gain": 0.20, "sell_frac": 0.5},
                 {"gain": 0.40, "sell_frac": 1.0}],
    "max_holding_days": 45,
    "signal_loss_runs": 10,
    "exit_threshold": -0.10,
}


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def resolve_exit_cfg(strategy_cfg: dict) -> dict:
    """Effective exit knobs: defaults <- strategy.exits block <- legacy flat
    keys. Flat stop_loss_pct/take_profit_pct still win when present so the API
    tune endpoint (which sets the flat keys) keeps working."""
    cfg = dict(DEFAULTS)
    cfg.update(strategy_cfg.get("exits") or {})
    if strategy_cfg.get("stop_loss_pct") is not None:
        cfg["stop_loss_pct"] = float(strategy_cfg["stop_loss_pct"])
    if strategy_cfg.get("take_profit_pct") is not None:
        cfg["tp_tiers"] = [{"gain": float(strategy_cfg["take_profit_pct"]),
                            "sell_frac": 1.0}]
    if strategy_cfg.get("exit_threshold") is not None:
        cfg["exit_threshold"] = float(strategy_cfg["exit_threshold"])
    return cfg


def _held_days(opened_at: str | None, today: str) -> int | None:
    if not opened_at:
        return None
    try:
        return (date.fromisoformat(today) - date.fromisoformat(opened_at[:10])).days
    except ValueError:
        return None


def _sell(tkr: str, qty: float, price: float | None, comp: float | None,
          rule: str, reason: str) -> TradeProposal:
    return TradeProposal(ticker=tkr, side="sell", composite=comp or 0.0,
                         quantity=qty, est_price=price, reason=reason,
                         exit_rule=rule)


@dataclass
class PositionCheck:
    """One position's exit evaluation: the sell decision AND the diagnostics
    behind it (distance to every line that could have fired).

    The audit trail needs to explain a HOLD, not just a sell — so the same
    evaluation that produces the sell proposal produces the hold row, and the
    two can never diverge. `rule is None` means the position was held.
    """
    ticker: str
    quantity: float
    price: float | None
    avg_price: float | None
    hwm: float | None
    pnl_pct: float | None            # price/avg - 1
    dd_from_hwm_pct: float | None    # price/hwm - 1 (<= 0)
    held_days: int | None
    composite: float | None
    missed_runs: int
    tiers_fired: int
    rule: str | None = None          # None = hold
    reason: str | None = None
    sell_qty: float | None = None    # full qty, or the tier fraction
    dist_stop_pct: float | None = None    # fractional move to the hard stop (<= 0)
    dist_trail_pct: float | None = None   # ... to the trailing stop, armed only
    dist_tp_pct: float | None = None      # ... up to the next unfired TP tier (>= 0)
    days_to_max_age: int | None = None

    def as_row(self) -> dict:
        """The dict `Store.record_exit_checks` stores (`rule` -> `rule_fired`)."""
        return {"ticker": self.ticker, "price": self.price,
                "avg_price": self.avg_price, "quantity": self.quantity,
                "hwm": self.hwm, "pnl_pct": self.pnl_pct,
                "dd_from_hwm_pct": self.dd_from_hwm_pct,
                "held_days": self.held_days, "composite": self.composite,
                "missed_runs": self.missed_runs, "tiers_fired": self.tiers_fired,
                "rule_fired": self.rule, "dist_stop_pct": self.dist_stop_pct,
                "dist_trail_pct": self.dist_trail_pct,
                "dist_tp_pct": self.dist_tp_pct,
                "days_to_max_age": self.days_to_max_age}


def check_position(ticker: str, pos: dict, state: dict | None, price, composite,
                   exit_cfg: dict, *, intraday: bool = False,
                   today: str | None = None) -> PositionCheck:
    """Evaluate ONE position against the rule table (priority order, first match
    wins) and measure how far it sits from each line. Pure."""
    today = today or _today()
    sl = float(exit_cfg.get("stop_loss_pct") or 0)
    trail = float(exit_cfg.get("trailing_stop_pct") or 0)
    arm = float(exit_cfg.get("trailing_arm_gain_pct") or 0)
    tiers = list(exit_cfg.get("tp_tiers") or [])
    max_days = exit_cfg.get("max_holding_days")
    loss_runs = exit_cfg.get("signal_loss_runs")
    exit_th = exit_cfg.get("exit_threshold")

    st = state or {}
    qty = float(pos.get("quantity", 0) or 0)
    avg = pos.get("average_buy_price")
    avg = float(avg) if avg else None
    price = price or pos.get("price")
    price = float(price) if price else None
    hwm = float(st.get("high_water_mark") or 0) or None
    comp = None if composite is None else float(composite)
    fired = int(st.get("tp_tiers_fired") or 0)
    missed = int(st.get("missed_score_runs") or 0)
    held = _held_days(st.get("opened_at"), today)
    # The trailing stop only exists once the position has run far enough.
    trail_armed = bool(trail and hwm and avg
                       and (arm <= 0 or hwm >= avg * (1 + arm)))

    # ---- full-exit rules, priority order ----
    rule = reason = None
    if sl and avg and price and price <= avg * (1 - sl):
        rule, reason = "stop_loss", f"stop-loss: {price} <= {avg}*(1-{sl})"
    if rule is None and trail and avg and price:
        if trail_armed and price <= hwm * (1 - trail):
            rule, reason = "trailing_stop", \
                f"trailing-stop: {price} <= hwm {hwm}*(1-{trail})"
    if rule is None and not intraday and exit_th is not None \
            and comp is not None and comp < float(exit_th):
        rule, reason = "composite_exit", \
            f"composite {comp:.2f} < exit {exit_th}"
    if rule is None and not intraday and loss_runs \
            and missed >= int(loss_runs):
        rule, reason = "signal_loss", \
            f"unscored for {st.get('missed_score_runs')} runs (>= {loss_runs})"
    if rule is None and max_days is not None:
        if held is not None and held > int(max_days):
            rule, reason = "max_age", \
                f"held {held}d > max_holding_days {max_days}"
    sell_qty = qty if rule else None

    # ---- scale-out take-profit tiers (no full exit fired) ----
    if rule is None and tiers and avg and price:
        best = None
        for i, tier in enumerate(tiers, start=1):
            if i <= fired:
                continue
            if price >= avg * (1 + float(tier["gain"])):
                best = (i, tier)
        if best:
            i, tier = best
            frac = float(tier.get("sell_frac", 1.0))
            sell_qty = qty if frac >= 1.0 else qty * frac
            rule = f"tp_tier:{i}"
            reason = (f"take-profit tier {i}: {price} >= "
                      f"{avg}*(1+{tier['gain']}), sell {frac:.0%}")

    # ---- distances (diagnostics; never affect the decision) ----
    dist_stop = (avg * (1 - sl)) / price - 1 if (sl and avg and price) else None
    dist_trail = (hwm * (1 - trail)) / price - 1 if (trail_armed and price) else None
    dist_tp = None
    if tiers and avg and price:
        for i, tier in enumerate(tiers, start=1):
            if i <= fired:
                continue
            line = avg * (1 + float(tier["gain"]))
            if price < line:               # first tier not yet reached
                dist_tp = line / price - 1
                break
    return PositionCheck(
        ticker=ticker, quantity=qty, price=price, avg_price=avg, hwm=hwm,
        pnl_pct=(price / avg - 1) if (avg and price) else None,
        dd_from_hwm_pct=(price / hwm - 1) if (hwm and price) else None,
        held_days=held, composite=comp, missed_runs=missed, tiers_fired=fired,
        rule=rule, reason=reason, sell_qty=sell_qty, dist_stop_pct=dist_stop,
        dist_trail_pct=dist_trail, dist_tp_pct=dist_tp,
        days_to_max_age=(int(max_days) - held)
        if (max_days is not None and held is not None) else None)


def explain_exits(positions: dict, states: dict, prices: dict, exit_cfg: dict,
                  scores=None, manageable: set | None = None,
                  intraday: bool = False, today: str | None = None
                  ) -> list[PositionCheck]:
    """One PositionCheck per manageable, non-empty position — sells AND holds.
    `evaluate_exits` is the sells-only projection of this list."""
    today = today or _today()
    out: list[PositionCheck] = []
    for tkr, pos in positions.items():
        if manageable is not None and tkr not in manageable:
            continue
        if float(pos.get("quantity", 0) or 0) <= 0:
            continue
        comp = None
        if scores is not None and tkr in getattr(scores, "index", []):
            comp = float(scores.loc[tkr, "composite"])
        out.append(check_position(tkr, pos, states.get(tkr), prices.get(tkr),
                                  comp, exit_cfg, intraday=intraday, today=today))
    return out


def evaluate_exits(positions: dict, states: dict, prices: dict, exit_cfg: dict,
                   scores=None, manageable: set | None = None,
                   intraday: bool = False, today: str | None = None
                   ) -> list[TradeProposal]:
    return [_sell(c.ticker, c.sell_qty, c.price, c.composite, c.rule, c.reason)
            for c in explain_exits(positions, states, prices, exit_cfg,
                                   scores=scores, manageable=manageable,
                                   intraday=intraday, today=today)
            if c.rule]


def sync_states(states: dict, positions: dict, prices: dict, manageable: set,
                scored: set | None = None, today: str | None = None
                ) -> tuple[dict, list[str]]:
    """Pure state transition for position_state rows. Returns (updated_states,
    tickers_to_delete). `scored` is the daily scored-universe ticker set; pass
    None on intraday runs so missed_score_runs only advances once per day."""
    today = today or _today()
    updated: dict = {}
    for tkr, pos in positions.items():
        if tkr not in manageable or float(pos.get("quantity", 0) or 0) <= 0:
            continue
        price = prices.get(tkr) or pos.get("price")
        price = float(price) if price else None
        avg = float(pos.get("average_buy_price") or 0) or None
        st = dict(states.get(tkr) or {})
        if not st:
            st = {"opened_at": today,
                  "high_water_mark": max(p for p in (avg, price) if p) if (avg or price) else 0.0,
                  "hwm_date": today, "tp_tiers_fired": 0, "missed_score_runs": 0}
        if price and price > float(st.get("high_water_mark") or 0):
            st["high_water_mark"] = price
            st["hwm_date"] = today
        if scored is not None:
            st["missed_score_runs"] = 0 if tkr in scored \
                else int(st.get("missed_score_runs") or 0) + 1
        updated[tkr] = st
    deletions = [t for t in states
                 if t not in positions
                 or float(positions[t].get("quantity", 0) or 0) <= 0]
    return updated, deletions


def evaluate_option_exits(option_positions: dict, quotes: dict, opt_exit_cfg: dict,
                          today: str | None = None) -> list[TradeProposal]:
    """Long puts the agent holds -> sell-to-close proposals. Rules (first
    match wins): option_loss (mark <= avg*(1-loss_pct)), option_gain (mark >=
    avg*(1+gain_pct)), option_expiry (DTE <= min_dte_close). `average_price`
    is per CONTRACT (RH), quotes are per share: compare mark*100. Limit at the
    bid so a close can actually fill; no quote -> no action."""
    from datetime import date as _date
    today_d = today if isinstance(today, _date) else _date.fromisoformat((today or _today())[:10])
    loss = float(opt_exit_cfg.get("loss_pct") or 0)
    gain = float(opt_exit_cfg.get("gain_pct") or 0)
    min_dte = int(opt_exit_cfg.get("min_dte_close") or 0)
    out: list[TradeProposal] = []
    for oid, pos in (option_positions or {}).items():
        qty = float(pos.get("quantity") or 0)
        q = (quotes or {}).get(oid)
        if qty <= 0 or not q:
            continue
        mark = float(q.get("mark") or 0)
        bid = float(q.get("bid") or 0)
        avg = pos.get("average_price")
        avg = float(avg) if avg else None
        mark_c = mark * 100.0
        rule = None
        if avg and loss and mark_c <= avg * (1 - loss):
            rule = "option_loss"
        elif avg and gain and mark_c >= avg * (1 + gain):
            rule = "option_gain"
        else:
            exp = pos.get("expiration")
            if exp:
                try:
                    dte = (_date.fromisoformat(str(exp)[:10]) - today_d).days
                    if dte <= min_dte:
                        rule = "option_expiry"
                except ValueError:
                    pass
        if rule is None:
            continue
        limit = bid if bid > 0 else round(mark * 0.5, 2)
        out.append(TradeProposal(ticker=str(pos.get("symbol") or "").upper(), side="sell",
                                 composite=0.0, quantity=int(qty), est_price=limit,
                                 reason=f"{rule}: mark {mark:.2f} vs avg {(avg or 0)/100:.2f}/sh",
                                 exit_rule=rule, instrument="put", option_id=str(oid)))
    return out
