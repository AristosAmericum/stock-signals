"""Trump-family disclosure tracker over reference.sqlite (read-only).

Surfaces, for the tracked principals (Donald J. Trump + family), the filing
EVENTS we watch (OGE 278/278-T disclosures and SEC Form 3/4/5 filings by Donald
Trump Jr. / Eric Trump, in `principal_filings`) plus their trades — the Quiver
`principal_trades` stream for Trump and the parsed Form 4 lines in
`insider_trades` filtered to the family reporting-owner CIKs.

Same mode=ro connection discipline as `members.py`/`reference.py`: this router
can never mutate the KB. `_has_table` degrades a pre-migration DB to empty
results (200) rather than 500; a missing DB file is a 503.

CIK matching is padding-drift-proof: config carries zero-padded CIKs
(`0002016181`) while `insider_trades.insider_cik` may be stored unpadded
(`2016181`), so every compare is `CAST(insider_cik AS INTEGER) = <int>`.
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException

from ..deps import get_config, reference_db_path

router = APIRouter(prefix="/api/family", tags=["family"])

MAX_LIMIT = 200
SOURCES = ("oge", "sec")


def _ro_conn() -> sqlite3.Connection:
    path = reference_db_path()
    if not path.exists():
        raise HTTPException(503, "reference.sqlite not found")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _ds(rows) -> list[dict]:
    return [dict(r) for r in rows]


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone() is not None


def _clamp(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(int(limit), MAX_LIMIT)), max(0, int(offset))


def _family_cik_map() -> dict[str, str]:
    """{principal_id: unpadded-cik-str} from config `dataset.sec_persons`.

    Keyed by each entry's principal_id (falling back to the slug key) so the
    same map resolves both the summary CIK column and the insider-trade legs.
    Non-integer / missing CIKs are skipped.
    """
    out: dict[str, str] = {}
    for slug, meta in (get_config().dataset.get("sec_persons") or {}).items():
        meta = meta or {}
        pid = meta.get("principal_id") or slug
        cik = meta.get("cik")
        if cik is None:
            continue
        try:
            out[pid] = str(int(str(cik)))
        except (TypeError, ValueError):
            continue
    return out


@router.get("/summary")
def family_summary() -> list[dict]:
    fam = _family_cik_map()
    conn = _ro_conn()
    try:
        if not _has_table(conn, "principals"):
            return []
        has_social = _has_table(conn, "principal_social")
        has_filings = _has_table(conn, "principal_filings")
        has_ptrades = _has_table(conn, "principal_trades")
        has_insider = _has_table(conn, "insider_trades")

        out: list[dict] = []
        for p in conn.execute("SELECT id, name, role FROM principals ORDER BY id"):
            pid = p["id"]
            cik = fam.get(pid)
            socials = _ds(conn.execute(
                "SELECT platform, handle FROM principal_social "
                "WHERE principal_id=? ORDER BY platform", (pid,))) if has_social else []
            if has_filings:
                filings_count = conn.execute(
                    "SELECT COUNT(*) FROM principal_filings WHERE principal_id=?",
                    (pid,)).fetchone()[0]
                lr = conn.execute(
                    "SELECT form, filed_date, title, url FROM principal_filings "
                    "WHERE principal_id=? "
                    "ORDER BY (filed_date IS NULL), filed_date DESC, id DESC LIMIT 1",
                    (pid,)).fetchone()
                latest = dict(lr) if lr else None
            else:
                filings_count, latest = 0, None
            trades_count = conn.execute(
                "SELECT COUNT(*) FROM principal_trades WHERE principal_id=?",
                (pid,)).fetchone()[0] if has_ptrades else 0
            if has_insider and cik is not None:
                trades_count += conn.execute(
                    "SELECT COUNT(*) FROM insider_trades "
                    "WHERE CAST(insider_cik AS INTEGER)=?", (int(cik),)).fetchone()[0]
            out.append({
                "principal_id": pid, "name": p["name"], "role": p["role"],
                "cik": cik, "socials": socials, "filings_count": filings_count,
                "latest_filing": latest, "trades_count": trades_count,
            })
        return out
    finally:
        conn.close()


@router.get("/filings")
def family_filings(person: str | None = None, source: str | None = None,
                   limit: int = 50, offset: int = 0) -> dict:
    if source is not None and source not in SOURCES:
        raise HTTPException(400, f"bad source; allowed: {list(SOURCES)}")
    limit, offset = _clamp(limit, offset)
    conn = _ro_conn()
    try:
        if not _has_table(conn, "principal_filings"):
            return {"rows": [], "total": 0, "limit": limit, "offset": offset}
        where, params = [], []
        if person:
            where.append("principal_id = ?")
            params.append(person)
        if source:
            where.append("source = ?")
            params.append(source)
        cond = (" WHERE " + " AND ".join(where)) if where else ""
        total = conn.execute(
            f"SELECT COUNT(*) FROM principal_filings{cond}", params).fetchone()[0]
        rows = _ds(conn.execute(
            f"SELECT id, principal_id, person, cik, form, filed_date, source, "
            f"title, url FROM principal_filings{cond} "
            f"ORDER BY (filed_date IS NULL), filed_date DESC, id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset)))
        return {"rows": rows, "total": total, "limit": limit, "offset": offset}
    finally:
        conn.close()


@router.get("/trades")
def family_trades(person: str | None = None,
                  limit: int = 50, offset: int = 0) -> dict:
    limit, offset = _clamp(limit, offset)
    fam = _family_cik_map()
    # which (principal_id, cik) pairs feed the SEC leg — narrowed by `person`.
    sec_pairs = [(pid, cik) for pid, cik in fam.items()
                 if not person or pid == person]
    conn = _ro_conn()
    try:
        legs, params = [], []
        if _has_table(conn, "principal_trades"):
            q = ("SELECT 'quiver' AS src, principal_id, ticker, txn_type, date, "
                 "amount, NULL AS detail FROM principal_trades")
            if person:
                q += " WHERE principal_id = ?"
                params.append(person)
            legs.append(q)
        if _has_table(conn, "insider_trades") and sec_pairs:
            # CASE maps each CIK back to its slug; WHERE IN keeps only family rows.
            case = " ".join("WHEN ? THEN ?" for _ in sec_pairs)
            for pid, cik in sec_pairs:
                params.extend([int(cik), pid])
            marks = ", ".join("?" for _ in sec_pairs)
            legs.append(
                "SELECT 'sec' AS src, "
                f"CASE CAST(insider_cik AS INTEGER) {case} ELSE NULL END AS principal_id, "
                "ticker, "
                "CASE txn_code WHEN 'P' THEN 'buy' WHEN 'S' THEN 'sell' END AS txn_type, "
                "txn_date AS date, value AS amount, "
                "insider_name || COALESCE(' — ' || officer_title, '') AS detail "
                f"FROM insider_trades WHERE CAST(insider_cik AS INTEGER) IN ({marks})")
            params.extend(int(cik) for _, cik in sec_pairs)

        if not legs:
            return {"rows": [], "total": 0, "limit": limit, "offset": offset}

        union = " UNION ALL ".join(legs)
        total = conn.execute(
            f"SELECT COUNT(*) FROM ({union})", params).fetchone()[0]
        rows = _ds(conn.execute(
            f"SELECT * FROM ({union}) ORDER BY (date IS NULL), date DESC "
            f"LIMIT ? OFFSET ?", (*params, limit, offset)))
        return {"rows": rows, "total": total, "limit": limit, "offset": offset}
    finally:
        conn.close()
