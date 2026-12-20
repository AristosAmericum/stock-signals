"""Read-only access to the reference knowledge base (`data/reference.sqlite`).

Inspection must never mutate the KB, so the connection is opened with the SQLite
URI `mode=ro` flag — any write raises rather than silently succeeding. Path
resolution mirrors the loaders (`config.yaml` `dataset.reference_db_path`,
default `data/reference.sqlite`) so the CLI and the build step agree on the file.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from src.config import Config, load_config
from src.storage.dataset_db import TABLES

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "data" / "reference.sqlite"

# The inspectable tables, straight from the schema registry so the CLI can never
# drift from the loaders' view of the world.
TABLE_NAMES: tuple[str, ...] = tuple(TABLES)


class InspectError(RuntimeError):
    """User-facing CLI error — printed without a traceback by __main__."""


def resolve_db_path(cfg: Config | None = None, override: str | Path | None = None) -> Path:
    """Where the reference DB lives. Explicit `override` wins, then config, then default."""
    if override:
        return Path(override)
    if cfg is None:
        try:
            cfg = load_config()
        except Exception:
            return DEFAULT_DB
    return cfg.path(cfg.dataset.get("reference_db_path", "data/reference.sqlite"))


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open `db_path` READ-ONLY. Raises InspectError with a fix hint if missing."""
    p = Path(db_path)
    if not p.exists():
        raise InspectError(
            f"reference DB not found at {p}. Build it first: "
            f"python -m src.dataset.build --source all"
        )
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def rows(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> list[sqlite3.Row]:
    """Run a query and return all rows (each a sqlite3.Row, dict-accessible)."""
    return conn.execute(sql, tuple(params)).fetchall()


def one(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> sqlite3.Row | None:
    """Run a query and return the first row or None."""
    return conn.execute(sql, tuple(params)).fetchone()
