"""Loader: congressional trades + derived current holdings.

`trades`          <- Quiver live/congresstrading (one row per disclosed trade,
                     carrying the member's BioGuide so it joins straight to
                     `members`). Dollar ranges are split into amount_min/max and
                     the STOCK-Act disclosure lag is computed.
`member_holdings` <- the live/congress/politicians endpoint when it exposes
                     ticker-level holdings; otherwise DERIVED from trade history
                     (net signed dollars per ticker; a positive net = still held).

The Quiver pull uses a SEPARATE cache subdir (`<cache>/dataset`) and a wide
lookback so it doesn't collide with the scoring pipeline's narrow 90-day
congress cache.
"""
from __future__ import annotations

import logging
import re

import pandas as pd

from src.data.quiver import POLITICIANS_URL, QuiverClient, _find_col
from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    paths,
    today_str,
    valid_ticker_mask,
    write_staging,
)

log = logging.getLogger("agent.dataset.trades")

TRADE_COLS = ["bioguide_id", "ticker", "txn_type", "txn_date", "report_date",
              "amount_min", "amount_max", "raw_amount", "disclosure_lag_days"]
HOLD_COLS = ["bioguide_id", "ticker", "shares", "value_usd", "as_of"]

_MONEY = re.compile(r"\$?\s*([\d,]+(?:\.\d+)?)")
_LOOKBACK_DAYS = 3650  # ~10y of disclosures for the reference dataset


def parse_amount_range(s) -> tuple[float | None, float | None]:
    """'$1,001 - $15,000' -> (1001.0, 15000.0); single value -> (v, v)."""
    if s is None:
        return None, None
    nums = [float(x.replace(",", "")) for x in _MONEY.findall(str(s))]
    if not nums:
        return None, None
    return min(nums), max(nums)


def _txn_type(s) -> str | None:
    t = str(s).lower()
    if any(k in t for k in ("purchase", "buy", "acquir")):
        return "buy"
    if any(k in t for k in ("sale", "sell", "dispos")):
        return "sell"
    return None


def trades_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Raw congresstrading frame -> tidy `trades` rows (defensive columns)."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=TRADE_COLS)
    bio = _find_col(raw, "BioGuideID", "Bioguide", "bioguide", "bioguide_id")
    tkr = _find_col(raw, "Ticker")
    txn = _find_col(raw, "Transaction", "Type")
    td = _find_col(raw, "TransactionDate", "Traded", "Date")
    rd = _find_col(raw, "ReportDate", "Filed", "Disclosed")
    amt = _find_col(raw, "Range", "Amount", "Value")
    if not (tkr and txn and td):
        return pd.DataFrame(columns=TRADE_COLS)

    out = pd.DataFrame()
    out["bioguide_id"] = raw[bio] if bio else None
    out["ticker"] = raw[tkr].astype(str).str.upper().str.strip()
    out["txn_type"] = raw[txn].map(_txn_type)
    txn_date = pd.to_datetime(raw[td], errors="coerce", utc=True).dt.tz_localize(None)
    report_date = (pd.to_datetime(raw[rd], errors="coerce", utc=True).dt.tz_localize(None)
                   if rd else pd.Series(pd.NaT, index=raw.index))
    out["txn_date"] = txn_date.dt.strftime("%Y-%m-%d")
    out["report_date"] = report_date.dt.strftime("%Y-%m-%d")
    out["disclosure_lag_days"] = (report_date - txn_date).dt.days
    if amt:
        rng = raw[amt].map(parse_amount_range)
        out["amount_min"] = [r[0] for r in rng]
        out["amount_max"] = [r[1] for r in rng]
        out["raw_amount"] = raw[amt].astype(str)
    else:
        out["amount_min"] = out["amount_max"] = out["raw_amount"] = None
    out = out[TRADE_COLS]
    return out[valid_ticker_mask(out["ticker"]) & out["txn_type"].notna()]


def holdings_from_politicians(raw: pd.DataFrame) -> pd.DataFrame:
    """Politicians endpoint -> holdings IF it carries ticker-level rows, else empty."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=HOLD_COLS)
    bio = _find_col(raw, "BioGuideID", "Bioguide", "bioguide")
    tkr = _find_col(raw, "Ticker", "Holding", "Symbol")
    if not (bio and tkr):
        return pd.DataFrame(columns=HOLD_COLS)
    val = _find_col(raw, "Value", "Amount", "MarketValue")
    shr = _find_col(raw, "Shares", "Quantity")
    out = pd.DataFrame({
        "bioguide_id": raw[bio],
        "ticker": raw[tkr].astype(str).str.upper().str.strip(),
        "shares": pd.to_numeric(raw[shr], errors="coerce") if shr else None,
        "value_usd": pd.to_numeric(raw[val], errors="coerce") if val else None,
        "as_of": today_str(),
    })
    return out[valid_ticker_mask(out["ticker"])][HOLD_COLS]


def holdings_from_trades(trades: pd.DataFrame) -> pd.DataFrame:
    """Net signed dollars per (member, ticker); positive net => currently held.

    A rough proxy (disclosures are ranges, not exact lots), but it always works
    and gives a sane "what does this member still own" view keyed off the trade
    log. value_usd is the net midpoint dollars.
    """
    if trades is None or trades.empty:
        return pd.DataFrame(columns=HOLD_COLS)
    t = trades.copy()
    mid = t[["amount_min", "amount_max"]].astype(float).mean(axis=1).fillna(0.0)
    t["signed"] = mid * t["txn_type"].map({"buy": 1.0, "sell": -1.0}).fillna(0.0)
    g = (t.groupby(["bioguide_id", "ticker"], dropna=False)
         .agg(net=("signed", "sum"), as_of=("report_date", "max")).reset_index())
    held = g[g["net"] > 0].copy()
    held["as_of"] = held["as_of"].fillna(today_str())
    held["shares"] = None
    held = held.rename(columns={"net": "value_usd"})
    return held[HOLD_COLS]


def traded_tickers(client) -> set[str]:
    """Set of tickers Congress has disclosed trading — the bounded subset the
    contracts/lobbying loaders enrich with per-ticker history (vs. ~12k calls)."""
    try:
        return set(trades_frame(client.pull_raw("congress"))["ticker"].dropna())
    except Exception as e:
        log.warning("traded_tickers: %s", e)
        return set()


def rank_traders(trades: pd.DataFrame, n: int = 20) -> list[str]:
    """BioGuide IDs of the most ACTIVE traders (most disclosed trades), best first.

    "Trades most often" = row count per bioguide_id. Pure + network-free so the
    ranking unit-tests on a fixture; the network-fed `top_traders*` wrappers feed
    it a real trades frame. Ties break on pandas' stable value_counts order.
    """
    if trades is None or trades.empty or "bioguide_id" not in trades.columns:
        return []
    s = trades["bioguide_id"].dropna().astype(str).str.strip()
    s = s[s.str.len() > 0]
    return [str(b) for b in s.value_counts().head(int(n)).index]


def top_traders(client, n: int = 20) -> list[str]:
    """Top-n most-frequent congressional traders (BioGuide IDs).

    Mirrors `traded_tickers`: one cached Quiver `congress` pull -> `trades_frame`
    -> `rank_traders`. The shared daily cache means the interaction-graph loaders
    that call this don't each re-pull the disclosures.
    """
    try:
        return rank_traders(trades_frame(client.pull_raw("congress")), n)
    except Exception as e:
        log.warning("top_traders: %s", e)
        return []


def top_traders_from_cfg(cfg, n: int = 20) -> list[str]:
    """`top_traders` convenience that builds the dataset QuiverClient from cfg —
    the entry point the cosponsors/bluesky loaders call (contacts derives the same
    ranking from STAGED trades instead, staying network-free)."""
    p = paths(cfg)
    try:
        client = QuiverClient(cfg.secrets.quiver_token, p["cache"] / "dataset",
                              lookback_days=_LOOKBACK_DAYS)
    except Exception as e:
        log.warning("top_traders_from_cfg: client init failed: %s", e)
        return []
    return top_traders(client, n)


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    qcache = p["cache"] / "dataset"
    res = LoaderResult(source="trades")
    try:
        client = QuiverClient(cfg.secrets.quiver_token, qcache, lookback_days=_LOOKBACK_DAYS)
    except Exception as e:
        log.warning("trades: QuiverClient init failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res

    raw = client.pull_raw("congress")
    status = raw.attrs.get("status", "ok")
    trades = trades_frame(raw)
    if limit:
        trades = trades.head(int(limit))

    # Holdings: prefer the politicians endpoint, fall back to trade-derived.
    holdings = pd.DataFrame(columns=HOLD_COLS)
    try:
        pol = cached_fetch(qcache, "politicians", lambda: client.fetch_records(POLITICIANS_URL))
        holdings = holdings_from_politicians(pol)
    except Exception as e:
        log.warning("trades: politicians endpoint failed: %s", e)
    if holdings.empty:
        holdings = holdings_from_trades(trades)

    write_staging(p["staging"], "trades", "trades", trades)
    write_staging(p["staging"], "trades", "member_holdings", holdings)
    res.staged("trades", len(trades))
    res.staged("member_holdings", len(holdings))
    res.status = status if status != "ok" else ("ok" if not trades.empty else "empty")
    res.http_status = raw.attrs.get("http_status")
    return res
