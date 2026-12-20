"""Loader: per-ticker sentiment events -> `security_sentiment`.

Three signed sources, each a row with source + signed_value:
  - scotus       : SCOTUS dispositions (CourtListener) — favored party +, else -.
  - legislation  : advancing bills tilt every ticker in the matching sector
                   (reuses legislation_canonical + the staged securities sectors).
  - twitter      : company mentions sentiment — no wired free source yet (GAP),
                   staged empty and flagged.

Reuses the existing CourtListenerClient / CongressGovClient / TickerResolver so
the rate-limit handling (125/day SCOTUS cap, etc.) is shared with the scoring
pipeline rather than re-implemented.
"""
from __future__ import annotations

import logging

import pandas as pd

from src.data.congress_gov import CongressGovClient, legislation_canonical
from src.data.courtlistener import CourtListenerClient
from src.data.resolve import TickerResolver
from src.dataset.base import LoaderResult, iter_staging, paths, write_staging

log = logging.getLogger("agent.dataset.sentiment")

SENT_COLS = ["ticker", "date", "source", "signed_value", "detail"]


def canonical_to_sentiment(df: pd.DataFrame, source: str) -> pd.DataFrame:
    """Canonical {ticker,date,value} frame -> security_sentiment rows."""
    if df is None or df.empty:
        return pd.DataFrame(columns=SENT_COLS)
    dates = pd.to_datetime(df["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    return pd.DataFrame({
        "ticker": df["ticker"].astype(str).str.upper().str.strip(),
        "date": dates,
        "source": source,
        "signed_value": pd.to_numeric(df["value"], errors="coerce"),
        "detail": source,
    })[SENT_COLS]


def _ticker_sectors_from_staging(staging_dir) -> dict[str, str]:
    """{ticker -> sector} from any staged securities frame (for the legislation
    tilt). Empty if universe.py hasn't run — the tilt then simply sits out."""
    out: dict[str, str] = {}
    for table, path in iter_staging(staging_dir):
        if table != "securities":
            continue
        try:
            d = pd.read_parquet(path)
        except Exception:
            continue
        if "ticker" not in d.columns or "sector" not in d.columns:
            continue
        for t, s in zip(d["ticker"], d["sector"]):
            if isinstance(s, str) and s:
                out[str(t).upper()] = s
    return out


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    cache = p["cache"]
    ext = cfg.section("external")
    res = LoaderResult(source="sentiment")
    frames: list[pd.DataFrame] = []
    statuses: list[str] = []

    # SCOTUS litigation (CourtListener; 125/day cap handled in the client).
    try:
        resolver = TickerResolver(cache, threshold=int(ext.get("fuzzy_match_threshold", 88)))
        clcfg = ext.get("courtlistener", {}) or {}
        scotus = CourtListenerClient(
            cfg.secrets.courtlistener_token, resolver, cache,
            sweep_days=int(clcfg.get("sweep_days", 120)),
            max_pages=int(clcfg.get("max_pages", 5)),
            fetch_delay=float(clcfg.get("fetch_delay", 13.0)),
            max_opinion_fetches=int(clcfg.get("max_opinion_fetches", 20))).pull()
        statuses.append(scotus.attrs.get("status", "ok"))
        frames.append(canonical_to_sentiment(scotus, "scotus"))
    except Exception as e:
        log.warning("sentiment: SCOTUS failed: %s", e)

    # Legislation sector tilt (advancing bills x staged securities sectors).
    try:
        ticker_sectors = _ticker_sectors_from_staging(p["staging"])
        lookback = int((cfg.scoring.get("lookback_days") or {}).get("legislation", 90))
        events = CongressGovClient(cfg.secrets.congress_gov_key, cache,
                                   lookback_days=lookback).recent_bills()
        leg = legislation_canonical(events, ext.get("policy_sectors", {}), ticker_sectors)
        statuses.append(events.attrs.get("status", "ok"))
        frames.append(canonical_to_sentiment(leg, "legislation"))
    except Exception as e:
        log.warning("sentiment: legislation failed: %s", e)

    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=SENT_COLS)
    df = df[df["ticker"].notna()]
    if limit:
        df = df.head(int(limit))
    write_staging(p["staging"], "sentiment", "security_sentiment", df)
    res.staged("security_sentiment", len(df))
    res.status = "ok" if not df.empty else (
        "gated" if "gated" in statuses else "empty")
    res.notes = "twitter mentions: no free source yet (GAP)"
    return res
