"""Loader: government contract awards -> `gov_contracts`.

Primary source is the Quiver BULK live/govcontractsall pull (a few calls covering
every company) — this is how we avoid ~12k per-ticker calls. An optional,
rate-capped per-ticker historical pass (`historical/govcontract/{ticker}`) deepens
history for the bounded TRADED subset only (tickers Congress actually trades),
resuming via a per-ticker cache.
"""
from __future__ import annotations

import logging

import pandas as pd

from src.data.quiver import QuiverClient, _find_col, _to_num, hist_url
from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    paths,
    throttle_from_cfg,
    valid_ticker_mask,
    write_staging,
)
from src.dataset.trades import traded_tickers

log = logging.getLogger("agent.dataset.contracts")

GOV_COLS = ["ticker", "date", "amount", "agency", "source"]


def _dates(raw: pd.DataFrame):
    """Best date column -> YYYY-MM-DD strings; a bare Year pins to Dec 31."""
    dcol = _find_col(raw, "Date", "ReportDate", "Year")
    if not dcol:
        return pd.Series([None] * len(raw), index=raw.index)
    if dcol.lower() == "year":
        s = pd.to_datetime(raw[dcol].astype(str) + "-12-31", errors="coerce")
    else:
        s = pd.to_datetime(raw[dcol], errors="coerce", utc=True).dt.tz_localize(None)
    return s.dt.strftime("%Y-%m-%d")


def gov_contracts_frame(raw: pd.DataFrame, source: str = "quiver_bulk") -> pd.DataFrame:
    """Raw govcontracts frame -> tidy gov_contracts rows (defensive columns)."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=GOV_COLS)
    tkr = _find_col(raw, "Ticker", "Symbol")
    amt = _find_col(raw, "Amount", "Value", "Dollars", "Obligated", "DollarsObligated")
    if not (tkr and amt):
        return pd.DataFrame(columns=GOV_COLS)
    ag = _find_col(raw, "Agency", "Department", "AwardingAgency")
    out = pd.DataFrame({
        "ticker": raw[tkr].astype(str).str.upper().str.strip(),
        "date": _dates(raw),
        "amount": _to_num(raw[amt]).abs(),
        "agency": raw[ag].astype(str) if ag else None,
        "source": source,
    })
    return out[valid_ticker_mask(out["ticker"])][GOV_COLS]


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    qcache = p["cache"] / "dataset"
    res = LoaderResult(source="contracts")
    try:
        client = QuiverClient(cfg.secrets.quiver_token, qcache, lookback_days=0)
    except Exception as e:
        res.status, res.notes = "error", str(e)
        return res

    bulk_raw = client.pull_raw("gov")
    frames = [gov_contracts_frame(bulk_raw, "quiver_bulk")]
    res.http_status = bulk_raw.attrs.get("http_status")

    # Optional deep history for the bounded traded subset (paced + resumable).
    th = throttle_from_cfg(cfg, "quiver_hist", name="quiver_hist")
    subset = sorted(traded_tickers(client))
    if limit:
        subset = subset[:int(limit)]
    for ticker in subset:
        if not th.acquire():
            res.status = "partial"
            break
        try:
            raw = cached_fetch(qcache / "govcontract", ticker,
                               lambda t=ticker: client.fetch_records(hist_url("govcontract", t)))
            frames.append(gov_contracts_frame(raw, "quiver_hist"))
        except Exception as e:
            log.warning("contracts: %s history failed: %s", ticker, e)

    df = pd.concat(frames, ignore_index=True).drop_duplicates() if frames else pd.DataFrame(columns=GOV_COLS)
    write_staging(p["staging"], "contracts", "gov_contracts", df)
    res.staged("gov_contracts", len(df))
    if res.status == "ok":
        res.status = bulk_raw.attrs.get("status", "ok") if df.empty else "ok"
    return res
