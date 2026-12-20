"""Shared plumbing for the reference-dataset loaders (src/dataset/*).

Every loader follows the same shape:

    fetch (daily parquet-cached)  ->  transform to a tidy frame  ->  write staging

and writes NOTHING to SQLite. The merge step (`merge.py`) is the only writer.
This module factors out the four things every loader needs so each stays short:

  - `cached_fetch`   : daily parquet cache around any fetch callable (same
                       once-per-weekday discipline as quiver.py).
  - `write_staging`  : drop a frame at staging/<source>/[shard_k/]<table>.parquet,
                       where the filename IS the target table (merge keys on it).
  - `Throttle`       : per-run pacing + a hard call ceiling so a per-ticker loop
                       can't blow a provider's rate limit.
  - shard helpers    : split a big universe (prices) across parallel instances by
                       a stable ticker hash, so two workers never fetch the same
                       symbol.

Staging layout (merge globs the whole tree and keys each file by its stem):

    data/staging/<source>/<table>.parquet
    data/staging/prices/shard_0/security_prices.parquet   # sharded loaders
"""
from __future__ import annotations

import fcntl
import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
import yaml

log = logging.getLogger("agent.dataset")

DEFAULT_UA = "stockMarket-agent/1.0 (user@example.com)"

# Columns every interaction-graph loader (cosponsors/bluesky/contacts) stages into
# `member_interactions`. uid is computed at merge from the natural key, so loaders
# never set it. Shared here so the three loaders can't drift apart.
INTERACTION_COLS = ["bioguide_id", "source", "kind", "counterparty_type",
                    "counterparty_id", "counterparty_name", "date", "ticker", "detail"]


def user_agent(cfg) -> str:
    return cfg.dataset.get("user_agent") or DEFAULT_UA


def get_yaml(url: str, ua: str = DEFAULT_UA, timeout: int = 45):
    """GET + parse a YAML document (congress-legislators feeds)."""
    r = requests.get(url, headers={"User-Agent": ua}, timeout=timeout)
    r.raise_for_status()
    return yaml.safe_load(r.content)


_SECRET_PARAM = re.compile(r"([?&](?:api_key|apikey|key|token|access_token)=)[^&]*", re.I)


def _redact(url: str) -> str:
    """Scrub secret query params so a logged URL never carries a key/token."""
    return _SECRET_PARAM.sub(r"\1<redacted>", str(url))


def get_json(url: str, ua: str = DEFAULT_UA, headers: dict | None = None,
             timeout: int = 45) -> tuple[int | None, object]:
    """GET a URL, return (status_code, parsed_json_or_None). Never raises on a
    bad body — mirrors quiver.py's tolerance so a gated/HTML response degrades.
    Prefer passing secrets via `headers` (e.g. X-Api-Key) over the query string;
    logged URLs are redacted regardless as a backstop."""
    h = {"User-Agent": ua}
    if headers:
        h.update(headers)
    try:
        r = requests.get(url, headers=h, timeout=timeout)
    except Exception as e:
        log.warning("GET failed %s: %s", _redact(url), e)
        return None, None
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, None


def post_json(url: str, payload: dict, ua: str = DEFAULT_UA, timeout: int = 45,
              headers: dict | None = None) -> tuple[int | None, object]:
    """POST a JSON body, return (status_code, parsed_json_or_None). Same
    tolerance as get_json (USAspending's search endpoints are POST-only)."""
    h = {"User-Agent": ua, "Content-Type": "application/json"}
    if headers:
        h.update(headers)
    try:
        r = requests.post(url, json=payload, headers=h, timeout=timeout)
    except Exception as e:
        log.warning("POST failed %s: %s", _redact(url), e)
        return None, None
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, None


@dataclass
class LoaderResult:
    """What a loader reports back to build.py (which logs ingest_log + prints).

    Loaders only WRITE staging parquet; they never touch SQLite. The orchestrator
    turns this into one ingest_log row, keeping merge.py the sole bulk DB writer.
    """
    source: str
    status: str = "ok"            # STATUS_* vocabulary
    http_status: int | None = None
    rows: int = 0                 # total staged rows across tables
    tables: dict = field(default_factory=dict)   # table -> rows staged
    notes: str = ""

    def staged(self, table: str, n: int) -> None:
        self.tables[table] = self.tables.get(table, 0) + int(n)
        self.rows += int(n)


# Junk values feeds put in a Ticker column when there isn't a real symbol.
_BAD_TICKERS = {"", "N/A", "NA", "NAN", "NONE", "NULL", "--", "-"}


def valid_ticker_mask(s: pd.Series) -> pd.Series:
    """Boolean mask of rows whose ticker is a plausible symbol (drops N/A, NaN,
    blanks, anything with a slash). Centralized so every loader filters the same
    way."""
    t = s.astype(str).str.upper().str.strip()
    return (~t.isin(_BAD_TICKERS)) & (t.str.len() > 0) & (~t.str.contains("/", na=False))


def today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# staging + caching
# --------------------------------------------------------------------------- #
def cached_fetch(cache_dir: str | Path, name: str, fetch_fn, use_cache: bool = True) -> pd.DataFrame:
    """Daily parquet cache around `fetch_fn()`.

    A cache hit (today's file) skips the network entirely. Only non-empty
    results are cached, so a throttle/gated empty doesn't poison the rest of the
    day — exactly the rule quiver.py uses. The returned frame carries .attrs
    ['status'] / ['cached'] for the loader to log.
    """
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{name}_{today_str()}.parquet"
    if use_cache and path.exists():
        df = pd.read_parquet(path)
        df.attrs["status"] = "ok"
        df.attrs["cached"] = True
        return df
    df = fetch_fn()
    if df is None:
        df = pd.DataFrame()
    if not df.empty:
        try:
            df.to_parquet(path, index=False)
        except Exception:
            pass  # caching is best-effort; never fail a pull on a cache write
    return df


def write_staging(staging_dir: str | Path, source: str, table: str,
                  df: pd.DataFrame, shard: int | None = None) -> Path | None:
    """Write `df` to staging/<source>/[shard_k/]<table>.parquet. None if empty.

    The filename is the destination table so merge.py needs no extra metadata.
    A frame with no columns is skipped (nothing to merge); a 0-row frame WITH
    columns is still written so the absence of data is observable.
    """
    if df is None or df.shape[1] == 0:
        return None
    sub = Path(staging_dir) / source
    if shard is not None:
        sub = sub / f"shard_{shard}"
    sub.mkdir(parents=True, exist_ok=True)
    path = sub / f"{table}.parquet"
    try:
        df.to_parquet(path, index=False)
    except Exception as e:
        log.warning("staging write failed for %s/%s: %s", source, table, e)
        return None
    return path


def iter_staging(staging_dir: str | Path):
    """Yield (table, path) for every staging parquet. Used by merge.py.

    `table` is the file stem, which write_staging set to the destination table.
    """
    root = Path(staging_dir)
    if not root.exists():
        return
    for path in sorted(root.rglob("*.parquet")):
        yield path.stem, path


# --------------------------------------------------------------------------- #
# build-vs-autopull mutual exclusion
# --------------------------------------------------------------------------- #
def acquire_lock(path: str | Path, *, exclusive: bool = True):
    """Non-blocking flock on `path`. Returns the open file handle (hold it for
    the process lifetime; the kernel releases on exit/crash) or None if
    contended. Autopull takes exclusive; manual builds take shared so parallel
    shard instances never block each other. Local-filesystem semantics only.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
    try:
        fcntl.flock(fh, mode | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


# --------------------------------------------------------------------------- #
# pacing / sharding
# --------------------------------------------------------------------------- #
class Throttle:
    """Sleep between calls + cap calls per run, to respect provider limits."""

    def __init__(self, sleep_seconds: float = 0.0, max_calls: int | None = None,
                 name: str = ""):
        self.sleep_seconds = float(sleep_seconds or 0.0)
        self.max_calls = max_calls
        self.name = name
        self.calls = 0

    def acquire(self) -> bool:
        """Call before each network request. False once the per-run cap is hit
        (the loader should stop and resume next run)."""
        if self.max_calls is not None and self.calls >= self.max_calls:
            log.info("throttle[%s]: hit max_calls=%s — stopping for this run",
                     self.name, self.max_calls)
            return False
        if self.calls and self.sleep_seconds:
            time.sleep(self.sleep_seconds)
        self.calls += 1
        return True


def throttle_from_cfg(cfg, key: str, name: str | None = None) -> Throttle:
    """Build a Throttle from config `dataset.rate_limits.<key>`.

    max_calls is the smaller of max_calls_per_run / daily_cap (we treat the run
    as the unit; resume-by-parquet-presence spreads the rest across days).
    """
    rl = (cfg.dataset.get("rate_limits", {}) or {}).get(key, {}) or {}
    caps = [c for c in (rl.get("max_calls_per_run"), rl.get("daily_cap")) if c]
    return Throttle(sleep_seconds=rl.get("sleep_seconds", 0.0),
                    max_calls=min(caps) if caps else None, name=name or key)


def parse_shard(spec: str | None) -> tuple[int, int]:
    """'k/N' -> (k, N); None/'' -> (0, 1) (no sharding)."""
    if not spec:
        return 0, 1
    k, _, n = str(spec).partition("/")
    k, n = int(k), int(n or 1)
    if not (0 <= k < n):
        raise ValueError(f"bad shard spec {spec!r}: need 0 <= k < N")
    return k, n


def in_shard(key: str, shard: int, nshards: int) -> bool:
    """Stable ticker-hash partition so parallel workers never overlap."""
    if nshards <= 1:
        return True
    h = int(hashlib.sha1(str(key).upper().strip().encode("utf-8")).hexdigest(), 16)
    return h % nshards == shard


# --------------------------------------------------------------------------- #
# path resolution
# --------------------------------------------------------------------------- #
def paths(cfg) -> dict[str, Path]:
    """Resolved dataset paths (staging, raw cache, reference db) from config."""
    d = cfg.dataset
    return {
        "staging": cfg.path(d.get("staging_dir", "data/staging")),
        "cache": cfg.path(d.get("raw_cache_dir", "data/cache")),
        "db": cfg.path(d.get("reference_db_path", "data/reference.sqlite")),
    }
