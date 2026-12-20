"""KB-backed ticker matcher for headlines and posts.

Three rules, precision over recall (the research ladder does real entity
resolution later; here we only need a good-enough "which names is this
about" for triage and routing):

  1. cashtags  `$NVDA` — always, if the symbol is in the KB universe;
  2. bare tickers — an ALL-CAPS 3-5 letter token that IS a KB symbol and is
     NOT a common acronym/English word (stoplist); 1-2 letter symbols never
     bare-match (too many false positives: A, X, IT, GO);
  3. company names — the KB `securities.name` cleaned of corporate suffixes
     ("NVIDIA CORP" -> "nvidia"), matched on word boundaries; a generic
     single word ("target", "general") only matches in its suffixed form
     ("Target Corp"), and single words shorter than 4 chars are skipped.

`TickerMatcher.from_kb` reads reference.sqlite read-only (mode=ro) once at
startup; an absent DB yields an empty matcher rather than a crash.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path

log = logging.getLogger("agent.watch.tickers")

STOP_ACRONYMS = {
    # agencies / institutions / macro
    "FDA", "SEC", "DOJ", "FTC", "FCC", "FERC", "EPA", "IRS", "CDC", "NIH", "WHO", "CIA",
    "FBI", "NSA", "DHS", "DOD", "DOE", "USDA", "CFPB", "OCC", "FDIC", "GOP", "DNC", "RNC",
    "USA", "UK", "EU", "UN", "NATO", "OPEC", "IMF", "ECB", "FED", "FOMC", "GDP", "CPI",
    "PPI", "PCE", "ISM", "PMI", "NYSE", "ETF", "IPO", "SPAC", "REIT", "AI", "ML", "API",
    "CEO", "CFO", "COO", "CTO", "CMO", "CIO", "LLC", "INC", "LTD", "CORP", "PLC", "LP",
    "BTC", "ETH", "NFL", "NBA", "MLB", "NHL", "TV", "PC", "AM", "PM", "EST", "PST", "GMT",
    "UTC", "ET", "PT", "AND", "THE", "FOR", "NEW", "NOW", "BIG", "TOP", "LOW", "ALL", "ANY",
    "ONE", "TWO", "CAN", "MAY", "ARE", "HAS", "HAD", "WAS", "HIS", "HER", "ITS", "OUT",
    "OFF", "SET", "RUN", "HIT", "GET", "SEE", "SAY", "WHY", "HOW", "WHO", "DAY", "WAR",
    "OIL", "GAS", "TAX", "JOB", "KEY", "CAT", "DOG", "MAN", "CAR", "BUY", "SELL", "HOLD",
    "CASH", "DEBT", "RATE", "BANK", "TECH", "DATA", "NEWS", "LIVE", "OPEN", "HIGH", "REAL",
    "GOLD", "FREE", "FAST", "SAFE", "BEST", "WELL", "GOOD", "BOOM", "BUST", "JUST", "ONLY",
    "OVER", "INTO", "FROM", "WITH", "THAT", "THIS", "WHAT", "WHEN", "WILL", "MORE", "LESS",
    "MOST", "SOME", "SAID", "SAYS", "AFTER", "AMID", "CHINA", "INDIA", "JAPAN", "TRUMP",
    "BIDEN", "HOUSE", "SENATE", "WHITE", "STATE", "STOCK", "STOCKS", "SHARE", "SHARES",
    "TRADE", "CHIPS", "CHIP", "DEAL", "PLAN", "VOTE", "BILL", "LAW", "ACT", "USD", "EUR",
}

# Single-word cleaned names that are ordinary English words: only match in the
# suffixed form ("Target Corp", "General Motors" is multi-word so unaffected).
GENERIC_WORDS = {
    "target", "general", "national", "american", "first", "united", "global",
    "international", "standard", "universal", "box", "gap", "best", "key", "ally",
    "main", "block", "match", "snap", "square", "shell", "visa", "total", "energy",
    "capital", "financial", "trust", "digital", "health", "healthcare", "life",
    "home", "sun", "star", "prime", "core", "peak", "edge", "wave", "true", "next",
    "open", "public", "premier", "pure", "select", "simple", "smart", "super",
    "united states", "america", "genuine", "progressive", "guardian", "liberty",
    "independence", "discover", "citizens", "regions", "principal", "alliance",
    "advance", "affirm", "planet", "gartner", "oracle", "amazon", "apple",
}
# Words in GENERIC_WORDS that are nonetheless unambiguous company names in
# headline usage: allow the bare form for these.
GENERIC_ALLOW_BARE = {"apple", "amazon", "oracle", "visa", "gartner", "shell", "affirm"}

_SUFFIX = re.compile(
    r"\s*(?:,|\b(?:incorporated|inc|corporation|corp|company|co|ltd|limited|plc|"
    r"holdings?|group|llc|lp|l\.p|sa|nv|ag|se|trust|fund|bancorp|bancshares)\b\.?)+\s*$",
    re.I)
_CLASS = re.compile(r"\s*\b(?:class|series)\s+[a-z]\b.*$", re.I)
_AMP_CO = re.compile(r"\s*(?:&|and)\s*(?:co|company)\b\.?\s*$", re.I)
_CASHTAG = re.compile(r"\$([A-Za-z]{1,5})\b")
_BARE = re.compile(r"\b[A-Z]{3,5}\b")
# Tokens keep inner '&', '-', '.', "'" so "at&t", "coca-cola", "u.s." stay whole.
_TOKEN = re.compile(r"[a-z0-9]+(?:[&\-.'][a-z0-9]+)*")
SUFFIX_TOKENS = {"corp", "corporation", "inc", "co", "company", "group", "holdings", "holding"}


class TickerMatcher:
    def __init__(self, tickers: set[str], names: dict[str, str]):
        self.tickers = {str(t).upper() for t in tickers}
        self.names = {k: v for k, v in names.items() if k}
        self._bare_ok = {t for t in self.tickers if len(t) >= 3 and t not in STOP_ACRONYMS}
        self._index = self._build_index(self.names)

    # ---- construction ----
    @staticmethod
    def clean_name(name) -> str | None:
        if not name or not isinstance(name, str):
            return None
        n = name.strip().lower()
        n = re.sub(r"^the\s+", "", n)
        n = _CLASS.sub("", n)
        n = _AMP_CO.sub("", n)
        prev = None
        while prev != n:
            prev = n
            n = _SUFFIX.sub("", n).strip(" ,.-")
        n = re.sub(r"\s+", " ", n).strip()
        if len(n) < 3 or n in ("the", "inc", "corp"):
            return None
        return n

    @classmethod
    def from_kb(cls, db_path) -> "TickerMatcher":
        path = Path(db_path)
        if not path.exists():
            log.warning("ticker matcher: %s missing — empty matcher", path)
            return cls(set(), {})
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT ticker, name FROM securities").fetchall()
        finally:
            con.close()
        tickers, names = set(), {}
        for t, name in rows:
            if not t:
                continue
            t = str(t).upper()
            tickers.add(t)
            cn = cls.clean_name(name)
            if cn and cn not in names:      # first ticker wins on a name collision
                names[cn] = t
        return cls(tickers, names)

    @staticmethod
    def _build_index(names: dict[str, str]) -> dict[str, list[tuple[tuple[str, ...], str]]]:
        """first token -> [(name tokens, name key)]. Matching is then linear in
        the text: for each text token, compare the few candidate phrases that
        start with it. (A single 8k-branch regex took ~0.2 s per headline.)"""
        index: dict[str, list[tuple[tuple[str, ...], str]]] = {}
        for n in names:
            toks = tuple(_TOKEN.findall(n))
            if not toks:
                continue
            if len(toks) == 1 and len(toks[0]) < 4:
                continue
            index.setdefault(toks[0], []).append((toks, n))
        for lst in index.values():          # longest phrase first
            lst.sort(key=lambda x: -len(x[0]))
        return index

    # ---- matching ----
    def match(self, text: str) -> list[str]:
        if not text:
            return []
        found: set[str] = set()
        for m in _CASHTAG.finditer(text):
            sym = m.group(1).upper()
            if sym in self.tickers:
                found.add(sym)
        for m in _BARE.finditer(text):
            tok = m.group(0)
            if tok in self._bare_ok:
                found.add(tok)
        if self._index:
            toks = _TOKEN.findall(text.lower())
            n = len(toks)
            for i, tok in enumerate(toks):
                for ntoks, key in self._index.get(tok, ()):
                    k = len(ntoks)
                    if i + k > n or tuple(toks[i:i + k]) != ntoks:
                        continue
                    if key in GENERIC_WORDS and key not in GENERIC_ALLOW_BARE:
                        if i + k >= n or toks[i + k] not in SUFFIX_TOKENS:
                            continue
                    sym = self.names.get(key)
                    if sym:
                        found.add(sym)
        return sorted(found)
