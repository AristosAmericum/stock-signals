"""Per-ticker company card for the UI hover tooltip.

Merges the KB row (name/sector/industry/market_cap from reference.sqlite, read
straight off disk) with the live RH "company profile" (the prose description,
CEO, HQ, year founded — fields RH returns but we never persist to the KB). The
live half is fetched once per ticker and cached for the process lifetime, so a
busy dashboard makes at most one fundamentals call per unique symbol. RH being
unavailable (no token) degrades to the KB fields only — never a crash.
"""
from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter, HTTPException

from ..deps import get_broker, reference_db_path

router = APIRouter(prefix="/api", tags=["security"])

_TICKER_RE = re.compile(r"^[A-Za-z.\-]{1,12}$")

# Process-lifetime cache of the live RH profile half, keyed by ticker. The KB
# half is already a fast local read, so only the network half is memoized.
_PROFILE_CACHE: dict[str, dict] = {}

# The live-only fields we surface from RH fundamentals (everything else in the
# card comes from the KB row).
_PROFILE_FIELDS = ("description", "ceo", "headquarters_city",
                   "headquarters_state", "year_founded")


def _kb_row(tkr: str) -> dict:
    """name/sector/industry/market_cap from the securities table (or {})."""
    path = reference_db_path()
    if not path.exists():
        return {}
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cols = {c[1] for c in conn.execute("PRAGMA table_info(securities)").fetchall()}
        if not cols:
            return {}
        want = [c for c in ("name", "sector", "industry", "market_cap",
                            "num_employees", "in_sp500", "in_nasdaq100") if c in cols]
        row = conn.execute(
            f'SELECT {", ".join(want)} FROM securities WHERE ticker=?', (tkr,)
        ).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def _live_profile(tkr: str) -> dict:
    """Live RH profile half (cached). Empty dict if RH is unavailable."""
    if tkr in _PROFILE_CACHE:
        return _PROFILE_CACHE[tkr]
    profile = {k: None for k in _PROFILE_FIELDS}
    try:
        data = get_broker().fundamentals([tkr]).get(tkr) or {}
        for k in _PROFILE_FIELDS:
            profile[k] = data.get(k)
    except Exception:
        # No token / network down: KB-only card. Don't cache the failure so a
        # later request (token refreshed) can still enrich.
        return profile
    _PROFILE_CACHE[tkr] = profile
    return profile


@router.get("/security/{ticker}")
def security(ticker: str) -> dict:
    tkr = ticker.upper().strip()
    if not _TICKER_RE.match(tkr):
        raise HTTPException(400, "bad ticker")
    kb = _kb_row(tkr)
    profile = _live_profile(tkr)
    if not kb and all(v is None for v in profile.values()):
        raise HTTPException(404, f"no data for {tkr}")
    return {"ticker": tkr,
            "name": kb.get("name"),
            "sector": kb.get("sector"),
            "industry": kb.get("industry"),
            "market_cap": kb.get("market_cap"),
            "num_employees": kb.get("num_employees"),
            "in_sp500": kb.get("in_sp500"),
            "in_nasdaq100": kb.get("in_nasdaq100"),
            **profile}
