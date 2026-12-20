"""Event model shared by every watcher, plus the hashing/clustering helpers
the events table relies on.

- `text_hash` is the dedupe key: the normalized URL when there is one (same
  article syndicated through two feeds), else the normalized title.
- `cluster_key` is the velocity key: the same STORY reported under different
  headlines by several outlets shares most of its long words, so the sorted
  set of the six longest words is a cheap, order-insensitive story signature.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s$]")
_WORD = re.compile(r"[a-z]{3,}")
_TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "ref", "ncid", "cmpid", "ocid")


@dataclass
class Event:
    source: str                  # rss:<feed> | gdelt | bluesky | data_landed:<loader>
    kind: str                    # article | post | data_landed
    title: str
    url: str | None = None
    text: str | None = None
    published_at: str | None = None
    tickers: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    level: int | None = None     # triage level 1-5 (None = not yet triaged)
    meta: dict = field(default_factory=dict)


def normalize_title(title: str) -> str:
    return _WS.sub(" ", _PUNCT.sub("", (title or "").lower())).strip()


def normalize_url(url: str) -> str:
    p = urlsplit((url or "").strip())
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if not k.lower().startswith(_TRACKING_PREFIXES)]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"),
                       urlencode(q), ""))


def text_hash(ev: Event) -> str:
    key = normalize_url(ev.url) if ev.url else "t:" + normalize_title(ev.title)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def _stem(w: str) -> str:
    """Crude suffix strip so 'imposes'/'imposed', 'tariffs'/'tariff' cluster."""
    for suf in ("ing", "ies", "ed", "es", "s"):
        if len(w) - len(suf) >= 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def cluster_key(title: str) -> str:
    stems = {_stem(w) for w in _WORD.findall(normalize_title(title))}
    words = sorted(stems, key=lambda w: (-len(w), w))[:6]
    return "|".join(sorted(words))
