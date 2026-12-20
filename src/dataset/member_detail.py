"""Loader: member detailed bio (best-effort) + net-worth placeholder.

`members.bio` is filled from the member's Wikipedia summary. We don't have to
guess the page title — the congress-legislators record already carries
`id.wikipedia`, so this is a clean keyless lookup against Wikipedia's REST
summary API. The staged frame is a PARTIAL `members` update (bioguide_id + bio);
merge's COALESCE folds it in without disturbing the columns members.py set.

`net_worth` has no clean free API (OpenSecrets/disclosure scraping is out of
scope per the agreed plan), so it is left NULL and flagged in ingest notes.
"""
from __future__ import annotations

import logging
from urllib.parse import quote

import pandas as pd

from src.data.congress_gov import LEGISLATORS_URL
from src.dataset.base import (
    LoaderResult,
    get_json,
    get_yaml,
    in_shard,
    now_iso,
    parse_shard,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.member_detail")

WIKI_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"


def wiki_titles(legislators: list) -> dict[str, str]:
    """{bioguide -> Wikipedia page title} from the legislators feed's id block."""
    out: dict[str, str] = {}
    for L in legislators or []:
        ids = L.get("id", {}) or {}
        bio, title = ids.get("bioguide"), ids.get("wikipedia")
        if bio and title:
            out[bio] = title
    return out


def bio_frame(bio_by_bioguide: dict[str, str]) -> pd.DataFrame:
    """{bioguide -> extract text} -> partial `members` frame (bioguide_id, bio)."""
    rows = [{"bioguide_id": b, "bio": txt, "updated_at": now_iso()}
            for b, txt in bio_by_bioguide.items() if txt]
    return pd.DataFrame(rows, columns=["bioguide_id", "bio", "updated_at"])


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    ua = user_agent(cfg)
    res = LoaderResult(source="member_detail")
    try:
        legislators = get_yaml(LEGISLATORS_URL, ua)
    except Exception as e:
        log.warning("member_detail: legislators feed fetch failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res

    titles = wiki_titles(legislators)
    k, n = parse_shard(shard)
    items = [(b, t) for b, t in titles.items() if in_shard(b, k, n)]
    if limit:
        items = items[:int(limit)]

    th = throttle_from_cfg(cfg, "wikidata", name="wikipedia")
    bios: dict[str, str] = {}
    for bio, title in items:
        if not th.acquire():
            res.status = "partial"
            break
        status, j = get_json(WIKI_SUMMARY.format(title=quote(title.replace(" ", "_"))), ua)
        if status == 200 and isinstance(j, dict) and j.get("extract"):
            bios[bio] = j["extract"]

    df = bio_frame(bios)
    write_staging(p["staging"], "member_detail", "members", df)
    res.staged("members", len(df))
    if res.status == "ok":
        res.status = "ok" if not df.empty else "empty"
    res.notes = "bio<-wikipedia; net_worth: no free source (NULL, flagged)"
    return res
