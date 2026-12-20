"""Loader: principals (executive) — Trump trades, social, family/cabinet.

`principals` / `principal_associates` / `principal_social` come from static
config (`dataset.principals` in config.yaml) — there's no clean free API for a
president's family/cabinet, and these change rarely. `principal_trades` come from
Quiver bulk/trumpstocktrades (may be gated). `principal_mentions` (companies
Trump named on social media) has no wired free source yet — it's a flagged GAP,
staged empty, so the table exists and fills in later.

The schema is deliberately principal-generic so other executive figures can be
added to config without code changes.
"""
from __future__ import annotations

import logging

import pandas as pd

from src.data.quiver import TRUMP_TRADES_URL, QuiverClient, _find_col, _to_num
from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    paths,
    valid_ticker_mask,
    write_staging,
)
from src.dataset.trades import _txn_type

log = logging.getLogger("agent.dataset.trump")

PRINCIPAL_COLS = ["id", "name", "role"]
ASSOC_COLS = ["principal_id", "relation", "name", "role"]
SOCIAL_COLS = ["principal_id", "platform", "handle"]
TRADE_COLS = ["principal_id", "ticker", "txn_type", "date", "amount"]


def principals_frames(principals_cfg: dict):
    """config dataset.principals -> (principals, associates, social) frames."""
    pr, assoc, soc = [], [], []
    for slug, info in (principals_cfg or {}).items():
        info = info or {}
        pr.append({"id": slug, "name": info.get("name"), "role": info.get("role")})
        for a in info.get("associates", []) or []:
            assoc.append({"principal_id": slug, "relation": a.get("relation"),
                          "name": a.get("name"), "role": a.get("role")})
        for plat, handle in (info.get("social", {}) or {}).items():
            soc.append({"principal_id": slug, "platform": plat, "handle": handle})
    return (pd.DataFrame(pr, columns=PRINCIPAL_COLS),
            pd.DataFrame(assoc, columns=ASSOC_COLS),
            pd.DataFrame(soc, columns=SOCIAL_COLS))


def trump_trades_frame(raw: pd.DataFrame, principal_id: str = "trump") -> pd.DataFrame:
    """Raw trumpstocktrades frame -> tidy `principal_trades` rows."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=TRADE_COLS)
    tkr = _find_col(raw, "Ticker", "Symbol")
    txn = _find_col(raw, "Transaction", "Type")
    dt = _find_col(raw, "Date", "TransactionDate", "Traded", "Filed")
    amt = _find_col(raw, "Amount", "Range", "Value")
    if not (tkr and dt):
        return pd.DataFrame(columns=TRADE_COLS)
    dates = pd.to_datetime(raw[dt], errors="coerce", utc=True).dt.tz_localize(None)
    out = pd.DataFrame({
        "principal_id": principal_id,
        "ticker": raw[tkr].astype(str).str.upper().str.strip(),
        "txn_type": raw[txn].map(_txn_type) if txn else None,
        "date": dates.dt.strftime("%Y-%m-%d"),
        "amount": _to_num(raw[amt]) if amt else None,
    })
    return out[valid_ticker_mask(out["ticker"])][TRADE_COLS]


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    qcache = p["cache"] / "dataset"
    res = LoaderResult(source="trump")

    principals, associates, social = principals_frames(cfg.dataset.get("principals", {}))
    for table, df in (("principals", principals), ("principal_associates", associates),
                      ("principal_social", social)):
        write_staging(p["staging"], "trump", table, df)
        res.staged(table, len(df))

    status = "ok"
    try:
        client = QuiverClient(cfg.secrets.quiver_token, qcache, lookback_days=0)
        raw = cached_fetch(qcache, "trumpstocktrades",
                           lambda: client.fetch_records(TRUMP_TRADES_URL))
        status = raw.attrs.get("status", "ok")
        trades = trump_trades_frame(raw)
        if limit:
            trades = trades.head(int(limit))
        write_staging(p["staging"], "trump", "principal_trades", trades)
        res.staged("principal_trades", len(trades))
        res.http_status = raw.attrs.get("http_status")
    except Exception as e:
        log.warning("trump: trades fetch failed: %s", e)
        status = "error"
        res.notes = str(e)

    res.status = status if status not in ("ok",) else "ok"
    note = "principal_mentions: no free source yet (GAP)"
    res.notes = f"{res.notes}; {note}" if res.notes else note
    return res
