"""Turn ranked composite scores + current holdings into trade proposals.

Strategy concerns only: what we'd *like* to do. Hard limits are NOT enforced
here — that is the risk layer's job (src/risk/guardrails.py), which may cap or
reject any proposal before it reaches execution.

v1 rules:
  - BUY new names whose composite exceeds buy_threshold (top_n of them),
    sized as max_position_usd scaled by composite strength.
  - SELL is delegated to the exit engine (src/strategy/exits.py), the single
    source of truth for WHEN we exit: hard/trailing stop, composite exit,
    signal-loss, max-age, and scale-out take-profit tiers.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TradeProposal:
    ticker: str
    side: str               # 'buy' | 'sell'
    composite: float
    target_usd: float = 0.0  # desired notional (buys)
    quantity: float = 0.0    # shares (sells)
    est_price: float | None = None
    reason: str = ""
    exit_rule: str = ""      # which exit rule fired (sells): stop_loss | trailing_stop | composite_exit | signal_loss | max_age | tp_tier:<n>
    # Research-ladder provenance (None/""/equity for score-driven proposals):
    instrument: str = "equity"   # equity | inverse_etf | put
    study_id: int | None = None  # action_studies.id that produced it
    family: str = ""             # hypothesis family of that study
    option_id: str | None = None # RH option instrument id (puts; Phase 4)


def decide(scores, positions: dict, portfolio_value: float, prices: dict,
           strategy_cfg: dict, risk_cfg: dict, states: dict | None = None,
           manageable: set | None = None) -> list[TradeProposal]:
    from src.strategy.exits import evaluate_exits, resolve_exit_cfg

    buy_th = float(strategy_cfg.get("buy_threshold", 0.3))
    top_n = int(strategy_cfg.get("top_n", 10))
    max_pos = float(risk_cfg.get("max_position_usd", 50))

    held = set(positions)
    proposals: list[TradeProposal] = []

    # ---- SELLS (exits / risk reduction) — single source of truth: exits.py ----
    proposals += evaluate_exits(positions, states or {}, prices,
                                resolve_exit_cfg(strategy_cfg), scores=scores,
                                manageable=manageable, intraday=False)

    # ---- BUYS (new names only in v1) ----
    if scores is not None and not scores.empty and "composite" in scores.columns:
        cands = scores[scores["composite"] > buy_th]
        cands = cands[~cands.index.isin(held)]
        for tkr, row in cands.head(top_n).iterrows():
            price = prices.get(tkr)
            if not price or price <= 0:
                continue
            comp = float(row["composite"])
            target = max_pos * min(max(comp, 0.0), 1.0)
            if target <= 0:
                continue
            proposals.append(TradeProposal(
                ticker=tkr, side="buy", composite=comp,
                target_usd=target, est_price=price,
                reason=f"composite {comp:.2f} > buy {buy_th}"))

    return proposals


def explain_skips(scores, positions: dict, prices: dict, strategy_cfg: dict,
                  proposed: set[str], limit: int = 50) -> list[dict]:
    """Why each scored-but-not-proposed ticker was passed over.

    Pure and read-only: it mirrors decide()'s buy branches on the SAME inputs
    AFTER the decision, so the audit trail can show the decisions the agent did
    not make. Precedence matches decide(): already_held -> below_threshold ->
    no_price (only inside the top-N candidate slice, where decide() actually
    looked at a price) -> not_top_n.
    """
    if scores is None or getattr(scores, "empty", True) or "composite" not in scores.columns:
        return []
    buy_th = float(strategy_cfg.get("buy_threshold", 0.3))
    top_n = int(strategy_cfg.get("top_n", 10))
    held = set(positions or {})

    cands = scores[scores["composite"] > buy_th]
    cands = cands[~cands.index.isin(held)]
    cand_rank = {t: i for i, t in enumerate(cands.index, start=1)}   # 1-based
    in_slice = set(cands.head(top_n).index)

    out: list[dict] = []
    for rank, (tkr, row) in enumerate(scores.head(limit).iterrows(), start=1):
        if tkr in (proposed or set()):
            continue
        comp = float(row["composite"])
        price = (prices or {}).get(tkr)
        if tkr in held:
            reason, detail = "already_held", f"held {float((positions[tkr] or {}).get('quantity') or 0):g} sh"
        elif comp <= buy_th:
            reason, detail = "below_threshold", f"{comp:.2f} <= {buy_th:.2f}"
        elif tkr in in_slice and (not price or float(price) <= 0):
            reason, detail = "no_price", f"cand #{cand_rank[tkr]}, no usable price"
        else:
            reason, detail = "not_top_n", \
                f"cand #{cand_rank.get(tkr, 0)} > top_n {top_n}"
        out.append({"ticker": tkr, "composite": comp, "rank": rank,
                    "reason": reason, "detail": detail,
                    "price": float(price) if price else None})
    return out
