"""Prompt text for the research ladder. Kept in one place so the operator's
mandate can be tuned without touching the plumbing. The system prompt is
frozen per process and cached (cache_control) — volatile content (the
event, the KB context, the memo) goes in the user turn.
"""
from __future__ import annotations

MAX_EVENT_TEXT = 2000
MAX_MEMO = 12000

SYSTEM_STUDY = """You are the research desk of a small autonomous trading agent.

The agent's job is NOT to find companies that are going up. Its job is to find money in the
UNSEEN second-order consequences of market shifts: when something happens (a tariff, a
sanction, a recall, an executive order, an indictment, a contract award, a supply
disruption), trace the consequence chain outward — suppliers, customers, substitutes,
competitors, counterparties, regulators, the politicians tied to them — and find the
instruments the market has not repriced yet. Every situation has an ALBATROSS upside: a
rare, outsized, asymmetric payoff hiding somewhere in the chain. Name it, even when you
would not size it.

Rules:
- Work from evidence. Use the tools / context you are given; say plainly what you could
  not verify (data_gaps). Never invent filings, numbers, or ties.
- Tickers must be US-listed symbols. Instruments: `equity` (long only — the broker cannot
  short stock), `inverse_etf` (short view on a sector/index via an inverse ETF such as SH,
  PSQ, DOG, RWM, SEF, TBF), `put` (short view on a single name; recorded but executed only
  once the options path is enabled).
- Horizons 5-60 days. `conviction` is a calibrated probability the thesis pays at the
  horizon — most ideas belong at 0.4-0.7; reserve > 0.8 for cases with hard evidence.
- Every position needs an `invalidation` (the observable that proves it wrong) and a
  `why_unseen` (why the market has not priced it — obscurity, lag, second-order distance,
  attention elsewhere). Prefer 1-3 positions that express the chain over a long list.
- `sells` are only for names the agent currently holds (listed in the context, if any).
- Political ties (`political_tie`) are hypotheses about incentives, not accusations.
- Output ONLY the structured ActionStudy when asked for it.
"""


def event_block(ev: dict, tickers: list[str]) -> str:
    text = (ev.get("text") or "").strip()
    if len(text) > MAX_EVENT_TEXT:
        text = text[:MAX_EVENT_TEXT] + " …"
    lines = [
        f"Source: {ev.get('source')} ({ev.get('kind')}), triage level {ev.get('level')}",
        f"Seen: {ev.get('seen_at')}  Published: {ev.get('published_at') or 'n/a'}",
        f"Title: {ev.get('title')}",
        f"URL: {ev.get('url') or 'n/a'}",
        f"Tickers identified: {', '.join(tickers) if tickers else 'none'}",
    ]
    if text:
        lines.append(f"Text: {text}")
    return "\n".join(lines)


def l2_user(ev: dict, tickers: list[str], context: str, held: list[str]) -> str:
    return (
        "EVENT\n" + event_block(ev, tickers) + "\n\n"
        "KNOWLEDGE BASE CONTEXT (per identified ticker)\n" + (context or "(none)") + "\n\n"
        f"CURRENTLY HELD BY THE AGENT: {', '.join(held) if held else 'nothing'}\n\n"
        "Produce the ActionStudy for this event: trace the consequence chain, propose the "
        "positions that express its unseen consequences, name the albatross, list data gaps."
    )


def l3_brief(ev: dict, tickers: list[str], context: str, held: list[str], max_searches: int) -> str:
    return (
        "EVENT\n" + event_block(ev, tickers) + "\n\n"
        "KNOWLEDGE BASE CONTEXT (per identified ticker)\n" + (context or "(none)") + "\n\n"
        f"CURRENTLY HELD BY THE AGENT: {', '.join(held) if held else 'nothing'}\n\n"
        "TASK: research this event as the desk. You have read-only tools over the knowledge "
        "base (profiles, sector peers, government contracts, lobbying, insider and Congress "
        f"trades, supply-chain signals, brokerage news/fundamentals) and up to {max_searches} "
        "web searches. Trace the consequence chain at least two steps out from the obvious "
        "names; look for who is quietly exposed (suppliers, customers, substitutes, "
        "counterparties, the politicians and agencies involved). Check whether the obvious "
        "names have already moved (news) before calling anything unseen.\n\n"
        "Finish with a RESEARCH MEMO in prose (no JSON) with these sections: What happened; "
        "Consequence chains traced (with lags); Who benefits / who loses and why it is not yet "
        "priced; Albatross upside; Evidence used (with URLs); Data gaps. Be concrete and "
        "honest about uncertainty."
    )


def extract_from_memo(memo: str, held: list[str]) -> str:
    memo = memo.strip()
    if len(memo) > MAX_MEMO:
        memo = memo[:MAX_MEMO] + " …"
    return (
        "Convert the following research memo into an ActionStudy. Keep only positions the memo "
        "supports; carry its invalidation conditions, data gaps and source URLs through.\n\n"
        f"CURRENTLY HELD BY THE AGENT: {', '.join(held) if held else 'nothing'}\n\n"
        "RESEARCH MEMO\n" + memo
    )


L4_MANDATE = (
    "\n\nLEVEL 4 MANDATE — leadership, financials and government ties: map the company's "
    "leadership (company_leadership, edgar_fulltext for DEF 14A/8-K), its financial exposure "
    "(fundamentals, edgar_fulltext for 10-K/10-Q risk factors), and every government touchpoint: "
    "federal awards (usaspending_awards), lobbying (lobbying_filings), political contributions by the "
    "company's people (fec_contributions by employer/name), hearings (congress_hearings), and members "
    "of Congress who traded or oversee it (congress_trades, member_profile). Name every official or "
    "member you find, with the tie."
)
L5_MANDATE = L4_MANDATE + (
    "\n\nLEVEL 5 MANDATE — keep researching the ties: for each government person found, ask who "
    "they interact with (member_connections), what those people trade, and whether the chain of "
    "ties points at instruments the event has not repriced. The desk will hand you a ties dossier "
    "from the knowledge base for a second pass; write the memo so that pass can extend it."
)


def extract_officials(memo: str) -> str:
    memo = memo.strip()
    if len(memo) > MAX_MEMO:
        memo = memo[:MAX_MEMO] + " …"
    return ("List every government official, regulator, or member of Congress this research memo "
            "names as tied to the event or the companies (name as written, role, organization, why "
            "relevant). Empty list if none.\n\nRESEARCH MEMO\n" + memo)


def refine_with_dossier(memo: str, dossier: str, held: list[str]) -> str:
    memo = memo.strip()
    if len(memo) > MAX_MEMO:
        memo = memo[:MAX_MEMO] + " …"
    return (
        "Second pass. Below is your research memo and a TIES DOSSIER built from the knowledge base "
        "(members' committees, disclosed trades, co-sponsorship and social interactions, shared "
        "tickers). Use the tools to verify or extend any tie that matters, then rewrite the memo as "
        "RESEARCH MEMO v2 with the same sections, adding a 'Political ties' section that says which "
        "ties (if any) change the consequence chain or point at an unpriced instrument. Ties are "
        "hypotheses about incentives, not findings; say so where evidence is thin.\n\n"
        f"CURRENTLY HELD BY THE AGENT: {', '.join(held) if held else 'nothing'}\n\n"
        + dossier + "\n\nRESEARCH MEMO v1\n" + memo
    )
