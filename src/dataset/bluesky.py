"""Loader: Bluesky feeds -> `member_interactions` (edges) + `member_posts` (stream).

For each seeded member, pull their recent author feed from the FREE public AT
Protocol AppView (no key, no auth) ONCE and stage two tables from it:
  member_interactions  the people they interact with — replies (-> parent
                       author), reposts (-> reposted author), @-mentions —
                       each dated, feeding the member_contacts rollup
  member_posts         the posts themselves (text/timestamps/engagement) for
                       the dashboard's twitter-style Stream view

NOTE: the congress-legislators social feed does NOT carry Bluesky handles (only
twitter/facebook/youtube/instagram/mastodon as of this writing), so handles are
read primarily from the operator-curated `dataset.network.bluesky_handles` map;
the feed path stays for when it adds them. Curated handles are pulled even when
the Quiver top-traders pull is empty/gated — seeding a handle means you want it.

Counterparties are keyed by DID (handles churn; DIDs don't). Follow edges are
deferred — the public AppView's getFollows has no clean per-edge timestamp, so it
can't feed the timing rollup; noted as a gap. The pure `edges_from_feed` /
`posts_from_feed` transforms are split from the paginated fetch so they
unit-test on a feed fixture.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import pandas as pd

from src.data.congress_gov import SOCIAL_MEDIA_URL
from src.dataset import members
from src.dataset.base import (
    INTERACTION_COLS,
    LoaderResult,
    cached_fetch,
    get_json,
    get_yaml,
    now_iso,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)
from src.dataset.trades import top_traders_from_cfg

log = logging.getLogger("agent.dataset.bluesky")

BSKY = "https://public.api.bsky.app/xrpc"

# member_posts staging columns; uid is computed at merge from
# (bioguide_id, uri, is_repost) so loaders never set it.
POST_COLS = ["bioguide_id", "handle", "author_did", "author_handle", "uri",
             "text", "created_at", "is_repost", "reply_count", "repost_count",
             "like_count", "quote_count", "ingested_at"]


def _did_from_uri(uri) -> str | None:
    """AT-URI -> the authoring DID. 'at://did:plc:abc/app.bsky.feed.post/k' -> did:plc:abc."""
    if isinstance(uri, str) and uri.startswith("at://"):
        return uri[len("at://"):].split("/", 1)[0] or None
    return None


def _edge(bio: str, kind: str, cp_id: str, cp_name, date) -> dict:
    return {
        "bioguide_id": bio, "source": "bluesky", "kind": kind,
        "counterparty_type": "handle", "counterparty_id": cp_id,
        "counterparty_name": cp_name, "date": date, "ticker": None, "detail": None,
    }


def edges_from_feed(member_bio: str, feed: list, owner_did: str | None = None) -> list[dict]:
    """getAuthorFeed `feed` items -> interaction edge rows for one member.

    reply  -> parent post author (DID parsed from the reply's parent AT-URI)
    repost -> the reposted post's author (post.author, present on the item)
    mention-> each richtext facet#mention's DID

    Edges back to the member themselves are dropped; `owner_did` is inferred from
    the first non-repost post's author when not supplied.
    """
    if owner_did is None:
        for item in feed or []:
            if not (item or {}).get("reason"):
                owner_did = (((item.get("post") or {}).get("author")) or {}).get("did")
                if owner_did:
                    break
    rows: list[dict] = []
    for item in feed or []:
        post = (item or {}).get("post") or {}
        record = post.get("record") or {}
        created = (record.get("createdAt") or post.get("indexedAt") or "")[:10] or None
        reason = item.get("reason") or {}
        if str(reason.get("$type", "")).endswith("reasonRepost"):
            author = post.get("author") or {}
            did = author.get("did")
            if did and did != owner_did:
                rows.append(_edge(member_bio, "repost", did, author.get("handle"),
                                  (reason.get("indexedAt") or created or "")[:10] or None))
            continue  # a repost item is not the member's own authored post
        parent_did = _did_from_uri(((record.get("reply") or {}).get("parent") or {}).get("uri"))
        if parent_did and parent_did != owner_did:
            rows.append(_edge(member_bio, "reply", parent_did, None, created))
        for facet in record.get("facets") or []:
            for feat in (facet or {}).get("features") or []:
                did = feat.get("did")
                if str(feat.get("$type", "")).endswith("facet#mention") and did and did != owner_did:
                    rows.append(_edge(member_bio, "mention", did, None, created))
    return rows


def handles_for(top: set, social: list, cfg_map: dict | None,
                resolved_map: dict | None = None) -> list[tuple[str, str]]:
    """(bioguide, handle) pairs to pull feeds for.

    The congress-legislators social feed carries NO Bluesky handles, so handles
    come from (a) `bluesky_resolve`'s auto-discovered `resolved_map` and (b) the
    operator-curated `dataset.network.bluesky_handles` map. Feed-derived handles
    (kept for when the feed adds them) are restricted to `top`; resolved and
    curated handles are NOT (they must work when the Quiver top-traders pull is
    empty/gated). Precedence low->high: feed < resolved < curated.
    """
    out: dict[str, str] = {}
    sf = members.social_frame(social)
    sf = sf[(sf["platform"] == "bluesky") & (sf["bioguide_id"].isin(top))]
    for bio, handle in sf[["bioguide_id", "handle"]].itertuples(index=False, name=None):
        if handle:
            out[str(bio)] = str(handle)
    for bio, handle in (resolved_map or {}).items():
        if handle:
            out[str(bio)] = str(handle)  # auto-discovered, unrestricted
    for bio, handle in (cfg_map or {}).items():
        if handle:
            out[str(bio)] = str(handle)  # curated map wins on conflict
    return sorted(out.items())


def load_resolved_handles(cfg) -> dict:
    """{bioguide: handle} from bluesky_resolve's data/bluesky_handles.json ({} if absent)."""
    path = paths(cfg)["db"].parent / "bluesky_handles.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            log.warning("bluesky: %s did not contain a JSON object — ignoring", path)
            return {}
        return {str(k): str(v) for k, v in data.items() if v}
    except Exception as e:
        log.warning("bluesky: could not read %s: %s", path, e)
        return {}


def posts_from_feed(member_bio: str, handle: str, feed: list) -> list[dict]:
    """getAuthorFeed `feed` items -> `member_posts` rows for one member's stream.

    Authored posts keep their record text + createdAt; a repost keeps the
    ORIGINAL author/text but is stamped with the repost time (reason.indexedAt)
    so the stream orders by when the member surfaced it. Junk items are skipped.
    """
    stamp = now_iso()
    rows: list[dict] = []
    for item in feed or []:
        if not isinstance(item, dict):
            continue
        post = item.get("post") or {}
        record = post.get("record") or {}
        author = post.get("author") or {}
        reason = item.get("reason") or {}
        is_repost = int(str(reason.get("$type", "")).endswith("reasonRepost"))
        created = (reason.get("indexedAt") if is_repost else None) \
            or record.get("createdAt") or post.get("indexedAt")
        if not post.get("uri") or not created:
            continue
        rows.append({
            "bioguide_id": member_bio, "handle": handle,
            "author_did": author.get("did"), "author_handle": author.get("handle"),
            "uri": post.get("uri"), "text": record.get("text"),
            "created_at": str(created), "is_repost": is_repost,
            "reply_count": post.get("replyCount"), "repost_count": post.get("repostCount"),
            "like_count": post.get("likeCount"), "quote_count": post.get("quoteCount"),
            "ingested_at": stamp,
        })
    return rows


def _oldest_date(page: list) -> str | None:
    dates = [((((i or {}).get("post") or {}).get("record") or {}).get("createdAt") or "")[:10]
             for i in page or []]
    dates = [d for d in dates if d]
    return min(dates) if dates else None


def _fetch_feed(handle: str, ua: str, th, max_pages: int, cutoff: str) -> list:
    """Paginate getAuthorFeed for one handle, stopping at the lookback window or
    the per-member page cap. Each page is one throttled call."""
    feed: list = []
    cursor = None
    for _ in range(max_pages):
        if not th.acquire():
            break
        url = f"{BSKY}/app.bsky.feed.getAuthorFeed?actor={quote(handle)}&limit=100"
        if cursor:
            url += f"&cursor={quote(cursor)}"
        st, j = get_json(url, ua)
        if st != 200 or not isinstance(j, dict):
            break
        page = j.get("feed") or []
        feed += page
        cursor = j.get("cursor")
        oldest = _oldest_date(page)
        if not cursor or not page or (oldest and oldest < cutoff):
            break
    return feed


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source="bluesky")
    net = cfg.dataset.get("network", {}) or {}
    n = int(net.get("top_traders_n", 20))
    lookback = int(net.get("social_lookback_days", 365))
    max_pages = int(net.get("bluesky_max_pages_per_member", 5))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback)).strftime("%Y-%m-%d")
    ua = user_agent(cfg)

    # Best-effort: an empty/gated Quiver pull only loses the FEED-derived handles;
    # curated dataset.network.bluesky_handles must still be fetched.
    try:
        top = set(top_traders_from_cfg(cfg, n))
    except Exception as e:
        log.warning("bluesky: top-traders pull failed (%s) — curated handles only", e)
        top = set()
    try:
        social = get_yaml(SOCIAL_MEDIA_URL, ua)
    except Exception as e:
        log.warning("bluesky: social feed fetch failed: %s", e)
        res.status, res.notes = "error", str(e)
        return res

    handles = handles_for(top, social, net.get("bluesky_handles", {}) or {},
                          resolved_map=load_resolved_handles(cfg))
    if limit:
        handles = handles[: int(limit)]
    if not handles:
        res.status = "empty"
        res.notes = ("no Bluesky handles — the congress-legislators feed carries "
                     "none; seed dataset.network.bluesky_handles {bioguide: handle}")
        log.warning(res.notes)
        write_staging(p["staging"], "bluesky", "member_interactions",
                      pd.DataFrame(columns=INTERACTION_COLS))
        write_staging(p["staging"], "bluesky", "member_posts",
                      pd.DataFrame(columns=POST_COLS))
        return res

    th = throttle_from_cfg(cfg, "bluesky", name="bluesky")
    cache_edges = p["cache"] / "dataset" / "bluesky_feed"
    cache_posts = p["cache"] / "dataset" / "bluesky_posts"
    edge_frames: list[pd.DataFrame] = []
    post_frames: list[pd.DataFrame] = []
    for bio, handle in handles:
        # One feed fetch feeds BOTH tables; the memo keeps a same-day cache miss
        # on one of the two parquets from re-hitting the network.
        memo: dict = {}

        def _feed(handle=handle, memo=memo):
            if "f" not in memo:
                memo["f"] = _fetch_feed(handle, ua, th, max_pages, cutoff)
            return memo["f"]

        edges = cached_fetch(cache_edges, bio, lambda bio=bio: pd.DataFrame(
            edges_from_feed(bio, _feed()), columns=INTERACTION_COLS))
        if not edges.empty:
            edges = edges[edges["date"].isna() | (edges["date"] >= cutoff)]
            edge_frames.append(edges)
        posts = cached_fetch(cache_posts, bio, lambda bio=bio, handle=handle: pd.DataFrame(
            posts_from_feed(bio, handle, _feed()), columns=POST_COLS))
        if not posts.empty:
            posts = posts[posts["created_at"].str[:10] >= cutoff]
            post_frames.append(posts)

    edges_df = (pd.concat(edge_frames, ignore_index=True).drop_duplicates()
                if edge_frames else pd.DataFrame(columns=INTERACTION_COLS))
    posts_df = (pd.concat(post_frames, ignore_index=True)
                .drop_duplicates(subset=["bioguide_id", "uri", "is_repost"], keep="last")
                if post_frames else pd.DataFrame(columns=POST_COLS))
    write_staging(p["staging"], "bluesky", "member_interactions", edges_df)
    write_staging(p["staging"], "bluesky", "member_posts", posts_df)
    res.staged("member_interactions", len(edges_df))
    res.staged("member_posts", len(posts_df))
    res.status = "ok" if (len(edges_df) or len(posts_df)) else "empty"
    res.notes = (f"bluesky edges+posts for {len(handles)} handles "
                 f"(top-{len(top)} feed-derived + curated); follow-edges deferred")
    return res
