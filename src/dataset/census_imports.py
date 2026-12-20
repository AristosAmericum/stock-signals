"""Loader: US import flow by HS code -> `import_flow` (source=census).

Physical import flow leads US sell-through: rising customs value/quantity of a
finished good (or its key input) foreshadows inventory build and demand, while a
collapse foreshadows a soft quarter or a discrete supply disruption (port,
tariff, sourcing shock). Mechanism = volume_demand. HS-keyed, mapped to tickers
on read (this loader stays purely a data-gathering layer; no scorer here).

Source is the **US Census Bureau International Trade API** (timeseries/intltrade/
imports/hs). The endpoint returns one row per (commodity, country, month) with
GEN_VAL_MO (general imports, total customs value, USD) and GEN_QY1_MO (general
imports, first quantity). Census returns a JSON ARRAY-OF-ARRAYS whose first row
is the header — `tidy_census_json` turns that into our 6-column tidy frame.

Access: free; the `hs` timeseries endpoint requires a `CENSUS_API_KEY` (a missing
key degrades to "no signal", logged, never a crash). An optional key also raises
rate limits. The key is sent as a query param; `base.get_json` redacts `key=`
from any logged URL.

The pure transform (`tidy_census_json`) is split from the download so it
unit-tests on a synthetic Census JSON fixture with no network.
"""
from __future__ import annotations

import logging
import os
from datetime import date

import pandas as pd

from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    get_json,
    paths,
    throttle_from_cfg,
    user_agent,
)
from src.dataset.base import write_staging as _write_staging

log = logging.getLogger("agent.dataset.census_imports")

CENSUS_HS_URL = "https://api.census.gov/data/timeseries/intltrade/imports/hs"

# Final staged schema for the `import_flow` table (filename = target table).
IMPORT_FLOW_COLS = ["hs_code", "country", "date", "value_usd", "qty", "source"]

# Census variables we request (header order in the returned array-of-arrays). The
# API appends the query-param vars (COMM_LVL, I_COMMODITY, time) to the header too,
# but we read by NAME, not position, so extra/reordered columns don't matter.
GET_VARS = ["GEN_VAL_MO", "GEN_QY1_MO", "CTY_CODE", "CTY_NAME", "I_COMMODITY", "time"]

# Verified default HS codes per sector (seed; overridable via config). Census
# I_COMMODITY accepts a chapter (2-digit, e.g. "61") or a 6-digit subheading; the
# matching COMM_LVL must be supplied (HS2 / HS6).
DEFAULT_HS_CODES = ["3304", "61", "62", "9018", "4015", "2941"]


def _comm_lvl(hs_code: str) -> str:
    """Census COMM_LVL aggregation level inferred from the HS-code digit count.

    2 digits -> HS2 (chapter), 4 -> HS4, 6 -> HS6 (subheading), 10 -> HS10. An
    odd/other length falls back to the nearest sensible bucket. I_COMMODITY and
    COMM_LVL must agree or the API returns nothing for that code.
    """
    n = len(str(hs_code).strip())
    if n <= 2:
        return "HS2"
    if n <= 4:
        return "HS4"
    if n <= 6:
        return "HS6"
    return "HS10"


def _months_back(n: int) -> list[str]:
    """The last `n` complete months as 'YYYY-MM', most recent first. Census FT900
    publishes ~5 weeks after month-end, so the most recent month or two may be
    empty — that just yields no rows for them, never an error."""
    today = date.today()
    y, m = today.year, today.month
    out = []
    for _ in range(max(1, int(n))):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y:04d}-{m:02d}")
    return out


def _to_float(v) -> float | None:
    """Census numerics arrive as strings; blanks/sentinels (-, (D), N) -> None."""
    if v is None:
        return None
    s = str(v).strip()
    if s == "" or s in {"-", "N", "(D)", "(X)"}:
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def tidy_census_json(data, hs_code: str | None = None) -> pd.DataFrame:
    """Census array-of-arrays -> tidy `import_flow` rows.

    `data` is the raw decoded JSON: row 0 is the header (variable names), the rest
    are values. Columns are read BY NAME from the header, so the loader survives
    Census reordering/appending columns. Output columns EXACTLY:
        hs_code, country, date, value_usd, qty, source

    - date     := the 'time' column ('YYYY-MM') normalized to month-start
                  'YYYY-MM-01'.
    - country  := CTY_NAME if present, else CTY_CODE.
    - hs_code  := I_COMMODITY from the row if present, else the passed `hs_code`.
    - source   := 'census'.
    Defensive: a non-list body (e.g. an HTML error page parsed to None/dict) or a
    header-only array yields an empty, correctly-columned frame, never a crash.
    """
    if not isinstance(data, list) or len(data) < 2:
        return pd.DataFrame(columns=IMPORT_FLOW_COLS)
    header = [str(h) for h in data[0]]
    idx = {name: i for i, name in enumerate(header)}

    def cell(row, name):
        i = idx.get(name)
        return row[i] if (i is not None and i < len(row)) else None

    rows = []
    for row in data[1:]:
        if not isinstance(row, (list, tuple)):
            continue
        time_v = cell(row, "time")
        d = None
        if time_v:
            s = str(time_v).strip()
            d = f"{s}-01" if len(s) == 7 else s  # 'YYYY-MM' -> 'YYYY-MM-01'
        code = cell(row, "I_COMMODITY") or hs_code
        country = cell(row, "CTY_NAME") or cell(row, "CTY_CODE")
        rows.append({
            "hs_code": str(code).strip() if code is not None else None,
            "country": str(country).strip() if country is not None else None,
            "date": d,
            "value_usd": _to_float(cell(row, "GEN_VAL_MO")),
            "qty": _to_float(cell(row, "GEN_QY1_MO")),
            "source": "census",
        })
    df = pd.DataFrame(rows, columns=IMPORT_FLOW_COLS)
    if not df.empty:
        # Drop rows with no usable key (no hs_code or no date) and de-dup on the
        # natural key the table is PRIMARY KEY'd on.
        df = df[df["hs_code"].notna() & df["date"].notna()]
        df = df.drop_duplicates(subset=["hs_code", "country", "date"])
    return df.reset_index(drop=True)


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    """Pull recent US import flow for the configured HS codes -> staging parquet.

    Config (config.yaml): `supply_chain.census_imports.hs_codes` (list) and
    `.months` (lookback window, default 12). Rate limit under
    `dataset.rate_limits.census_imports`. A missing CENSUS_API_KEY degrades to a
    flagged 'gated' result with no rows.
    """
    p = paths(cfg)
    res = LoaderResult(source="census_imports")

    sc = (cfg.section("supply_chain").get("census_imports", {}) or {})
    hs_codes = [str(h).strip() for h in (sc.get("hs_codes") or DEFAULT_HS_CODES)]
    months = _months_back(int(sc.get("months", 12)))
    if limit:  # --limit caps how many HS codes to pull (smoke/dev)
        hs_codes = hs_codes[: int(limit)]

    api_key = os.environ.get("CENSUS_API_KEY", "").strip()
    if not api_key:
        # Census /hs timeseries requires a key; without one we can't query at all.
        empty = pd.DataFrame(columns=IMPORT_FLOW_COLS)
        _write_staging(p["staging"], "census_imports", "import_flow", empty)
        res.status, res.notes = "gated", "CENSUS_API_KEY not set; Census /hs needs a key"
        log.warning("census_imports: CENSUS_API_KEY not set -> no signal (gated)")
        return res

    ua = user_agent(cfg)
    th = throttle_from_cfg(cfg, "census_imports", name="census_imports")
    cache = p["cache"] / "dataset" / "census_imports"
    frames: list[pd.DataFrame] = []
    last_http: int | None = None

    for hs in hs_codes:
        lvl = _comm_lvl(hs)
        stop = False
        for mo in months:
            if not th.acquire():
                res.status = "partial"
                stop = True
                break

            def _fetch(hs=hs, mo=mo, lvl=lvl):
                params = (
                    f"get={','.join(GET_VARS)}&COMM_LVL={lvl}"
                    f"&I_COMMODITY={hs}&time={mo}&key={api_key}"
                )
                url = f"{CENSUS_HS_URL}?{params}"
                status, body = get_json(url, ua=ua, timeout=60)
                df = tidy_census_json(body, hs_code=hs)
                df.attrs["http_status"] = status
                return df

            df = cached_fetch(cache, f"{hs}_{mo}", _fetch)
            last_http = df.attrs.get("http_status", last_http) or last_http
            frames.append(df)
        if stop:
            break  # throttle ceiling hit -> stop the outer loop too

    out = (pd.concat(frames, ignore_index=True) if frames
           else pd.DataFrame(columns=IMPORT_FLOW_COLS))
    if not out.empty:
        out = out.drop_duplicates(subset=["hs_code", "country", "date"]).reset_index(drop=True)

    _write_staging(p["staging"], "census_imports", "import_flow", out)
    res.staged("import_flow", len(out))
    res.http_status = last_http
    if res.status == "ok":
        res.status = "ok" if not out.empty else "empty"
    res.notes = (f"Census intltrade imports: {len(hs_codes)} HS code(s) x "
                 f"{len(months)} month(s) -> {len(out)} (hs,country,month) rows")
    return res
