"""Committee-tagging: enrich congressional trades with committee context.

The hypothesis: a member of Congress trading a stock whose sector falls under one
of THEIR committees' jurisdiction is a higher-signal (better-informed) trade than
the same member trading something unrelated. So we boost such trades.

This produces the SAME canonical {ticker, date, value} frame as
`quiver.normalize_congress`, but multiplies each trade's dollar magnitude by a
relevance factor when the trading member sits on a relevant committee. Because
the boost folds into `value`, the downstream `CongressScorer` and the composite
are completely unchanged — only the inputs are richer.

The join key is BioGuide ID, which Quiver already stamps on every trade and which
the congress-legislators committee data is keyed by — so there is no fuzzy member
matching. Any missing piece (no committee map, no sector for the ticker) yields a
relevance of 1.0: trades are never penalized, only optionally boosted.
"""
from __future__ import annotations

import pandas as pd

from src.data.quiver import (_canon, _empty, _find_col, _sign_from_transaction,
                             _to_num)


def _keywords_for_member(committees: set[str], committee_sectors: dict) -> set[str]:
    """Sector keywords this member's committees cover.

    `committee_sectors` maps a committee-name fragment (e.g. "Financial Services")
    to sector keywords. A member's committee full name ("House Committee on
    Financial Services") matches by substring, so we union the keywords of every
    config entry whose key appears in any of the member's committee names.
    """
    kws: set[str] = set()
    lc_committees = [c.lower() for c in committees]
    for frag, sectors in (committee_sectors or {}).items():
        f = str(frag).lower()
        if any(f in name for name in lc_committees):
            kws.update(str(s).lower() for s in (sectors or []))
    return kws


def sectors_for_committees(committee_names, committee_sectors) -> list[str]:
    """Sorted sector keywords a set of committee names confers privileged knowledge of."""
    return sorted(_keywords_for_member(set(committee_names or []), committee_sectors or {}))


def apply_committee_weights(raw: pd.DataFrame, member_committees: dict,
                            committee_sectors: dict, ticker_sectors: dict,
                            multiplier: float = 2.5) -> pd.DataFrame:
    """Raw Quiver congress frame -> canonical frame with committee-boosted value.

    Mirrors `normalize_congress` (sign from transaction type × dollar magnitude)
    but scales each row by `multiplier` when the member's committee jurisdiction
    covers the traded ticker's sector. Falls back to plain normalization for any
    row we can't enrich.
    """
    if raw is None or raw.empty:
        return _empty()
    tkr = _find_col(raw, "Ticker")
    dcol = _find_col(raw, "TransactionDate", "Traded", "ReportDate", "Date", "Filed")
    txn = _find_col(raw, "Transaction", "Type")
    amt = _find_col(raw, "Amount", "Range", "Value")
    bio = _find_col(raw, "BioGuideID", "Bioguide", "bioguide_id", "BioguideID")
    if not (tkr and dcol and txn):
        return _empty()

    mag = _to_num(raw[amt]).fillna(1.0) if amt else pd.Series(1.0, index=raw.index)
    base = _sign_from_transaction(raw[txn]) * mag.abs()

    rel = pd.Series(1.0, index=raw.index)
    if bio and member_committees and committee_sectors and ticker_sectors:
        tickers = raw[tkr].astype(str).str.upper()
        member_kw: dict[str, set[str]] = {}  # cache per member
        for i in raw.index:
            mid = str(raw.at[i, bio])
            kws = member_kw.get(mid)
            if kws is None:
                kws = _keywords_for_member(member_committees.get(mid, set()), committee_sectors)
                member_kw[mid] = kws
            if not kws:
                continue
            sector = str(ticker_sectors.get(tickers.at[i], "")).lower()
            if sector and any(kw in sector for kw in kws):
                rel.at[i] = float(multiplier)

    return _canon(raw[tkr], raw[dcol], base * rel)
