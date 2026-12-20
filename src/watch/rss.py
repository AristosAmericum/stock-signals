"""RSS 2.0 / Atom watcher — stdlib parser, injectable fetch.

Cable/business feeds (CNN Money, Fox Business, NBC, WSJ, CNBC, a Google News
query) are polled every few minutes by the WatchService. `parse` is pure
(xml.etree over the feed text); `poll` isolates per-feed failures so one dead
outlet never blanks the others. No feedparser dependency on purpose (the
six feeds are plain RSS 2.0; Atom handled for completeness).
"""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from src.watch.events import Event

log = logging.getLogger("agent.watch.rss")

ATOM = "{http://www.w3.org/2005/Atom}"
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    t = _WS.sub(" ", _TAG.sub(" ", text)).strip()
    return t or None


def _iso(date_text: str | None) -> str | None:
    if not date_text:
        return None
    s = date_text.strip()
    try:
        dt = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def parse(xml_text: str, source: str) -> list[Event]:
    """Feed text -> Events (kind='article'). Items without a title are skipped."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return []
    out: list[Event] = []
    for item in root.iter("item"):                       # RSS 2.0
        title = _clean(item.findtext("title"))
        if not title:
            continue
        out.append(Event(source=source, kind="article", title=title,
                         url=(item.findtext("link") or "").strip() or None,
                         text=_clean(item.findtext("description")),
                         published_at=_iso(item.findtext("pubDate"))))
    for entry in root.iter(f"{ATOM}entry"):            # Atom
        title = _clean(entry.findtext(f"{ATOM}title"))
        if not title:
            continue
        link = entry.find(f"{ATOM}link")
        out.append(Event(source=source, kind="article", title=title,
                         url=(link.get("href") if link is not None else None) or None,
                         text=_clean(entry.findtext(f"{ATOM}summary")
                                     or entry.findtext(f"{ATOM}content")),
                         published_at=_iso(entry.findtext(f"{ATOM}updated")
                                           or entry.findtext(f"{ATOM}published"))))
    return out


def fetch(url: str, ua: str, timeout: int = 20) -> str:
    r = requests.get(url, headers={"User-Agent": ua, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
                     timeout=timeout)
    r.raise_for_status()
    return r.text


def poll(feeds: dict[str, str], ua: str, fetch_fn=fetch) -> list[Event]:
    """Fetch + parse every configured feed; a failing feed logs and is skipped."""
    out: list[Event] = []
    for name, url in (feeds or {}).items():
        try:
            out += parse(fetch_fn(url, ua), f"rss:{name}")
        except Exception as e:  # network, HTTP, parse — never sink the tick
            log.warning("rss %s failed: %s", name, e)
    return out
