"""Loader: donor + lobbying contacts -> `member_interactions` (no network).

Reuses data already staged by the donors/lobbying/trades loaders (reading staging
parquet exactly like sentiment.py reads staged securities) to extend a top-trader's
sphere with the orgs around their money and their holdings:

  - donor    : a company/PAC that gave to the member (DIRECT member->org edge).
  - lobbying : a registrant lobbying on a stock the member traded (INDIRECT — the
               link is the ticker, not a disclosed meeting; flagged weaker).

Network-free, so it must run AFTER trades/donors/lobbying have staged. The top-N
ranking is taken from the STAGED trades frame (not a fresh Quiver pull) to keep it
self-contained. Degrades to empty if the upstream sources are gated/absent.
"""
from __future__ import annotations

import logging
import re

import pandas as pd

from src.dataset.base import (
    INTERACTION_COLS,
    LoaderResult,
    iter_staging,
    paths,
    write_staging,
)
from src.dataset.trades import rank_traders

log = logging.getLogger("agent.dataset.contacts")

_YEAR = re.compile(r"(\d{4})")


def _read_staged(staging_dir, table: str) -> pd.DataFrame:
    """Concatenate every staged parquet whose stem is `table`."""
    frames = []
    for t, path in iter_staging(staging_dir):
        if t != table:
            continue
        try:
            frames.append(pd.read_parquet(path))
        except Exception as e:
            log.warning("contacts: read failed %s: %s", path, e)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _cycle_to_date(cycle) -> str | None:
    """Election cycle ('2024', '2023-2024', 2024.0) -> a sortable as-of date."""
    if cycle is None:
        return None
    m = _YEAR.findall(str(cycle))
    return f"{m[-1]}-12-31" if m else None


def donor_edges(donors_df: pd.DataFrame, top: set) -> list[dict]:
    """`donors` rows whose recipient is a top trader -> member->org donation edges."""
    if donors_df is None or donors_df.empty or "recipient_bioguide" not in donors_df.columns:
        return []
    d = donors_df[donors_df["recipient_bioguide"].astype("string").isin(top)]
    rows = []
    for r in d.itertuples(index=False):
        name = getattr(r, "donor_name", None)
        if name is None or str(name).strip() == "" or pd.isna(name):
            continue
        rows.append({
            "bioguide_id": str(r.recipient_bioguide), "source": "donor", "kind": "donation",
            "counterparty_type": "org", "counterparty_id": str(name),
            "counterparty_name": str(name), "date": _cycle_to_date(getattr(r, "cycle", None)),
            "ticker": getattr(r, "company_ticker", None), "detail": "corporate donor",
        })
    return rows


def lobby_edges(trades_df: pd.DataFrame, lobbying_df: pd.DataFrame, top: set) -> list[dict]:
    """Registrants lobbying on a top trader's traded tickers -> indirect member->org
    edges (linked by ticker, not a disclosed meeting).

    Collapsed to ONE edge per (member, registrant, ticker), dated by the most
    recent filing. The raw lobbying log has thousands of filings per ticker back to
    1999, none of them an actual member interaction — keeping every one bloats the
    table and the dates are meaningless as "relationship timing" (which is also why
    this source is excluded from the member_contacts rollup). One recent marker per
    firm/stock keeps the indirect link queryable without the noise.
    """
    if (trades_df is None or trades_df.empty or lobbying_df is None or lobbying_df.empty
            or "registrant" not in lobbying_df.columns):
        return []
    tr = trades_df[trades_df["bioguide_id"].astype("string").isin(top)]
    if tr.empty:
        return []
    member_tickers = tr.groupby("bioguide_id")["ticker"].apply(lambda s: set(s.dropna()))
    lob = lobbying_df.dropna(subset=["ticker", "registrant"])
    lob = lob[lob["registrant"].astype(str).str.strip() != ""]
    rows = []
    for bio, tickers in member_tickers.items():
        sub = lob[lob["ticker"].isin(tickers)]
        if sub.empty:
            continue
        recent = sub.groupby(["registrant", "ticker"], dropna=True)["date"].max().reset_index()
        for r in recent.itertuples(index=False):
            rows.append({
                "bioguide_id": str(bio), "source": "lobbying", "kind": "lobby_contact",
                "counterparty_type": "org", "counterparty_id": str(r.registrant),
                "counterparty_name": str(r.registrant), "date": r.date,
                "ticker": r.ticker, "detail": "lobbied a traded ticker (indirect)",
            })
    return rows


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source="contacts")
    n = int((cfg.dataset.get("network", {}) or {}).get("top_traders_n", 20))
    staging = p["staging"]

    trades_df = _read_staged(staging, "trades")
    top = set(rank_traders(trades_df, n))
    if not top:
        res.status, res.notes = "empty", "no staged trades — run the trades loader first"
        write_staging(staging, "contacts", "member_interactions",
                      pd.DataFrame(columns=INTERACTION_COLS))
        return res

    donors_df = _read_staged(staging, "donors")
    lobbying_df = _read_staged(staging, "lobbying")
    donor = donor_edges(donors_df, top)
    lobby = lobby_edges(trades_df, lobbying_df, top)
    df = pd.DataFrame(donor + lobby, columns=INTERACTION_COLS).drop_duplicates()
    if limit:
        df = df.head(int(limit))
    write_staging(staging, "contacts", "member_interactions", df)
    res.staged("member_interactions", len(df))
    res.status = "ok" if not df.empty else "empty"
    res.notes = (f"top-{len(top)} traders: {len(donor)} donor + {len(lobby)} "
                 "indirect-lobbying edges (pre-dedup)")
    return res
