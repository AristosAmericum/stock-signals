"""Corruption-score engine: trade_returns + member_scores derived tables.

A SUSPICION HEURISTIC, not an accusation. Trading component: how far each
disclosed trade beat the benchmark (SPY) close-to-close over fixed horizons,
directed so that a sell ahead of a drop counts as skill, dollar-weighted by the
disclosure-range midpoint (disclosures give ranges, not executions — everything
here is an estimate). Donation component: percentile of log-scaled FEC
candidate-committee receipts. Industry-overlap between donors and traded
sectors is future work (needs Schedule A itemization).

Pure transforms (`trade_returns_frame`, `member_scores_frame`) are network-free
and DB-free; `rebuild` reads the store read-only, then clears + re-inserts both
tables (authoritative — an UPSERT would preserve stale rows for members whose
trades disappeared). Called from `merge.run()` after the contacts rollup, and
exposed as `python -m src.dataset.build --source scores`.

Knobs live in config.yaml under `dataset.corruption`; the table schema fixes
the horizons at 30/90 days, so a config with different horizon keys logs a
warning and falls back to the defaults (documented limitation).
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone

import numpy as np
import pandas as pd

log = logging.getLogger("agent.analytics.corruption")

HORIZONS = (30, 90)  # fixed by the trade_returns column set

DEFAULTS = {
    "horizons": {30: 0.5, 90: 0.5},  # horizon days -> blend weight
    "benchmark_ticker": "SPY",
    "entry_max_gap_days": 7,         # txn_date -> first price row tolerance
    "min_window_frac": 0.5,          # leg mature iff window >= frac * horizon
    "default_amount_mid": 8000.0,    # midpoint of the $1k-$15k disclosure band
    "shrink_k": 5,                   # low-activity shrink: raw * n/(n+k)
    "weights": {"trading": 0.7, "donation": 0.3},
}

RETURN_COLS = ["uid", "bioguide_id", "ticker", "txn_type", "txn_date",
               "entry_date", "weight",
               "exit_date_30", "ret_30", "spy_30", "excess_30", "mature_30",
               "exit_date_90", "ret_90", "spy_90", "excess_90", "mature_90",
               "computed_at"]

SCORE_COLS = ["bioguide_id", "trades_total", "trades_scored", "coverage",
              "excess_30", "excess_90", "trading_raw", "trading_score",
              "hit_rate", "total_receipts", "donation_score", "composite",
              "computed_at"]


def knobs_from_cfg(cfg=None) -> dict:
    """DEFAULTS overlaid with config.yaml `dataset.corruption` (if any)."""
    knobs = dict(DEFAULTS)
    raw = (getattr(cfg, "dataset", None) or {}).get("corruption", {}) if cfg else {}
    knobs.update(raw or {})
    if set(knobs["horizons"]) != set(HORIZONS):
        log.warning("corruption: config horizons %s != table columns %s — using defaults",
                    sorted(knobs["horizons"]), list(HORIZONS))
        knobs["horizons"] = dict(DEFAULTS["horizons"])
    return knobs


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _close_series(prices_df: pd.DataFrame) -> dict[str, pd.Series]:
    """ticker -> close Series indexed by Timestamp, sorted ascending."""
    df = prices_df[["ticker", "date", "close"]].copy()
    df["date"] = pd.to_datetime(df["date"])
    return {t: g.sort_values("date").set_index("date")["close"]
            for t, g in df.groupby("ticker")}


def _at_or_after(ser: pd.Series, d: pd.Timestamp):
    """(date, close) of the first row >= d, or (None, None)."""
    i = ser.index.searchsorted(d, side="left")
    if i >= len(ser):
        return None, None
    return ser.index[i], float(ser.iloc[i])


def _at_or_before(ser: pd.Series, d: pd.Timestamp):
    """(date, close) of the last row <= d, or (None, None)."""
    i = ser.index.searchsorted(d, side="right") - 1
    if i < 0:
        return None, None
    return ser.index[i], float(ser.iloc[i])


def trade_returns_frame(trades_df: pd.DataFrame, prices_df: pd.DataFrame,
                        knobs: dict | None = None) -> pd.DataFrame:
    """Per-trade horizon returns vs benchmark. One output row per input trade;
    trades with no usable entry price stay in the frame (NULL legs, mature=0)
    so per-member coverage is computable from this table alone."""
    k = {**DEFAULTS, **(knobs or {})}
    px = _close_series(prices_df)
    bench = px.get(k["benchmark_ticker"])
    if bench is None:
        log.warning("corruption: benchmark %s absent from prices — all legs unscoreable",
                    k["benchmark_ticker"])
    now = _now()

    rows = []
    for t in trades_df.to_dict("records"):
        lo, hi = t.get("amount_min"), t.get("amount_max")
        weight = ((lo + hi) / 2 if lo is not None and hi is not None
                  and not (pd.isna(lo) or pd.isna(hi)) else k["default_amount_mid"])
        row = {"uid": t.get("uid"), "bioguide_id": t.get("bioguide_id"),
               "ticker": t.get("ticker"), "txn_type": t.get("txn_type"),
               "txn_date": t.get("txn_date"), "entry_date": None, "weight": weight,
               "computed_at": now}
        for h in HORIZONS:
            row.update({f"exit_date_{h}": None, f"ret_{h}": None, f"spy_{h}": None,
                        f"excess_{h}": None, f"mature_{h}": 0})

        ser = px.get(t.get("ticker"))
        txn = pd.to_datetime(t.get("txn_date"), errors="coerce")
        if ser is None or pd.isna(txn):
            rows.append(row)
            continue
        entry_date, p0 = _at_or_after(ser, txn)
        if entry_date is None or (entry_date - txn).days > k["entry_max_gap_days"] or not p0:
            rows.append(row)
            continue
        row["entry_date"] = entry_date.strftime("%Y-%m-%d")
        d = -1.0 if str(t.get("txn_type")).lower() == "sell" else 1.0

        for h in HORIZONS:
            exit_date, p1 = _at_or_before(ser, entry_date + pd.Timedelta(days=h))
            if exit_date is None or exit_date < entry_date:
                continue
            ret = p1 / p0 - 1.0
            row[f"exit_date_{h}"] = exit_date.strftime("%Y-%m-%d")
            row[f"ret_{h}"] = ret
            if bench is not None:
                _, b0 = _at_or_after(bench, entry_date)
                _, b1 = _at_or_before(bench, exit_date)
                if b0 and b1 is not None:
                    spy = b1 / b0 - 1.0
                    row[f"spy_{h}"] = spy
                    row[f"excess_{h}"] = d * (ret - spy)
                    row[f"mature_{h}"] = int(
                        (exit_date - entry_date).days >= k["min_window_frac"] * h)
        rows.append(row)
    return pd.DataFrame(rows, columns=RETURN_COLS)


def member_scores_frame(trade_returns_df: pd.DataFrame,
                        fec_totals_df: pd.DataFrame | None = None,
                        knobs: dict | None = None) -> pd.DataFrame:
    """Aggregate trade_returns (+ FEC receipts) into per-member scores."""
    k = {**DEFAULTS, **(knobs or {})}
    blends = k["horizons"]
    now = _now()

    receipts = {}
    if fec_totals_df is not None and len(fec_totals_df):
        receipts = fec_totals_df.groupby("bioguide_id")["receipts"].sum().to_dict()

    rows = []
    for bio, g in trade_returns_df.groupby("bioguide_id"):
        row = {"bioguide_id": bio, "trades_total": len(g), "computed_at": now,
               "total_receipts": receipts.get(bio)}
        scored = g[(g[[f"mature_{h}" for h in HORIZONS]] == 1).any(axis=1)]
        row["trades_scored"] = len(scored)
        row["coverage"] = len(scored) / len(g) if len(g) else None

        means, hits, hit_n = {}, 0, 0
        for h in HORIZONS:
            legs = g[g[f"mature_{h}"] == 1]
            if len(legs):
                w = legs["weight"].astype(float)
                means[h] = float(np.average(legs[f"excess_{h}"].astype(float), weights=w))
                hits += int((legs[f"excess_{h}"] > 0).sum())
                hit_n += len(legs)
            row[f"excess_{h}"] = means.get(h)
        row["hit_rate"] = hits / hit_n if hit_n else None

        if means:  # blend available horizons, renormalized
            bw = {h: blends[h] for h in means}
            raw = sum(means[h] * bw[h] for h in means) / sum(bw.values())
            n = row["trades_scored"]
            row["trading_raw"] = raw * n / (n + k["shrink_k"])
        else:
            row["trading_raw"] = None
        rows.append(row)

    ms = pd.DataFrame(rows)
    if ms.empty:
        return pd.DataFrame(columns=SCORE_COLS)

    ms["trading_score"] = ms["trading_raw"].rank(pct=True) * 100
    logr = np.log10(1.0 + ms["total_receipts"].astype(float))
    ms["donation_score"] = logr.rank(pct=True) * 100  # NaN receipts stay NaN

    w = k["weights"]
    both = w["trading"] * ms["trading_score"] + w["donation"] * ms["donation_score"]
    denom = w["trading"] + w["donation"]
    ms["composite"] = np.where(ms["donation_score"].notna(), both / denom,
                               ms["trading_score"])
    ms.loc[ms["trading_score"].isna(), "composite"] = np.nan
    return ms[SCORE_COLS]


def rebuild(store, cfg=None) -> dict[str, int]:
    """Recompute both derived tables from what's in the store right now."""
    k = knobs_from_cfg(cfg)
    uri = f"file:{store.db_path}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        trades = pd.read_sql_query("SELECT * FROM trades", conn)
        tickers = set(trades["ticker"].dropna()) | {k["benchmark_ticker"]}
        marks = ",".join("?" for _ in tickers)
        prices = pd.read_sql_query(
            f"SELECT ticker, date, close FROM security_prices WHERE ticker IN ({marks})",
            conn, params=sorted(tickers))
        fec = pd.read_sql_query("SELECT bioguide_id, receipts FROM fec_totals", conn)

    tr = trade_returns_frame(trades, prices, k)
    ms = member_scores_frame(tr, fec, k)
    store.clear_table("trade_returns")
    store.clear_table("member_scores")
    n_tr = store.upsert_frame("trade_returns", tr)
    n_ms = store.upsert_frame("member_scores", ms)
    log.info("corruption: rebuilt trade_returns=%d member_scores=%d", n_tr, n_ms)
    return {"trade_returns": n_tr, "member_scores": n_ms}
