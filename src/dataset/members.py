"""Loader: the Congress-members anchor (members + committees + social).

Source is the free, no-key `unitedstates/congress-legislators` project, keyed by
the same BioGuide ID Quiver stamps on every congressional trade — so members
join to their trades, holdings, committees, and donors with zero name matching.

Three staged tables:
  members            <- legislators-current.yaml (party/chamber/state/district/terms)
  member_committees  <- CongressGovClient.committee_map() (no key)
  member_social      <- legislators-social-media.yaml (twitter/bluesky/instagram/...)

Pure transforms (`members_from_legislators`, `committees_frame`, `social_frame`)
are split from the fetch so they unit-test on fixtures with no network.
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd

from src.data.congress_gov import (
    LEGISLATORS_URL,
    SOCIAL_MEDIA_URL,
    CongressGovClient,
)
from src.dataset.base import (
    LoaderResult,
    get_yaml,
    now_iso,
    paths,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.members")

# Long party names (legislators feed) -> the single-letter code we store.
_PARTY = {"Democrat": "D", "Republican": "R", "Independent": "I"}
# Social platforms we keep, in priority order (the feed may carry others).
_SOCIAL_PLATFORMS = ("twitter", "bluesky", "instagram", "facebook", "youtube")


def _year(s) -> int | None:
    try:
        return int(str(s)[:4])
    except (TypeError, ValueError):
        return None


def _party_letter(p) -> str | None:
    if not p:
        return None
    return _PARTY.get(str(p), str(p)[:1].upper())


def members_from_legislators(legislators: list) -> pd.DataFrame:
    """legislators-current.yaml -> the `members` frame (one row per BioGuide).

    The LAST term is the member's current seat (chamber/state/district/party);
    the FIRST term's start dates first_elected and years_serving.
    """
    rows = []
    today_year = date.today().year
    for L in legislators or []:
        ids = L.get("id", {}) or {}
        bio = ids.get("bioguide")
        if not bio:
            continue
        name = L.get("name", {}) or {}
        biog = L.get("bio", {}) or {}
        terms = L.get("terms", []) or []
        last = terms[-1] if terms else {}
        first = terms[0] if terms else {}
        chamber = {"sen": "S", "rep": "H"}.get(last.get("type"))
        start_year = _year(first.get("start"))
        district = last.get("district")
        rows.append({
            "bioguide_id": bio,
            "first_name": name.get("first"),
            "last_name": name.get("last"),
            "full_name": name.get("official_full")
            or " ".join(x for x in (name.get("first"), name.get("last")) if x) or None,
            "party": _party_letter(last.get("party")),
            "chamber": chamber,
            "state": last.get("state"),
            "district": None if district is None else str(district),
            "term_start": last.get("start"),
            "first_elected": first.get("start"),
            "years_serving": (today_year - start_year) if start_year else None,
            "in_office": 1,
            "birthday": biog.get("birthday"),
            "gender": biog.get("gender"),
            "source": "congress-legislators",
            "updated_at": now_iso(),
        })
    return pd.DataFrame(rows)


def committees_frame(committee_map: dict) -> pd.DataFrame:
    """{bioguide -> set(committee names)} -> tidy (bioguide_id, committee, role)."""
    rows = [{"bioguide_id": b, "committee": c, "role": None}
            for b, names in (committee_map or {}).items() for c in sorted(names or [])]
    return pd.DataFrame(rows, columns=["bioguide_id", "committee", "role"])


def social_frame(social_media: list) -> pd.DataFrame:
    """legislators-social-media.yaml -> (bioguide_id, platform, handle) rows."""
    rows = []
    for s in social_media or []:
        bio = (s.get("id", {}) or {}).get("bioguide")
        if not bio:
            continue
        soc = s.get("social", {}) or {}
        for plat in _SOCIAL_PLATFORMS:
            handle = soc.get(plat)
            if handle:
                rows.append({"bioguide_id": bio, "platform": plat, "handle": str(handle)})
    return pd.DataFrame(rows, columns=["bioguide_id", "platform", "handle"])


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    """Fetch the three member feeds, stage members/committees/social."""
    p = paths(cfg)
    ua = user_agent(cfg)
    res = LoaderResult(source="members")
    try:
        legislators = get_yaml(LEGISLATORS_URL, ua)
        social = get_yaml(SOCIAL_MEDIA_URL, ua)
    except Exception as e:
        log.warning("members: legislators feed fetch failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res

    members = members_from_legislators(legislators)
    if limit:
        members = members.head(int(limit))
    keep = set(members["bioguide_id"]) if not members.empty else set()

    committee_map = {}
    try:  # no-key public YAML, daily-cached as parquet inside the client
        committee_map = CongressGovClient(cfg.secrets.congress_gov_key, p["cache"]).committee_map()
    except Exception as e:
        log.warning("members: committee map unavailable: %s", e)
    committees = committees_frame(committee_map)
    socials = social_frame(social)
    if keep:  # respect --limit across the child tables too
        committees = committees[committees["bioguide_id"].isin(keep)]
        socials = socials[socials["bioguide_id"].isin(keep)]

    for table, df in (("members", members), ("member_committees", committees),
                      ("member_social", socials)):
        write_staging(p["staging"], "members", table, df)
        res.staged(table, len(df))
    res.status = "ok" if not members.empty else "empty"
    return res
