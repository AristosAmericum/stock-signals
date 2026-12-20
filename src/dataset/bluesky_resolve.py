"""Resolver: discover Bluesky handles for current members of Congress.

The congress-legislators social feed carries NO Bluesky handles, so we discover
them by searching the free public AT-Protocol AppView (`app.bsky.actor.
searchActors`, no key/no auth) once per member and scoring the candidates.

Acceptance is deliberately conservative — impersonator/parody accounts are the
false-positive threat (a "Ted Cruz called the FBI on me" account will match the
name). A candidate is accepted only when it carries a strong, hard-to-fake
signal of officialness:
  Tier A  a `.house.gov`/`.senate.gov` domain handle, OR an official Bluesky
          `verifiedStatus == "valid"` badge, WITH a plausible name match.
  Tier B  a strong name match PLUS an independent role/state corroboration
          marker in the bio, AND no parody marker. (lower confidence)
Everything else is rejected and surfaced in the audit CSV for manual review.

Pure scoring transforms (`candidate_from_actor`/`score_candidate`/`pick_handle`/
`roster_from_legislators`) are split from the network `load()` so they unit-test
on fixtures with no network.
"""
from __future__ import annotations

import json
import logging
from urllib.parse import quote

import pandas as pd
from rapidfuzz import fuzz

from src.data.congress_gov import LEGISLATORS_URL
from src.dataset import members as members_mod
from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    get_json,
    get_yaml,
    paths,
    throttle_from_cfg,
    user_agent,
)

log = logging.getLogger("agent.dataset.bluesky_resolve")

CAND_COLS = ["handle", "did", "display_name", "description", "has_gov", "verified"]

GOV_SUFFIXES = (".house.gov", ".senate.gov")
# Substrings in a bio that corroborate a real member (Tier B only).
ROLE_MARKERS = ("rep.", "representative", "sen.", "senator", "congress",
                "congressman", "congresswoman", "u.s. house", "u.s. senate",
                "member of congress")
# Substrings that mark a fan/parody account — reject outright.
PARODY_MARKERS = ("parody", "fan account", "not affiliated", "satire",
                  "unofficial", "impersonat")


def _norm(s) -> str:
    return " ".join(str(s or "").lower().split())


def _has_gov_handle(handle) -> bool:
    h = str(handle or "").lower()
    return any(h.endswith(sfx) for sfx in GOV_SUFFIXES)


def _is_verified(actor: dict) -> bool:
    v = actor.get("verification") or {}
    return v.get("verifiedStatus") == "valid"


def candidate_from_actor(actor: dict) -> dict:
    """Flatten one `searchActors` actor into a scoring candidate."""
    return {
        "handle": actor.get("handle"),
        "did": actor.get("did"),
        "display_name": actor.get("displayName"),
        "description": actor.get("description"),
        "has_gov": _has_gov_handle(actor.get("handle")),
        "verified": bool(_is_verified(actor)),
    }


def _name_score(full_name, display_name) -> float:
    """0-100 token-sort similarity between the member name and a display name."""
    return float(fuzz.token_sort_ratio(_norm(full_name), _norm(display_name)))


def score_candidate(member: dict, cand: dict, *, name_min: int = 88) -> tuple[str | None, float]:
    """Return (tier, score). tier in {"A","B",None}; higher score is a better pick."""
    desc = _norm(cand.get("description"))
    if any(m in desc for m in PARODY_MARKERS):
        return None, 0.0
    name = _name_score(member.get("full_name"), cand.get("display_name"))
    gov = bool(cand.get("has_gov"))
    verified = bool(cand.get("verified"))
    # Tier A: hard officialness signal + a name that isn't wildly off.
    if (gov or verified) and name >= 60:
        return "A", 100.0 + name + (10.0 if gov else 0.0)
    # Tier B: strong name + an independent role marker in the bio.
    if name >= name_min and any(m in desc for m in ROLE_MARKERS):
        return "B", name
    return None, name


def pick_handle(member: dict, cands: list[dict], *, name_min: int = 88) -> dict | None:
    """Best accepted candidate for a member, or None. Ties broken by score, so a
    `.gov` domain handle (Tier A + gov bonus) beats a bare `.bsky.social`."""
    best = None
    best_key = None
    tier_rank = {"A": 2, "B": 1}
    for cand in cands or []:
        tier, score = score_candidate(member, cand, name_min=name_min)
        if tier is None or not cand.get("handle"):
            continue
        key = (tier_rank[tier], score)
        if best_key is None or key > best_key:
            best, best_key = cand, key
            best_tier = tier
    if best is None:
        return None
    return {
        "bioguide_id": member["bioguide_id"],
        "handle": best["handle"],
        "did": best.get("did"),
        "display_name": best.get("display_name"),
        "tier": best_tier,
        "score": best_key[1],
    }


SEARCH_URL = "https://public.api.bsky.app/xrpc/app.bsky.actor.searchActors"
HANDLES_FILENAME = "bluesky_handles.json"
AUDIT_FILENAME = "bluesky_handles_audit.csv"
AUDIT_COLS = ["bioguide_id", "full_name", "state", "handle", "did",
              "display_name", "tier", "score", "n_candidates"]


def roster_from_legislators(legislators: list) -> list[dict]:
    """legislators-current.yaml -> minimal member dicts for handle search."""
    df = members_mod.members_from_legislators(legislators)
    out: list[dict] = []
    for r in df.to_dict("records"):
        if not r.get("bioguide_id") or not r.get("full_name"):
            continue
        out.append({
            "bioguide_id": r["bioguide_id"],
            "full_name": r["full_name"],
            "first_name": r.get("first_name"),
            "last_name": r.get("last_name"),
            "state": r.get("state"),
        })
    return out


def _fetch_roster(ua: str) -> list[dict]:
    """Fetch the live legislators feed -> roster dicts (split for test stubbing)."""
    return roster_from_legislators(get_yaml(LEGISLATORS_URL, ua))


def _search(name: str, ua: str, th) -> list[dict]:
    """One throttled searchActors call; [] on cap/gated/error (never raises)."""
    if not th.acquire():
        return []
    st, j = get_json(f"{SEARCH_URL}?q={quote(str(name))}&limit=10", ua)
    if st != 200 or not isinstance(j, dict):
        return []
    return j.get("actors") or []


def _candidates_frame(member: dict, ua: str, th) -> pd.DataFrame:
    """searchActors -> a small candidate DataFrame (parquet-cacheable, no nesting)."""
    cands = [candidate_from_actor(a) for a in _search(member["full_name"], ua, th)]
    return pd.DataFrame(cands, columns=CAND_COLS)


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    """Discover handles for the current-Congress roster; write handles JSON + audit CSV."""
    res = LoaderResult(source="bluesky_resolve")
    ua = user_agent(cfg)
    net = (cfg.dataset.get("network", {}) or {}).get("bluesky_resolve", {}) or {}
    name_min = int(net.get("name_match_min", 88))

    try:
        roster = _fetch_roster(ua)
    except Exception as e:
        log.warning("bluesky_resolve: roster fetch failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res
    if limit:
        roster = roster[: int(limit)]

    th = throttle_from_cfg(cfg, "bluesky_search", name="bluesky_search")
    cache_dir = paths(cfg)["cache"] / "dataset" / "bluesky_search"
    data_dir = paths(cfg)["db"].parent

    handles: dict[str, str] = {}
    audit_rows: list[dict] = []
    for m in roster:
        cands_df = cached_fetch(cache_dir, m["bioguide_id"],
                                lambda m=m: _candidates_frame(m, ua, th))
        cands = cands_df.to_dict("records") if not cands_df.empty else []
        pick = pick_handle(m, cands, name_min=name_min)
        row = {"bioguide_id": m["bioguide_id"], "full_name": m["full_name"],
               "state": m.get("state"), "handle": None, "did": None,
               "display_name": None, "tier": None, "score": None,
               "n_candidates": len(cands)}
        if pick:
            handles[m["bioguide_id"]] = pick["handle"]
            row.update(handle=pick["handle"], did=pick["did"],
                       display_name=pick["display_name"], tier=pick["tier"],
                       score=round(pick["score"], 1))
        audit_rows.append(row)

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / HANDLES_FILENAME).write_text(json.dumps(handles, indent=2, sort_keys=True))
    pd.DataFrame(audit_rows, columns=AUDIT_COLS).to_csv(data_dir / AUDIT_FILENAME, index=False)

    res.staged("bluesky_handles", len(handles))
    res.status = "ok" if handles else "empty"
    tiers = pd.Series([r["tier"] for r in audit_rows]).value_counts(dropna=True).to_dict()
    res.notes = (f"resolved {len(handles)}/{len(roster)} members "
                 f"(tiers {tiers}); audit -> {AUDIT_FILENAME}; "
                 f"seed dataset.network.bluesky_handles to override")
    log.info(res.notes)
    return res
