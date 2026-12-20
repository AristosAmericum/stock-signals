"""Price history (local, for the trading-platform chart) + live quote.

History is daily OHLCV read straight from reference.sqlite (security_prices,
5yr/6.8k tickers) — no network. The live quote is a single broker read.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException

from ..deps import get_broker, reference_db_path

router = APIRouter(prefix="/api", tags=["prices"])

SPAN_DAYS = {"1m": 31, "3m": 92, "6m": 183, "1y": 366,
             "2y": 731, "5y": 1827, "all": 100_000}


@router.get("/prices/{ticker}")
def prices(ticker: str, span: str = "1y") -> dict:
    tkr = ticker.upper()
    days = SPAN_DAYS.get(span.lower(), 366)
    path = reference_db_path()
    if not path.exists():
        raise HTTPException(503, "reference.sqlite not found")
    q = ("SELECT date, open, high, low, close, volume FROM security_prices "
         "WHERE ticker=? AND date >= ? ORDER BY date")
    cutoff = "0000-00-00" if days >= 100_000 else (date.today() - timedelta(days=days)).isoformat()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = conn.execute(q, (tkr, cutoff)).fetchall()
    finally:
        conn.close()
    bars = [{"date": d, "open": o, "high": h, "low": low, "close": c, "volume": v}
            for (d, o, h, low, c, v) in rows]
    return {"ticker": tkr, "span": span, "bars": bars}


@router.get("/quote/{ticker}")
def quote(ticker: str) -> dict:
    tkr = ticker.upper()
    try:
        px = get_broker().latest_prices([tkr]).get(tkr)
    except Exception as e:
        raise HTTPException(502, f"quote unavailable: {type(e).__name__}: {e}")
    if px is None:
        raise HTTPException(404, f"no quote for {tkr}")
    return {"ticker": tkr, "price": px}
