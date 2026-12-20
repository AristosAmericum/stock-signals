"""Read-only check of the Bluesky interaction-graph layer (no key, no auth).

Resolves Bluesky handles from the congress-legislators social feed, picks the
first one, pulls a page of its author feed from the public AT Protocol AppView,
and prints the interaction edges (reply/repost/mention) the loader would stage.
Confirms the live JSON shape before a full build. Makes NO trades.

    python scripts/smoke_bluesky.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config
from src.data.congress_gov import SOCIAL_MEDIA_URL
from src.dataset import bluesky, members
from src.dataset.base import get_yaml, user_agent


def main() -> int:
    cfg = load_config()
    ua = user_agent(cfg)

    print("== bluesky handles (congress-legislators feed + config map) ==")
    social = get_yaml(SOCIAL_MEDIA_URL, ua)
    feed_handles = members.social_frame(social).query("platform == 'bluesky'")
    cfg_map = (cfg.dataset.get("network", {}) or {}).get("bluesky_handles", {}) or {}
    print(f"feed bluesky handles: {len(feed_handles)} (feed carries none today)")
    print(f"config bluesky_handles: {len(cfg_map)}")

    # smoke uses all sources; the loader restricts to the top-20 traders
    everyone = set(members.social_frame(social)["bioguide_id"]) | set(cfg_map)
    handles = bluesky.handles_for(everyone, social, cfg_map)
    if not handles:
        print("\n  No Bluesky handles available. Seed dataset.network.bluesky_handles\n"
              "  with {bioguide_id: handle} for the top-20 traders, then re-run.")
        return 0

    bio, handle = handles[0]
    print(f"\n== author feed for @{handle} ({bio}) ==")
    from src.dataset.base import Throttle
    feed = bluesky._fetch_feed(handle, ua, Throttle(sleep_seconds=0.5, max_calls=2),
                               max_pages=2, cutoff="2000-01-01")
    print(f"feed items pulled: {len(feed)}")
    edges = bluesky.edges_from_feed(bio, feed)
    print(f"interaction edges extracted: {len(edges)}")
    for e in edges[:15]:
        print(f"  {e['date']}  {e['kind']:8s} -> {e['counterparty_id']}"
              + (f" (@{e['counterparty_name']})" if e['counterparty_name'] else ""))
    print("\nDone (read-only).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
