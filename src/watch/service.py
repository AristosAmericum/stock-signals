"""WatchService — the conductor ticks it every minute.

Per tick: poll RSS (every `rss_interval_min`), GDELT (every
`gdelt_interval_min`, one throttled request per term), drain the Jetstream
listener; then `ingest` every Event: match tickers against the KB, compute
story velocity from the events table, assign a triage level, and record it
(deduplicated). Returns per-source counts for the daemon log. A failing
source never raises out of the tick.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.dataset.base import Throttle, get_json
from src.watch import gdelt as gdelt_mod
from src.watch import rss as rss_mod
from src.watch.bluesky_stream import JetstreamListener, resolve_handles
from src.watch.events import Event, cluster_key
from src.watch.tickers import TickerMatcher
from src.watch.triage import assign_level

log = logging.getLogger("agent.watch")

DEFAULT_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124 Safari/537.36")
GDELT_SLEEP_S = 5.0


class WatchService:
    def __init__(self, cfg, store, matcher: TickerMatcher, *, rss_poll=None,
                 gdelt_poll=None, listener=None):
        w = cfg.section("watch") or {}
        self.store = store
        self.matcher = matcher
        self.rss_poll = rss_poll or rss_mod.poll
        self.gdelt_poll = gdelt_poll or gdelt_mod.poll
        self.listener = listener
        self.ua = str(w.get("user_agent") or DEFAULT_UA)
        self.feeds = dict(w.get("rss_feeds") or {})
        self.terms = list(w.get("gdelt_terms") or [])
        self.rules = dict(w.get("level_rules") or {})
        self.rss_every = timedelta(minutes=float(w.get("rss_interval_min", 5)))
        self.gdelt_every = timedelta(minutes=float(w.get("gdelt_interval_min", 15)))
        self.velocity_window = timedelta(minutes=float(w.get("velocity_window_min", 30)))
        self._last_rss: datetime | None = None
        self._last_gdelt: datetime | None = None

    def start(self) -> None:
        if self.listener is not None:
            self.listener.start()

    def stop(self) -> None:
        if self.listener is not None and hasattr(self.listener, "stop"):
            self.listener.stop()

    # ---- polling ----
    def _due(self, last: datetime | None, every: timedelta, now: datetime) -> bool:
        return last is None or (now - last) >= every

    def tick(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        counts = {"rss": 0, "gdelt": 0, "bluesky": 0, "new": 0}
        if self.feeds and self._due(self._last_rss, self.rss_every, now):
            self._last_rss = now
            try:
                evs = self.rss_poll(self.feeds, self.ua)
                counts["rss"] = len(evs)
                counts["new"] += self.ingest(evs, now)
            except Exception:
                log.exception("rss poll failed")
        if self.terms and self._due(self._last_gdelt, self.gdelt_every, now):
            self._last_gdelt = now
            try:
                th = Throttle(sleep_seconds=GDELT_SLEEP_S, max_calls=len(self.terms), name="gdelt")
                evs = self.gdelt_poll(self.terms, self.ua, th)
                counts["gdelt"] = len(evs)
                counts["new"] += self.ingest(evs, now)
            except Exception:
                log.exception("gdelt poll failed")
        if self.listener is not None:
            try:
                evs = self.listener.drain()
                counts["bluesky"] = len(evs)
                counts["new"] += self.ingest(evs, now)
            except Exception:
                log.exception("bluesky drain failed")
        if counts["new"]:
            log.info("watch: %s", counts)
        return counts

    # ---- ingestion ----
    def ingest(self, events: list[Event], now: datetime) -> int:
        new = 0
        since = (now - self.velocity_window).isoformat()
        for ev in events:
            try:
                if not ev.tickers:
                    ev.tickers = self.matcher.match(" ".join(t for t in (ev.title, ev.text) if t))
                # +1 counts this event itself: the 3rd outlet on a story sees 3
                velocity = self.store.cluster_count(cluster_key(ev.title), since) + 1
                ev.level = assign_level(ev, velocity, self.rules)
                if self.store.record_event(ev, seen_at=now.isoformat()) is not None:
                    new += 1
            except Exception:
                log.exception("ingest failed for %r", ev.title[:80])
        return new


# --------------------------------------------------------------------------- #
# construction helpers (real I/O; build() in the daemon calls these)
# --------------------------------------------------------------------------- #
def build_dids(handles: list[str], member_handles_file: Path, cache_path: Path,
               get_json_fn=get_json, ua: str = DEFAULT_UA) -> dict[str, str]:
    """{did: handle} for the configured outlet handles + the tracked members'
    handles in data/bluesky_handles.json (bioguide -> handle), resolved
    through the cached resolver."""
    wanted = [str(h) for h in (handles or []) if h]
    p = Path(member_handles_file)
    if p.exists():
        try:
            members = json.loads(p.read_text()) or {}
            wanted += [str(h) for h in members.values() if h]
        except ValueError:
            log.warning("bluesky: %s unreadable — members skipped", p)
    if not wanted:
        return {}
    return resolve_handles(wanted, cache_path, get_json_fn, ua)


def build_listener(cfg) -> JetstreamListener | None:
    w = cfg.section("watch") or {}
    b = w.get("bluesky") or {}
    if not b.get("enabled", True):
        return None
    dids = build_dids(list(b.get("handles") or []),
                      cfg.path(b.get("member_handles_file", "data/bluesky_handles.json")),
                      cfg.path(b.get("dids_cache", "data/watch_dids.json")),
                      ua=str(w.get("user_agent") or DEFAULT_UA))
    if not dids:
        log.warning("bluesky: no DIDs resolved — listener disabled")
        return None
    return JetstreamListener(str(b.get("endpoint", "wss://jetstream.us-east.bsky.network/subscribe")),
                             dids, cfg.path(b.get("cursor_file", "data/jetstream.cursor")))


def build_service(cfg, store) -> WatchService | None:
    from src.dataset.base import paths
    w = cfg.section("watch") or {}
    if not w.get("enabled", False):
        return None
    matcher = TickerMatcher.from_kb(paths(cfg)["db"])
    listener = build_listener(cfg)
    svc = WatchService(cfg, store, matcher, listener=listener)
    log.info("watch: %d feeds, %d gdelt terms, bluesky=%s, %d KB names",
             len(svc.feeds), len(svc.terms), listener is not None, len(matcher.names))
    return svc
