"""Bluesky Jetstream listener — live posts from a curated DID list.

Jetstream (wss://jetstream.us-east.bsky.network/subscribe) is Bluesky's
free, no-auth JSON firehose. One subscription may filter on up to 100
collections and 10,000 DIDs; every event carries `time_us`, which doubles as
the resume cursor. We subscribe to `app.bsky.feed.post` creates for the
watched DIDs (news outlets by domain handle + tracked Congress members),
turn each into an Event, and keep the last cursor on disk so a restart
replays what was missed instead of dropping it.

The listener runs on a daemon thread (websockets' sync client), reconnects
with exponential backoff, and hands events to the WatchService through
`drain()` on the conductor's tick. `parse_frame` / `build_url` /
`resolve_handles` are pure (or take an injected getter) and unit-tested.
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from src.watch.events import Event

log = logging.getLogger("agent.watch.bluesky")

POST_COLLECTION = "app.bsky.feed.post"
RESOLVE_URL = "https://public.api.bsky.app/xrpc/com.atproto.identity.resolveHandle"
TITLE_CHARS = 140
CURSOR_FLUSH_EVERY = 100


def build_url(endpoint: str, dids: list[str], cursor: int | None = None) -> str:
    params = [("wantedCollections", POST_COLLECTION)] + [("wantedDids", d) for d in dids]
    if cursor is not None:
        params.append(("cursor", str(int(cursor))))
    return endpoint + "?" + urlencode(params)


def _iso(created: str | None) -> str | None:
    if not created:
        return None
    try:
        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def frame_time_us(raw: str) -> int | None:
    try:
        return int(json.loads(raw).get("time_us"))
    except (TypeError, ValueError, AttributeError):
        return None


def parse_frame(raw: str, handles: dict[str, str]) -> Event | None:
    """A Jetstream frame -> Event for a NEW post by a watched DID; else None."""
    try:
        f = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(f, dict) or f.get("kind") != "commit":
        return None
    did = f.get("did")
    handle = handles.get(did)
    if not handle:
        return None
    c = f.get("commit") or {}
    if c.get("operation") != "create" or c.get("collection") != POST_COLLECTION:
        return None
    rec = c.get("record") or {}
    text = (rec.get("text") or "").strip()
    if not text:
        return None
    rkey = c.get("rkey") or ""
    return Event(source="bluesky", kind="post", title=text[:TITLE_CHARS], text=text,
                 url=f"https://bsky.app/profile/{handle}/post/{rkey}",
                 published_at=_iso(rec.get("createdAt")),
                 meta={"did": did, "handle": handle, "time_us": f.get("time_us")})


def resolve_handles(handles: list[str], cache_path: Path, get_json, ua: str) -> dict[str, str]:
    """{did: handle} for the given handles via the public resolveHandle
    endpoint, cached as {handle: did} JSON so restarts cost no requests.
    Unresolvable handles are skipped (logged)."""
    cache_path = Path(cache_path)
    cache: dict[str, str] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text()) or {}
        except ValueError:
            cache = {}
    changed = False
    for h in handles or []:
        h = str(h).strip().lstrip("@")
        if not h or h in cache:
            continue
        st, j = get_json(f"{RESOLVE_URL}?handle={h}", ua, timeout=20)
        did = (j or {}).get("did") if st == 200 and isinstance(j, dict) else None
        if did:
            cache[h] = did
            changed = True
        else:
            log.warning("bluesky: could not resolve handle %r (status %s)", h, st)
    if changed:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True))
    return {did: h for h, did in cache.items() if h in {str(x).strip().lstrip("@") for x in handles}}


def _ssl_context():
    """The uv-built Python has no system CA store, so a default context fails
    TLS verification; certifi (a requests dependency, always installed) ships
    the Mozilla bundle."""
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:  # pragma: no cover
        return ssl.create_default_context()


def _default_connect(url: str):
    from websockets.sync.client import connect
    return connect(url, max_size=None, open_timeout=30, ssl=_ssl_context())


class JetstreamListener:
    def __init__(self, endpoint: str, dids: dict[str, str], cursor_path: Path,
                 connect_fn=None, backoff_s: float = 5.0, max_backoff_s: float = 60.0):
        self.endpoint = endpoint
        self.handles = dict(dids)               # did -> handle
        self.cursor_path = Path(cursor_path)
        self.connect_fn = connect_fn or _default_connect
        self.backoff_s = backoff_s
        self.max_backoff_s = max_backoff_s
        self.cursor: int | None = self._load_cursor()
        self._q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ws = None
        self.frames = 0

    # ---- cursor ----
    def _load_cursor(self) -> int | None:
        try:
            return int(self.cursor_path.read_text().strip())
        except (FileNotFoundError, ValueError):
            return None

    def _save_cursor(self) -> None:
        if self.cursor is None:
            return
        try:
            self.cursor_path.parent.mkdir(parents=True, exist_ok=True)
            self.cursor_path.write_text(f"{self.cursor}\n")
        except OSError as e:
            log.debug("cursor save failed: %s", e)

    # ---- lifecycle ----
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="jetstream", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=5)
        self._save_cursor()

    def drain(self) -> list[Event]:
        out: list[Event] = []
        while True:
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                return out

    # ---- loop ----
    def _run(self) -> None:
        backoff = self.backoff_s
        while not self._stop.is_set():
            url = build_url(self.endpoint, list(self.handles), self.cursor)
            try:
                with self.connect_fn(url) as ws:
                    self._ws = ws
                    backoff = self.backoff_s
                    log.info("jetstream connected (%d DIDs, cursor=%s)", len(self.handles), self.cursor)
                    for raw in ws:
                        if self._stop.is_set():
                            break
                        self._handle(raw)
            except Exception as e:
                if self._stop.is_set():
                    break
                log.warning("jetstream disconnected: %s — retry in %.0fs", e, backoff)
                self._save_cursor()
                time.sleep(backoff)
                backoff = min(backoff * 2 if backoff else self.backoff_s, self.max_backoff_s)
            finally:
                self._ws = None
        self._save_cursor()

    def _handle(self, raw) -> None:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        t = frame_time_us(raw)
        if t is not None:
            self.cursor = t
        self.frames += 1
        ev = parse_frame(raw, self.handles)
        if ev is not None:
            self._q.put(ev)
        if self.frames % CURSOR_FLUSH_EVERY == 0:
            self._save_cursor()
