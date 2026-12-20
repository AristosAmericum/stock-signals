"""Jetstream listener (src/watch/bluesky_stream.py): URL building, frame
parsing, cached handle->DID resolution, and the listener thread with an
injected connection (no network)."""
import json
import threading
from pathlib import Path

from src.watch.bluesky_stream import (JetstreamListener, build_url, parse_frame,
                                      resolve_handles)

DID = "did:plc:uewxgchsjy4kmtu7dcxa77us"
HANDLES = {DID: "bloomberg.com"}


def _frame(op="create", collection="app.bsky.feed.post", did=DID, kind="commit", time_us=1000,
           text="Tariffs hit chipmakers", rkey="3k2abc"):
    f = {"did": did, "time_us": time_us, "kind": kind}
    if kind == "commit":
        f["commit"] = {"rev": "x", "operation": op, "collection": collection, "rkey": rkey,
                       "record": {"$type": collection, "text": text,
                                  "createdAt": "2026-09-06T18:30:00.000Z"}}
    return json.dumps(f)


def test_build_url():
    u = build_url("wss://jetstream.us-east.bsky.network/subscribe", [DID, "did:plc:b"], cursor=42)
    assert u.startswith("wss://jetstream.us-east.bsky.network/subscribe?")
    assert "wantedCollections=app.bsky.feed.post" in u
    assert u.count("wantedDids=") == 2 and "cursor=42" in u
    assert "cursor" not in build_url("wss://x/subscribe", [DID])


def test_parse_frame_post():
    ev = parse_frame(_frame(), HANDLES)
    assert ev is not None
    assert ev.source == "bluesky" and ev.kind == "post"
    assert ev.title == "Tariffs hit chipmakers" and ev.text == "Tariffs hit chipmakers"
    assert ev.url == f"https://bsky.app/profile/bloomberg.com/post/3k2abc"
    assert ev.published_at == "2026-09-06T18:30:00+00:00"
    assert ev.meta == {"did": DID, "handle": "bloomberg.com", "time_us": 1000}


def test_parse_frame_filters():
    assert parse_frame(_frame(op="delete"), HANDLES) is None
    assert parse_frame(_frame(collection="app.bsky.feed.like"), HANDLES) is None
    assert parse_frame(_frame(kind="identity"), HANDLES) is None
    assert parse_frame(_frame(did="did:plc:stranger"), HANDLES) is None
    assert parse_frame("not json", HANDLES) is None
    assert parse_frame(_frame(text=""), HANDLES) is None
    long = parse_frame(_frame(text="x" * 300), HANDLES)
    assert len(long.title) == 140 and len(long.text) == 300


def test_resolve_handles_caches(tmp_path):
    cache = tmp_path / "dids.json"
    calls = []

    def get_json(url, ua, headers=None, timeout=45):
        calls.append(url)
        if "bad.example" in url:
            return 400, {"error": "InvalidRequest"}
        h = url.split("handle=")[1]
        return 200, {"did": f"did:plc:{h.replace('.', '')}"}

    out = resolve_handles(["bloomberg.com", "bad.example"], cache, get_json, ua="UA")
    assert out == {"did:plc:bloombergcom": "bloomberg.com"}
    assert len(calls) == 2
    out2 = resolve_handles(["bloomberg.com", "reuters.com"], cache, get_json, ua="UA")
    assert out2 == {"did:plc:bloombergcom": "bloomberg.com", "did:plc:reuterscom": "reuters.com"}
    assert len(calls) == 3                                # bloomberg served from cache
    assert json.loads(cache.read_text())["bloomberg.com"] == "did:plc:bloombergcom"


class FakeSocket:
    def __init__(self, frames):
        self.frames = frames
        self.closed = False

    def __iter__(self):
        yield from self.frames

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.closed = True

    def close(self):
        self.closed = True


def test_listener_drains_and_persists_cursor(tmp_path):
    frames = [_frame(time_us=1), _frame(op="delete", time_us=2), _frame(time_us=3, rkey="r3")]
    urls = []
    done = threading.Event()

    def connect(url):
        urls.append(url)
        if len(urls) > 1:
            done.set()
            raise RuntimeError("stop")            # second connect: stop the loop
        return FakeSocket(frames)

    lst = JetstreamListener("wss://x/subscribe", HANDLES, tmp_path / "cursor",
                            connect_fn=connect, backoff_s=0)
    lst.start()
    done.wait(5)
    lst.stop()
    evs = lst.drain()
    assert [e.url.rsplit("/", 1)[1] for e in evs] == ["3k2abc", "r3"]
    assert lst.cursor == 3
    assert Path(tmp_path / "cursor").read_text().strip() == "3"
    assert "cursor=3" in urls[1]                    # reconnect resumes from the last cursor
    assert lst.drain() == []
