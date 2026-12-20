"""Loader: the securities universe (full Robinhood-tradable set).

Seed = SEC `company_tickers.json` (~12k filers: ticker, name, CIK). Index
membership flags (S&P 500 / NASDAQ-100 / Dow) come from static public lists.
Sector / industry / market cap / employees / tradability are enriched from
Robinhood fundamentals + tradability (chunked reads — ~240 calls for the whole
seed). The RH enrichment is shardable: a worker only enriches its shard's
tickers, and merge's COALESCE stitches the shards together.
"""
from __future__ import annotations

import csv
import io
import logging

import pandas as pd
import requests

from src.dataset.base import (
    LoaderResult,
    in_shard,
    now_iso,
    parse_shard,
    paths,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.universe")

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COLS = ["ticker", "name", "cik", "sector", "industry", "market_cap",
            "num_employees", "pe_ratio", "rh_tradable", "avg_volume_1y",
            "in_sp500", "in_nasdaq100", "in_russell1000", "in_dow", "updated_at"]


def seed_frame(sec_json) -> pd.DataFrame:
    """SEC company_tickers.json -> base securities frame (ticker, name, cik)."""
    rows = list(sec_json.values()) if isinstance(sec_json, dict) else (sec_json or [])
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        tkr = r.get("ticker")
        if not tkr:
            continue
        cik = r.get("cik_str") or r.get("cik")
        out.append({"ticker": str(tkr).upper().strip(),
                    "name": r.get("title") or r.get("name"),
                    "cik": None if cik is None else str(cik).zfill(10)})
    df = pd.DataFrame(out, columns=["ticker", "name", "cik"]).drop_duplicates("ticker")
    return df


def apply_index_flags(df: pd.DataFrame, sp500: set, nasdaq100: set, dow: set) -> pd.DataFrame:
    """Add in_sp500 / in_nasdaq100 / in_dow 1/0 flags from constituent sets."""
    df = df.copy()
    t = df["ticker"]
    df["in_sp500"] = t.isin(sp500).astype(int)
    df["in_nasdaq100"] = t.isin(nasdaq100).astype(int)
    df["in_dow"] = t.isin(dow).astype(int)
    return df


def merge_enrichment(df: pd.DataFrame, fundamentals: dict, tradable: dict) -> pd.DataFrame:
    """Fold RH fundamentals + tradability into the securities frame."""
    df = df.copy()
    f = fundamentals or {}
    df["sector"] = df["ticker"].map(lambda x: (f.get(x) or {}).get("sector"))
    df["industry"] = df["ticker"].map(lambda x: (f.get(x) or {}).get("industry"))
    df["market_cap"] = df["ticker"].map(lambda x: (f.get(x) or {}).get("market_cap"))
    df["num_employees"] = df["ticker"].map(lambda x: (f.get(x) or {}).get("num_employees"))
    df["pe_ratio"] = df["ticker"].map(lambda x: (f.get(x) or {}).get("pe_ratio"))
    df["avg_volume_1y"] = df["ticker"].map(lambda x: (f.get(x) or {}).get("average_volume"))
    # Prefer the fundamentals company name when present, else keep the SEC title.
    df["name"] = df.apply(lambda r: (f.get(r["ticker"]) or {}).get("name") or r["name"], axis=1)
    if tradable:
        df["rh_tradable"] = df["ticker"].map(lambda x: int(bool(tradable[x]))
                                             if x in tradable else None)
    return df


def _fetch_index_set(url: str, ua: str) -> set[str]:
    """Pull a constituent list (CSV with a Symbol column, or a JSON ticker array)."""
    if not url:
        return set()
    try:
        r = requests.get(url, headers={"User-Agent": ua}, timeout=45)
        r.raise_for_status()
    except Exception as e:
        log.warning("index list fetch failed (%s): %s", url, e)
        return set()
    body = r.content.decode("utf-8", "ignore").strip()
    if body[:1] in ("[", "{"):  # JSON array/obj of tickers
        import json
        try:
            data = json.loads(body)
        except Exception:
            return set()
        if isinstance(data, dict):
            data = list(data.values())
        return {str(x).upper().strip() for x in data if isinstance(x, str)}
    # CSV: find a Symbol/Ticker column
    reader = csv.DictReader(io.StringIO(body))
    col = next((c for c in (reader.fieldnames or [])
                if c and c.lower() in ("symbol", "ticker")), None)
    if not col:
        return set()
    return {str(row[col]).upper().strip() for row in reader if row.get(col)}


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    ua = user_agent(cfg)
    res = LoaderResult(source="universe")

    import json
    try:
        r = requests.get(SEC_TICKERS_URL, headers={"User-Agent": ua}, timeout=45)
        r.raise_for_status()
        sec_json = json.loads(r.content)
    except Exception as e:
        log.warning("universe: SEC tickers fetch failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res

    df = seed_frame(sec_json)
    lists = cfg.dataset.get("index_lists", {}) or {}
    df = apply_index_flags(df,
                           _fetch_index_set(lists.get("sp500"), ua),
                           _fetch_index_set(lists.get("nasdaq100"), ua),
                           _fetch_index_set(lists.get("dow"), ua))

    # Restrict the (API-costly) RH enrichment to this shard / --limit.
    k, n = parse_shard(shard)
    if n > 1:
        df = df[df["ticker"].map(lambda t: in_shard(t, k, n))].copy()
    if limit:
        df = df.head(int(limit)).copy()

    fundamentals, tradable = {}, {}
    from src.execution.robinhood import RobinhoodBroker
    try:
        broker = RobinhoodBroker(cfg.secrets, dry_run=True, order_cfg=cfg.execution)
        broker.login()
        syms = df["ticker"].tolist()
        fundamentals = broker.fundamentals(syms)
        tradable = broker.tradability(syms)
        broker.close()
    except Exception as e:
        log.warning("universe: RH enrichment unavailable (%s) — staging seed only", e)
        res.notes = "RH enrichment skipped"

    df = merge_enrichment(df, fundamentals, tradable)
    df["in_russell1000"] = None
    df["updated_at"] = now_iso()
    df = df.reindex(columns=SEC_COLS)

    write_staging(p["staging"], "universe", "securities", df, shard=(k if n > 1 else None))
    res.staged("securities", len(df))
    res.status = "ok" if not df.empty else "empty"
    return res
