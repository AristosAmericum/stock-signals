"""Level-5 government-ties expansion: "if government ties are found, keep
researching all ties" — bounded.

Input: the officials the L4 memo named (extracted into `OfficialsList` by
the extract model). Each official is resolved against the KB's members
table; a member's interaction graph (co-sponsorships, Bluesky, donors) and
shared-ticker trades are walked breadth-first up to `depth` hops and
`max_nodes` nodes. The result is a small graph + a prose dossier the
refine pass reads. Pure over two injected lookups (`lookup_member`,
`lookup_connections` — the ext_tools functions, parsed), so it is unit-
tested without a KB. Ties are hypotheses about incentives, never findings.
"""
from __future__ import annotations

from collections import deque

from pydantic import BaseModel, Field


class Official(BaseModel):
    name: str
    role: str = ""
    organization: str = ""
    why_relevant: str = Field(default="", description="how this person touches the event")


class OfficialsList(BaseModel):
    officials: list[Official] = Field(default_factory=list)


def expand(seeds: list[Official], *, lookup_member, lookup_connections,
           max_nodes: int = 25, depth: int = 2) -> dict:
    nodes: list[dict] = []
    seen: set[str] = set()
    edges: list[dict] = []
    notes: list[str] = []
    stats = {"officials": 0, "members": 0, "depth": int(depth)}

    def add_node(node: dict) -> bool:
        if node["id"] in seen:
            return False
        if len(nodes) >= int(max_nodes):
            if not any(n.startswith("max_nodes") for n in notes):
                notes.append(f"max_nodes {max_nodes} reached — expansion truncated")
            return False
        seen.add(node["id"])
        nodes.append(node)
        return True

    queue: deque[tuple[str, int]] = deque()          # (bioguide, hop)
    seeded: list[tuple[str, Official]] = []
    for o in seeds:                                   # officials first (stable order)
        oid = f"official:{o.name}"
        if not add_node({"id": oid, "kind": "official", "name": o.name, "role": o.role,
                         "organization": o.organization, "why": o.why_relevant}):
            continue
        stats["officials"] += 1
        seeded.append((oid, o))
    for oid, o in seeded:                             # then resolve each to a member
        prof = None
        try:
            prof = lookup_member(o.name)
        except Exception as e:  # lookups are best-effort
            notes.append(f"{o.name}: lookup failed ({type(e).__name__})")
        if not prof or not prof.get("bioguide_id"):
            notes.append(f"{o.name}: not a member of Congress in the KB (no graph to walk)")
            continue
        bio = prof["bioguide_id"]
        mid = f"member:{bio}"
        if add_node(_member_node(mid, prof)):
            stats["members"] += 1
        edges.append({"from": oid, "to": mid, "kind": "is_member"})
        queue.append((bio, 0))

    while queue:
        bio, hop = queue.popleft()
        if hop >= int(depth):
            continue
        try:
            conn = lookup_connections(bio) or {}
        except Exception as e:
            notes.append(f"{bio}: connections lookup failed ({type(e).__name__})")
            continue
        shared = {s.get("bioguide_id"): s.get("tickers") or [] for s in (conn.get("shared_tickers") or [])}
        for c in conn.get("contacts") or []:
            cbio = c.get("bioguide_id")
            src = f"member:{bio}"
            if not cbio:
                continue                                  # non-member contacts stay out of the walk
            cid = f"member:{cbio}"
            if cid not in seen:
                prof = None
                try:
                    prof = lookup_member(cbio)
                except Exception:
                    prof = None
                node = _member_node(cid, prof or {"bioguide_id": cbio, "full_name": c.get("counterparty")})
                if not add_node(node):
                    continue
                stats["members"] += 1
                queue.append((cbio, hop + 1))
            edges.append({"from": src, "to": cid, "kind": str(c.get("source") or "contact"),
                          "weight": int(c.get("interactions") or 0)})
            for t in shared.get(cbio, []):
                edges.append({"from": src, "to": cid, "kind": f"shared_ticker:{t}"})
    return {"nodes": nodes, "edges": edges, "notes": notes, "stats": stats}


def _member_node(mid: str, prof: dict) -> dict:
    return {"id": mid, "kind": "member", "name": prof.get("full_name"), "party": prof.get("party"),
            "chamber": prof.get("chamber"), "state": prof.get("state"),
            "committees": list(prof.get("committees") or [])[:6],
            "recent_tickers": sorted({t.get("ticker") for t in (prof.get("recent_trades") or []) if t.get("ticker")})[:10],
            "score": ((prof.get("scores") or {}) or {}).get("composite")}


def dossier_text(graph: dict, max_chars: int = 3500) -> str:
    """Compact prose for the refine prompt."""
    by_id = {n["id"]: n for n in graph.get("nodes") or []}
    lines = ["TIES DOSSIER (KB graph; hypotheses about incentives, not findings)"]
    for n in graph.get("nodes") or []:
        if n["kind"] == "official":
            lines.append(f"- OFFICIAL {n['name']} ({n.get('role')}, {n.get('organization')}): {n.get('why')}")
        else:
            comms = ", ".join(n.get("committees") or []) or "no committee data"
            tk = ", ".join(n.get("recent_tickers") or []) or "no recent trades"
            sc = f"; suspicion score {n['score']:.0f}" if n.get("score") is not None else ""
            lines.append(f"- MEMBER {n.get('name')} [{n.get('party')}-{n.get('state')}, {n.get('chamber')}]: "
                         f"{comms}; trades: {tk}{sc}")
    for e in graph.get("edges") or []:
        a, b = by_id.get(e["from"], {}).get("name") or e["from"], by_id.get(e["to"], {}).get("name") or e["to"]
        w = f" x{e['weight']}" if e.get("weight") else ""
        lines.append(f"  {a} -> {b}: {e['kind']}{w}")
    for n in graph.get("notes") or []:
        lines.append(f"  note: {n}")
    txt = "\n".join(lines)
    return txt if len(txt) <= max_chars else txt[:max_chars] + " …"
