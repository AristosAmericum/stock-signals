"""Loader: OGE President/VP disclosure FILING EVENTS -> `principal_filings`
(source='oge').

WHAT: a once-a-day scrape of the U.S. Office of Government Ethics "President and
Vice President Index" (a hand-rendered Lotus Notes view) to detect when a new
OGE financial-disclosure filing appears for Donald Trump — the annual **OGE Form
278** and the **278-T** periodic transaction reports.

WHY (and why only a tripwire): the actual TRADES land in our knowledge base in
structured form via Quiver's `principal_trades`; this loader deliberately does
NOT parse the 278 PDFs. All it records is the EVENT — "a new 278/278-T dropped"
— as a cheap, high-signal freshness tripwire (a filing means a fresh batch of
disclosed activity is now public, and a layout change on the index page trips a
partial/error so the Health tab notices). PDF line-item parsing is out of scope.

Shape mirrors the other reference-dataset loaders (fda_drug_shortages.py):

    fetch (one GET/day, parquet-cached)  ->  parse_index (pure)  ->  write_staging

The pure `parse_index` is split from the fetch so it unit-tests on inline HTML
with no network. It stages rows for `principal_filings`; `uid` is computed at
merge from the natural key [source, person, form, filed_date, url], so we never
set it here.

`principal_filings` columns we fill (FILING_COLS; uid excluded):
    principal_id, person, cik, form, filed_date, source, title, url
  - source     = 'oge'  (the row source; SOURCE below is the loader/staging id)
  - cik        = None   (OGE rows have no reporting-owner CIK; that's SEC-only)
  - form       = '278-T' | '278' | 'other'
  - filed_date = ISO YYYY-MM-DD for a 278-T (from its label date), else None
  - title      = the raw anchor label text (stripped)
  - url        = absolute PDF/box.com URL (relative hrefs urljoin'd onto extapps2)
"""
from __future__ import annotations

import html as _html
import logging
import re
from urllib.parse import urljoin

import pandas as pd
import requests

from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.oge_disclosures")

SOURCE = "oge_disclosures"                    # loader id + staging subdir
ROW_SOURCE = "oge"                            # value stored in the row `source`
BASE_URL = "https://extapps2.oge.gov"        # host for relative index hrefs
DEFAULT_INDEX_URL = (
    "https://extapps2.oge.gov/201/Presiden.nsf/"
    "President%20and%20Vice%20President%20Index?OpenView&Count=400"
)

# Column contract for the target table (uid is merge-computed, so excluded).
# Pinned against DatasetStore.TABLES in the tests so it can't silently drift.
FILING_COLS = ["principal_id", "person", "cik", "form", "filed_date",
               "source", "title", "url"]

# A filing anchor. href accepts single OR double quotes, and is EITHER a
# `.../$FILE/....pdf` document under the Notes view OR a legacy oge.box.com link.
# An optional <img ...> may sit inside the anchor before the label text; the
# label is the anchor's inner text (tags stripped downstream).
_HREF = r"(?:[^'\"]*\$FILE/[^'\"]*\.pdf|https?://oge\.box\.com/[^'\"]*)"
ANCHOR_RE = re.compile(
    r"<a\b[^>]*?href=['\"](" + _HREF + r")['\"][^>]*>(.*?)</a>",
    re.IGNORECASE | re.DOTALL,
)

# A "category row" heading, e.g.
#   Trump, Donald J, White House Office, President
# anchored on a `>` (end of the enclosing element/tag) immediately before a
# `Surname, First` pair so mid-row comma pairs ("White House Office, President",
# "Donald J, White") do NOT register. Headings of UNCONFIGURED people act as
# attribution terminators (pinned by the Vance test). Note the live page has
# no single "segment" per person: the legacy intro block repeats the person's
# name on EVERY row while the modern collapsible table names them once — so
# attribution is per-anchor (nearest preceding marker), not per-segment.
CATEGORY_RE = re.compile(r">\s*([A-Z][A-Za-z.'\-]+,\s*[A-Z][A-Za-z.]*)")

# Label -> (form, filed_date) mapping.
_TXN_RE = re.compile(r"278\s*Transaction\s*\((\d{2})/(\d{2})/(\d{4})\)", re.I)
_ANNUAL_RE = re.compile(r"Annual\s*\((\d{4})\)", re.I)
_TAG_RE = re.compile(r"<[^>]+>")


def _label_to_form_date(label: str) -> tuple[str, str | None]:
    """`278 Transaction (MM/DD/YYYY)` -> ('278-T', 'YYYY-MM-DD');
    `Annual (YYYY)` -> ('278', None); anything else -> ('other', None)."""
    m = _TXN_RE.search(label)
    if m:
        mm, dd, yyyy = m.groups()
        return "278-T", f"{yyyy}-{mm}-{dd}"
    if _ANNUAL_RE.search(label):
        return "278", None
    return "other", None


def _clean_label(inner: str) -> str:
    """Anchor inner HTML -> plain label: drop nested tags (e.g. <img>), unescape
    entities, collapse whitespace."""
    text = _TAG_RE.sub("", inner)
    text = _html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _markers(html: str, people: list[dict]) -> list[tuple[int, dict | None]]:
    """Attribution markers, position-sorted: (pos, person_config) at EVERY
    occurrence of a configured person's `match` (the legacy layout repeats the
    name on each row; the modern table names the person once above its rows),
    plus (pos, None) at any OTHER person's category heading — a terminator, so
    an unconfigured "Vance, JD" block can't inherit the previous person.
    """
    matches = [p.get("match", "") for p in people if p.get("match")]
    marks: list[tuple[int, dict | None]] = []
    for person in people:
        needle = person.get("match", "")
        start = 0
        while needle and (i := html.find(needle, start)) >= 0:
            marks.append((i, person))
            start = i + 1
    for m in CATEGORY_RE.finditer(html):
        head = m.group(1).strip()
        # A heading that prefixes (or is prefixed by) a configured match is that
        # person's own row, not a terminator — the regex captures only
        # "Surname, First" while config matches may carry more ("..., Donald J").
        if any(mt.startswith(head) or head.startswith(mt) for mt in matches):
            continue
        marks.append((m.start(1), None))
    return sorted(marks, key=lambda t: t[0])


def parse_index(html: str, people: list[dict]) -> pd.DataFrame:
    """OGE index HTML -> tidy `principal_filings` frame (FILING_COLS).

    Network-free; this is the unit-tested core. Never raises on junk — malformed
    or empty HTML just yields an empty frame WITH the columns. Each filing
    anchor is attributed to the nearest PRECEDING marker: a configured person's
    name occurrence claims it, an unconfigured person's category heading (or no
    marker at all) drops it.
    """
    html = html or ""
    marks = _markers(html, people or [])
    rows: list[dict] = []
    for m in ANCHOR_RE.finditer(html):
        person: dict | None = None
        for pos, p in marks:
            if pos >= m.start():
                break
            person = p
        if person is None:
            continue
        href_raw, inner = m.group(1), m.group(2)
        label = _clean_label(inner)
        form, filed_date = _label_to_form_date(label)
        url = urljoin(BASE_URL, _html.unescape(href_raw))
        rows.append({
            "principal_id": person.get("principal_id"),
            "person": person.get("person"),
            "cik": None,
            "form": form,
            "filed_date": filed_date,
            "source": ROW_SOURCE,
            "title": label,
            "url": url,
        })
    # dtype=object so None (cik, and a 278/other's absent filed_date) stays a
    # literal None rather than being coerced to NaN under pandas' str-inference
    # (merge stores it as SQL NULL either way, but the contract is None here).
    df = pd.DataFrame(rows, columns=FILING_COLS, dtype=object)
    if not df.empty:
        df = df.drop_duplicates().reset_index(drop=True)
    return df


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    """One GET/day of the OGE index -> staged `principal_filings` events.

    Statuses: `error` on exception/non-200 (http_status set when available,
    notes=message); `partial` when a configured person matched zero anchors
    (layout-drift tripwire); `empty` when 0 rows; else `ok`. Always stages a
    frame (empty-with-columns included) so the absence of data is observable.
    """
    p = paths(cfg)
    res = LoaderResult(source=SOURCE)
    conf = (cfg.dataset.get("oge_disclosures", {}) or {})
    index_url = conf.get("index_url") or DEFAULT_INDEX_URL
    people = conf.get("people", []) or []
    ua = user_agent(cfg)
    th = throttle_from_cfg(cfg, SOURCE, name=SOURCE)
    cache = p["cache"] / "dataset" / SOURCE

    # The fetch closure reports http status / errors out-of-band so the daily
    # cache still memoizes the PARSED frame (not raw HTML), per the base helper.
    state: dict[str, object] = {"http": None, "error": None}

    def _fetch():
        if not th.acquire():
            state["error"] = "throttled (per-run call cap hit)"
            return pd.DataFrame(columns=FILING_COLS)
        try:
            r = requests.get(index_url, headers={"User-Agent": ua}, timeout=45)
        except Exception as e:                       # network / DNS / timeout
            state["error"] = str(e)
            return pd.DataFrame(columns=FILING_COLS)
        state["http"] = r.status_code
        if r.status_code != 200:
            state["error"] = f"HTTP {r.status_code}"
            return pd.DataFrame(columns=FILING_COLS)
        return parse_index(r.text, people)

    df = cached_fetch(cache, "index", _fetch)
    res.http_status = state["http"]

    # Layout-drift tripwire: any configured person with zero staged rows.
    counts = {pp.get("person"): 0 for pp in people}
    if not df.empty:
        for name, n in df["person"].value_counts().items():
            counts[name] = int(n)
    missing = [name for name, n in counts.items() if n == 0]

    if state["error"] is not None:
        res.status = "error"
        res.notes = str(state["error"])
    elif missing:
        res.status = "partial"
        res.notes = ("no filings parsed for configured person(s): "
                     f"{', '.join(str(m) for m in missing)} (layout drift?)")
    elif df.empty:
        res.status = "empty"
        res.notes = "no filing events parsed"
    else:
        res.status = "ok"
        res.notes = f"{len(df)} OGE filing events"

    if limit is not None:
        df = df.head(int(limit))

    write_staging(p["staging"], SOURCE, "principal_filings", df)
    res.staged("principal_filings", len(df))
    return res
