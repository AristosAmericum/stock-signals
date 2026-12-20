"""Optional external deepening for the research panels. READ-ONLY GETs.

The harness runs fully on on-hand data (data/reference.sqlite). These loaders
only *extend* history when reachable; each degrades to an empty frame + a status
string if the network is blocked or a token is absent (mirroring the data
layer's STATUS_* philosophy) — they never raise into the study.

  - stock_watcher_congress(): House/Senate Stock Watcher bulk JSON (no account),
    multi-year (2020+) congressional trades -> the same event schema as
    panel.congress_events (sign * dollar midpoint, txn_date, report_date).
  - tiingo_adjusted_closes(): split/dividend-adjusted daily closes (TIINGO_TOKEN,
    free account) -> long [ticker,date,close] to override security_prices.
  - quiver_offexchange(): wide-lookback off-exchange short ratio via the existing
    QuiverClient -> panel flow-event schema [ticker,date,value].

Results are parquet-cached under data/cache/research/ keyed by day.
"""
from __future__ import annotations

import logging
import os

import pandas as pd

from src.config import ROOT

log = logging.getLogger("agent.research.sources")

CACHE = ROOT / "data" / "cache" / "research"
HOUSE_URLS = [
    "https://house-stock-watcher-data.s3-us-west-2.amazonaws.com/data/all_transactions.json",
    "https://housestockwatcher.com/api/transactions",
]
SENATE_URLS = [
    "https://senate-stock-watcher-data.s3-us-west-2.amazonaws.com/aggregate/all_transactions.json",
]


def _result(df: pd.DataFrame, status: str, note: str = "") -> pd.DataFrame:
    df.attrs["status"] = status
    if note:
        df.attrs["note"] = note
    return df


def _get_json(urls: list[str], timeout: int = 45):
    """Try each URL; return parsed JSON for the first that succeeds, else None."""
    import requests
    for u in urls:
        try:
            r = requests.get(u, headers={"User-Agent": "stockMarket-research/1.0"},
                             timeout=timeout)
            if r.ok:
                return r.json()
            log.warning("fetch %s -> HTTP %s", u, r.status_code)
        except Exception as e:  # offline / blocked / bad JSON
            log.warning("fetch %s failed: %s", u, e)
    return None


def _norm_watcher(rows: list, chamber: str) -> pd.DataFrame:
    """Stock Watcher rows -> panel.congress_events schema (best-effort columns)."""
    from src.dataset.trades import parse_amount_range, _txn_type
    out = []
    for r in rows or []:
        tkr = (r.get("ticker") or r.get("Ticker") or "").strip().upper()
        if not tkr or tkr in ("--", "N/A"):
            continue
        side = _txn_type(r.get("type") or r.get("transaction_type") or r.get("Transaction"))
        if not side:
            continue
        lo, hi = parse_amount_range(r.get("amount") or r.get("Range") or r.get("amount_range"))
        mid = (lo + hi) / 2 if lo is not None and hi is not None else None
        out.append({
            "ticker": tkr, "txn_type": side,
            "txn_date": r.get("transaction_date") or r.get("Traded"),
            "report_date": r.get("disclosure_date") or r.get("Filed") or r.get("report_date"),
            "amount_mid": mid, "chamber": chamber,
            "member_name": (r.get("representative") or r.get("senator")
                            or r.get("Name") or "").strip(),
        })
    df = pd.DataFrame(out)
    if df.empty:
        return df
    df["txn_date"] = pd.to_datetime(df["txn_date"], errors="coerce")
    df["report_date"] = pd.to_datetime(df["report_date"], errors="coerce").fillna(df["txn_date"])
    df["disclosure_lag_days"] = (df["report_date"] - df["txn_date"]).dt.days
    df["value"] = df["txn_type"].map({"buy": 1.0, "sell": -1.0}).fillna(0.0) * df["amount_mid"].abs()
    return df.dropna(subset=["ticker", "txn_date"])


def stock_watcher_congress() -> pd.DataFrame:
    """Multi-year House+Senate trades; empty + status if unreachable."""
    house = _norm_watcher(_get_json(HOUSE_URLS), "house")
    senate = _norm_watcher(_get_json(SENATE_URLS), "senate")
    frames = [f for f in (house, senate) if f is not None and not f.empty]
    if not frames:
        return _result(pd.DataFrame(columns=["ticker", "txn_date", "report_date", "value"]),
                       "unavailable", "stock watcher unreachable (offline/blocked)")
    return _result(pd.concat(frames, ignore_index=True), "ok",
                   f"house={len(house)} senate={len(senate)}")


def tiingo_adjusted_closes(tickers: list[str], start: str = "2021-01-01") -> pd.DataFrame:
    """Adjusted daily closes via Tiingo; needs TIINGO_TOKEN. Empty if absent."""
    token = os.environ.get("TIINGO_TOKEN", "")
    if not token:
        return _result(pd.DataFrame(columns=["ticker", "date", "close"]),
                       "gated", "no TIINGO_TOKEN in .env")
    import requests
    rows = []
    for t in tickers:
        try:
            r = requests.get(
                f"https://api.tiingo.com/tiingo/daily/{t}/prices",
                params={"startDate": start, "token": token, "format": "json"},
                headers={"Content-Type": "application/json"}, timeout=30)
            if not r.ok:
                continue
            for bar in r.json():
                rows.append({"ticker": t.upper(), "date": bar.get("date"),
                             "close": bar.get("adjClose", bar.get("close"))})
        except Exception as e:
            log.warning("tiingo %s failed: %s", t, e)
    df = pd.DataFrame(rows)
    if df.empty:
        return _result(df, "empty", "tiingo returned no rows")
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.tz_localize(None)
    return _result(df.dropna(subset=["date", "close"]), "ok")


def quiver_offexchange(lookback_days: int = 1825) -> pd.DataFrame:
    """Wide-lookback off-exchange short ratio as flow events [ticker,date,value]."""
    try:
        from src.config import Secrets
        from src.data.quiver import QuiverClient
        client = QuiverClient(Secrets.from_env().quiver_token, CACHE, lookback_days=lookback_days)
        df = client.pull("offexchange")  # canonical {ticker,date,value}
        return _result(df.rename_axis(None), df.attrs.get("status", "ok"))
    except Exception as e:
        return _result(pd.DataFrame(columns=["ticker", "date", "value"]), "error", str(e))
