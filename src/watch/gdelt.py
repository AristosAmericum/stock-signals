"""GDELT DOC 2.0 watcher — worldwide news mentions of the watch terms.

Free, no key, but GDELT asks for at most one request every 5 seconds; the
WatchService passes a `Throttle(sleep_seconds=5, ...)` and polls every 15
minutes (GDELT's own update cadence). English-language articles only.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from urllib.parse import urlencode

from src.dataset.base import get_json
from src.watch.events import Event

log = logging.getLogger("agent.watch.gdelt")

BASE = "https://api.gdeltproject.org/api/v2/doc/doc"


def build_url(term: str, timespan: str = "15min", maxrecords: int = 50) -> str:
    q = f'"{term}"' if " " in term.strip() else term.strip()
    return BASE + "?" + urlencode({"query": q, "mode": "artlist", "format": "json",
                                   "timespan": timespan, "maxrecords": int(maxrecords),
                                   "sort": "datedesc"})


def _iso(seendate: str | None) -> str | None:
    if not seendate:
        return None
    try:
        return datetime.strptime(seendate, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc).isoformat()
    except ValueError:
        return None


def parse(payload: dict, term: str) -> list[Event]:
    out: list[Event] = []
    for a in (payload or {}).get("articles") or []:
        if str(a.get("language", "")).lower() != "english":
            continue
        title, url = (a.get("title") or "").strip(), (a.get("url") or "").strip()
        if not title or not url:
            continue
        out.append(Event(source="gdelt", kind="article", title=title, url=url,
                         published_at=_iso(a.get("seendate")),
                         meta={"term": term, "domain": a.get("domain"),
                               "country": a.get("sourcecountry")}))
    return out


def fetch(term: str, ua: str, timespan: str = "15min", maxrecords: int = 50) -> dict | None:
    st, j = get_json(build_url(term, timespan, maxrecords), ua, timeout=30)
    if st != 200 or not isinstance(j, dict):
        log.warning("gdelt %r: status=%s", term, st)
        return None
    return j


def poll(terms: list[str], ua: str, throttle, fetch_fn=fetch,
         timespan: str = "15min") -> list[Event]:
    """One throttled request per term; stops when the throttle's call cap is
    reached; a failed term is skipped."""
    out: list[Event] = []
    for term in terms or []:
        if not throttle.acquire():
            log.warning("gdelt: call cap reached — remaining terms skipped")
            break
        try:
            payload = fetch_fn(term, ua, timespan=timespan)
        except Exception as e:
            log.warning("gdelt %r failed: %s", term, e)
            continue
        if payload:
            out += parse(payload, term)
    return out
