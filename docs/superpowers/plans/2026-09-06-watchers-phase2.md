# Watchers + Events (Phase 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (user directive: single agent, no subagents). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Continuously watch news RSS, GDELT and a curated Bluesky DID list, land every hit as a deduplicated `events` row with a 1–5 triage level, and expose the stream through the API + an Events tab — the trigger side of the research ladder.

**Architecture:** `src/watch/` holds pure parsers (RSS, GDELT, Jetstream frames), a ticker matcher over the KB `securities` table, rule-based triage, and a `WatchService` the conductor ticks every minute (RSS every 5 min, GDELT every 15 min at 1 req/5 s, Jetstream drained from a listener thread). Events live in `agent.sqlite`; loader completions add `data_landed` events. Nothing here trades or calls an LLM.

**Tech Stack:** stdlib (`xml.etree`, `hashlib`, `threading`, `queue`), `websockets` 16 (already installed; `websockets.sync.client`), `requests` (already used by `src/dataset/base.py`), FastAPI, React/Vite client.

**Spec:** `docs/superpowers/specs/2026-09-06-conductor-consequence-engine-design.md` §5 (data flow), §7 (`events` table), §9 (triage base levels).

## Global Constraints

- Network-free tests: every fetcher is injectable; parsers take text/JSON fixtures.
- GDELT: 1 request per 5 s (`src/dataset/base.Throttle(sleep_seconds=5)`); RSS: browser UA for CNBC; Bluesky: Jetstream only (no auth), ≤10,000 DIDs.
- No new pip dependencies (RSS parsed with `xml.etree`).
- Events are data, not instructions: text is stored verbatim but never executed or templated into commands.
- Commit after every task; full suite green before each commit (`set -o pipefail`).

---

### Task 1: `events` table + `Event` model + Store methods

**Files:**
- Create: `src/watch/__init__.py`, `src/watch/events.py`
- Modify: `src/storage/db.py` (SCHEMA + `record_event`, `list_events`, `cluster_count`, `update_event`; `record_job_run` gains `rows`)
- Test: `tests/test_watch_events.py`

**Interfaces (produces):**
```python
@dataclass
class Event:
    source: str; kind: str; title: str
    url: str | None = None; text: str | None = None; published_at: str | None = None
    tickers: list[str] = []; entities: list[str] = []; level: int | None = None; meta: dict = {}
def normalize_title(title: str) -> str          # lowercase, collapse whitespace, strip punctuation
def text_hash(ev: Event) -> str                 # sha1 of url (normalized) if present, else normalized title
def cluster_key(title: str) -> str              # '|'.join(sorted 6 longest alpha words, lowercase)
Store.record_event(ev: Event, seen_at: str | None = None) -> int | None   # None on duplicate
Store.list_events(limit=100, level_min=1, status=None, since=None) -> list[dict]
Store.cluster_count(cluster_key: str, since: str) -> int
Store.update_event(event_id: int, *, status=None, level=None, study_id=None) -> None
Store.record_job_run(..., slot_day=None, rows: int | None = None)   # rows folded into notes
```

- [ ] **Step 1: Write the failing tests** (`tests/test_watch_events.py`)

```python
from datetime import datetime, timedelta, timezone
from src.storage.db import Store
from src.watch.events import Event, cluster_key, normalize_title, text_hash

def test_hash_prefers_url_and_normalizes():
    a = Event("rss:cnn", "article", "Tariffs Hit!", url="https://x.com/a?utm=1")
    b = Event("rss:fox", "article", "tariffs   hit", url="https://x.com/a")
    assert text_hash(a) == text_hash(b)                     # url wins, utm stripped
    c = Event("gdelt", "article", "Tariffs hit!"); d = Event("rss:nbc", "article", "tariffs HIT")
    assert text_hash(c) == text_hash(d)                     # title fallback normalized
    assert text_hash(a) != text_hash(c)

def test_cluster_key_is_order_insensitive_and_bounded():
    k1 = cluster_key("White House announces new tariffs on Chinese semiconductors today")
    k2 = cluster_key("New Chinese semiconductor tariffs announced by the White House")
    assert k1.split("|") and len(k1.split("|")) <= 6
    assert set(k1.split("|")) & set(k2.split("|")) >= {"semiconductor", "tariffs", "chinese"} or \
           len(set(k1.split("|")) & set(k2.split("|"))) >= 3

def test_store_records_dedupes_and_lists(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    ev = Event("rss:cnn", "article", "Tariffs hit", url="https://x.com/a", tickers=["NVDA"], level=3)
    eid = store.record_event(ev)
    assert isinstance(eid, int)
    assert store.record_event(ev) is None                   # duplicate
    rows = store.list_events(limit=10)
    assert rows[0]["id"] == eid and rows[0]["tickers"] == ["NVDA"] and rows[0]["level"] == 3
    assert rows[0]["status"] == "new" and rows[0]["cluster_key"]
    assert store.list_events(level_min=4) == []
    store.update_event(eid, status="studied", study_id=7, level=4)
    r = store.list_events(status="studied")[0]
    assert r["study_id"] == 7 and r["level"] == 4

def test_cluster_count_window(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    now = datetime(2026, 9, 8, 14, 0, tzinfo=timezone.utc)
    for i, src in enumerate(("rss:cnn", "rss:fox", "gdelt")):
        store.record_event(Event(src, "article", f"Tariffs hit chips {i}", url=f"https://{src}/x"),
                           seen_at=(now - timedelta(minutes=5 * i)).isoformat())
    key = cluster_key("Tariffs hit chips 0")
    assert store.cluster_count(key, (now - timedelta(minutes=30)).isoformat()) == 3
    assert store.cluster_count(key, (now - timedelta(minutes=2)).isoformat()) == 1

def test_job_run_rows_folded_into_notes(tmp_path):
    store = Store(tmp_path / "a.sqlite")
    store.record_job_run("trades", "2026-09-08T10:00:00+00:00", "2026-09-08T10:00:05+00:00", "ok", None, rows=42)
    import sqlite3
    notes = sqlite3.connect(store.db_path).execute("SELECT notes FROM job_runs").fetchone()[0]
    assert "rows=42" in notes
```

- [ ] **Step 2: Run** `pytest tests/test_watch_events.py -q` → FAIL (`No module named 'src.watch'`).

- [ ] **Step 3: Implement**

`src/watch/events.py`:
```python
"""Event model shared by every watcher + the events table writer."""
from __future__ import annotations
import hashlib, re
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

_WS = re.compile(r"\s+"); _PUNCT = re.compile(r"[^\w\s$]"); _WORD = re.compile(r"[a-z]{3,}")
_TRACKING = ("utm_", "fbclid", "gclid", "ref", "ncid", "cmpid")

@dataclass
class Event:
    source: str            # rss:<feed> | gdelt | bluesky | data_landed:<loader>
    kind: str              # article | post | data_landed
    title: str
    url: str | None = None
    text: str | None = None
    published_at: str | None = None
    tickers: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    level: int | None = None
    meta: dict = field(default_factory=dict)

def normalize_title(title: str) -> str:
    return _WS.sub(" ", _PUNCT.sub("", (title or "").lower())).strip()

def normalize_url(url: str) -> str:
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(_TRACKING)]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(q), ""))

def text_hash(ev: Event) -> str:
    key = normalize_url(ev.url) if ev.url else "t:" + normalize_title(ev.title)
    return hashlib.sha1(key.encode()).hexdigest()

def cluster_key(title: str) -> str:
    words = sorted(set(_WORD.findall(normalize_title(title))), key=lambda w: (-len(w), w))[:6]
    return "|".join(sorted(words))
```

`db.py` SCHEMA addition:
```sql
CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT NOT NULL,
    kind         TEXT NOT NULL,
    level        INTEGER NOT NULL DEFAULT 1,
    title        TEXT NOT NULL,
    url          TEXT,
    text         TEXT,
    text_hash    TEXT NOT NULL UNIQUE,
    cluster_key  TEXT,
    tickers      TEXT NOT NULL DEFAULT '[]',
    entities     TEXT NOT NULL DEFAULT '[]',
    meta         TEXT NOT NULL DEFAULT '{}',
    published_at TEXT,
    seen_at      TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'new',   -- new | queued | studied | ignored
    study_id     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_events_seen ON events(seen_at);
CREATE INDEX IF NOT EXISTS idx_events_cluster ON events(cluster_key, seen_at);
CREATE INDEX IF NOT EXISTS idx_events_status ON events(status, level);
```
Store methods: `record_event` = `INSERT OR IGNORE` keyed on `text_hash`, returns `lastrowid` when `rowcount == 1` else None; `list_events` parses `tickers/entities/meta` JSON, orders `seen_at DESC, id DESC`; `cluster_count` = `COUNT(*) WHERE cluster_key=? AND seen_at>=?`; `update_event` builds a SET from the non-None kwargs. `record_job_run(..., rows=None)`: `notes = f"{notes or ''} rows={rows}".strip()` when rows is not None.

- [ ] **Step 4: Run** the file → PASS. **Step 5: Commit** `feat(watch): events table + Event model`.

---

### Task 2: Ticker matcher over the KB

**Files:** Create `src/watch/tickers.py`; Test `tests/test_watch_tickers.py`.

**Interfaces:** `TickerMatcher(tickers: set[str], names: dict[str, str])`, `.match(text: str) -> list[str]` (sorted, unique), `TickerMatcher.clean_name(name) -> str | None`, `TickerMatcher.from_kb(db_path) -> TickerMatcher` (read-only `mode=ro`; `securities.ticker`, `securities.name`).

- [ ] **Step 1: Tests**
```python
from src.watch.tickers import TickerMatcher
M = TickerMatcher({"NVDA", "AAPL", "JPM", "IT", "A", "GO", "TGT"},
                  {"nvidia": "NVDA", "apple": "AAPL", "jpmorgan chase": "JPM", "target": "TGT"})
def test_cashtags_and_bare_tickers():
    assert M.match("$NVDA rips as AAPL lags") == ["AAPL", "NVDA"]
def test_stoplist_blocks_english_words():
    assert M.match("IT is time to GO for A walk") == []          # bare 1-2 letter / stop words never match
def test_company_names_word_boundaries():
    assert M.match("Nvidia and JPMorgan Chase announce a pact") == ["JPM", "NVDA"]
    assert M.match("pineapple season") == []                       # 'apple' not a whole word
    assert M.match("the target is unclear") == []                  # generic single word blocked
    assert M.match("Target Corp misses") == ["TGT"]                 # 'target corp' form allowed
def test_clean_name():
    assert TickerMatcher.clean_name("NVIDIA CORP") == "nvidia"
    assert TickerMatcher.clean_name("Apple Inc.") == "apple"
    assert TickerMatcher.clean_name("JPMORGAN CHASE & CO") == "jpmorgan chase"
    assert TickerMatcher.clean_name("EXXON MOBIL CORP") == "exxon mobil"
    assert TickerMatcher.clean_name("The") is None
def test_from_kb(tmp_path):
    import sqlite3
    db = tmp_path / "ref.sqlite"; con = sqlite3.connect(db)
    con.execute("CREATE TABLE securities (ticker TEXT, name TEXT)")
    con.executemany("INSERT INTO securities VALUES (?,?)", [("NVDA", "NVIDIA CORP"), ("X", "United States Steel")])
    con.commit(); con.close()
    m = TickerMatcher.from_kb(db)
    assert m.match("Nvidia beats") == ["NVDA"] and m.match("X marks") == []
```
- [ ] **Step 2:** run → FAIL. **Step 3: Implement** (suffix strip regex `\b(inc|corp|corporation|co|company|ltd|plc|holdings?|group|the)\b\.?` + trailing `&`/`,`; generic single-word stoplist `{"target","general","national","american","first","united","global","international","standard","universal","apple"?}` — keep `apple`; bare ticker rule: cashtag always; bare uppercase 3–5 letters in set, not in `STOP_ACRONYMS`; names: single-word names need the `<name> (corp|inc|co|group|...)` form when in `GENERIC_WORDS`, else whole-word match. **Step 4:** PASS. **Step 5: Commit** `feat(watch): ticker matcher over KB securities`.

---

### Task 3: RSS + GDELT watchers (pure parsers + injectable fetch)

**Files:** Create `src/watch/rss.py`, `src/watch/gdelt.py`; Test `tests/test_watch_feeds.py` (fixtures inline).

**Interfaces:**
```python
rss.parse(xml_text: str, source: str) -> list[Event]        # RSS 2.0 + Atom; kind='article'
rss.fetch(url: str, ua: str, timeout: int = 20) -> str       # requests.get with browser-ish UA fallback
rss.poll(feeds: dict[str, str], ua: str, fetch_fn=fetch) -> list[Event]   # never raises; per-feed errors logged
gdelt.parse(payload: dict, term: str) -> list[Event]         # English only; seendate -> ISO
gdelt.fetch(term: str, ua: str, timespan="15min", maxrecords=50) -> dict | None
gdelt.poll(terms: list[str], ua: str, throttle, fetch_fn=fetch) -> list[Event]
```
- [ ] **Step 1: Tests**: RSS 2.0 fixture (2 items, one with `<pubDate>`), Atom fixture (`<entry><link href=>`), GDELT fixture `{"articles":[{"url":..,"title":..,"seendate":"20260906T183000Z","domain":"cnn.com","language":"English"},{"language":"Spanish",...}]}` → 1 event with `published_at == "2026-09-06T18:30:00+00:00"`, `source == "gdelt"`, `meta["term"] == term`, `meta["domain"]`; `poll` with a fetch_fn that raises for one feed still returns the other's events; throttle `acquire()` false → stop.
- [ ] **Step 2:** FAIL. **Step 3: Implement** (`xml.etree.ElementTree.fromstring`; RSS: `channel/item` → `title/link/pubDate/description`; Atom ns `{http://www.w3.org/2005/Atom}`; strip HTML tags from description via regex; `published_at` parsed with `email.utils.parsedate_to_datetime` when possible). **Step 4:** PASS. **Step 5: Commit** `feat(watch): RSS + GDELT watchers`.

---

### Task 4: Bluesky Jetstream listener

**Files:** Create `src/watch/bluesky_stream.py`; Test `tests/test_watch_bluesky.py`.

**Interfaces:**
```python
build_url(endpoint: str, dids: list[str], cursor: int | None = None) -> str
parse_frame(raw: str, handles: dict[str, str]) -> Event | None     # commit/create/app.bsky.feed.post only
resolve_handles(handles: list[str], cache_path: Path, get_json) -> dict[str, str]   # did -> handle, cached JSON
class JetstreamListener:
    def __init__(self, endpoint, dids: dict[str, str], cursor_path: Path, connect_fn=None, backoff_s=5)
    def start(self) -> None          # daemon thread; reconnects with the last cursor
    def stop(self) -> None
    def drain(self) -> list[Event]   # queued events since the last drain (thread-safe)
```
Frame → Event: `source="bluesky"`, `kind="post"`, `title=first 140 chars of text`, `text=full`, `url=f"https://bsky.app/profile/{handle}/post/{rkey}"`, `published_at=record.createdAt`, `meta={"did", "handle", "time_us"}`. Cursor = `time_us`, persisted to `cursor_path` every 100 frames and on stop.

- [ ] **Step 1: Tests**: `build_url` encodes `wantedCollections=app.bsky.feed.post` + repeated `wantedDids` + `cursor`; `parse_frame` accepts a create-post commit, returns None for `delete`, for `app.bsky.feed.like`, for `kind: identity`, and for a DID not in `handles`; `resolve_handles` uses cache on second call (get_json called once per new handle; failures skipped); `JetstreamListener` with `connect_fn` yielding a fake socket iterable of 3 frames → `drain()` returns 2 post events and the cursor file holds the last `time_us`.
- [ ] **Step 2:** FAIL. **Step 3: Implement** with `websockets.sync.client.connect` inside the thread (`for raw in ws:`), `queue.Queue`, exponential backoff capped at 60 s, `stop()` sets an Event and closes the socket. **Step 4:** PASS. **Step 5: Commit** `feat(watch): Jetstream listener with cursor resume`.

---

### Task 5: Triage rules

**Files:** Create `src/watch/triage.py`; Test `tests/test_watch_triage.py`; Modify `config.yaml` (`watch:` block, see Task 6).

**Interface:** `assign_level(ev: Event, cluster_count: int, rules: dict) -> int` with `rules = {velocity_min: 3, gov_keywords: [...], gov_actors: [...], official_patterns: [...], money_patterns: [...]}`. Base 1; velocity ≥ min → 2; any `gov_keywords` hit → 3; hit AND (tickers or entities) with a `gov_actors` hit → 4; `official_patterns` + `money_patterns` + tickers → 5. Case-insensitive, whole-word (`\b`).

- [ ] **Step 1: Tests** cover each rung, the velocity bump alone (=2), and that an event with a pre-set `level` is never lowered.
- [ ] **Step 2:** FAIL. **Step 3: Implement.** **Step 4:** PASS. **Step 5: Commit** `feat(watch): rule-based triage levels 1-5`.

---

### Task 6: WatchService + conductor integration + `data_landed` + config

**Files:** Create `src/watch/service.py`; Modify `src/conductor/daemon.py` (`watch=` injectable, ticked after jobs; `build()` constructs it when `watch.enabled`), `src/conductor/jobs.py` (`_recorder` wrapper emits `data_landed` events for `SIGNAL_LOADERS`), `src/dataset/autopull.py` (`rec(..., rows=res.rows)`), `config.yaml`; Test `tests/test_watch_service.py`, extend `tests/test_conductor_daemon.py` + `tests/test_conductor_jobs.py`.

**Interfaces:**
```python
class WatchService:
    def __init__(self, cfg, store, matcher, *, clock, rss_poll=None, gdelt_poll=None, listener=None, throttle=None)
    def tick(self, now: datetime) -> dict          # {"rss": n, "gdelt": n, "bluesky": n, "new": n}
    def ingest(self, events: list[Event], now: datetime) -> int   # match tickers, hash, velocity, triage, record
SIGNAL_LOADERS = {"trades", "contracts", "trump", "sec_person_filings", "oge_disclosures",
                  "insider_form345", "openfda_enforcement", "fda_drug_shortages", "cbp_uflpa", "lobbying"}
```
`config.yaml`:
```yaml
watch:
  enabled: true
  rss_interval_min: 5
  gdelt_interval_min: 15
  user_agent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
  rss_feeds:
    cnn_money: http://rss.cnn.com/rss/money_latest.rss
    fox_business: https://moxie.foxbusiness.com/google-publisher/latest.xml
    nbc_business: https://feeds.nbcnews.com/nbcnews/public/business
    wsj_markets: https://feeds.a.dj.com/rss/RSSMarketsMain.xml
    cnbc_top: https://www.cnbc.com/id/100003114/device/rss/rss.html
    google_news_gov: "https://news.google.com/rss/search?q=(tariff+OR+sanctions+OR+%22executive+order%22+OR+recall+OR+indictment+OR+%22supply+chain%22)+when:1h&hl=en-US&gl=US&ceid=US:en"
  gdelt_terms: [tariff, sanctions, "executive order", recall, indictment, "supply chain", strike, outage, subpoena, "export controls"]
  bluesky:
    enabled: true
    endpoint: wss://jetstream.us-east.bsky.network/subscribe
    handles: [bloomberg.com, reuters.com, wsj.com, cnbc.com, apnews.com, nytimes.com,
              washingtonpost.com, axios.com, politico.com, semafor.com, theinformation.com]
    include_member_handles: true          # + data/bluesky_handles.json (172 members)
    dids_cache: data/watch_dids.json
    cursor_file: data/jetstream.cursor
  level_rules:
    velocity_min: 3
    gov_keywords: [tariff, tariffs, sanction, sanctions, "executive order", indictment, indicted,
                   subpoena, recall, "export control", "export controls", antitrust, "consent decree",
                   FDA, DOJ, FTC, FERC, SEC, CFIUS, "Commerce Department", "Treasury"]
    gov_actors: [White House, President, Senate, House, Congress, Senator, Secretary, Governor,
                 Department of, Administration, regulator, regulators, Commission]
    official_patterns: ["\\bSen(ator|\\.)\\s+[A-Z][a-z]+", "\\bRep(resentative|\\.)\\s+[A-Z][a-z]+",
                        "\\bSecretary\\s+[A-Z][a-z]+", "\\bGovernor\\s+[A-Z][a-z]+"]
    money_patterns: ["\\$\\s?\\d", "\\bcontract\\b", "\\bdonation", "\\baward(ed)?\\b", "\\bgrant\\b", "\\bstake\\b"]
```
- [ ] **Step 1: Tests**: `WatchService.tick` polls RSS at t0 and not again at t0+1 min but again at t0+5; GDELT at 15; `ingest` dedupes, sets `tickers` via matcher, computes level with velocity from `store.cluster_count`; daemon test: injected `watch` object's `tick` is called once per conductor tick even under KILL? — **No**: under KILL nothing runs, watchers included (idle means idle). Jobs test: `_recorder` emits a `data_landed:trades` L2 event when rows > 0 and status ok, none for `members`.
- [ ] **Step 2:** FAIL. **Step 3: Implement.** **Step 4:** PASS + full suite. **Step 5: Commit** `feat(watch): WatchService ticked by the conductor; data_landed events`.

---

### Task 7: Events API + Events tab

**Files:** Create `src/api/routers/events.py`, `client/src/views/EventsView.tsx`; Modify `src/api/app.py` (include router), `client/src/lib/api.ts` (`EventRow` + `api.events()`), `client/src/App.tsx` (tab `events` in `research`); Test `tests/test_events_api.py`.

**Interfaces:** `GET /api/events?limit=50&level_min=1&status=` → `{"events": [...]}`; `GET /api/events/summary` → `{"by_level": {"1": n, ...}, "last_24h": n, "latest_seen_at": iso|null}`.

- [ ] **Step 1: Tests** (TestClient with `get_store` monkeypatched to a tmp Store seeded with 3 events): list order, `level_min` filter, summary counts.
- [ ] **Step 2:** FAIL. **Step 3: Implement** router + minimal view (list of cards: level chip, source, title as link, tickers, seen_at; filter select for min level; auto-refresh every 60 s). **Step 4:** PASS; `cd client && npm run build` succeeds. **Step 5: Commit** `feat(api,ui): events stream endpoint + Events tab`.

---

## Self-review
- Spec coverage: watchers (T3/T4), events table (T1), triage (T5), conductor wiring + data_landed (T6), API/UI (T7). Haiku tie-break deferred to Phase 3 (budget module) — noted in triage docstring.
- Type consistency: `Event` fields used by parsers, service, store and router are the same names; `assign_level(ev, cluster_count, rules)` signature used in service.
