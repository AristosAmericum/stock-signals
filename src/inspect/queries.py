"""Curated joins over the reference KB — the domain glue a generic SQLite viewer
can't give you.

Each `*_card` builds one human-facing view by joining across the schema the way an
analyst actually reads it: a member with their trades + committees + sphere, a
ticker with who-in-Congress touched it + contracts + lobbying + a price summary.
Cards are returned as small dataclasses so `render.py` owns *how* they print and
this module owns *what* they contain. Everything runs over a read-only connection
(see `db.py`); nothing here writes.

Price summaries deliberately never `SELECT *` the 8.5M-row `security_prices` —
they use the `idx_prices_ticker` index with `WHERE ticker=?` + aggregates, so a
card stays instant no matter how wide the history grows.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from src.inspect.db import TABLE_NAMES, InspectError, one, rows
from src.signals.congress_committee import sectors_for_committees


def _d(row: sqlite3.Row | None) -> dict:
    return dict(row) if row is not None else {}


def _ds(rs) -> list[dict]:
    return [dict(r) for r in rs]


# ===== member card =====================================================
@dataclass
class MemberCard:
    member: dict
    sectors: list[str]
    trades: list[dict]
    holdings: list[dict]
    contacts: list[dict]
    trade_count: int = 0
    contact_count: int = 0


def member_card(conn: sqlite3.Connection, bioguide_id: str, *, limit: int = 20,
                committee_sectors: dict | None = None) -> MemberCard:
    """Identity + privileged-knowledge sectors + recent trades + holdings + top sphere contacts.

    Tolerates members that only appear in `trades` (no `members` row): the card
    still renders with whatever identity we have. `committee_sectors` maps committee
    name fragments to sector keywords (from config.yaml `external.committee_sectors`);
    when None the sectors list is empty but committees are still fetched for the count.
    """
    member = _d(one(conn, "SELECT * FROM members WHERE bioguide_id=?", (bioguide_id,)))
    if not member:
        member = {"bioguide_id": bioguide_id, "full_name": None}
    committees_rows = _ds(rows(
        conn, "SELECT committee, role FROM member_committees WHERE bioguide_id=? ORDER BY committee",
        (bioguide_id,)))
    sectors = sectors_for_committees(
        [c["committee"] for c in committees_rows], committee_sectors)
    trades = _ds(rows(conn, """
        SELECT ticker, txn_type, txn_date, amount_min, amount_max, disclosure_lag_days
        FROM trades WHERE bioguide_id=? ORDER BY txn_date DESC LIMIT ?""",
        (bioguide_id, limit)))
    holdings = _ds(rows(conn, """
        SELECT ticker, shares, value_usd, as_of FROM member_holdings
        WHERE bioguide_id=? ORDER BY value_usd DESC LIMIT ?""", (bioguide_id, limit)))
    contacts = _ds(rows(conn, """
        SELECT source, counterparty_name, interaction_count, first_seen, last_seen
        FROM member_contacts WHERE bioguide_id=?
        ORDER BY interaction_count DESC LIMIT ?""", (bioguide_id, limit)))
    trade_count = one(conn, "SELECT COUNT(*) n FROM trades WHERE bioguide_id=?", (bioguide_id,))["n"]
    contact_count = one(conn, "SELECT COUNT(*) n FROM member_contacts WHERE bioguide_id=?",
                        (bioguide_id,))["n"]
    return MemberCard(member, sectors, trades, holdings, contacts, trade_count, contact_count)


# ===== ticker card =====================================================
@dataclass
class TickerCard:
    security: dict
    traders: list[dict]
    contracts: list[dict]
    lobbying: list[dict]
    price: dict = field(default_factory=dict)
    trader_count: int = 0
    contract_count: int = 0
    lobby_count: int = 0


def _price_summary(conn: sqlite3.Connection, ticker: str) -> dict:
    """Last close + 52-week range + avg volume, all via the ticker index."""
    agg = one(conn, """
        SELECT COUNT(*) n, MIN(date) first_date, MAX(date) last_date, AVG(volume) avg_volume
        FROM security_prices WHERE ticker=?""", (ticker,))
    if not agg or not agg["n"]:
        return {}
    last = one(conn, "SELECT date, close FROM security_prices WHERE ticker=? ORDER BY date DESC LIMIT 1",
               (ticker,))
    hl = one(conn, """
        SELECT MIN(low) low_52w, MAX(high) high_52w FROM security_prices
        WHERE ticker=? AND date >= date(?, '-1 year')""", (ticker, last["date"]))
    return {
        "rows": agg["n"], "first_date": agg["first_date"], "last_date": last["date"],
        "last_close": last["close"], "avg_volume": agg["avg_volume"],
        "low_52w": hl["low_52w"], "high_52w": hl["high_52w"],
    }


def ticker_card(conn: sqlite3.Connection, ticker: str, *, limit: int = 20) -> TickerCard:
    """Fundamentals + who-in-Congress traded it + gov contracts + lobbying + price."""
    security = _d(one(conn, "SELECT * FROM securities WHERE ticker=?", (ticker,)))
    if not security:
        security = {"ticker": ticker, "name": None}
    traders = _ds(rows(conn, """
        SELECT t.bioguide_id, m.full_name, m.party, m.chamber, t.txn_type, t.txn_date,
               t.amount_min, t.amount_max
        FROM trades t LEFT JOIN members m USING (bioguide_id)
        WHERE t.ticker=? ORDER BY t.txn_date DESC LIMIT ?""", (ticker, limit)))
    contracts = _ds(rows(conn, """
        SELECT date, amount, agency FROM gov_contracts WHERE ticker=?
        ORDER BY date DESC LIMIT ?""", (ticker, limit)))
    lobbying = _ds(rows(conn, """
        SELECT date, amount, client, registrant FROM lobbying WHERE ticker=?
        ORDER BY date DESC LIMIT ?""", (ticker, limit)))
    trader_count = one(conn, "SELECT COUNT(*) n FROM trades WHERE ticker=?", (ticker,))["n"]
    contract_count = one(conn, "SELECT COUNT(*) n FROM gov_contracts WHERE ticker=?", (ticker,))["n"]
    lobby_count = one(conn, "SELECT COUNT(*) n FROM lobbying WHERE ticker=?", (ticker,))["n"]
    return TickerCard(security, traders, contracts, lobbying, _price_summary(conn, ticker),
                      trader_count, contract_count, lobby_count)


# ===== sphere (network) view ===========================================
@dataclass
class SphereView:
    bioguide_id: str
    member_name: str | None
    contacts: list[dict]
    edges_by_source: list[dict]
    total_edges: int = 0


def sphere_view(conn: sqlite3.Connection, bioguide_id: str, *, limit: int = 30) -> SphereView:
    """The member's interaction graph: contacts rollup + raw-edge counts by source."""
    name_row = one(conn, "SELECT full_name FROM members WHERE bioguide_id=?", (bioguide_id,))
    contacts = _ds(rows(conn, """
        SELECT source, counterparty_type, counterparty_name, interaction_count, first_seen, last_seen
        FROM member_contacts WHERE bioguide_id=?
        ORDER BY interaction_count DESC LIMIT ?""", (bioguide_id, limit)))
    edges_by_source = _ds(rows(conn, """
        SELECT source, COUNT(*) n FROM member_interactions WHERE bioguide_id=?
        GROUP BY source ORDER BY n DESC""", (bioguide_id,)))
    total = one(conn, "SELECT COUNT(*) n FROM member_interactions WHERE bioguide_id=?",
                (bioguide_id,))["n"]
    return SphereView(bioguide_id, name_row["full_name"] if name_row else None,
                      contacts, edges_by_source, total)


# ===== flat table browse ===============================================
def browse(conn: sqlite3.Connection, table: str, where: str = "", params: list | None = None,
           *, limit: int = 50, order: str | None = None) -> tuple[list[str], list[dict]]:
    """List any reference table with a (pre-built, parameterized) WHERE clause.

    `where` is the bare condition from `filters.build_where` (no leading WHERE);
    `order` is an optional already-validated column. LIMIT always bounds the scan
    so even `security_prices` stays cheap.
    """
    if table not in TABLE_NAMES:
        raise InspectError(f"unknown table {table!r}. Valid: {', '.join(TABLE_NAMES)}")
    sql = f'SELECT * FROM "{table}"'
    if where:
        sql += f" WHERE {where}"
    if order:
        sql += f' ORDER BY "{order}" DESC'
    sql += " LIMIT ?"
    cur = conn.execute(sql, tuple(params or []) + (limit,))
    cols = [c[0] for c in cur.description]
    return cols, [dict(r) for r in cur.fetchall()]


def count(conn: sqlite3.Connection, table: str, where: str = "", params: list | None = None) -> int:
    """Total matching rows for a browse (so we can show "showing N of M")."""
    if table not in TABLE_NAMES:
        raise InspectError(f"unknown table {table!r}")
    sql = f'SELECT COUNT(*) n FROM "{table}"'
    if where:
        sql += f" WHERE {where}"
    return conn.execute(sql, tuple(params or [])).fetchone()["n"]
