"""Loader: FRED input-cost commodity/PPI series -> `commodity_series`.

Mechanism = **cost_margin**: rising input prices (a buyer's PPI/commodity cost)
compress that buyer's gross margin, so a rising series is BEARISH the pure-play
tickers that consume it. This loader only *gathers the time series*; the sign +
ticker mapping lives in config (`supply_chain.fred_series.series`) for a later
scorer to consume. Here we just stage the raw observations.

Source is the **FRED API** (St. Louis Fed):

    https://api.stlouisfed.org/fred/series/observations
        ?series_id=<ID>&api_key=<KEY>&file_type=json

Access is a free key (`FRED_API_KEY` in .env). A missing key degrades to status
`missing` with a note — never a crash — exactly like the other external-source
loaders (the network-free transform is what the unit test gates on).

The pure transform (`observations_to_rows`) is split from the HTTP fetch so it
unit-tests on a synthetic FRED-JSON fixture with no network. FRED returns one
observation per period with a string `value` (a missing value is the literal
`"."`); we coerce to float and drop the holes.

Staged frame (`commodity_series`) has EXACTLY: series_id, source, date, value,
unit — one row per (series_id, date). `source` is always `'fred'`.
"""
from __future__ import annotations

import logging
import os

import pandas as pd
from dotenv import load_dotenv

from src.config import ROOT
from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    get_json,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.fred_series")

OBS_URL = ("https://api.stlouisfed.org/fred/series/observations"
           "?series_id={series_id}&api_key={api_key}&file_type=json")

# The target table's column contract. The merge step keys the staged file by its
# stem (the table name); these columns map straight onto the table DDL.
COMMODITY_COLS = ["series_id", "source", "date", "value", "unit"]

SOURCE = "fred"


def _fred_api_key() -> str:
    """FRED_API_KEY from env (.env loaded the same way Secrets.from_env does).

    Kept out of the Secrets dataclass so this loader is self-contained; an empty
    string just gates the pull (status=missing), it never raises.
    """
    load_dotenv(ROOT / ".env")
    return os.environ.get("FRED_API_KEY", "")


def observations_to_rows(payload: object, series_id: str, unit: str) -> pd.DataFrame:
    """A FRED `/series/observations` JSON body -> tidy `commodity_series` rows.

    Pure + network-free (the unit test's gate). Defensive: a non-dict body, a
    missing `observations` array, a missing date, or a non-numeric value (FRED
    writes `"."` for a hole) is skipped, never fatal. One row per dated
    observation, stamped with the caller-supplied series_id + unit.
    """
    obs = payload.get("observations") if isinstance(payload, dict) else None
    rows: list[dict] = []
    for o in obs or []:
        if not isinstance(o, dict):
            continue
        date = o.get("date")
        raw = o.get("value")
        if not date or raw is None:
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue  # FRED uses "." for a missing observation
        rows.append({
            "series_id": series_id, "source": SOURCE, "date": str(date),
            "value": value, "unit": unit,
        })
    df = pd.DataFrame(rows, columns=COMMODITY_COLS)
    if not df.empty:
        df = df.drop_duplicates(subset=["series_id", "date"], keep="last")
    return df


def _series_config(cfg) -> dict:
    """{series_id -> {unit, tickers, sign, ...}} from supply_chain.fred_series.

    Read defensively from the raw config so a missing block degrades to empty
    (the loader then reports `empty`) rather than KeyError-ing.
    """
    block = (cfg.raw.get("supply_chain", {}) or {}).get("fred_series", {}) or {}
    return block.get("series", {}) or {}


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source="fred_series")
    ua = user_agent(cfg)

    series = _series_config(cfg)
    ids = list(series.keys())
    if limit:  # --limit caps how many series to pull (smoke/dev)
        ids = ids[: int(limit)]
    if not ids:
        res.status, res.notes = "empty", "no series configured (supply_chain.fred_series.series)"
        write_staging(p["staging"], "fred_series", "commodity_series",
                      pd.DataFrame(columns=COMMODITY_COLS))
        return res

    api_key = _fred_api_key()
    if not api_key:
        # No key -> gather nothing, but stage an empty (schema-carrying) frame so
        # the absence is observable. Degrade, never crash.
        write_staging(p["staging"], "fred_series", "commodity_series",
                      pd.DataFrame(columns=COMMODITY_COLS))
        res.status = "missing"
        res.notes = "FRED_API_KEY not set in .env -> no observations pulled"
        return res

    th = throttle_from_cfg(cfg, "fred", name="fred")
    cache = p["cache"] / "dataset" / "fred"
    frames: list[pd.DataFrame] = []
    pulled = 0
    for sid in ids:
        meta = series.get(sid) or {}
        unit = str(meta.get("unit") or "")
        if not th.acquire():
            res.status = "partial"
            break

        def _fetch(sid=sid, unit=unit):
            url = OBS_URL.format(series_id=sid, api_key=api_key)
            status, j = get_json(url, ua)
            if status != 200 or j is None:
                log.warning("fred_series: %s -> HTTP %s (no data)", sid, status)
                return pd.DataFrame(columns=COMMODITY_COLS)
            return observations_to_rows(j, sid, unit)

        df = cached_fetch(cache, sid, _fetch)
        if not df.empty:
            pulled += 1
        frames.append(df)

    out = (pd.concat(frames, ignore_index=True) if frames
           else pd.DataFrame(columns=COMMODITY_COLS))
    if not out.empty:
        out = out[COMMODITY_COLS].drop_duplicates(subset=["series_id", "date"], keep="last")

    write_staging(p["staging"], "fred_series", "commodity_series", out)
    res.staged("commodity_series", len(out))
    if res.status == "ok":
        res.status = "ok" if not out.empty else "empty"
    res.notes = (f"FRED observations for {pulled}/{len(ids)} series "
                 f"(cost_margin input-price series; sign+tickers in config)")
    return res
