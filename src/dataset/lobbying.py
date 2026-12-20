"""Loader: corporate lobbying spend -> `lobbying`.

Same shape as contracts.py: the Quiver BULK live/lobbying pull is primary (a few
calls), and an optional rate-capped per-ticker `historical/lobbying/{ticker}`
pass deepens history for the bounded TRADED subset only, resuming via per-ticker
cache.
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

log = logging.getLogger("agent.dataset.lobbying")

LOBBY_COLS = ["ticker", "date", "amount", "client", "registrant", "source"]


def lobbying_frame(raw: pd.DataFrame, source: str = "quiver_bulk") -> pd.DataFrame:
    """Raw lobbying frame -> tidy lobbying rows (defensive columns)."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=LOBBY_COLS)
    tkr = _find_col(raw, "Ticker", "Symbol")
    amt = _find_col(raw, "Amount", "Value", "Dollars")
    if not (tkr and amt):
        return pd.DataFrame(columns=LOBBY_COLS)
    dcol = _find_col(raw, "Date", "ReportDate", "Year")
    client_c = _find_col(raw, "Client", "ClientName")
    reg = _find_col(raw, "Registrant", "RegistrantName", "Firm")
    if dcol and dcol.lower() == "year":
        dates = pd.to_datetime(raw[dcol].astype(str) + "-12-31", errors="coerce").dt.strftime("%Y-%m-%d")
    elif dcol:
        dates = pd.to_datetime(raw[dcol], errors="coerce", utc=True).dt.tz_localize(None).dt.strftime("%Y-%m-%d")
    else:
        dates = None
    out = pd.DataFrame({
        "ticker": raw[tkr].astype(str).str.upper().str.strip(),
        "date": dates,
        "amount": _to_num(raw[amt]).abs(),
        "client": raw[client_c].astype(str) if client_c else None,
        "registrant": raw[reg].astype(str) if reg else None,
        "source": source,
    })
    return out[valid_ticker_mask(out["ticker"])][LOBBY_COLS]


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    qcache = p["cache"] / "dataset"
    res = LoaderResult(source="lobbying")
    try:
        client = QuiverClient(cfg.secrets.quiver_token, qcache, lookback_days=0)
    except Exception as e:
        res.status, res.notes = "error", str(e)
        return res

    bulk_raw = client.pull_raw("lobbying")
    frames = [lobbying_frame(bulk_raw, "quiver_bulk")]
    res.http_status = bulk_raw.attrs.get("http_status")

    th = throttle_from_cfg(cfg, "quiver_hist", name="quiver_hist")
    subset = sorted(traded_tickers(client))
    if limit:
        subset = subset[:int(limit)]
    for ticker in subset:
        if not th.acquire():
            res.status = "partial"
            break
        try:
            raw = cached_fetch(qcache / "lobbying_hist", ticker,
                               lambda t=ticker: client.fetch_records(hist_url("lobbying", t)))
            frames.append(lobbying_frame(raw, "quiver_hist"))
        except Exception as e:
            log.warning("lobbying: %s history failed: %s", ticker, e)

    df = pd.concat(frames, ignore_index=True).drop_duplicates() if frames else pd.DataFrame(columns=LOBBY_COLS)
    write_staging(p["staging"], "lobbying", "lobbying", df)
    res.staged("lobbying", len(df))
    if res.status == "ok":
        res.status = bulk_raw.attrs.get("status", "ok") if df.empty else "ok"
    return res
