"""Company name -> stock ticker resolver, backed by SEC EDGAR.

----------------------------------------------------------------------------
WHY THIS EXISTS
----------------------------------------------------------------------------
The new external signals (SCOTUS litigation, legislation) describe companies by
NAME ("Apple Inc.", "Meta Platforms, Inc."), not by ticker. The rest of this
codebase is keyed on tickers. This module bridges that gap.

It downloads SEC's free `company_tickers.json` — the authoritative public map of
every SEC filer's name <-> ticker <-> CIK — caches it daily (same parquet
discipline as `quiver.py`), and resolves a free-text company name to a ticker via
normalization + fuzzy matching. Low-confidence matches are rejected (returns
None) so we never mis-tag a stock off a vague party name.

    "Apple Inc."            -> AAPL
    "Meta Platforms, Inc."  -> META
    "John Q. Public"        -> None   (no confident match)

No API key is needed. SEC asks that automated clients send a descriptive
User-Agent with a contact, so we always set one.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

try:  # rapidfuzz is fast C-backed fuzzy matching; degrade gracefully if absent
    from rapidfuzz import fuzz, process
except Exception:  # pragma: no cover - import guard
    fuzz = None
    process = None

log = logging.getLogger("agent.resolve")

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
# SEC blocks generic bot user-agents; a descriptive UA with contact is required.
DEFAULT_USER_AGENT = "stockMarket-agent/1.0 (user@example.com)"

# Corporate-form suffixes and filler words stripped before matching, so
# "Apple Inc." and "Apple" collapse to the same key. Order doesn't matter — all
# are removed as standalone tokens.
_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "companies",
    "llc", "llp", "lp", "ltd", "limited", "plc", "holdings", "holding", "group",
    "the", "sa", "nv", "ag", "se", "ab", "spa", "and", "of", "trust", "partners",
    "international", "intl", "industries", "enterprises", "technologies", "tech",
}


def normalize_name(name: str) -> str:
    """Lowercase, strip punctuation + corporate-form words -> a match key.

    e.g. "Meta Platforms, Inc." -> "meta platforms". Returns "" for junk so the
    caller can skip it rather than fuzzy-match against noise.
    """
    if not name:
        return ""
    s = str(name).lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)          # punctuation -> space
    tokens = [t for t in s.split() if t and t not in _SUFFIXES]
    return " ".join(tokens).strip()


class TickerResolver:
    """Resolve company names to tickers using the SEC EDGAR name<->ticker map.

    The map is cached to parquet once per day (cheap, ~10k rows). Matching is:
      1. exact on the normalized name (fast, certain), else
      2. fuzzy (rapidfuzz token_sort) and accepted only at/above `threshold`.
    """

    def __init__(self, cache_dir: str | Path = "data/cache",
                 user_agent: str | None = None, threshold: int = 88):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent or DEFAULT_USER_AGENT
        self.threshold = int(threshold)
        self._df: pd.DataFrame | None = None       # cols: ticker, title, norm
        self._exact: dict[str, str] | None = None   # norm -> ticker

    # ----- map loading / caching -----
    def _cache_path(self) -> Path:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return self.cache_dir / f"sec_tickers_{day}.parquet"

    def _download(self) -> pd.DataFrame:
        """Fetch + flatten company_tickers.json into a ticker/title frame.

        Shape is {"0": {cik_str, ticker, title}, "1": {...}, ...}. Any network or
        parse failure returns an empty frame (the signal degrades, never crashes).
        """
        try:
            r = requests.get(SEC_TICKERS_URL,
                             headers={"User-Agent": self.user_agent}, timeout=30)
            if r.status_code != 200:
                log.warning("SEC tickers HTTP %s", r.status_code)
                return pd.DataFrame(columns=["ticker", "title"])
            data = json.loads(r.content)
        except Exception as e:  # pragma: no cover - network guard
            log.warning("SEC tickers fetch failed: %s", e)
            return pd.DataFrame(columns=["ticker", "title"])
        rows = list(data.values()) if isinstance(data, dict) else data
        df = pd.DataFrame(rows)
        if "ticker" not in df.columns or "title" not in df.columns:
            return pd.DataFrame(columns=["ticker", "title"])
        return df[["ticker", "title"]].dropna()

    def _load(self) -> pd.DataFrame:
        """Return the resolver frame (cached in memory, then on disk per day)."""
        if self._df is not None:
            return self._df
        path = self._cache_path()
        if path.exists():
            df = pd.read_parquet(path)
        else:
            df = self._download()
            if not df.empty:
                try:
                    df.to_parquet(path, index=False)
                except Exception:
                    pass  # caching is best-effort
        if not df.empty:
            df = df.copy()
            df["ticker"] = df["ticker"].astype(str).str.upper().str.strip()
            df["norm"] = df["title"].map(normalize_name)
            df = df[df["norm"] != ""]
        self._df = df
        # Build the exact-match index (first ticker wins on collisions).
        self._exact = {}
        for _, row in df.iterrows():
            self._exact.setdefault(row["norm"], row["ticker"])
        return df

    # ----- resolution -----
    def resolve(self, name: str) -> str | None:
        """Best ticker for a company name, or None if no confident match."""
        norm = normalize_name(name)
        if not norm:
            return None
        df = self._load()
        if df.empty:
            return None
        # 1) exact normalized hit — certain, skip fuzzy.
        hit = (self._exact or {}).get(norm)
        if hit:
            return hit
        # 2) fuzzy. token_sort_ratio is robust to word order / extra tokens.
        if process is None:
            return None
        choices = df["norm"].tolist()
        match = process.extractOne(norm, choices, scorer=fuzz.token_sort_ratio)
        if match and match[1] >= self.threshold:
            return df.iloc[match[2]]["ticker"]
        return None

    def resolve_many(self, names) -> dict[str, str]:
        """Resolve an iterable of names -> {name: ticker} (drops misses)."""
        out: dict[str, str] = {}
        for n in names:
            t = self.resolve(n)
            if t:
                out[n] = t
        return out
