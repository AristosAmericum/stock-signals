# Bluesky Handle Discovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Auto-discover the Bluesky handle of every current member of Congress possible by searching the free public AT-Protocol AppView, and feed those handles into the existing `bluesky` loader (which today has an empty hand-seeded map).

**Architecture:** A new resolver (`src/dataset/bluesky_resolve.py`) walks the `congress-legislators` roster, calls `app.bsky.actor.searchActors` once per member (throttled + daily-cached), and scores the candidates. Acceptance is conservative — a `.house.gov`/`.senate.gov` domain handle or an official Bluesky `verifiedStatus == "valid"` badge with a plausible name is auto-accepted (Tier A); a strong name match plus a role/state corroboration marker is a lower-confidence accept (Tier B); everything else is rejected and written to an audit CSV for manual review. Accepted handles are written to `data/bluesky_handles.json` (`{bioguide: handle}`), which the `bluesky` loader loads and merges into its handle set with the same unrestricted, config-overridable precedence as the curated `dataset.network.bluesky_handles` map.

**Tech Stack:** Python 3.13, `requests` (via `src/dataset/base.get_json`), `rapidfuzz` (already a dep) for name matching, `pandas`/`pyarrow` for the parquet cache, `pytest`.

## Global Constraints

- **All network access is read-only GETs** to the free public AppView `https://public.api.bsky.app/xrpc` (no key, no auth). A missing/gated/HTTP-error response must degrade to "no candidate" (logged), never crash — mirror the `STATUS_*` tolerance in `src/dataset/base.get_json` (returns `(status, None)`, never raises).
- **Loaders only WRITE; merge is the sole DB writer.** This resolver stages NOTHING to the KB and does NOT touch `reference.sqlite`. Its output is two files under the data dir (`data/bluesky_handles.json`, `data/bluesky_handles_audit.csv`). It conforms to the loader signature `load(cfg, *, limit=None, shard=None) -> LoaderResult` so `build.py` can run and log it.
- **Conservative acceptance to avoid parody/impersonator false positives.** Verified live behavior (do not regress): `Ted Cruz` → only parody accounts exist → accept NONE; `Katie Britt`/`John Smith` → only namesakes → accept NONE; `Nancy Pelosi` → `pelosi.house.gov`; `Chuck Schumer` → `schumer.senate.gov`; `Alexandria Ocasio-Cortez` → prefer `ocasio-cortez.house.gov` over the also-real `aoc.bsky.social`.
- **Config-driven tunables**, not magic numbers in code: name-match floor and file path live under `dataset.network.bluesky_resolve` in `config.yaml`; the call budget lives under `dataset.rate_limits.bluesky_search`.
- **Secret hygiene:** N/A here (no keys), but keep using `base.get_json`/`base.get_yaml` which redact query params as a backstop.
- **Precedence when merging handle sources (lowest → highest):** feed-derived (top-trader-restricted, currently always empty) < resolved (`data/bluesky_handles.json`, unrestricted) < curated `dataset.network.bluesky_handles` (unrestricted, hand-corrections win).

---

## File Structure

- **Create `src/dataset/bluesky_resolve.py`** — the resolver. Pure scoring transforms (`candidate_from_actor`, `score_candidate`, `pick_handle`, `roster_from_legislators`) split from the network/IO `load()`, so scoring unit-tests on fixtures with no network. Writes `data/bluesky_handles.json` + `data/bluesky_handles_audit.csv`.
- **Modify `src/dataset/bluesky.py`** — add `load_resolved_handles(cfg)` (reads the JSON file); extend `handles_for(...)` with a `resolved_map` argument merged at unrestricted precedence below the config map; wire both into `load()`.
- **Modify `src/dataset/build.py`** — register `bluesky_resolve` in `LOADERS`, positioned immediately before `bluesky` so `--source all` resolves handles before the feed pull.
- **Modify `config.yaml`** — add `dataset.rate_limits.bluesky_search` and `dataset.network.bluesky_resolve` knobs.
- **Create `tests/test_bluesky_resolve.py`** — scoring fixtures (domain accept, verified accept, parody reject, namesake reject, prefer-domain-over-bsky.social, empty→None) + a monkeypatched end-to-end `load()` writing the two files.
- **Modify `tests/test_dataset.py`** OR add to `tests/test_bluesky_resolve.py` — `handles_for` precedence test (resolved merges in unrestricted; config overrides resolved).
- **Modify `CLAUDE.md`** — one line documenting the new `bluesky_resolve` source and the `data/bluesky_handles.json` output.

---

### Task 1: Scoring core (pure, network-free)

**Files:**
- Create: `src/dataset/bluesky_resolve.py`
- Test: `tests/test_bluesky_resolve.py`

**Interfaces:**
- Consumes: `rapidfuzz.fuzz`; `src/dataset/members.members_from_legislators` (Task 2 only).
- Produces:
  - `CAND_COLS: list[str]` = `["bioguide_id"...]`? No — candidate is actor-scoped: `["handle", "did", "display_name", "description", "has_gov", "verified"]`.
  - `candidate_from_actor(actor: dict) -> dict` — flatten one `searchActors` actor to a candidate dict with keys `CAND_COLS`.
  - `score_candidate(member: dict, cand: dict, *, name_min: int = 88) -> tuple[str | None, float]` — returns `(tier, score)`, `tier` in `{"A", "B", None}`.
  - `pick_handle(member: dict, cands: list[dict], *, name_min: int = 88) -> dict | None` — best accepted candidate as `{"bioguide_id","handle","did","display_name","tier","score"}`, or `None`.
  - `member` dict shape (produced by Task 2): `{"bioguide_id","full_name","first_name","last_name","state"}`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_bluesky_resolve.py`:

```python
from src.dataset import bluesky_resolve as br

PELOSI = {"bioguide_id": "P000197", "full_name": "Nancy Pelosi",
          "first_name": "Nancy", "last_name": "Pelosi", "state": "CA"}
CRUZ = {"bioguide_id": "C001098", "full_name": "Ted Cruz",
        "first_name": "Ted", "last_name": "Cruz", "state": "TX"}
AOC = {"bioguide_id": "O000172", "full_name": "Alexandria Ocasio-Cortez",
       "first_name": "Alexandria", "last_name": "Ocasio-Cortez", "state": "NY"}


def _actor(handle, name, desc="", verified=False):
    v = {"verifiedStatus": "valid"} if verified else {"verifiedStatus": "none"}
    return {"handle": handle, "did": "did:plc:" + handle.replace(".", ""),
            "displayName": name, "description": desc, "verification": v}


def test_candidate_from_actor_flattens_and_flags_gov_and_verified():
    c = br.candidate_from_actor(_actor("pelosi.house.gov", "Nancy Pelosi",
                                       "Representative for CA-11", verified=True))
    assert c["handle"] == "pelosi.house.gov"
    assert c["display_name"] == "Nancy Pelosi"
    assert c["has_gov"] is True
    assert c["verified"] is True


def test_gov_domain_handle_is_tier_a():
    tier, score = br.score_candidate(
        PELOSI, br.candidate_from_actor(_actor("pelosi.house.gov", "Nancy Pelosi")))
    assert tier == "A"
    assert score > 100


def test_bluesky_verified_badge_is_tier_a_without_gov_handle():
    tier, _ = br.score_candidate(
        AOC, br.candidate_from_actor(
            _actor("aoc.bsky.social", "Alexandria Ocasio-Cortez", verified=True)))
    assert tier == "A"


def test_parody_account_with_name_in_display_is_rejected():
    # displayName contains "Ted Cruz" but no gov handle, no verify, no clean name
    cand = br.candidate_from_actor(
        _actor("weareronin.bsky.social", "Ted Cruz called the FBI on me",
               desc="snark"))
    tier, _ = br.score_candidate(CRUZ, cand)
    assert tier is None


def test_parody_with_exact_name_but_parody_marker_is_rejected():
    cand = br.candidate_from_actor(
        _actor("fake.bsky.social", "Ted Cruz",
               desc="Parody account. Not affiliated with the Senator."))
    tier, _ = br.score_candidate(CRUZ, cand)
    assert tier is None


def test_namesake_low_name_match_is_rejected():
    cand = br.candidate_from_actor(_actor("brendansmith.bsky.social", "Brendan Smith"))
    member = {"bioguide_id": "X", "full_name": "John Smith",
              "first_name": "John", "last_name": "Smith", "state": "TX"}
    tier, _ = br.score_candidate(member, cand)
    assert tier is None


def test_pick_handle_prefers_gov_domain_over_bsky_social():
    cands = [
        br.candidate_from_actor(_actor("aoc.bsky.social",
                                       "Alexandria Ocasio-Cortez", verified=True)),
        br.candidate_from_actor(_actor("ocasio-cortez.house.gov",
                                       "Rep. Alexandria Ocasio-Cortez")),
    ]
    pick = br.pick_handle(AOC, cands)
    assert pick["handle"] == "ocasio-cortez.house.gov"
    assert pick["bioguide_id"] == "O000172"


def test_pick_handle_returns_none_when_no_candidate_qualifies():
    cands = [br.candidate_from_actor(_actor("rando.bsky.social", "Some Rando"))]
    assert br.pick_handle(CRUZ, cands) is None


def test_pick_handle_returns_none_on_empty_candidates():
    assert br.pick_handle(PELOSI, []) is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_bluesky_resolve.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.dataset.bluesky_resolve'`.

- [ ] **Step 3: Write the scoring core**

Create `src/dataset/bluesky_resolve.py` (scoring section only; IO added in Task 2):

```python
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

import logging

from rapidfuzz import fuzz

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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_bluesky_resolve.py -q`
Expected: PASS (9 passed).

- [ ] **Step 5: Commit**

```bash
git add src/dataset/bluesky_resolve.py tests/test_bluesky_resolve.py
git commit -m "feat(dataset): bluesky handle scoring core (tiered, parody-safe)"
```

---

### Task 2: Resolver IO — roster walk, search, write handles + audit

**Files:**
- Modify: `src/dataset/bluesky_resolve.py` (add roster + `load()`)
- Modify: `config.yaml` (add `rate_limits.bluesky_search` + `network.bluesky_resolve`)
- Modify: `src/dataset/build.py:52-79` (register `bluesky_resolve` before `bluesky`)
- Test: `tests/test_bluesky_resolve.py` (add roster + monkeypatched `load()` tests)

**Interfaces:**
- Consumes: `src/dataset/members.members_from_legislators(legislators) -> DataFrame`; `src/data/congress_gov.LEGISLATORS_URL`; `src/dataset/base` helpers `get_yaml`, `get_json`, `cached_fetch`, `throttle_from_cfg`, `user_agent`, `paths`, `now_iso`, `LoaderResult`.
- Produces:
  - `roster_from_legislators(legislators: list) -> list[dict]` — member dicts `{"bioguide_id","full_name","first_name","last_name","state"}` for current members with a bioguide + a name.
  - `HANDLES_FILENAME = "bluesky_handles.json"`, `AUDIT_FILENAME = "bluesky_handles_audit.csv"` (written under the data dir = `paths(cfg)["db"].parent`).
  - `load(cfg, *, limit=None, shard=None) -> LoaderResult` — the build.py entry point.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_bluesky_resolve.py`:

```python
import json

import pandas as pd


def test_roster_from_legislators_extracts_current_members():
    legislators = [{
        "id": {"bioguide": "P000197"},
        "name": {"first": "Nancy", "last": "Pelosi", "official_full": "Nancy Pelosi"},
        "bio": {}, "terms": [{"type": "rep", "state": "CA", "start": "1987-06-02"}],
    }]
    roster = br.roster_from_legislators(legislators)
    assert roster == [{"bioguide_id": "P000197", "full_name": "Nancy Pelosi",
                       "first_name": "Nancy", "last_name": "Pelosi", "state": "CA"}]


def test_load_writes_handles_json_and_audit_csv(tmp_path, monkeypatch):
    from src.config import load_config
    cfg = load_config()
    # Redirect the data dir (reference db lives in the data dir) into tmp_path.
    monkeypatch.setitem(cfg.dataset, "reference_db_path", str(tmp_path / "reference.sqlite"))
    monkeypatch.setitem(cfg.dataset, "raw_cache_dir", str(tmp_path / "cache"))

    # One member: Pelosi. Stub the roster fetch and the per-member search.
    monkeypatch.setattr(br, "_fetch_roster", lambda ua: [
        {"bioguide_id": "P000197", "full_name": "Nancy Pelosi",
         "first_name": "Nancy", "last_name": "Pelosi", "state": "CA"}])

    def fake_search(name, ua, th):
        return [{"handle": "pelosi.house.gov", "did": "did:plc:x",
                 "displayName": "Nancy Pelosi",
                 "description": "Representative for CA-11",
                 "verification": {"verifiedStatus": "valid"}}]
    monkeypatch.setattr(br, "_search", fake_search)

    res = br.load(cfg)
    assert res.status == "ok"

    data_dir = tmp_path
    handles = json.loads((data_dir / br.HANDLES_FILENAME).read_text())
    assert handles == {"P000197": "pelosi.house.gov"}
    audit = pd.read_csv(data_dir / br.AUDIT_FILENAME)
    assert set(audit["bioguide_id"]) == {"P000197"}
    assert audit.iloc[0]["tier"] == "A"


def test_load_rejects_parody_and_writes_empty_handles(tmp_path, monkeypatch):
    from src.config import load_config
    cfg = load_config()
    monkeypatch.setitem(cfg.dataset, "reference_db_path", str(tmp_path / "reference.sqlite"))
    monkeypatch.setitem(cfg.dataset, "raw_cache_dir", str(tmp_path / "cache"))
    monkeypatch.setattr(br, "_fetch_roster", lambda ua: [
        {"bioguide_id": "C001098", "full_name": "Ted Cruz",
         "first_name": "Ted", "last_name": "Cruz", "state": "TX"}])
    monkeypatch.setattr(br, "_search", lambda name, ua, th: [
        {"handle": "weareronin.bsky.social", "did": "did:plc:z",
         "displayName": "Ted Cruz called the FBI on me",
         "description": "snark", "verification": {"verifiedStatus": "none"}}])
    br.load(cfg)
    handles = json.loads((tmp_path / br.HANDLES_FILENAME).read_text())
    assert handles == {}
```

Note: the tmp-path data dir is derived as `paths(cfg)["db"].parent`; `load()` must write the two files there (not CWD).

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_bluesky_resolve.py -q`
Expected: FAIL with `AttributeError: module 'src.dataset.bluesky_resolve' has no attribute 'roster_from_legislators'`.

- [ ] **Step 3: Add roster + IO to the resolver**

Append to `src/dataset/bluesky_resolve.py`:

```python
import json
from urllib.parse import quote

import pandas as pd

from src.data.congress_gov import LEGISLATORS_URL
from src.dataset import members as members_mod
from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    get_json,
    get_yaml,
    now_iso,
    paths,
    throttle_from_cfg,
    user_agent,
)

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
```

- [ ] **Step 4: Add config knobs**

In `config.yaml`, under `dataset.rate_limits:` (after the `bluesky:` line, ~line 154) add:

```yaml
    bluesky_search: {sleep_seconds: 0.4, max_calls_per_run: 600}   # free public AppView searchActors (~535 members/run)
```

In `config.yaml`, under `dataset.network:` (after `bluesky_handles: {}`, ~line 178) add:

```yaml
    bluesky_resolve:                   # auto-discovery of member Bluesky handles
      name_match_min: 88               # Tier-B display-name similarity floor (0-100)
```

- [ ] **Step 5: Register the source in build.py**

In `src/dataset/build.py`, add the import (alphabetical, in the `from src.dataset import (...)` block ~line 21):

```python
    bluesky,
    bluesky_resolve,
```

In the `LOADERS` dict (`src/dataset/build.py:52-79`), insert immediately BEFORE the `"bluesky": bluesky.load,` line so `--source all` resolves handles first:

```python
    "bluesky_resolve": bluesky_resolve.load,
    "bluesky": bluesky.load,
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest tests/test_bluesky_resolve.py -q`
Expected: PASS (12 passed).

- [ ] **Step 7: Commit**

```bash
git add src/dataset/bluesky_resolve.py src/dataset/build.py config.yaml tests/test_bluesky_resolve.py
git commit -m "feat(dataset): bluesky_resolve source — search + write handles/audit"
```

---

### Task 3: Wire resolved handles into the bluesky loader

**Files:**
- Modify: `src/dataset/bluesky.py:113-132` (`handles_for`), `:198-234` (`load`)
- Test: `tests/test_bluesky_resolve.py` (precedence tests)

**Interfaces:**
- Consumes: `data/bluesky_handles.json` (Task 2 output); `src/dataset/base.paths`.
- Produces:
  - `load_resolved_handles(cfg) -> dict` — `{bioguide: handle}` from the JSON file (`{}` if absent/unreadable).
  - `handles_for(top, social, cfg_map, resolved_map=None) -> list[tuple[str, str]]` — extended signature; precedence feed(top-restricted) < resolved(unrestricted) < cfg_map(unrestricted).

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_bluesky_resolve.py`:

```python
from src.dataset import bluesky as bsky


def test_handles_for_merges_resolved_unrestricted():
    # Not a top-trader, no feed handle: resolved map still contributes.
    got = dict(bsky.handles_for(top=set(), social=[],
                                cfg_map={}, resolved_map={"A000001": "a.house.gov"}))
    assert got == {"A000001": "a.house.gov"}


def test_config_map_overrides_resolved():
    got = dict(bsky.handles_for(top=set(), social=[],
                                cfg_map={"A000001": "curated.bsky.social"},
                                resolved_map={"A000001": "auto.house.gov"}))
    assert got["A000001"] == "curated.bsky.social"


def test_load_resolved_handles_missing_file_returns_empty(tmp_path, monkeypatch):
    from src.config import load_config
    cfg = load_config()
    monkeypatch.setitem(cfg.dataset, "reference_db_path", str(tmp_path / "reference.sqlite"))
    assert bsky.load_resolved_handles(cfg) == {}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_bluesky_resolve.py -k "handles_for or resolved" -q`
Expected: FAIL — `handles_for()` got an unexpectstate keyword `resolved_map` / `load_resolved_handles` not found.

- [ ] **Step 3: Extend `handles_for` and add `load_resolved_handles`**

In `src/dataset/bluesky.py`, replace the `handles_for` signature/body (lines 113-132) so it takes `resolved_map`, merged BELOW `cfg_map` and unrestricted like it:

```python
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
```

Add near the top of `src/dataset/bluesky.py` (after imports; needs `json`):

```python
import json


def load_resolved_handles(cfg) -> dict:
    """{bioguide: handle} from bluesky_resolve's data/bluesky_handles.json ({} if absent)."""
    path = paths(cfg)["db"].parent / "bluesky_handles.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except Exception as e:
        log.warning("bluesky: could not read %s: %s", path, e)
        return {}
    return {str(k): str(v) for k, v in (data or {}).items() if v}
```

In `src/dataset/bluesky.py` `load()` (the `handles = handles_for(...)` call, ~line 222), pass the resolved map:

```python
    handles = handles_for(top, social, net.get("bluesky_handles", {}) or {},
                          resolved_map=load_resolved_handles(cfg))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_bluesky_resolve.py -q`
Expected: PASS (15 passed).

- [ ] **Step 5: Run the full dataset test module (no regressions)**

Run: `python -m pytest tests/test_dataset.py tests/test_bluesky_resolve.py -q`
Expected: PASS (existing bluesky tests unaffected — `handles_for`'s new arg is optional).

- [ ] **Step 6: Commit**

```bash
git add src/dataset/bluesky.py tests/test_bluesky_resolve.py
git commit -m "feat(dataset): feed resolved bluesky handles into the bluesky loader"
```

---

### Task 4: Live end-to-end run + docs

**Files:**
- Modify: `CLAUDE.md` (Reference-dataset section + Commands block)
- No new code; this task validates against the live API and records results.

**Interfaces:**
- Consumes: everything from Tasks 1-3.
- Produces: `data/bluesky_handles.json` + `data/bluesky_handles_audit.csv` populated from live data; a documented run.

- [ ] **Step 1: Smoke-run against the live API on a small slice**

Run: `source .venv/bin/activate && python -m src.dataset.build --source bluesky_resolve --limit 15`
Expected: prints `[bluesky_resolve] status=ok rows=<n> ... notes=resolved <n>/15 members (tiers {...})`. Confirms roster fetch + live search + file writes work.

- [ ] **Step 2: Eyeball the audit + handles output**

Run: `python -c "import json,pandas as pd; print(json.load(open('data/bluesky_handles.json'))); print(pd.read_csv('data/bluesky_handles_audit.csv').to_string())"`
Expected: accepted rows carry a `.house.gov`/`.senate.gov` handle or a Tier-A verified handle; no obviously-parody handles among accepted. Spot-check that a known member in the slice resolves correctly and no namesake slipped in.

- [ ] **Step 3: Full run (all ~535 current members)**

Run: `python -m src.dataset.build --source bluesky_resolve`
Expected: `status=ok`, `resolved N/535ish members`. Call budget (`max_calls_per_run: 600`) covers the roster in one run; reruns are cache-cheap (per-member daily parquet). If the cap is hit, the run resumes next invocation (uncached members only).

- [ ] **Step 4: Confirm the handles flow into the bluesky loader**

Run: `python -m src.dataset.build --source bluesky --limit 10`
Expected: `notes=` reports handles resolved (no longer the "no Bluesky handles — seed dataset.network.bluesky_handles" empty message), because `load_resolved_handles` now supplies them.

- [ ] **Step 5: Update CLAUDE.md**

In `CLAUDE.md`, in the "Reference dataset" section's GAPS note about Bluesky handles (currently: "the legislators feed carries NO Bluesky handles → seed `dataset.network.bluesky_handles {bioguide: handle}` by hand"), append:

```
`bluesky_resolve` now auto-discovers handles via searchActors (tiered accept:
.gov domain / verified badge / name+role) -> data/bluesky_handles.json, merged
into the bluesky loader below the curated map (curated still overrides); audit at
data/bluesky_handles_audit.csv.
```

In the `## Commands` build block, add:

```bash
python -m src.dataset.build --source bluesky_resolve   # discover member bluesky handles -> data/bluesky_handles.json
```

- [ ] **Step 6: Commit**

```bash
git add CLAUDE.md data/bluesky_handles.json data/bluesky_handles_audit.csv
git commit -m "docs+data: bluesky handle discovery run + CLAUDE.md notes"
```

Note: `data/` may be gitignored — if `git add` reports the files are ignored, drop them from the commit and commit only `CLAUDE.md`. Check `git check-ignore data/bluesky_handles.json` first.

---

## Self-Review

**1. Spec coverage** ("get the bluesky handle of every member of congress possible"):
- Roster of *every* current member ← `roster_from_legislators` over `legislators-current.yaml` (Task 2).
- Discover handle *possible* ← `searchActors` per member + tiered accept; "possible" = every member with a defensible official match; the rest are surfaced in the audit CSV, not silently dropped (Task 2).
- Handles actually *used* ← wired into the `bluesky` loader with correct precedence (Task 3) + live-run proof (Task 4).

**2. Placeholder scan:** No TBD/TODO/"handle edge cases"/"add validation" — every step has concrete code or a concrete command with expected output. ✅

**3. Type consistency:** `member` dict keys (`bioguide_id`/`full_name`/`first_name`/`last_name`/`state`) are produced by `roster_from_legislators` (Task 2) and consumed by `score_candidate`/`pick_handle` (Task 1) — consistent. `candidate` keys = `CAND_COLS` (`handle`/`did`/`display_name`/`description`/`has_gov`/`verified`), produced by `candidate_from_actor` and read by `score_candidate`/`pick_handle` — consistent. `handles_for(..., resolved_map=None)` optional arg keeps existing callers/tests valid. `load(cfg, *, limit, shard)` matches the loader signature `build.py` calls. File names centralized as module constants (`HANDLES_FILENAME`/`AUDIT_FILENAME`) and reused by `bluesky.load_resolved_handles` via the literal `"bluesky_handles.json"` — ⚠ minor: `load_resolved_handles` hardcodes the filename rather than importing `bluesky_resolve.HANDLES_FILENAME` (avoids a new import cycle; acceptable, but keep the two strings in sync).

**Design notes / open forks the implementer should be aware of:**
- **Output location, not config.yaml.** Discovered handles go to `data/bluesky_handles.json`, NOT into `config.yaml`'s `bluesky_handles` map — keeps ~535 auto rows out of the tunables file and preserves the curated map as the hand-correction override. If you'd rather the discovery write straight into config, that's a different (messier) design — flag before changing.
- **Tier B is a small supplemental net.** Real officials are overwhelmingly Tier A (gov domain or Bluesky-verified). If live results show Tier-B false positives, raise `name_match_min` or drop Tier B entirely — it's config-gated and isolated in `score_candidate`.
