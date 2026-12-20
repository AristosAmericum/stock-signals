import json

import pandas as pd

from src.dataset import bluesky as bsky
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


def test_strong_name_and_role_marker_no_gov_is_tier_b():
    # Plain .bsky.social handle, not verified, but exact name match + "senator"
    # role marker in the bio -> accepted at Tier B (lower confidence than A).
    cand = br.candidate_from_actor(
        _actor("tedcruz.bsky.social", "Ted Cruz",
               desc="U.S. Senator from Texas"))
    tier, _ = br.score_candidate(CRUZ, cand)
    assert tier == "B"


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


def test_load_resolved_handles_non_dict_json_returns_empty(tmp_path, monkeypatch):
    from src.config import load_config
    cfg = load_config()
    monkeypatch.setitem(cfg.dataset, "reference_db_path", str(tmp_path / "reference.sqlite"))
    db_parent = bsky.paths(cfg)["db"].parent
    db_parent.mkdir(parents=True, exist_ok=True)
    (db_parent / "bluesky_handles.json").write_text(json.dumps(["not", "a", "dict"]))
    assert bsky.load_resolved_handles(cfg) == {}
