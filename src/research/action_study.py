"""ActionStudy — the structured output of the research ladder — and its
conversion into guardrail-ready TradeProposals.

The model produces an ActionStudy (structured output, see prompts.py):
the consequence chain it traced, the positions that express it, held names
to sell, the albatross idea, and its own data gaps. Nothing in it is trusted
as-is: `validate_study` filters positions against the tradable universe
and the instrument rules, and `to_proposals` turns the survivors into the
same TradeProposal objects score-driven trades use — so `Guardrails.vet`
and `execute_decision` treat them identically. Sells are limited to
agent-opened held positions (manual holdings are never touched).

Instrument rules (user decision 2026-09-06):
  equity       long only (Robinhood has no equity shorting)
  inverse_etf  short only, ticker must be in `risk.inverse_etfs`
  put          short only; recorded as a paper-twin position, NOT executed
               until the options path lands (Phase 4)
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from src.strategy.decide import TradeProposal

FAMILIES = ("policy_shock", "supply_chain", "regulatory_action", "litigation", "leadership",
            "gov_contract_flow", "political_tie", "macro_flow", "other")
Family = Literal["policy_shock", "supply_chain", "regulatory_action", "litigation", "leadership",
                 "gov_contract_flow", "political_tie", "macro_flow", "other"]
Instrument = Literal["equity", "inverse_etf", "put"]
Direction = Literal["long", "short"]


class ChainLink(BaseModel):
    actor: str = Field(description="who/what is affected at this step (company, sector, supplier, customer, regulator)")
    mechanism: str = Field(description="how the previous step causes this one")
    direction: Literal["up", "down", "mixed"] = Field(description="expected effect on this actor's value")
    lag_days: int = Field(description="typical days until this step shows up in results or prices")
    confidence: float = Field(ge=0.0, le=1.0)


class StudyPosition(BaseModel):
    ticker: str
    instrument: Instrument
    direction: Direction
    conviction: float = Field(ge=0.0, le=1.0, description="calibrated probability the thesis pays at the horizon")
    horizon_days: int = Field(ge=1, le=120)
    invalidation: str = Field(description="the observable that would prove the thesis wrong")
    why_unseen: str = Field(description="why the market has not already priced this consequence")


class StudySell(BaseModel):
    ticker: str
    reason: str


class Albatross(BaseModel):
    idea: str = Field(description="the rare, outsized asymmetric payoff hiding in this situation")
    ticker: str | None = None
    instrument: str | None = None
    why_market_misses_it: str
    payoff_multiple_guess: float | None = Field(default=None, description="rough upside multiple if right")


class ActionStudy(BaseModel):
    event_summary: str
    hypothesis_family: Family
    consequence_chain: list[ChainLink]
    positions: list[StudyPosition] = Field(default_factory=list)
    sells: list[StudySell] = Field(default_factory=list)
    albatross: Albatross | None = None
    data_gaps: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


def validate_study(study: ActionStudy, *, universe: set[str], inverse_etfs: set[str],
                   max_positions: int, min_conviction: float) -> tuple[ActionStudy, list[str]]:
    """Filter positions to what the system can actually express and afford
    to trust; returns (validated copy, human-readable notes for the audit)."""
    universe = {t.upper() for t in universe}
    inverse_etfs = {t.upper() for t in inverse_etfs}
    notes: list[str] = []
    kept: list[StudyPosition] = []
    for p in study.positions:
        t = p.ticker.upper().strip()
        if t not in universe:
            notes.append(f"dropped {t}: not in the tradable universe")
            continue
        if p.instrument == "equity" and p.direction != "long":
            notes.append(f"dropped {t}: equity can only be long (no shorting on Robinhood)")
            continue
        if p.instrument == "inverse_etf":
            if p.direction != "short":
                notes.append(f"dropped {t}: an inverse ETF expresses a SHORT view")
                continue
            if t not in inverse_etfs:
                notes.append(f"dropped {t}: inverse ETF not in risk.inverse_etfs allowlist")
                continue
        if p.instrument == "put" and p.direction != "short":
            notes.append(f"dropped {t}: a put expresses a SHORT view")
            continue
        if p.conviction < float(min_conviction):
            notes.append(f"dropped {t}: conviction {p.conviction:.2f} below floor {min_conviction}")
            continue
        kept.append(p.model_copy(update={"ticker": t}))
    if len(kept) > int(max_positions):
        kept.sort(key=lambda p: -p.conviction)
        notes.append(f"capped positions {len(kept)} -> {max_positions} (by conviction)")
        kept = kept[: int(max_positions)]
    sells = [s.model_copy(update={"ticker": s.ticker.upper().strip()}) for s in study.sells]
    return study.model_copy(update={"positions": kept, "sells": sells}), notes


def to_proposals(study: ActionStudy, *, study_id: int, level: int, prices: dict,
                 positions: dict, manageable: set[str], max_position_usd: float,
                 put_quotes: dict | None = None, options_cfg: dict | None = None,
                 return_notes: bool = False):
    """Validated study -> TradeProposals. Equity/inverse-ETF buys are sized
    `max_position_usd * conviction` (the same shape decide() uses for composite
    strength). A put is priced from `put_quotes[ticker]` (the execute layer's
    `broker.find_put` result): contracts = floor(max_premium_usd * conviction /
    (ask * multiplier)); 0 contracts, no quote, or an illiquid quote (bid 0 or
    spread > max_spread_pct) drops it with a note. Sells only for `manageable`
    (agent-opened AND held) tickers, full quantity."""
    out: list[TradeProposal] = []
    notes: list[str] = []
    ocfg = options_cfg or {}
    put_quotes = put_quotes or {}
    tag = f"study #{study_id} L{level} {study.hypothesis_family}"
    for p in study.positions:
        if p.instrument == "put":
            q = put_quotes.get(p.ticker)
            if not q:
                notes.append(f"{p.ticker}: no put found (chain/expiry/quote unavailable)")
                continue
            ask, bid = float(q.get("ask") or 0), float(q.get("bid") or 0)
            mult = float(q.get("multiplier") or 100)
            if ask <= 0 or bid <= 0 or (ask - bid) / ask > float(ocfg.get("max_spread_pct", 0.25)):
                notes.append(f"{p.ticker}: put {q.get('strike')} {q.get('expiration')} illiquid "
                             f"(bid {bid:.2f} / ask {ask:.2f})")
                continue
            cap = float(ocfg.get("max_premium_usd", max_position_usd)) * float(p.conviction)
            contracts = int(cap // (ask * mult))
            if contracts < 1:
                notes.append(f"{p.ticker}: put {q.get('strike')} {q.get('expiration')} ask {ask:.2f} "
                             f"-> 0 contracts within ${cap:.0f} premium cap")
                continue
            out.append(TradeProposal(
                ticker=p.ticker, side="buy", composite=float(p.conviction),
                target_usd=round(contracts * ask * mult, 2), quantity=contracts, est_price=ask,
                reason=f"{tag}: put {q.get('strike')} exp {q.get('expiration')} "
                       f"({q.get('dte')}d): {p.why_unseen}"[:300],
                instrument="put", study_id=int(study_id), family=study.hypothesis_family,
                option_id=str(q.get("option_id"))))
            continue
        px = prices.get(p.ticker)
        if not px or px <= 0:
            continue
        target = round(float(max_position_usd) * float(p.conviction), 2)
        if target <= 0:
            continue
        out.append(TradeProposal(ticker=p.ticker, side="buy", composite=float(p.conviction),
                                 target_usd=target, est_price=float(px),
                                 reason=f"{tag}: {p.why_unseen}"[:300],
                                 instrument=p.instrument, study_id=int(study_id),
                                 family=study.hypothesis_family))
    held = {str(t).upper(): v for t, v in (positions or {}).items()}
    for s in study.sells:
        t = s.ticker.upper()
        if t not in manageable or t not in held:
            continue
        qty = float((held[t] or {}).get("quantity", 0) or 0)
        if qty <= 0:
            continue
        out.append(TradeProposal(ticker=t, side="sell", composite=0.0, quantity=qty,
                                 est_price=prices.get(t) or (held[t] or {}).get("price"),
                                 reason=f"{tag}: {s.reason}"[:300], exit_rule="study",
                                 instrument="equity", study_id=int(study_id),
                                 family=study.hypothesis_family))
    return (out, notes) if return_notes else out
