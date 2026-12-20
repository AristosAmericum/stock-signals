"""Congress-member study module over reference.sqlite (read-only).

Leaderboard of members ranked by the corruption composite (see
`src/analytics/corruption.py` — a suspicion heuristic built from disclosed-range
estimates, not an accusation), a per-member detail card (profile, score
breakdown, trades joined to their per-trade excess returns, holdings, sphere
contacts), and the Bluesky post stream. Same mode=ro connection discipline as
`reference.py`: this router can never mutate the KB.
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException

from src.signals.congress_committee import sectors_for_committees
from ..deps import get_config, reference_db_path

router = APIRouter(prefix="/api", tags=["members"])

MAX_LIMIT = 200

# Whitelist for leaderboard ORDER BY (anything else is a 400).
SORT_COLS = {"composite", "trading_score", "donation_score", "excess_30",
             "excess_90", "hit_rate", "trades_total", "trades_scored",
             "coverage", "total_receipts", "full_name"}


def _ro_conn() -> sqlite3.Connection:
    path = reference_db_path()
    if not path.exists():
        raise HTTPException(503, "reference.sqlite not found")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _ds(rows) -> list[dict]:
    return [dict(r) for r in rows]


@router.get("/members")
def members(limit: int = 50, offset: int = 0, sort: str = "composite",
            desc: bool = True, party: str | None = None,
            chamber: str | None = None, state: str | None = None,
            q: str | None = None) -> dict:
    if sort not in SORT_COLS:
        raise HTTPException(400, f"bad sort column; allowed: {sorted(SORT_COLS)}")
    limit = max(1, min(int(limit), MAX_LIMIT))
    where, params = [], []
    for col, val in (("m.party", party), ("m.chamber", chamber), ("m.state", state)):
        if val:
            where.append(f"{col} = ?")
            params.append(val.upper())
    if q:
        where.append("m.full_name LIKE ?")
        params.append(f"%{q}%")
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    # LEFT JOIN: a member that appears only in trades (no members row) still ranks.
    base = f"FROM member_scores s LEFT JOIN members m USING (bioguide_id){cond}"
    # NULLs (unscoreable members) sink to the bottom regardless of direction.
    order = f"ORDER BY s.{sort} IS NULL, s.{sort} {'DESC' if desc else 'ASC'}" \
        if sort != "full_name" else f"ORDER BY m.full_name {'DESC' if desc else 'ASC'}"
    conn = _ro_conn()
    try:
        total = conn.execute(f"SELECT COUNT(*) {base}", params).fetchone()[0]
        rows = _ds(conn.execute(f"""
            SELECT s.bioguide_id, m.full_name, m.party, m.chamber, m.state,
                   s.trades_total, s.trades_scored, s.coverage, s.excess_30,
                   s.excess_90, s.trading_score, s.donation_score,
                   s.total_receipts, s.hit_rate, s.composite
            {base} {order} LIMIT ? OFFSET ?""", (*params, limit, int(offset))))
        return {"rows": rows, "total": total, "limit": limit, "offset": offset}
    finally:
        conn.close()


@router.get("/members/{bioguide}")
def member_detail(bioguide: str, limit: int = 50) -> dict:
    limit = max(1, min(int(limit), MAX_LIMIT))
    conn = _ro_conn()
    try:
        member = conn.execute("SELECT * FROM members WHERE bioguide_id=?",
                              (bioguide,)).fetchone()
        has_trades = conn.execute("SELECT 1 FROM trades WHERE bioguide_id=? LIMIT 1",
                                  (bioguide,)).fetchone()
        if member is None and has_trades is None:
            raise HTTPException(404, "unknown member")
        score = conn.execute("SELECT * FROM member_scores WHERE bioguide_id=?",
                             (bioguide,)).fetchone()
        committees_rows = _ds(conn.execute(
            "SELECT committee, role FROM member_committees WHERE bioguide_id=? "
            "ORDER BY committee", (bioguide,)))
        sectors = sectors_for_committees(
            [c["committee"] for c in committees_rows],
            get_config().external.get("committee_sectors", {}))
        trades = _ds(conn.execute("""
            SELECT t.ticker, t.txn_type, t.txn_date, t.amount_min, t.amount_max,
                   t.disclosure_lag_days, r.entry_date, r.excess_30, r.mature_30,
                   r.excess_90, r.mature_90
            FROM trades t LEFT JOIN trade_returns r USING (uid)
            WHERE t.bioguide_id=? ORDER BY t.txn_date DESC LIMIT ?""",
            (bioguide, limit)))
        holdings = _ds(conn.execute("""
            SELECT ticker, shares, value_usd, as_of FROM member_holdings
            WHERE bioguide_id=? ORDER BY value_usd DESC LIMIT 20""", (bioguide,)))
        contacts = _ds(conn.execute("""
            SELECT source, counterparty_type, counterparty_name, interaction_count,
                   first_seen, last_seen
            FROM member_contacts WHERE bioguide_id=?
            ORDER BY interaction_count DESC LIMIT 15""", (bioguide,)))
        post_count = conn.execute(
            "SELECT COUNT(*) FROM member_posts WHERE bioguide_id=?",
            (bioguide,)).fetchone()[0] if _has_table(conn, "member_posts") else 0
        return {"member": dict(member) if member else {"bioguide_id": bioguide},
                "score": dict(score) if score else None,
                "sectors": sectors, "trades": trades, "holdings": holdings,
                "contacts": contacts, "post_count": post_count}
    finally:
        conn.close()


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone() is not None


def _posts_page(conn: sqlite3.Connection, bioguide: str | None,
                limit: int, offset: int) -> dict:
    # A DB from before the member_posts migration has no table yet — empty, not 500.
    if not _has_table(conn, "member_posts"):
        return {"posts": [], "total": 0, "limit": limit, "offset": offset}
    where, params = "", []
    if bioguide:
        where, params = " WHERE p.bioguide_id = ?", [bioguide]
    total = conn.execute(
        f"SELECT COUNT(*) FROM member_posts p{where}", params).fetchone()[0]
    posts = _ds(conn.execute(f"""
        SELECT p.bioguide_id, p.handle, p.author_did, p.author_handle, p.uri,
               p.text, p.created_at, p.is_repost, p.reply_count, p.repost_count,
               p.like_count, p.quote_count, m.full_name, m.party, m.chamber, m.state
        FROM member_posts p LEFT JOIN members m USING (bioguide_id){where}
        ORDER BY p.created_at DESC LIMIT ? OFFSET ?""",
        (*params, limit, int(offset))))
    return {"posts": posts, "total": total, "limit": limit, "offset": offset}


@router.get("/posts")
def posts(limit: int = 50, offset: int = 0, bioguide: str | None = None) -> dict:
    limit = max(1, min(int(limit), MAX_LIMIT))
    conn = _ro_conn()
    try:
        return _posts_page(conn, bioguide, limit, offset)
    finally:
        conn.close()


@router.get("/posts/authors")
def post_authors() -> dict:
    """Members with stored posts — feeds the Stream view's filter dropdown."""
    conn = _ro_conn()
    try:
        if not _has_table(conn, "member_posts"):
            return {"authors": []}
        authors = _ds(conn.execute("""
            SELECT p.bioguide_id, COALESCE(m.full_name, p.bioguide_id) full_name,
                   MAX(p.handle) handle, COUNT(*) post_count
            FROM member_posts p LEFT JOIN members m USING (bioguide_id)
            GROUP BY p.bioguide_id ORDER BY post_count DESC"""))
        return {"authors": authors}
    finally:
        conn.close()


@router.get("/members/{bioguide}/posts")
def member_posts(bioguide: str, limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(int(limit), MAX_LIMIT))
    conn = _ro_conn()
    try:
        return _posts_page(conn, bioguide, limit, offset)
    finally:
        conn.close()
