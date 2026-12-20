"""Global spotlight: fuzzy-rank a free-text query across every KB anchor.

The candidate set is small (~11k strings: ~537 members, ~10.4k securities, plus
distinct lobbying/donor org names and social handles), so we just load match
strings once per run and let rapidfuzz score them — no FTS index to maintain. Each
candidate carries its type + id so a hit can drill straight into the right card.

`resolve_member` / `resolve_ticker` are the narrowed forms used when a subcommand
already knows it wants a person or a security; both short-circuit on an exact id
(bioguide / ticker) so `chk member P000197` never goes through fuzzy at all.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

# Cap org candidates so a future lobbying explosion can't blow up the index; names
# are deduped first so the cap bites only on genuinely distinct orgs.
ORG_LIMIT = 4000


@dataclass
class Hit:
    type: str            # member | ticker | org | handle
    id: str              # bioguide / ticker / org-name / handle
    label: str           # human display string
    score: float = 0.0
    extra: dict = field(default_factory=dict)


def _member_candidates(conn: sqlite3.Connection) -> list[tuple[str, Hit]]:
    out: list[tuple[str, Hit]] = []
    for r in conn.execute(
            "SELECT bioguide_id, full_name, last_name, party, state, chamber FROM members"):
        name = r["full_name"] or r["bioguide_id"]
        tag = "-".join(x for x in (r["party"], r["state"]) if x)
        label = f"{name} ({tag})" if tag else name
        hit = Hit("member", r["bioguide_id"], label,
                  extra={"party": r["party"], "state": r["state"], "chamber": r["chamber"]})
        # Match on full name, surname (so "boozman" scores ~100), and bioguide, so
        # any typed form resolves to the same person.
        out.append((name, hit))
        if r["last_name"]:
            out.append((r["last_name"], hit))
        if r["bioguide_id"]:
            out.append((r["bioguide_id"], hit))
    return out


def _ticker_candidates(conn: sqlite3.Connection) -> list[tuple[str, Hit]]:
    out: list[tuple[str, Hit]] = []
    for r in conn.execute("SELECT ticker, name, sector FROM securities"):
        label = f"{r['ticker']}  {r['name']}" if r["name"] else r["ticker"]
        hit = Hit("ticker", r["ticker"], label, extra={"sector": r["sector"], "name": r["name"]})
        out.append((r["ticker"], hit))
        if r["name"]:
            out.append((r["name"], hit))
    return out


def _org_candidates(conn: sqlite3.Connection) -> list[tuple[str, Hit]]:
    seen: dict[str, Hit] = {}
    for r in conn.execute("""
            SELECT client AS name FROM lobbying WHERE client IS NOT NULL
            UNION SELECT registrant FROM lobbying WHERE registrant IS NOT NULL
            UNION SELECT donor_name FROM donors WHERE donor_name IS NOT NULL
            LIMIT ?""", (ORG_LIMIT,)):
        n = r["name"]
        if n and n not in seen:
            seen[n] = Hit("org", n, n, extra={})
    return [(n, h) for n, h in seen.items()]


def _handle_candidates(conn: sqlite3.Connection) -> list[tuple[str, Hit]]:
    out: list[tuple[str, Hit]] = []
    for r in conn.execute("SELECT bioguide_id, platform, handle FROM member_social WHERE handle IS NOT NULL"):
        out.append((r["handle"], Hit("handle", r["handle"], f"@{r['handle']} ({r['platform']})",
                                     extra={"bioguide_id": r["bioguide_id"], "platform": r["platform"]})))
    return out


_BUILDERS = {
    "member": _member_candidates,
    "ticker": _ticker_candidates,
    "org": _org_candidates,
    "handle": _handle_candidates,
}


def _rank(query: str, candidates: list[tuple[str, Hit]], *, limit: int,
          threshold: float) -> list[Hit]:
    """Score `candidates` against `query`, dedupe by hit id keeping the best score."""
    if not candidates:
        return []
    strings = [c[0] for c in candidates]
    # Case-fold both sides: rapidfuzz is case-sensitive, and tickers/orgs are
    # stored upper-case while users type lower-case ("nvidia" vs "NVIDIA CORP").
    scored = process.extract(query, strings, scorer=fuzz.WRatio, processor=str.lower,
                             limit=len(strings), score_cutoff=threshold)
    best: dict[tuple[str, str], Hit] = {}
    for _match, score, idx in scored:
        hit = candidates[idx][1]
        key = (hit.type, hit.id)
        if key not in best or score > best[key].score:
            h = Hit(hit.type, hit.id, hit.label, float(score), hit.extra)
            best[key] = h
    return sorted(best.values(), key=lambda h: h.score, reverse=True)[:limit]


def search(conn: sqlite3.Connection, text: str, *, types: list[str] | None = None,
           limit: int = 10, threshold: float = 60) -> list[Hit]:
    """Spotlight: best fuzzy matches across the requested anchor `types`."""
    types = types or ["member", "ticker", "org", "handle"]
    candidates: list[tuple[str, Hit]] = []
    for t in types:
        candidates.extend(_BUILDERS[t](conn))
    return _rank(text, candidates, limit=limit, threshold=threshold)


def resolve_member(conn: sqlite3.Connection, text: str, *, limit: int = 8) -> list[Hit]:
    """Members only. An exact bioguide id short-circuits to a single 100-score hit."""
    exact = conn.execute("SELECT bioguide_id FROM members WHERE bioguide_id=?",
                         (text.upper(),)).fetchone()
    if exact:
        return search(conn, text.upper(), types=["member"], limit=1, threshold=0) or \
            [Hit("member", text.upper(), text.upper(), 100.0)]
    return search(conn, text, types=["member"], limit=limit, threshold=55)


def resolve_ticker(conn: sqlite3.Connection, text: str, *, limit: int = 8) -> list[Hit]:
    """Securities only. An exact ticker short-circuits to a single 100-score hit."""
    sym = text.upper()
    exact = conn.execute("SELECT ticker, name, sector FROM securities WHERE ticker=?",
                        (sym,)).fetchone()
    if exact:
        label = f"{exact['ticker']}  {exact['name']}" if exact["name"] else exact["ticker"]
        return [Hit("ticker", sym, label, 100.0, {"sector": exact["sector"], "name": exact["name"]})]
    return search(conn, text, types=["ticker"], limit=limit, threshold=55)
