"""Loader: member near-associates (spouse, children) — best-effort via Wikidata.

The legislators feed carries each member's `id.wikidata` QID, so we resolve
family with a handful of BATCHED SPARQL queries (P26 spouse, P40 child) keyed by
QID — not one request per member. Most members yield a spouse and maybe children;
those without a QID or Wikidata family simply contribute nothing (flagged).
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
    parse_shard,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.associates")

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
_CHUNK = 120  # QIDs per SPARQL request — keeps the GET URL well under limits


def wikidata_qids(legislators: list) -> dict[str, str]:
    """{bioguide -> Wikidata QID} from the legislators feed."""
    out: dict[str, str] = {}
    for L in legislators or []:
        ids = L.get("id", {}) or {}
        bio, qid = ids.get("bioguide"), ids.get("wikidata")
        if bio and qid:
            out[bio] = qid
    return out


def associates_frame(bindings: list, qid_to_bio: dict[str, str]) -> pd.DataFrame:
    """SPARQL bindings -> (bioguide_id, relation, name, notes) rows."""
    rows = []
    for b in bindings or []:
        person = (b.get("person", {}) or {}).get("value", "").rsplit("/", 1)[-1]
        rel = (b.get("rel", {}) or {}).get("value")
        name = (b.get("relativeLabel", {}) or {}).get("value")
        bio = qid_to_bio.get(person)
        if bio and rel and name:
            rows.append({"bioguide_id": bio, "relation": rel, "name": name,
                         "notes": "wikidata"})
    return pd.DataFrame(rows, columns=["bioguide_id", "relation", "name", "notes"])


def _query_chunk(qids: list[str], ua: str) -> tuple[int | None, list]:
    values = " ".join(f"wd:{q}" for q in qids)
    sparql = (
        "SELECT ?person ?rel ?relativeLabel WHERE { "
        f"VALUES ?person {{ {values} }} "
        '{ ?person wdt:P26 ?relative. BIND("spouse" AS ?rel) } '
        'UNION { ?person wdt:P40 ?relative. BIND("child" AS ?rel) } '
        '?relative rdfs:label ?relativeLabel. FILTER(LANG(?relativeLabel)="en") }'
    )
    url = f"{WIKIDATA_SPARQL}?format=json&query={quote(sparql)}"
    status, j = get_json(url, ua, headers={"Accept": "application/sparql-results+json"})
    if status == 200 and isinstance(j, dict):
        return status, j.get("results", {}).get("bindings", []) or []
    return status, []


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    ua = user_agent(cfg)
    res = LoaderResult(source="associates")
    try:
        legislators = get_yaml(LEGISLATORS_URL, ua)
    except Exception as e:
        log.warning("associates: legislators feed fetch failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res

    k, n = parse_shard(shard)
    items = [(b, q) for b, q in wikidata_qids(legislators).items() if in_shard(b, k, n)]
    if limit:
        items = items[:int(limit)]
    qid_to_bio = {q: b for b, q in items}
    qids = [q for _, q in items]

    th = throttle_from_cfg(cfg, "wikidata", name="wikidata")
    bindings: list = []
    last_status = 200
    for i in range(0, len(qids), _CHUNK):
        if not th.acquire():
            res.status = "partial"
            break
        last_status, chunk = _query_chunk(qids[i:i + _CHUNK], ua)
        bindings += chunk

    df = associates_frame(bindings, qid_to_bio)
    write_staging(p["staging"], "associates", "member_associates", df)
    res.staged("member_associates", len(df))
    res.http_status = last_status
    if res.status == "ok":
        res.status = "ok" if not df.empty else "empty"
    res.notes = "best-effort wikidata (P26 spouse, P40 child)"
    return res
