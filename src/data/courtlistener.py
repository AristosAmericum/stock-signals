"""CourtListener (Free Law) data layer — Supreme Court litigation signal.

Turns recent SCOTUS decisions into a canonical {ticker, date, value} frame where
`value` is a SIGNED litigation outcome: positive when a public company is the
FAVORED party in a decided case, negative when it's the disfavored party.

Direction is inferred from the disposition (the user's chosen heuristic):
  - "reversed" => the petitioner (who appealed and won the reversal) is favored,
  - "affirmed" => the respondent is favored (petitioner lost).
Party NAMES come from the case caption ("Petitioner v. Respondent") and are
mapped to tickers via the shared SEC EDGAR resolver (`resolve.py`). Most SCOTUS
parties aren't public companies, so most cases yield no rows — that's expected.

API constraints drive the design: CourtListener allows only ~125 requests/DAY,
so the agent does ONE cached sweep per day, hard-capped at a few pages. Token
auth via `Authorization: Token ...`. A missing token / throttle degrades to "no
signal" (STATUS tagged) instead of crashing, same as `quiver.py`.

The pure `clusters_to_canonical()` transform is split out for offline tests.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from src.data.quiver import STATUS_GATED, STATUS_OK, _canon, _classify

log = logging.getLogger("agent.courtlistener")

CL_BASE = "https://www.courtlistener.com/api/rest/v4"
# Disposition text scanned to infer who won. Order matters: check "reversed"
# (and its relatives) before "affirmed" since opinions often mention both.
_REVERSE_WORDS = ("reversed", "vacated", "remanded")
_AFFIRM_WORDS = ("affirmed",)
# Fields a cluster/opinion might carry disposition language in (varies by record).
_DISPOSITION_FIELDS = ("disposition", "summary", "syllabus", "headnotes",
                       "procedural_history", "case_name")


def _split_parties(case_name: str) -> tuple[str | None, str | None]:
    """'Apple Inc. v. Pepper' -> ('Apple Inc.', 'Pepper'). None if no ' v. '."""
    if not case_name:
        return None, None
    for sep in (" v. ", " v ", " vs. ", " vs "):
        if sep in case_name:
            pet, _, resp = case_name.partition(sep)
            return pet.strip() or None, resp.strip() or None
    return None, None


def _infer_direction(text: str) -> int:
    """+1 if disposition reverses (petitioner favored), -1 if affirms, 0 unknown."""
    t = (text or "").lower()
    if any(w in t for w in _REVERSE_WORDS):
        return 1
    if any(w in t for w in _AFFIRM_WORDS):
        return -1
    return 0


def _default_disposition(cluster: dict) -> str:
    """Disposition text from the cluster's own fields (offline default).

    On the live API these fields are usually empty — the real disposition lives
    in the opinion's plain_text, which the client fetches (see
    CourtListenerClient._opinion_disposition). Tests pass disposition inline, so
    this default keeps them network-free.
    """
    return " ".join(str(cluster.get(f, "")) for f in _DISPOSITION_FIELDS)


def clusters_to_canonical(results: list, resolver, disposition_fn=None) -> pd.DataFrame:
    """SCOTUS cluster records -> canonical signed-event frame.

    `resolver` has `.resolve(name) -> ticker | None` (EDGAR resolver or a fake).
    `disposition_fn(cluster) -> text` supplies the disposition language to infer
    win/loss from (default: the cluster's own fields).

    Order matters for rate limits: we resolve the party names to tickers FIRST
    and only call `disposition_fn` (which may hit the network for the opinion
    text) when at least one party is a public company. Cases with no public-
    company party, no inferable direction, simply contribute nothing.
    """
    disposition_fn = disposition_fn or _default_disposition
    tickers, dates, values = [], [], []
    for c in results or []:
        if not isinstance(c, dict):
            continue
        name = c.get("case_name") or c.get("caseName") or ""
        when = c.get("date_filed") or c.get("dateFiled")
        pet, resp = _split_parties(name)
        if not when or not (pet or resp):
            continue
        pet_t = resolver.resolve(pet) if pet else None
        resp_t = resolver.resolve(resp) if resp else None
        if not (pet_t or resp_t):  # no public company -> never spend an opinion fetch
            continue
        direction = _infer_direction(disposition_fn(c))
        if direction == 0:
            continue
        # reversed (+1): petitioner favored; affirmed (-1): respondent favored.
        favored_t, disfavored_t = (pet_t, resp_t) if direction == 1 else (resp_t, pet_t)
        for tkr, sign in ((favored_t, 1.0), (disfavored_t, -1.0)):
            if tkr:
                tickers.append(tkr)
                dates.append(when)
                values.append(sign)
    return _canon(pd.Series(tickers), pd.Series(dates), pd.Series(values))


class CourtListenerClient:
    """One daily, page-capped SCOTUS cluster sweep -> canonical frame."""

    def __init__(self, token: str, resolver, cache_dir: str | Path = "data/cache",
                 sweep_days: int = 120, max_pages: int = 5,
                 fetch_delay: float = 13.0, max_opinion_fetches: int = 20,
                 user_agent: str | None = None):
        self.token = token
        self.resolver = resolver
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.sweep_days = sweep_days
        self.max_pages = max_pages
        # Opinion-text fetches are throttled (CourtListener allows ~5 req/min) and
        # hard-capped per sweep so a busy term can't blow the daily budget.
        self.fetch_delay = fetch_delay
        self.max_opinion_fetches = max_opinion_fetches
        self._fetches = 0
        self.headers = {"User-Agent": user_agent or "stockMarket-agent/1.0"}
        if token:
            self.headers["Authorization"] = f"Token {token}"

    def _cache_path(self) -> Path:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return self.cache_dir / f"scotus_{day}.parquet"

    def _fetch_clusters(self) -> tuple[int | None, list]:
        """Paginated GET of recent SCOTUS merits clusters, capped at max_pages."""
        since = (date.today() - timedelta(days=self.sweep_days)).isoformat()
        # v4 clusters filter by the docket's court (docket__court), NOT `court`;
        # ordering param is `order_by` (NOT `ordering`); precedential_status
        # focuses on merits opinions over cert-stage orders. All verified live.
        url = (f"{CL_BASE}/clusters/?docket__court=scotus&date_filed__gte={since}"
               f"&precedential_status=Published&order_by=-date_filed")
        results: list = []
        status = None
        for _ in range(self.max_pages):
            r = requests.get(url, headers=self.headers, timeout=45)
            status = r.status_code
            if r.status_code != 200:
                log.warning("CourtListener HTTP %s for %s", r.status_code, url)
                break
            body = r.json() or {}
            results += body.get("results", []) or []
            url = body.get("next")
            if not url:
                break
        return status, results

    def _opinion_disposition(self, cluster: dict) -> str:
        """Disposition text for a cluster, from its lead opinion's full text.

        Called only for clusters whose caption already resolved to a public
        company (see clusters_to_canonical), so the per-opinion GET happens for
        the rare relevant case, not every cluster. Throttled + capped + wrapped;
        any failure falls back to the cluster's own (usually empty) fields.
        """
        if self._fetches >= self.max_opinion_fetches:
            return _default_disposition(cluster)
        so = cluster.get("sub_opinions")
        first = so[0] if isinstance(so, list) and so else None
        if not first:
            return _default_disposition(cluster)
        url = first if isinstance(first, str) and first.startswith("http") \
            else f"{CL_BASE}/opinions/{first}/"
        try:
            time.sleep(self.fetch_delay)  # respect the ~5 req/min limit
            self._fetches += 1
            r = requests.get(url, headers=self.headers, timeout=45)
            if r.status_code != 200:
                return _default_disposition(cluster)
            op = r.json() or {}
            return op.get("plain_text") or op.get("html_with_citations") \
                or op.get("html") or _default_disposition(cluster)
        except Exception as e:
            log.warning("opinion fetch failed (%s): %s", url, e)
            return _default_disposition(cluster)

    def pull(self) -> pd.DataFrame:
        """Canonical `scotus` frame (ticker/date/value), daily-cached.

        Missing token -> empty + STATUS_GATED so the operator is warned when the
        signal is enabled without credentials.
        """
        if not self.token:
            df = _canon(pd.Series(dtype=str), pd.Series(dtype=str), pd.Series(dtype=float))
            df.attrs["status"] = STATUS_GATED
            log.warning("COURTLISTENER_TOKEN missing — SCOTUS signal gated")
            return df
        path = self._cache_path()
        if path.exists():
            df = pd.read_parquet(path)
            df.attrs["status"] = STATUS_OK
            return df
        status, results = self._fetch_clusters()
        self._fetches = 0  # reset per-sweep opinion-fetch budget
        df = clusters_to_canonical(results, self.resolver, self._opinion_disposition)
        df.attrs["status"] = _classify(status, df.empty)
        if not df.empty:
            try:
                df.to_parquet(path, index=False)
            except Exception:
                pass
        return df
