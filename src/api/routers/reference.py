"""Server-side explorer over reference.sqlite (replaces in-browser sql.js, so the
901 MB DB never ships to the client). Every query opens the file READ-ONLY and
the SQL endpoint accepts a single SELECT/WITH statement only."""
from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..deps import reference_db_path

router = APIRouter(prefix="/api/reference", tags=["reference"])

MAX_ROWS = 1000
_READONLY_RE = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ro_conn() -> sqlite3.Connection:
    path = reference_db_path()
    if not path.exists():
        raise HTTPException(503, "reference.sqlite not found")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


@router.get("/tables")
def tables() -> dict:
    conn = _ro_conn()
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
        out = []
        for name in names:
            n = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            cols = [c[1] for c in conn.execute(f'PRAGMA table_info("{name}")').fetchall()]
            out.append({"name": name, "rows": n, "columns": cols})
        return {"tables": out}
    finally:
        conn.close()


@router.get("/table/{name}")
def table(name: str, limit: int = 100, offset: int = 0,
          order_by: str | None = None, desc: bool = False) -> dict:
    if not _IDENT_RE.match(name):
        raise HTTPException(400, "bad table name")
    limit = max(1, min(int(limit), MAX_ROWS))
    conn = _ro_conn()
    try:
        cols = [c[1] for c in conn.execute(f'PRAGMA table_info("{name}")').fetchall()]
        if not cols:
            raise HTTPException(404, "table not found")
        q = f'SELECT * FROM "{name}"'
        if order_by:
            if not _IDENT_RE.match(order_by) or order_by not in cols:
                raise HTTPException(400, "bad order_by")
            q += f' ORDER BY "{order_by}" {"DESC" if desc else "ASC"}'
        q += " LIMIT ? OFFSET ?"
        rows = [dict(r) for r in conn.execute(q, (limit, int(offset))).fetchall()]
        total = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        return {"name": name, "columns": cols, "rows": rows, "total": total,
                "limit": limit, "offset": offset}
    finally:
        conn.close()


class SqlRequest(BaseModel):
    sql: str


@router.post("/sql")
def run_sql(req: SqlRequest) -> dict:
    sql = (req.sql or "").strip().rstrip(";")
    if not _READONLY_RE.match(sql):
        raise HTTPException(400, "only a single SELECT/WITH query is allowed")
    if ";" in sql:
        raise HTTPException(400, "only one statement is allowed")
    conn = _ro_conn()
    try:
        cur = conn.execute(sql)
        rows = [dict(r) for r in cur.fetchmany(MAX_ROWS)]
        cols = [d[0] for d in cur.description] if cur.description else []
        return {"columns": cols, "rows": rows, "truncated": len(rows) >= MAX_ROWS}
    except sqlite3.Error as e:
        raise HTTPException(400, f"sql error: {e}")
    finally:
        conn.close()
