"""Quiver Quantitative data layer.

Wraps the `quiverquant` package, pulls each dataset we use, caches raw pulls to
parquet, and normalizes every dataset to a canonical tidy frame so the scoring
layer never has to know raw API column names.

----------------------------------------------------------------------------
BIG PICTURE (read this first if you're new to the file)
----------------------------------------------------------------------------
Quiver sells many different datasets (who in Congress bought what, which company
insiders are selling, government contract awards, Reddit/WSB mention counts...).
Each one comes back from the API with its OWN column names and shapes. If the
scoring code had to know all of those shapes, every API change would ripple
through the whole codebase.

So this module does ONE job: turn every messy, dataset-specific raw response
into the SAME tidy 3-column table. We call that the "canonical schema". After
this module, the rest of the app only ever sees those 3 columns.

    raw Quiver JSON  --(normalize_*)-->  canonical frame  -->  scoring layer

Canonical schema (all normalize_* functions return this):
    ticker : str (upper)        e.g. "AAPL"
    date   : datetime64         when the event happened
    value  : float              the magnitude/signal for that ticker on that date

What `value` MEANS depends on the dataset:
  - "flow" datasets (congress, insiders): value is SIGNED dollars
    (+ for buying / - for selling). Sign carries the bullish/bearish info.
  - gov / lobbying: value is positive $ notional (spending toward a company).
  - attention datasets (wsb, wikipedia, offexchange): value is the raw level
    (mention count / page views / short-volume ratio).

Raw column names from the Quiver API vary and occasionally change, so column
lookup is defensive (case-insensitive, candidate lists). If a required column is
missing the dataset normalizes to an empty canonical frame (that signal simply
contributes 0), and the smoke script surfaces the real columns to refine here.

The design rule throughout: a single dataset misbehaving (missing column,
throttled request, plan-gated endpoint) must NEVER crash the whole run. Worst
case, that one signal contributes nothing this cycle.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

# The quiverquant pip package exposes its main class at the top level, but its
# import shape has changed across versions. We try the known name and, if that
# fails for any reason, set it to None instead of crashing at import time. The
# QuiverClient constructor below checks for None and raises a clear error only
# when someone actually tries to use it.
try:  # the package exposes class `quiver` at top level
    from quiverquant import quiver as _Quiver
except Exception:  # pragma: no cover - import shape guard
    _Quiver = None

log = logging.getLogger("agent.quiver")

# The three columns every normalizer must produce. Defined once so the empty-
# frame and canonical-frame helpers below can't drift out of sync.
CANON = ["ticker", "date", "value"]


# --------------------------------------------------------------------------- #
# helpers
#
# Small, reusable building blocks the normalizers lean on. Keeping the fiddly
# "clean up messy real-world data" logic here means each normalizer stays short
# and readable.
# --------------------------------------------------------------------------- #
def _find_col(df: pd.DataFrame, *candidates: str) -> str | None:
    """Find a column by name, case-insensitively, trying several spellings.

    Why this exists: Quiver might call the ticker column "Ticker" today and
    "ticker" or "Symbol" tomorrow. Instead of hard-coding one name, callers pass
    a list of likely names (most-preferred first) and we return the ACTUAL
    column name present in this frame, or None if none of them match.

    Example: _find_col(df, "TransactionDate", "Date") returns whichever of
    those two columns exists.
    """
    # Build a lookup from lowercased name -> the real (original-case) name.
    lower = {c.lower(): c for c in df.columns}
    for cand in candidates:
        if cand.lower() in lower:
            return lower[cand.lower()]
    return None


def _to_num(s: pd.Series) -> pd.Series:
    """Coerce a possibly money-formatted column ('$1,234') to float.

    Quiver dollar amounts often arrive as strings like "$1,234" or "(500)"
    (parentheses sometimes denote negatives/ranges). Plain float() chokes on
    those, so we strip the decoration first. Anything still unparseable becomes
    NaN (errors="coerce") rather than raising.
    """
    # Already numeric? Just make sure it's a clean numeric dtype and return.
    if pd.api.types.is_numeric_dtype(s):
        return pd.to_numeric(s, errors="coerce")
    # Otherwise treat as text: drop $ and commas, drop parentheses, trim spaces,
    # then parse. e.g. "$1,234" -> "1234" -> 1234.0
    cleaned = (
        s.astype(str)
        .str.replace(r"[\$,]", "", regex=True)
        .str.replace(r"[()]", "", regex=True)
        .str.strip()
    )
    return pd.to_numeric(cleaned, errors="coerce")


def _empty() -> pd.DataFrame:
    """A valid-but-empty canonical frame.

    Returned whenever a dataset can't be normalized (missing columns, no data,
    an error). It has the right columns so downstream code can treat it like any
    other result — the scoring layer just sees zero rows for that signal.
    """
    return pd.DataFrame(columns=CANON)


def _canon(ticker, date, value) -> pd.DataFrame:
    """Assemble + clean the final canonical frame from three raw columns.

    This is the single choke-point every normalizer funnels through, so all the
    standard cleanup lives here exactly once:
      - drop rows with no ticker or no value (useless to us),
      - uppercase/trim tickers so "aapl" and " AAPL " both become "AAPL"
        (consistent keys = correct grouping later),
      - parse dates robustly to naive (tz-free) datetimes,
      - force value to numeric and drop rows where it failed to parse.
    """
    df = pd.DataFrame({"ticker": ticker, "date": date, "value": value})
    df = df.dropna(subset=["ticker", "value"])
    df["ticker"] = df["ticker"].astype(str).str.upper().str.strip()
    # Parse to UTC then strip the timezone, giving consistent naive datetimes.
    # (Mixing tz-aware and naive datetimes later causes pandas comparison errors,
    # so we standardize on naive here.)
    df["date"] = pd.to_datetime(df["date"], errors="coerce", utc=True).dt.tz_localize(None)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    # Reorder to canonical columns, reset the row index to 0..n-1, drop bad values.
    return df.dropna(subset=["value"])[CANON].reset_index(drop=True)


def _sign_from_transaction(s: pd.Series) -> pd.Series:
    """Turn a free-text transaction type into a sign: +1 buy, -1 sell, 0 unknown.

    Congress/insider feeds describe a trade in words ("Purchase", "Sale",
    "Acquired"...). For a SIGNED flow we need that as a number. We scan the text
    for buy-like vs sell-like keywords. Anything we don't recognize stays 0 so it
    contributes nothing rather than guessing wrong.
    """
    t = s.astype(str).str.lower()
    sign = pd.Series(0.0, index=s.index)
    sign[t.str.contains("purchase|buy|acquire", regex=True, na=False)] = 1.0
    sign[t.str.contains("sale|sell|dispos", regex=True, na=False)] = -1.0
    return sign


# --------------------------------------------------------------------------- #
# normalizers (raw Quiver frame -> canonical)
#
# One function per dataset. Each follows the same recipe:
#   1. bail out to _empty() if there's no data,
#   2. locate the columns it needs (defensively, via _find_col),
#   3. compute a `value` with the right meaning/sign for that dataset,
#   4. hand (ticker, date, value) to _canon() for final cleanup.
# If a required column is missing, it returns _empty() — the signal just doesn't
# vote this cycle instead of blowing up the run.
# --------------------------------------------------------------------------- #
def normalize_congress(df: pd.DataFrame) -> pd.DataFrame:
    """Congressional trades -> SIGNED dollar flow per ticker/date.

    value = (+1 buy / -1 sell) * dollar magnitude. Buying by members of Congress
    is treated as a (mildly) bullish signal; selling, bearish.
    """
    if df is None or df.empty:
        return _empty()
    # Find the columns we need under any of their known spellings.
    tkr = _find_col(df, "Ticker")
    dcol = _find_col(df, "TransactionDate", "Traded", "ReportDate", "Date", "Filed")
    txn = _find_col(df, "Transaction", "Type")
    amt = _find_col(df, "Amount", "Range", "Value")
    # Ticker, date, and transaction type are mandatory — without them there's no
    # usable signal, so give up gracefully.
    if not (tkr and dcol and txn):
        return _empty()
    # Amount is optional: if it's missing we still know direction, so use a
    # magnitude of 1.0 for every row (each trade counts equally).
    mag = _to_num(df[amt]).fillna(1.0) if amt else pd.Series(1.0, index=df.index)
    # Combine direction (sign) with size (magnitude). .abs() guards against a
    # feed that already encoded the sign in the amount — we want sign to come
    # solely from the transaction type.
    value = _sign_from_transaction(df[txn]) * mag.abs()
    return _canon(df[tkr], df[dcol], value)


def normalize_insiders(df: pd.DataFrame) -> pd.DataFrame:
    """Insider (SEC Form 4) trades -> SIGNED dollar flow per ticker/date.

    Dollar magnitude is taken directly if present, else reconstructed from
    shares * price, else falls back to share count. Direction comes from an
    acquired/disposed style code.
    """
    if df is None or df.empty:
        return _empty()
    tkr = _find_col(df, "Ticker")
    dcol = _find_col(df, "Date", "TransactionDate", "FilingDate", "filing_date")
    if not (tkr and dcol):
        return _empty()
    # Figure out the trade SIZE. We prefer an explicit dollar value; if that's
    # not in the feed, derive it from shares*price; if only shares exist, use
    # that as a rough magnitude. This "best available" ladder keeps the signal
    # working across feed variations.
    shares = _find_col(df, "Shares", "TransactionShares", "shares")
    price = _find_col(df, "PricePerShare", "Price", "price")
    val = _find_col(df, "Value", "TransactionValue", "value")
    if val:
        mag = _to_num(df[val]).abs()
    elif shares and price:
        mag = (_to_num(df[shares]).abs() * _to_num(df[price]).abs())
    elif shares:
        mag = _to_num(df[shares]).abs()
    else:
        return _empty()
    # Figure out the trade DIRECTION from a transaction/code column. SEC codes
    # start with letters: A=Acquired, P=Purchase, B=Buy -> bullish (+1);
    # D=Disposed, S=Sale -> bearish (-1); anything else -> 0 (no opinion).
    sidecol = _find_col(df, "AcquiredDisposedCode", "AcquiredDisposed", "Transaction",
                        "TransactionCode", "Code", "Type")
    if sidecol:
        raw = df[sidecol].astype(str).str.upper().str.strip()
        sign = raw.map(lambda x: 1.0 if x.startswith(("A", "P", "B"))
                       else (-1.0 if x.startswith(("D", "S")) else 0.0))
    else:
        # No direction column at all -> assume buys (+1). Insider BUYING is the
        # rarer, higher-signal event, so defaulting to + is the sensible bias.
        sign = pd.Series(1.0, index=df.index)
    return _canon(df[tkr], df[dcol], sign * mag.fillna(0.0))


def _normalize_positive_flow(df: pd.DataFrame) -> pd.DataFrame:
    """Shared shape for gov_contracts and lobbying: positive $ per ticker/date.

    These two datasets are structurally identical for our purposes — money
    flowing TOWARD a company, always positive (you can't un-spend a contract).
    So both normalizers just delegate here. value = dollar amount, never signed.
    """
    if df is None or df.empty:
        return _empty()
    tkr = _find_col(df, "Ticker")
    amt = _find_col(df, "Amount", "Value", "Dollars")
    if not (tkr and amt):
        return _empty()
    # Date handling is the only wrinkle: gov-contract data sometimes gives a
    # bare Year (or Year+Quarter) instead of a real date. If so, pin it to
    # Dec 31 of that year so it still slots into our time-based scoring. If
    # there's no date column at all, stamp it with today.
    dcol = _find_col(df, "Date", "Year", "ReportDate")
    if dcol:
        date = df[dcol]
        # gov contracts sometimes give Year (+optional Quarter) instead of a date
        if dcol.lower() == "year":
            date = pd.to_datetime(df[dcol].astype(str) + "-12-31", errors="coerce")
    else:
        date = pd.Series(datetime.now(timezone.utc).date().isoformat(), index=df.index)
    return _canon(df[tkr], date, _to_num(df[amt]).abs())


def normalize_gov(df: pd.DataFrame) -> pd.DataFrame:
    """Government contract awards -> positive $ flow (see _normalize_positive_flow)."""
    return _normalize_positive_flow(df)


def normalize_lobbying(df: pd.DataFrame) -> pd.DataFrame:
    """Corporate lobbying spend -> positive $ flow (see _normalize_positive_flow)."""
    return _normalize_positive_flow(df)


def normalize_wsb(df: pd.DataFrame) -> pd.DataFrame:
    """WallStreetBets mentions -> raw mention count per ticker/date.

    Not signed: a mention count is just a level of retail attention. The scoring
    layer later turns raw levels into momentum (rising attention = bullish).
    """
    if df is None or df.empty:
        return _empty()
    tkr = _find_col(df, "Ticker")
    dcol = _find_col(df, "Date", "Time")
    valc = _find_col(df, "Mentions", "Count", "count")
    if not (tkr and dcol and valc):
        return _empty()
    return _canon(df[tkr], df[dcol], _to_num(df[valc]))


def normalize_wikipedia(df: pd.DataFrame) -> pd.DataFrame:
    """Wikipedia page views -> raw view count per ticker/date (attention level)."""
    if df is None or df.empty:
        return _empty()
    tkr = _find_col(df, "Ticker")
    dcol = _find_col(df, "Date")
    valc = _find_col(df, "Views", "views", "PageViews")
    if not (tkr and dcol and valc):
        return _empty()
    return _canon(df[tkr], df[dcol], _to_num(df[valc]))


def normalize_offexchange(df: pd.DataFrame) -> pd.DataFrame:
    """Off-exchange short activity -> short ratio per ticker/date.

    value = off-exchange short ratio (higher = more short pressure). Note this
    is a level, not a direction — the scoring layer treats HIGH short pressure
    as CONTRARIAN (bearish), so it negates this signal there, not here.
    """
    if df is None or df.empty:
        return _empty()
    tkr = _find_col(df, "Ticker")
    dcol = _find_col(df, "Date")
    if not (tkr and dcol):
        return _empty()
    # The ratio can arrive two ways: as separate short/total volume columns (we
    # divide), or pre-computed (DPI / ShortRatio). Prefer computing from raw
    # volumes when available; fall back to the pre-computed field.
    short = _find_col(df, "OTC_Short", "ShortVolume", "Short")
    total = _find_col(df, "OTC_Total", "TotalVolume", "Total", "Volume")
    dpi = _find_col(df, "DPI", "ShortRatio", "Ratio")
    if short and total:
        # Replace 0 totals with NA first so we never divide by zero (that row
        # becomes NaN and gets dropped in _canon instead of producing inf).
        tot = _to_num(df[total]).replace(0, pd.NA)
        ratio = _to_num(df[short]) / tot
    elif dpi:
        ratio = _to_num(df[dpi])
    else:
        return _empty()
    return _canon(df[tkr], df[dcol], ratio)


# dataset registry: name -> (live endpoint URL, normalizer).
#
# This is the single place that ties everything together: each dataset's short
# name maps to where to fetch it and how to normalize it. To add a new signal
# you write a normalize_* above and add one line here (plus a Scorer elsewhere).
# URL is None for datasets needing a custom request builder (wsb).
_BASE = "https://api.quiverquant.com/beta/live"
_BULK = "https://api.quiverquant.com/beta/bulk"
_HIST = "https://api.quiverquant.com/beta/historical"

# Extra endpoints used by the reference-dataset loaders (src/dataset/). These are
# NOT in DATASETS because they aren't part of the scoring pipeline's canonical
# pull; the loaders hit them directly via QuiverClient.fetch_records(). Several
# (bulk/*, congress/politicians) may be plan-gated — the loaders tag+degrade.
POLITICIANS_URL = f"{_BASE}/congress/politicians"
CORPORATE_DONORS_URL = f"{_BULK}/corporatedonors"
TRUMP_TRADES_URL = f"{_BULK}/trumpstocktrades"


def hist_url(kind: str, ticker: str) -> str:
    """Per-ticker historical endpoint, e.g. hist_url('lobbying','AAPL')."""
    return f"{_HIST}/{kind}/{str(ticker).upper().strip()}"


DATASETS = {
    "congress": (f"{_BASE}/congresstrading", normalize_congress),
    "insiders": (f"{_BASE}/insiders", normalize_insiders),
    "gov": (f"{_BASE}/govcontractsall", normalize_gov),
    "lobbying": (f"{_BASE}/lobbying", normalize_lobbying),
    "wsb": (None, normalize_wsb),  # None: built by _pull_wsb_raw, not a plain GET
    "wikipedia": (f"{_BASE}/wikipedia", normalize_wikipedia),
    "offexchange": (f"{_BASE}/offexchange", normalize_offexchange),
}


# Status vocabulary used across the app to describe a dataset pull. Stored on
# each frame's .attrs["status"]. Only "ok" means "this signal can contribute";
# every other value means no usable data, and the reason is in the name.
STATUS_OK = "ok"                  # 200 with rows
STATUS_EMPTY = "empty"            # 200 but genuinely no rows in the window
STATUS_GATED = "gated"            # 401/403 — subscription/plan does not include it
STATUS_MISSING = "missing"        # 404 — endpoint moved/removed
STATUS_UNAVAILABLE = "unavailable"  # throttled / server error / non-JSON
STATUS_ERROR = "error"            # an exception was raised pulling/normalizing


def _classify(http_status: int | None, is_empty: bool) -> str:
    """Map an HTTP status + emptiness to one of the STATUS_* values.

    This is the heart of the "don't silently drop a signal" fix: a 403 (you
    aren't subscribed) and a 200-with-no-rows (real, just quiet) both produce an
    empty frame, but they mean very different things and we must be able to tell
    them apart downstream.
    """
    if not is_empty:
        return STATUS_OK
    if http_status in (401, 403):
        return STATUS_GATED
    if http_status == 404:
        return STATUS_MISSING
    if http_status == 200:
        return STATUS_EMPTY
    # None (non-JSON), 429, or 5xx all land here.
    return STATUS_UNAVAILABLE


class QuiverClient:
    """Fetches Quiver datasets, caches raw pulls to disk, returns canonical frames.

    Lifecycle of one dataset:
        pull(name) -> pull_raw(name) [HTTP or cache] -> normalize_*() -> canonical

    Caching: each raw pull is saved to a parquet file tagged with today's date.
    A second pull of the same dataset on the same day reads the file instead of
    hitting the API again. Parquet is a fast, compact columnar file format —
    think "a DataFrame saved to disk". This matters because Quiver data refreshes
    roughly once per weekday and the API is rate-limited, so we don't want to
    re-download the same table repeatedly within a day.
    """

    def __init__(self, token: str, cache_dir: str | Path = "data/cache",
                 lookback_days: int = 180):
        # Fail fast with clear messages if prerequisites are missing, rather than
        # producing confusing errors deep inside a request later.
        if not token:
            raise RuntimeError("QUIVER_TOKEN is empty.")
        if _Quiver is None:
            raise RuntimeError("quiverquant package not importable.")
        # We keep a quiverquant instance mainly for its authenticated headers
        # (self.q.headers carries the API token) — we issue the actual HTTP GETs
        # ourselves (see _get_json for why).
        self.q = _Quiver(token)
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        # Bound live-endpoint pulls to this window so we don't drag the full
        # table over the wire every run. 0/None disables date filtering.
        self.lookback_days = lookback_days

    def _cache_path(self, name: str) -> Path:
        """Where today's raw pull for `name` lives, e.g. .../congress_2026-06-18.parquet.

        The date in the filename is what makes the cache expire daily: tomorrow's
        run computes a different path, finds no file, and re-fetches.
        """
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return self.cache_dir / f"{name}_{day}.parquet"

    def _dated(self, url: str) -> str:
        """Append date_from/date_to bounding the configured lookback window.

        Mirrors the wsb request's YYYYMMDD params. Not every live endpoint
        honors these; pull_raw falls back to the undated URL if a dated pull
        comes back empty, so this can only shrink payloads, never lose data.
        """
        # lookback_days of 0/None means "don't filter" — return the URL untouched.
        if not self.lookback_days:
            return url
        today = date.today()
        start = today - timedelta(days=int(self.lookback_days))
        # Append params with the right separator: "?" if the URL has none yet,
        # otherwise "&" to add to existing query params.
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}date_from={start:%Y%m%d}&date_to={today:%Y%m%d}"

    # We fetch the live endpoints directly off the authenticated session rather
    # than via the quiverquant package, whose parser does pd.DataFrame(json) and
    # crashes when the API returns a throttle/error object or a plan-gated page.
    def _get_json(self, url: str, _retry: bool = True) -> tuple[int | None, object]:
        """GET a URL and return (http_status, parsed_json_or_None).

        Robustness is the whole point here. The API can return:
          - 200 with JSON data (the happy path),
          - 401/403 ("Upgrade your subscription plan...") -> JSON, but a gating
            message, not data,
          - 404 (endpoint moved/removed) -> HTML,
          - 429 (rate-limited) or 5xx (server error) -> one short retry, then give up,
          - an HTML "upgrade your plan" page or empty body.
        We now return the STATUS CODE alongside the payload so callers can tell
        *why* there's no data — "you don't have access" (403) is very different
        from "there genuinely were no rows" (200, empty). That distinction is
        what lets the agent warn loudly instead of silently dropping a signal.
        Payload is None whenever the body wasn't usable JSON.
        """
        r = requests.get(url, headers=self.q.headers, timeout=30)
        # Make throttling visible (it used to be indistinguishable from no data)
        # and give a 429/5xx one short backoff retry before giving up.
        if r.status_code == 429 or r.status_code >= 500:
            log.warning("Quiver HTTP %s (throttle/server) for %s", r.status_code, url)
            if _retry:
                time.sleep(2)  # brief pause, then a single retry
                return self._get_json(url, _retry=False)
            return r.status_code, None
        if r.status_code != 200:
            log.warning("Quiver HTTP %s for %s", r.status_code, url)
        # Even a 200 might be an HTML upgrade page rather than JSON. Try to parse;
        # if it isn't valid JSON, hand back None (caller treats it as no data) but
        # keep the status code so the reason is still visible.
        try:
            return r.status_code, json.loads(r.content)
        except (json.JSONDecodeError, ValueError):
            return r.status_code, None  # upgrade page / HTML / empty -> no JSON

    def _fetch_records(self, url: str) -> pd.DataFrame:
        """Defensively turn a live endpoint response into a records frame.

        Handles: a JSON list of records (normal); a columnar dict {col:[..]};
        a keyed dict of record-dicts. A scalar-valued dict (e.g. a throttle
        message {"detail": "..."}) or non-JSON -> empty frame, never a crash.

        Why so many shapes? Different Quiver endpoints (and error responses) use
        different JSON layouts. We sniff the structure and convert each to a
        DataFrame the right way; anything we don't recognize becomes empty.

        The returned frame carries the HTTP status in df.attrs["http_status"] so
        pull_raw can later classify *why* a frame is empty (gated vs throttled vs
        truly no rows). pandas .attrs is a per-frame metadata dict that rides
        along with the DataFrame without affecting its data.
        """
        status, j = self._get_json(url)
        # Build the frame from whichever JSON shape we got (default: empty).
        if isinstance(j, list):
            # Shape 1: a plain list of row dicts -> the normal, easy case.
            df = pd.DataFrame(j)
        elif isinstance(j, dict):
            vals = list(j.values())
            if vals and all(isinstance(v, list) for v in vals):
                # Shape 2: columnar dict like {"Ticker": [...], "Amount": [...]} —
                # every value is a list, so it maps straight to columns.
                df = pd.DataFrame(j)
            elif vals and isinstance(vals[0], dict):
                # Shape 3: dict keyed by something, each value a record dict —
                # build rows from the values (ignore the outer keys).
                df = pd.DataFrame.from_dict(j, orient="index").reset_index(drop=True)
            else:
                # Shape 4: a scalar dict like {"detail": "Upgrade your..."} —
                # that's a gating/error message, not data. Empty frame.
                df = pd.DataFrame()  # scalar dict = error/throttle/gated/empty
        else:
            df = pd.DataFrame()
        df.attrs["http_status"] = status
        return df

    def _pull_wsb_raw(self, lookback_days: int = 35) -> pd.DataFrame:
        """Special-case fetcher for WallStreetBets (its URL/response differ).

        WSB needs its own request (count_all + date params) and can come back in
        several shapes — a time series of records, a {ticker: {...}} map, or a
        flat {ticker: count} snapshot. We normalize all of them to a frame with
        at least Ticker + Date columns so the standard normalize_wsb can run.
        This is why wsb's URL is None in DATASETS: it can't use the generic path.
        """
        today = date.today()
        start = today - timedelta(days=lookback_days)
        url = (f"{_BASE}/wallstreetbets"
               f"?count_all=true&date_from={start:%Y%m%d}&date_to={today:%Y%m%d}")
        status, j = self._get_json(url)
        df = pd.DataFrame()  # default empty; filled in if we recognize the shape
        if isinstance(j, list):
            df = pd.DataFrame(j)
        elif isinstance(j, dict):
            vals = list(j.values())
            if vals and isinstance(vals[0], dict):
                # {ticker: {record...}} -> rows, lifting the ticker key into a column
                df = pd.DataFrame.from_dict(j, orient="index").reset_index()
                df = df.rename(columns={"index": "Ticker"})
            elif vals and not isinstance(vals[0], dict):  # {ticker: count} snapshot
                df = pd.DataFrame({"Ticker": list(j.keys()), "Mentions": vals})
        # Make sure there's a usable Date column for the time-based scoring later.
        if not df.empty:
            # Some responses carry a millisecond "Time" instead of a "Date".
            if "Time" in df.columns and "Date" not in df.columns:
                df["Date"] = pd.to_datetime(df["Time"], unit="ms", errors="coerce")
            # A flat snapshot has no date at all -> stamp every row with today.
            if "Date" not in df.columns:
                df["Date"] = pd.Timestamp(today)
        # Carry the status so pull_raw can classify gated vs empty, same as the
        # generic _fetch_records path.
        df.attrs["http_status"] = status
        return df

    def pull_raw(self, name: str, use_cache: bool = True) -> pd.DataFrame:
        """Pull one dataset's RAW frame, caching per-day to parquet.

        "Raw" = the API's columns as-is, before normalization. Order of events:
          1. if a cached file for today exists, read and return it (no HTTP),
          2. otherwise fetch (wsb has its own path; others use the generic one),
          3. if a date-filtered fetch came back empty, retry without the dates
             (some endpoints ignore date params),
          4. cache the result ONLY if it has data (see the note below),
          5. return it.
        """
        url, _ = DATASETS[name]
        path = self._cache_path(name)
        # Step 1: serve from cache if we already pulled this dataset today. We
        # only ever cache real data (Step 4), so a cache hit is always "ok".
        if use_cache and path.exists():
            df = pd.read_parquet(path)
            df.attrs["http_status"] = 200
            df.attrs["status"] = STATUS_OK
            return df
        # Step 2: fetch fresh.
        if name == "wsb":
            df = self._pull_wsb_raw()
        else:
            dated = self._dated(url)
            df = self._fetch_records(dated)
            # Step 3: a dated pull that came back empty might just mean the
            # endpoint ignores date filtering -> try the full, undated URL once.
            if (df is None or df.empty) and dated != url:
                # endpoint may not support date filtering -> retry full pull
                df = self._fetch_records(url)
        if df is None:
            df = pd.DataFrame()
        # Tag WHY this frame is what it is, so callers can distinguish "no access"
        # (gated) from "genuinely no rows" (empty) instead of silently treating
        # both as a zero signal. _fetch_records / _pull_wsb_raw left the HTTP
        # status on .attrs; classify it together with emptiness.
        df.attrs["status"] = _classify(df.attrs.get("http_status"), df.empty)
        # Step 4: Only cache real data. An empty frame here usually means a
        # throttle / error / upgrade page; caching it would poison the per-day
        # cache and serve "no data" for every later run today. Leaving it
        # uncached lets the next run retry (cadence is ~1/weekday, so retries
        # are cheap).
        if not df.empty:
            try:
                df.to_parquet(path, index=False)
            except Exception:
                pass  # caching is best-effort; never fail a pull on a cache write
        return df

    def pull(self, name: str, use_cache: bool = True) -> pd.DataFrame:
        """Pull one dataset and return it in canonical schema.

        The public, normal-use entry point for a single dataset: get the raw
        frame (cached or fetched), then run it through that dataset's normalizer.
        """
        _, normalizer = DATASETS[name]
        raw = self.pull_raw(name, use_cache=use_cache)
        out = normalizer(raw)
        # The normalizer builds a brand-new frame, so attrs don't carry over
        # automatically — copy the status forward so callers (and pull_all) keep
        # the gated/empty/ok information on the canonical frame they receive.
        out.attrs["http_status"] = raw.attrs.get("http_status")
        out.attrs["status"] = raw.attrs.get("status", STATUS_OK)
        return out

    def fetch_records(self, url: str) -> pd.DataFrame:
        """Fetch an ARBITRARY Quiver endpoint as a raw records frame + status.

        The public door the reference-dataset loaders use for endpoints outside
        DATASETS (politicians, bulk/*, historical/{kind}/{ticker}). Returns the
        raw API columns (loaders normalize) with the same gated/empty/ok status
        tagged on .attrs as pull_raw, so a plan-gated bulk endpoint degrades
        loudly instead of looking like genuinely-empty data. No parquet caching
        here — the loader base owns that (its cache key isn't the dataset name).
        """
        df = self._fetch_records(url)
        df.attrs["status"] = _classify(df.attrs.get("http_status"), df.empty)
        return df

    def pull_all(self, names: list[str] | None = None, use_cache: bool = True) -> dict[str, pd.DataFrame]:
        """Pull several datasets, returning {name: canonical frame}.

        Crucially fault-tolerant: each dataset is pulled in its own try/except so
        ONE failing dataset can't sink the whole run. A failed dataset comes back
        as an empty frame with the error stashed in df.attrs["error"] (the
        orchestrator logs that), and the other datasets still come through.
        """
        names = names or list(DATASETS)  # default to every known dataset
        out: dict[str, pd.DataFrame] = {}
        for n in names:
            try:
                out[n] = self.pull(n, use_cache=use_cache)
            except Exception as e:  # one dataset failing must not sink the run
                out[n] = _empty()
                # Attach the error to the frame so callers can see WHY it's empty
                # without it being fatal. .attrs is pandas' per-frame metadata bag.
                out[n].attrs["error"] = str(e)
                out[n].attrs["status"] = STATUS_ERROR
        return out
