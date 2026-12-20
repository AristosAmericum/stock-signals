"""Bounded government-ties expansion (src/research/ties.py) over injected KB
lookups; dossier text for the L5 refine pass."""
import json

from src.research.ties import Official, OfficialsList, dossier_text, expand

MEMBERS = {
    "Nancy Pelosi": {"bioguide_id": "P000197", "full_name": "Nancy Pelosi", "party": "D", "chamber": "H",
                     "state": "CA", "committees": ["Financial Services"], "recent_trades": [{"ticker": "NVDA"}],
                     "scores": {"composite": 82.6}},
    "Tammy Baldwin": {"bioguide_id": "B001230", "full_name": "Tammy Baldwin", "party": "D", "chamber": "S",
                      "state": "WI", "committees": [], "recent_trades": [], "scores": None},
    "Ron Wyden": {"bioguide_id": "W000779", "full_name": "Ron Wyden", "party": "D", "chamber": "S",
                  "state": "OR", "committees": ["Finance"], "recent_trades": [], "scores": None},
}
CONN = {
    "P000197": {"contacts": [{"counterparty": "Tammy Baldwin", "bioguide_id": "B001230", "type": "member",
                              "source": "cosponsor", "interactions": 12, "last_seen": "2026-08-01"},
                             {"counterparty": "someone", "bioguide_id": None, "type": "handle",
                              "source": "bluesky", "interactions": 2, "last_seen": "2026-02-01"}],
                "shared_tickers": [{"bioguide_id": "B001230", "name": "Tammy Baldwin", "tickers": ["NVDA"]}]},
    "B001230": {"contacts": [{"counterparty": "Ron Wyden", "bioguide_id": "W000779", "type": "member",
                              "source": "cosponsor", "interactions": 30, "last_seen": "2026-08-01"},
                             {"counterparty": "Nancy Pelosi", "bioguide_id": "P000197", "type": "member",
                              "source": "cosponsor", "interactions": 12, "last_seen": "2026-08-01"}],
                "shared_tickers": []},
    "W000779": {"contacts": [], "shared_tickers": []},
}


def lookup_member(name):
    for k, v in MEMBERS.items():
        if k.lower() == name.lower() or v["bioguide_id"] == name or k.split()[-1].lower() == name.lower():
            return v
    return None


def lookup_connections(bio):
    return CONN.get(bio, {"contacts": [], "shared_tickers": []})


def test_expand_bfs_bounded_and_deduped():
    seeds = [Official(name="Nancy Pelosi", role="Speaker emerita", organization="House", why_relevant="named"),
             Official(name="Jane Doe", role="Commerce Secretary", organization="Commerce", why_relevant="signed order")]
    g = expand(seeds, lookup_member=lookup_member, lookup_connections=lookup_connections, max_nodes=10, depth=2)
    ids = [n["id"] for n in g["nodes"]]
    assert ids[:2] == ["official:Nancy Pelosi", "official:Jane Doe"]
    assert "member:P000197" in ids and "member:B001230" in ids and "member:W000779" in ids
    assert ids.count("member:P000197") == 1                                   # deduped (Baldwin -> Pelosi back-edge)
    kinds = {(e["from"], e["to"], e["kind"]) for e in g["edges"]}
    assert ("official:Nancy Pelosi", "member:P000197", "is_member") in kinds
    assert ("member:P000197", "member:B001230", "cosponsor") in kinds
    assert ("member:P000197", "member:B001230", "shared_ticker:NVDA") in kinds
    assert ("member:B001230", "member:W000779", "cosponsor") in kinds
    assert any("Jane Doe" in n and "not a member" in n for n in g["notes"])
    assert g["stats"]["members"] == 3 and g["stats"]["depth"] == 2


def test_expand_respects_max_nodes_and_depth():
    seeds = [Official(name="Pelosi", role="Rep", organization="House", why_relevant="x")]
    g = expand(seeds, lookup_member=lookup_member, lookup_connections=lookup_connections, max_nodes=3, depth=2)
    assert len(g["nodes"]) <= 3 and any("max_nodes" in n for n in g["notes"])
    g = expand(seeds, lookup_member=lookup_member, lookup_connections=lookup_connections, max_nodes=10, depth=1)
    assert "member:W000779" not in [n["id"] for n in g["nodes"]]              # depth 1 stops at Baldwin


def test_dossier_text_and_schema():
    seeds = [Official(name="Nancy Pelosi", role="Rep", organization="House", why_relevant="x")]
    g = expand(seeds, lookup_member=lookup_member, lookup_connections=lookup_connections, max_nodes=10, depth=2)
    txt = dossier_text(g)
    assert "Nancy Pelosi" in txt and "cosponsor" in txt and "NVDA" in txt and len(txt) < 4000
    ol = OfficialsList.model_validate({"officials": [{"name": "A", "role": "r", "organization": "o", "why_relevant": "w"}]})
    assert ol.officials[0].name == "A"
    assert json.loads(json.dumps(g, default=str))["stats"]["members"] == 3
