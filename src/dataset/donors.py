"""Loader: corporate donors -> `donors` (company PAC money to members).

Source is Quiver bulk/corporatedonors. This endpoint may be plan-gated on the
current subscription; if so the loader tags `gated` and stages nothing (the
operator sees it in ingest_log) rather than crashing. Column names are looked up
defensively, like everything else that touches Quiver.
"""
from __future__ import annotations

import logging

import pandas as pd

from src.data.quiver import CORPORATE_DONORS_URL, QuiverClient, _find_col, _to_num
from src.dataset.base import LoaderResult, cached_fetch, paths, write_staging

log = logging.getLogger("agent.dataset.donors")

DONOR_COLS = ["company_ticker", "recipient_bioguide", "donor_name", "amount", "cycle"]


def donors_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Raw corporatedonors frame -> tidy `donors` rows (defensive columns)."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=DONOR_COLS)
    tkr = _find_col(raw, "Ticker", "Symbol")
    company = _find_col(raw, "Company", "Donor", "Corporation", "Name")
    bio = _find_col(raw, "BioGuideID", "Bioguide", "bioguide", "RecipientBioguide")
    amt = _find_col(raw, "Amount", "Total", "Contribution", "Value")
    cycle = _find_col(raw, "Cycle", "Year", "ElectionCycle")
    if not (tkr or company):
        return pd.DataFrame(columns=DONOR_COLS)
    out = pd.DataFrame({
        "company_ticker": (raw[tkr].astype(str).str.upper().str.strip() if tkr else None),
        "recipient_bioguide": raw[bio] if bio else None,
        "donor_name": raw[company] if company else None,
        "amount": _to_num(raw[amt]) if amt else None,
        "cycle": raw[cycle].astype(str) if cycle else None,
    })
    return out[DONOR_COLS]


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    qcache = p["cache"] / "dataset"
    res = LoaderResult(source="donors")
    try:
        client = QuiverClient(cfg.secrets.quiver_token, qcache, lookback_days=0)
        raw = cached_fetch(qcache, "corporatedonors",
                           lambda: client.fetch_records(CORPORATE_DONORS_URL))
    except Exception as e:
        log.warning("donors: fetch failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res

    status = raw.attrs.get("status", "ok")
    df = donors_frame(raw)
    if limit:
        df = df.head(int(limit))
    write_staging(p["staging"], "donors", "donors", df)
    res.staged("donors", len(df))
    res.http_status = raw.attrs.get("http_status")
    res.status = status if status != "ok" else ("ok" if not df.empty else "empty")
    if status == "gated":
        res.notes = "corporatedonors plan-gated on this subscription"
    return res
