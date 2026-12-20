"""Loader: daily OHLCV price history -> `security_prices`.

This is the one genuinely large loop (RH historicals over a ~10k universe), so it
is built to spread out safely:

  - BATCHED: the agent MCP get_equity_historicals takes up to 10 symbols/call, so
    we fetch BATCH symbols per throttled call — ~10x fewer calls for the universe.
  - RESUMABLE: each symbol's bars are cached to its own parquet keyed by today's
    date. A re-run loads cached symbols for free and only fetches new ones, so an
    interrupted run (or the per-run call cap) just resumes next time.
  - SHARDABLE: `--shard k/N` partitions the universe by ticker hash so several
    workers cover disjoint symbols without overlap.
  - PACED + CAPPED: a Throttle sleeps between calls and stops at the configured
    per-run ceiling (now counted in batches, not symbols).

The staged frame for a shard is the union of all cached symbol frames in that
shard, written to staging/prices/shard_k/security_prices.parquet.
"""
from __future__ import annotations

import logging

import pandas as pd

from src.data.quiver import _find_col
from src.dataset.base import (
    LoaderResult,
    in_shard,
    parse_shard,
    paths,
    throttle_from_cfg,
    today_str,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.prices")

PRICE_COLS = ["ticker", "date", "open", "high", "low", "close", "volume"]

# Agent MCP get_equity_historicals accepts up to 10 symbols per call, so we
# fetch in batches of BATCH to cut the full-universe call count ~10x. Each batch
# is one throttled call; per-symbol parquet caching keeps runs resumable.
BATCH = 10


def prices_frame(ticker: str, bars: list) -> pd.DataFrame:
    """Raw RH historicals bars -> tidy security_prices rows (defensive fields)."""
    if not bars:
        return pd.DataFrame(columns=PRICE_COLS)
    raw = pd.DataFrame(bars)
    if raw.empty:
        return pd.DataFrame(columns=PRICE_COLS)
    dcol = _find_col(raw, "begins_at", "date", "Date", "timestamp")
    if not dcol:
        return pd.DataFrame(columns=PRICE_COLS)
    o = _find_col(raw, "open_price", "open", "Open")
    h = _find_col(raw, "high_price", "high", "High")
    lo = _find_col(raw, "low_price", "low", "Low")
    c = _find_col(raw, "close_price", "close", "Close", "adjusted_close")
    v = _find_col(raw, "volume", "Volume")
    dates = pd.to_datetime(raw[dcol], errors="coerce", utc=True).dt.tz_localize(None)
    out = pd.DataFrame({
        "ticker": str(ticker).upper().strip(),
        "date": dates.dt.strftime("%Y-%m-%d"),
        "open": pd.to_numeric(raw[o], errors="coerce") if o else None,
        "high": pd.to_numeric(raw[h], errors="coerce") if h else None,
        "low": pd.to_numeric(raw[lo], errors="coerce") if lo else None,
        "close": pd.to_numeric(raw[c], errors="coerce") if c else None,
        "volume": pd.to_numeric(raw[v], errors="coerce") if v else None,
    })
    return out[out["date"].notna()][PRICE_COLS]


def _universe_tickers(cfg, ua: str) -> list[str]:
    """Universe symbols for price history — reuse universe.py's SEC seed, plus
    configured extras (e.g. sector ETFs, `dataset.prices.extra_tickers`) that are
    ALWAYS included, even when the SEC seed fetch itself fails — the extras are
    load-bearing for other studies (T4 insider study benchmarks) and must not
    degrade along with the (much larger, flakier) full-universe pull."""
    import json

    import requests

    from src.dataset.universe import SEC_TICKERS_URL, seed_frame
    tickers: list[str] = []
    try:
        r = requests.get(SEC_TICKERS_URL, headers={"User-Agent": ua}, timeout=45)
        r.raise_for_status()
        tickers = seed_frame(json.loads(r.content))["ticker"].tolist()
    except Exception as e:
        log.warning("prices: universe seed fetch failed: %s", e)

    ds = cfg.section("dataset") if hasattr(cfg, "section") else {}
    extras = [str(t).upper() for t in (ds.get("prices", {}) or {}).get("extra_tickers", [])]
    return sorted(set(tickers) | set(extras))


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    ua = user_agent(cfg)
    span = cfg.dataset.get("price_history_span", "5year")
    res = LoaderResult(source="prices")
    k, n = parse_shard(shard)

    targets = [t for t in _universe_tickers(cfg, ua) if in_shard(t, k, n)]
    if limit:
        targets = targets[:int(limit)]

    pcache = p["cache"] / "dataset" / "prices"
    pcache.mkdir(parents=True, exist_ok=True)
    th = throttle_from_cfg(cfg, "rh_historicals", name="rh_historicals")

    broker = None
    from src.execution.robinhood import RobinhoodBroker
    frames: list[pd.DataFrame] = []
    fetched = 0

    # Resume: load symbols already pulled today (free); batch-fetch the rest.
    to_fetch: list[str] = []
    for ticker in targets:
        # span in the key: a same-day short-span autopull cache must never be
        # mistaken for (or poison) the monthly full-history backfill
        cache_path = pcache / f"{ticker}_{span}_{today_str()}.parquet"
        if cache_path.exists():
            try:
                frames.append(pd.read_parquet(cache_path))
            except Exception:
                pass
        else:
            to_fetch.append(ticker)

    for i in range(0, len(to_fetch), BATCH):
        if not th.acquire():  # per-run cap hit (1 call = up to BATCH symbols)
            res.status = "partial"
            break
        if broker is None:
            try:
                broker = RobinhoodBroker(cfg.secrets, dry_run=True, order_cfg=cfg.execution)
                broker.login()
            except Exception as e:
                log.warning("prices: RH unavailable: %s", e)
                res.status, res.notes = "error", str(e)
                break
        chunk = to_fetch[i:i + BATCH]
        bars_by_sym = broker.historicals_batch(chunk, span=span)
        for ticker in chunk:
            df = prices_frame(ticker, bars_by_sym.get(ticker.upper(), []))
            fetched += 1
            if not df.empty:
                cache_path = pcache / f"{ticker}_{span}_{today_str()}.parquet"
                try:
                    df.to_parquet(cache_path, index=False)
                except Exception:
                    pass
                frames.append(df)
    if broker is not None:
        broker.close()

    allf = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=PRICE_COLS)
    write_staging(p["staging"], "prices", "security_prices", allf, shard=(k if n > 1 else None))
    res.staged("security_prices", len(allf))
    res.notes = f"{res.notes + '; ' if res.notes else ''}fetched={fetched}, cached={len(targets) - fetched}"
    if res.status == "ok":
        res.status = "ok" if not allf.empty else "empty"
    return res
