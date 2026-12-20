"""Relational reference dataset — `data/reference.sqlite`.

This is the KNOWLEDGE BASE the agent reasons over, distinct from the audit trail
in `db.py` (runs/scores/orders). It is anchored on the people we believe trade
with an edge — **Congress members** and **principals** (the executive / Trump) —
plus the **securities** universe, joined by trades, holdings, donors, contracts,
lobbying, and sentiment.

Design rules (mirroring `src/storage/db.py`):
  - One `DatasetStore` owns the connection + schema.
  - Writes are idempotent UPSERTs so a re-run of any loader never duplicates.
  - Loaders never write here directly; they emit staging parquet and the merge
    step (`src/dataset/merge.py`) calls `upsert_frame` once, serially. That keeps
    SQLite's single-writer model happy while many loaders run in parallel.

UPSERT semantics: dimension rows (members, securities) are updated with
COALESCE(new, old) so a loader that only knows SOME columns never clobbers
columns another loader filled. Fact rows (trades, contracts, …) carry a `uid`
hash of their natural key so the same event lands exactly once regardless of
NULLs in the key (SQLite treats NULLs as distinct, which would otherwise defeat
a composite UNIQUE).
"""
from __future__ import annotations

import hashlib
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

SCHEMA = """
-- ===== ANCHOR 1: Congress members ======================================
CREATE TABLE IF NOT EXISTS members (
    bioguide_id   TEXT PRIMARY KEY,
    first_name    TEXT,
    last_name     TEXT,
    full_name     TEXT,
    party         TEXT,          -- D | R | I
    chamber       TEXT,          -- S | H
    state         TEXT,
    district      TEXT,          -- NULL for senators
    term_start    TEXT,
    first_elected TEXT,
    years_serving INTEGER,
    in_office     INTEGER,
    birthday      TEXT,
    gender        TEXT,
    bio           TEXT,
    net_worth     REAL,          -- best-effort; NULL until sourced
    source        TEXT,
    updated_at    TEXT
);
CREATE TABLE IF NOT EXISTS member_committees (
    bioguide_id TEXT NOT NULL,
    committee   TEXT NOT NULL,
    role        TEXT,
    UNIQUE(bioguide_id, committee)
);
CREATE TABLE IF NOT EXISTS member_social (
    bioguide_id TEXT NOT NULL,
    platform    TEXT NOT NULL,   -- twitter | bluesky | instagram | facebook | youtube
    handle      TEXT,
    UNIQUE(bioguide_id, platform)
);
CREATE TABLE IF NOT EXISTS member_associates (
    bioguide_id TEXT NOT NULL,
    relation    TEXT NOT NULL,   -- spouse | child | ...
    name        TEXT NOT NULL,
    notes       TEXT,
    UNIQUE(bioguide_id, relation, name)
);
CREATE TABLE IF NOT EXISTS member_holdings (
    bioguide_id TEXT NOT NULL,
    ticker      TEXT NOT NULL,
    shares      REAL,
    value_usd   REAL,
    as_of       TEXT NOT NULL,
    UNIQUE(bioguide_id, ticker, as_of)
);
-- The "sphere of interaction": each dated edge from a member to someone/something
-- they interact with (another member, a social handle, a donor/lobbying org).
-- member_interactions holds the raw events; member_contacts is the derived
-- per-counterparty rollup (first_seen/last_seen/count = timing + relationship
-- length) rebuilt from it after every merge.
CREATE TABLE IF NOT EXISTS member_interactions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    uid               TEXT UNIQUE,
    bioguide_id       TEXT NOT NULL,
    source            TEXT NOT NULL,   -- cosponsor | bluesky | donor | lobbying
    kind              TEXT NOT NULL,   -- cosponsor | reply | repost | mention | follow | donation | lobby_contact
    counterparty_type TEXT,            -- member | handle | org | company
    counterparty_id   TEXT,            -- bioguide / DID / org-name key
    counterparty_name TEXT,
    date              TEXT,
    ticker            TEXT,            -- NULL unless the edge is about a stock
    detail            TEXT
);
CREATE TABLE IF NOT EXISTS member_contacts (
    bioguide_id       TEXT NOT NULL,
    counterparty_type TEXT,
    counterparty_id   TEXT NOT NULL,
    counterparty_name TEXT,
    source            TEXT NOT NULL,
    first_seen        TEXT,
    last_seen         TEXT,
    interaction_count INTEGER,
    UNIQUE(bioguide_id, source, counterparty_id)
);
-- Bluesky post stream for seeded members (bluesky loader). One row per feed
-- item per feed OWNER: a post two members repost lands twice, keyed by
-- (bioguide_id, uri, is_repost). Engagement counts refresh via COALESCE upsert.
CREATE TABLE IF NOT EXISTS member_posts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT UNIQUE,
    bioguide_id   TEXT NOT NULL,     -- feed owner (seeded member)
    handle        TEXT,              -- the member's seeded handle
    author_did    TEXT,              -- actual post author (differs on reposts)
    author_handle TEXT,
    uri           TEXT,              -- AT-URI of the post
    text          TEXT,
    created_at    TEXT,              -- full ISO timestamp (reposts: reason.indexedAt)
    is_repost     INTEGER,
    reply_count   INTEGER,
    repost_count  INTEGER,
    like_count    INTEGER,
    quote_count   INTEGER,
    ingested_at   TEXT
);
CREATE TABLE IF NOT EXISTS trades (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    uid                 TEXT UNIQUE,
    bioguide_id         TEXT,
    ticker              TEXT,
    txn_type            TEXT,    -- buy | sell
    txn_date            TEXT,
    report_date         TEXT,
    amount_min          REAL,
    amount_max          REAL,
    raw_amount          TEXT,
    disclosure_lag_days INTEGER
);

-- ===== ANCHOR 2: Securities (full Robinhood universe) ==================
CREATE TABLE IF NOT EXISTS securities (
    ticker         TEXT PRIMARY KEY,
    name           TEXT,
    cik            TEXT,
    sector         TEXT,
    industry       TEXT,
    market_cap     REAL,
    num_employees  INTEGER,
    pe_ratio       REAL,
    rh_tradable    INTEGER,
    avg_volume_1y  REAL,
    in_sp500       INTEGER,
    in_nasdaq100   INTEGER,
    in_russell1000 INTEGER,
    in_dow         INTEGER,
    updated_at     TEXT
);
CREATE TABLE IF NOT EXISTS security_prices (
    ticker TEXT NOT NULL,
    date   TEXT NOT NULL,
    open   REAL,
    high   REAL,
    low    REAL,
    close  REAL,
    volume REAL,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS gov_contracts (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    uid    TEXT UNIQUE,
    ticker TEXT,
    date   TEXT,
    amount REAL,
    agency TEXT,
    source TEXT
);
CREATE TABLE IF NOT EXISTS lobbying (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    uid        TEXT UNIQUE,
    ticker     TEXT,
    date       TEXT,
    amount     REAL,
    client     TEXT,
    registrant TEXT,
    source     TEXT
);
CREATE TABLE IF NOT EXISTS security_sentiment (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT UNIQUE,
    ticker       TEXT,
    date         TEXT,
    source       TEXT,           -- scotus | legislation | twitter
    signed_value REAL,
    detail       TEXT
);
-- Supply-chain leading indicators (Round 2). commodity_series = continuous numeric
-- series (PPI/commodity/inventory/port/surveillance); import_flow = HS-code customs
-- volumes. Signed dated supply-chain events reuse security_sentiment above.
CREATE TABLE IF NOT EXISTS commodity_series (
    series_id TEXT NOT NULL,
    source    TEXT NOT NULL,
    date      TEXT NOT NULL,
    value     REAL,
    unit      TEXT,
    PRIMARY KEY (series_id, date)
);
CREATE TABLE IF NOT EXISTS import_flow (
    hs_code   TEXT,
    country   TEXT,
    date      TEXT,
    value_usd REAL,
    qty       REAL,
    source    TEXT,
    PRIMARY KEY (hs_code, country, date)
);
-- Drug/device shortage roster (fda_drug_shortages / fda_device_shortages). A fact
-- row per (product, date_added, source); status flips current->resolved via UPSERT.
CREATE TABLE IF NOT EXISTS supply_shortage (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT UNIQUE,
    ticker        TEXT,
    product       TEXT,
    date_added    TEXT,
    date_resolved TEXT,
    status        TEXT,
    source        TEXT
);
CREATE TABLE IF NOT EXISTS insider_trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT UNIQUE,
    ticker        TEXT,
    issuer_cik    TEXT,
    insider_cik   TEXT,
    insider_name  TEXT,
    is_officer    INTEGER,
    is_director   INTEGER,
    is_ten_pct    INTEGER,
    officer_title TEXT,
    txn_code      TEXT,
    txn_date      TEXT,
    filing_date   TEXT,
    shares        REAL,
    price         REAL,
    value         REAL,
    accession     TEXT,
    source        TEXT
);
CREATE TABLE IF NOT EXISTS donors (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    uid               TEXT UNIQUE,
    company_ticker    TEXT,
    recipient_bioguide TEXT,
    donor_name        TEXT,
    amount            REAL,
    cycle             TEXT
);
-- FEC per-cycle candidate-committee totals (fec_donations loader). Kept apart
-- from `donors`: that table's (company_ticker, donor_name) rows are Quiver
-- corporate-donor semantics; these are official committee money magnitudes.
CREATE TABLE IF NOT EXISTS fec_totals (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    uid                  TEXT UNIQUE,
    bioguide_id          TEXT NOT NULL,
    fec_candidate_id     TEXT,
    cycle                INTEGER,
    receipts             REAL,
    disbursements        REAL,
    individual_itemized  REAL,
    pac_contributions    REAL,
    cash_on_hand         REAL
);
-- Corruption-score derived tables (src/analytics/corruption.py). Rebuilt
-- authoritatively (clear + insert) at merge time — never UPSERT-accreted.
-- excess_* store the DIRECTED excess vs the benchmark (sign flipped for sells),
-- so positive always means "good for the member". All dollar weights are
-- disclosure-range midpoints — estimates, not executions.
CREATE TABLE IF NOT EXISTS trade_returns (
    uid          TEXT PRIMARY KEY,   -- = trades.uid (1:1)
    bioguide_id  TEXT,
    ticker       TEXT,
    txn_type     TEXT,
    txn_date     TEXT,
    entry_date   TEXT,               -- NULL = unscoreable (no price within gap)
    weight       REAL,
    exit_date_30 TEXT,
    ret_30       REAL,
    spy_30       REAL,
    excess_30    REAL,
    mature_30    INTEGER,
    exit_date_90 TEXT,
    ret_90       REAL,
    spy_90       REAL,
    excess_90    REAL,
    mature_90    INTEGER,
    computed_at  TEXT
);
CREATE TABLE IF NOT EXISTS member_scores (
    bioguide_id    TEXT PRIMARY KEY,
    trades_total   INTEGER,
    trades_scored  INTEGER,
    coverage       REAL,
    excess_30      REAL,             -- dollar-weighted mean directed excess
    excess_90      REAL,
    trading_raw    REAL,             -- shrunk blend of horizon means
    trading_score  REAL,             -- percentile 0-100
    hit_rate       REAL,
    total_receipts REAL,
    donation_score REAL,             -- NULL when member has no FEC rows
    composite      REAL,             -- renormalized to trading when donation NULL
    computed_at    TEXT
);

-- ===== ANCHOR 3: Principals (Trump; extensible) ========================
CREATE TABLE IF NOT EXISTS principals (
    id   TEXT PRIMARY KEY,       -- slug, e.g. 'trump'
    name TEXT,
    role TEXT
);
CREATE TABLE IF NOT EXISTS principal_associates (
    principal_id TEXT NOT NULL,
    relation     TEXT NOT NULL,  -- family | cabinet | ...
    name         TEXT NOT NULL,
    role         TEXT,
    UNIQUE(principal_id, relation, name)
);
CREATE TABLE IF NOT EXISTS principal_social (
    principal_id TEXT NOT NULL,
    platform     TEXT NOT NULL,
    handle       TEXT,
    UNIQUE(principal_id, platform)
);
CREATE TABLE IF NOT EXISTS principal_trades (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT UNIQUE,
    principal_id TEXT,
    ticker       TEXT,
    txn_type     TEXT,
    date         TEXT,
    amount       REAL
);
CREATE TABLE IF NOT EXISTS principal_mentions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT UNIQUE,
    principal_id TEXT,
    ticker       TEXT,
    date         TEXT,
    source       TEXT,
    sentiment    REAL,
    text         TEXT
);
-- Filing EVENTS for principals + tracked family (oge_disclosures /
-- sec_person_filings loaders). A "new filing released" tripwire: no PDF
-- parsing; SEC Form 4/5 transactions are parsed separately into insider_trades.
CREATE TABLE IF NOT EXISTS principal_filings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT UNIQUE,
    principal_id TEXT,   -- principals.id slug ('trump' | 'trump_jr' | 'eric_trump')
    person       TEXT,   -- display name
    cik          TEXT,   -- unpadded SEC reporting-owner CIK; NULL for OGE rows
    form         TEXT,   -- '278-T' | '278' | '3' | '4' | '13D/A' | ...
    filed_date   TEXT,   -- YYYY-MM-DD when parseable, else NULL (raw label in title)
    source       TEXT,   -- 'oge' | 'sec'
    title        TEXT,   -- human label, incl. issuer ticker for SEC 3/4/5 when known
    url          TEXT    -- PDF / EDGAR primary-document URL
);

-- ===== Ops =============================================================
CREATE TABLE IF NOT EXISTS ingest_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,
    run_at      TEXT NOT NULL,
    status      TEXT NOT NULL,   -- STATUS_* vocabulary from quiver.py
    http_status INTEGER,
    rows        INTEGER,
    notes       TEXT
);

CREATE INDEX IF NOT EXISTS idx_posts_bioguide ON member_posts(bioguide_id);
CREATE INDEX IF NOT EXISTS idx_posts_created  ON member_posts(created_at);
CREATE INDEX IF NOT EXISTS idx_fec_bioguide ON fec_totals(bioguide_id);
CREATE INDEX IF NOT EXISTS idx_tr_bioguide  ON trade_returns(bioguide_id);
CREATE INDEX IF NOT EXISTS idx_trades_bioguide ON trades(bioguide_id);
CREATE INDEX IF NOT EXISTS idx_trades_ticker   ON trades(ticker);
CREATE INDEX IF NOT EXISTS idx_holdings_ticker ON member_holdings(ticker);
CREATE INDEX IF NOT EXISTS idx_prices_ticker   ON security_prices(ticker);
CREATE INDEX IF NOT EXISTS idx_gov_ticker      ON gov_contracts(ticker);
CREATE INDEX IF NOT EXISTS idx_lobby_ticker    ON lobbying(ticker);
CREATE INDEX IF NOT EXISTS idx_sentiment_ticker ON security_sentiment(ticker);
CREATE INDEX IF NOT EXISTS idx_interactions_bioguide ON member_interactions(bioguide_id);
CREATE INDEX IF NOT EXISTS idx_contacts_bioguide ON member_contacts(bioguide_id);
CREATE INDEX IF NOT EXISTS idx_ingest_source   ON ingest_log(source, run_at);
CREATE INDEX IF NOT EXISTS idx_pfilings_principal ON principal_filings(principal_id, filed_date);
"""

# Per-table contract used by upsert_frame: the column order to write, the ON
# CONFLICT target, and (for fact tables) the natural-key columns hashed into uid.
# Keeping this beside the DDL means a column rename can't silently desync the two.
TABLES: dict[str, dict] = {
    "members": {
        "columns": ["bioguide_id", "first_name", "last_name", "full_name", "party",
                    "chamber", "state", "district", "term_start", "first_elected",
                    "years_serving", "in_office", "birthday", "gender", "bio",
                    "net_worth", "source", "updated_at"],
        "conflict": ["bioguide_id"],
    },
    "member_committees": {
        "columns": ["bioguide_id", "committee", "role"],
        "conflict": ["bioguide_id", "committee"],
    },
    "member_social": {
        "columns": ["bioguide_id", "platform", "handle"],
        "conflict": ["bioguide_id", "platform"],
    },
    "member_associates": {
        "columns": ["bioguide_id", "relation", "name", "notes"],
        "conflict": ["bioguide_id", "relation", "name"],
    },
    "member_holdings": {
        "columns": ["bioguide_id", "ticker", "shares", "value_usd", "as_of"],
        "conflict": ["bioguide_id", "ticker", "as_of"],
    },
    "member_interactions": {
        "columns": ["uid", "bioguide_id", "source", "kind", "counterparty_type",
                    "counterparty_id", "counterparty_name", "date", "ticker", "detail"],
        "conflict": ["uid"],
        "natural_key": ["bioguide_id", "source", "kind", "counterparty_id", "date"],
    },
    "member_contacts": {
        "columns": ["bioguide_id", "counterparty_type", "counterparty_id",
                    "counterparty_name", "source", "first_seen", "last_seen",
                    "interaction_count"],
        "conflict": ["bioguide_id", "source", "counterparty_id"],
    },
    "member_posts": {
        "columns": ["uid", "bioguide_id", "handle", "author_did", "author_handle",
                    "uri", "text", "created_at", "is_repost", "reply_count",
                    "repost_count", "like_count", "quote_count", "ingested_at"],
        "conflict": ["uid"],
        "natural_key": ["bioguide_id", "uri", "is_repost"],
    },
    "trades": {
        "columns": ["uid", "bioguide_id", "ticker", "txn_type", "txn_date",
                    "report_date", "amount_min", "amount_max", "raw_amount",
                    "disclosure_lag_days"],
        "conflict": ["uid"],
        "natural_key": ["bioguide_id", "ticker", "txn_type", "txn_date", "raw_amount"],
    },
    "securities": {
        "columns": ["ticker", "name", "cik", "sector", "industry", "market_cap",
                    "num_employees", "pe_ratio", "rh_tradable", "avg_volume_1y",
                    "in_sp500", "in_nasdaq100", "in_russell1000", "in_dow",
                    "updated_at"],
        "conflict": ["ticker"],
    },
    "security_prices": {
        "columns": ["ticker", "date", "open", "high", "low", "close", "volume"],
        "conflict": ["ticker", "date"],
    },
    "gov_contracts": {
        "columns": ["uid", "ticker", "date", "amount", "agency", "source"],
        "conflict": ["uid"],
        "natural_key": ["ticker", "date", "amount", "agency"],
    },
    "lobbying": {
        "columns": ["uid", "ticker", "date", "amount", "client", "registrant", "source"],
        "conflict": ["uid"],
        "natural_key": ["ticker", "date", "amount", "client", "registrant"],
    },
    "security_sentiment": {
        "columns": ["uid", "ticker", "date", "source", "signed_value", "detail"],
        "conflict": ["uid"],
        "natural_key": ["ticker", "date", "source", "detail"],
    },
    "commodity_series": {
        "columns": ["series_id", "source", "date", "value", "unit"],
        "conflict": ["series_id", "date"],
    },
    "import_flow": {
        "columns": ["hs_code", "country", "date", "value_usd", "qty", "source"],
        "conflict": ["hs_code", "country", "date"],
    },
    "supply_shortage": {
        "columns": ["uid", "ticker", "product", "date_added", "date_resolved",
                    "status", "source"],
        "conflict": ["uid"],
        "natural_key": ["product", "date_added", "source"],
    },
    "insider_trades": {
        "columns": ["uid", "ticker", "issuer_cik", "insider_cik", "insider_name",
                    "is_officer", "is_director", "is_ten_pct", "officer_title",
                    "txn_code", "txn_date", "filing_date", "shares", "price",
                    "value", "accession", "source"],
        "conflict": ["uid"],
        "natural_key": ["accession", "insider_cik", "ticker", "txn_date",
                        "txn_code", "shares", "price"],
    },
    "donors": {
        "columns": ["uid", "company_ticker", "recipient_bioguide", "donor_name",
                    "amount", "cycle"],
        "conflict": ["uid"],
        "natural_key": ["company_ticker", "recipient_bioguide", "donor_name", "cycle"],
    },
    "fec_totals": {
        "columns": ["uid", "bioguide_id", "fec_candidate_id", "cycle", "receipts",
                    "disbursements", "individual_itemized", "pac_contributions",
                    "cash_on_hand"],
        "conflict": ["uid"],
        "natural_key": ["bioguide_id", "fec_candidate_id", "cycle"],
    },
    "trade_returns": {
        "columns": ["uid", "bioguide_id", "ticker", "txn_type", "txn_date",
                    "entry_date", "weight",
                    "exit_date_30", "ret_30", "spy_30", "excess_30", "mature_30",
                    "exit_date_90", "ret_90", "spy_90", "excess_90", "mature_90",
                    "computed_at"],
        "conflict": ["uid"],
    },
    "member_scores": {
        "columns": ["bioguide_id", "trades_total", "trades_scored", "coverage",
                    "excess_30", "excess_90", "trading_raw", "trading_score",
                    "hit_rate", "total_receipts", "donation_score", "composite",
                    "computed_at"],
        "conflict": ["bioguide_id"],
    },
    "principals": {
        "columns": ["id", "name", "role"],
        "conflict": ["id"],
    },
    "principal_associates": {
        "columns": ["principal_id", "relation", "name", "role"],
        "conflict": ["principal_id", "relation", "name"],
    },
    "principal_social": {
        "columns": ["principal_id", "platform", "handle"],
        "conflict": ["principal_id", "platform"],
    },
    "principal_trades": {
        "columns": ["uid", "principal_id", "ticker", "txn_type", "date", "amount"],
        "conflict": ["uid"],
        "natural_key": ["principal_id", "ticker", "txn_type", "date", "amount"],
    },
    "principal_mentions": {
        "columns": ["uid", "principal_id", "ticker", "date", "source", "sentiment", "text"],
        "conflict": ["uid"],
        "natural_key": ["principal_id", "ticker", "date", "source"],
    },
    "principal_filings": {
        "columns": ["uid", "principal_id", "person", "cik", "form",
                    "filed_date", "source", "title", "url"],
        "conflict": ["uid"],
        # url stays in the key: OGE posts distinct PDFs sharing one label date.
        "natural_key": ["source", "person", "form", "filed_date", "url"],
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean(v):
    """Coerce a pandas/numpy cell to something sqlite3 can bind.

    Handles the three things that bite: NaN/NaT -> None (so it stores as SQL
    NULL), pandas Timestamps -> ISO strings, and numpy scalars -> native Python
    (sqlite3 won't bind numpy.int64 on some builds).
    """
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass  # arrays/lists make pd.isna ambiguous — leave them be
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if hasattr(v, "item"):  # numpy scalar -> Python scalar
        try:
            return v.item()
        except Exception:
            return v
    return v


def make_uid(parts) -> str:
    """Deterministic id for a fact row from its natural-key values.

    Hashing rather than relying on a composite UNIQUE means NULL key parts don't
    each count as distinct (SQLite quirk), so re-running a loader is truly
    idempotent.
    """
    s = "|".join("" if _clean(p) is None else str(_clean(p)) for p in parts)
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


class DatasetStore:
    """Owns reference.sqlite: schema, idempotent UPSERTs, ingest logging."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as c:
            c.executescript(SCHEMA)

    def upsert_frame(self, table: str, df: pd.DataFrame) -> int:
        """Idempotently UPSERT a DataFrame into `table`. Returns rows written.

        Unknown columns in `df` are ignored; missing columns become NULL. For
        tables with a `natural_key`, the `uid` is computed here so loaders never
        have to. Dimension columns update via COALESCE(new, old) so a partial
        update can't wipe values another loader supplied.
        """
        spec = TABLES.get(table)
        if spec is None:
            raise KeyError(f"unknown table {table!r}")
        if df is None or len(df) == 0:
            return 0
        cols = spec["columns"]
        conflict = spec["conflict"]
        natural = spec.get("natural_key")

        df = df.copy()
        if "uid" in cols and natural:
            df["uid"] = [make_uid([row.get(k) for k in natural])
                         for row in df.to_dict("records")]
        for c in cols:
            if c not in df.columns:
                df[c] = None
        df = df[cols]

        records = [tuple(_clean(v) for v in row)
                   for row in df.itertuples(index=False, name=None)]
        col_list = ", ".join(f'"{c}"' for c in cols)
        placeholders = ", ".join("?" for _ in cols)
        conflict_list = ", ".join(f'"{c}"' for c in conflict)
        update_cols = [c for c in cols if c not in conflict]
        sql = f'INSERT INTO "{table}" ({col_list}) VALUES ({placeholders})'
        if update_cols:
            set_clause = ", ".join(
                f'"{c}" = COALESCE(excluded."{c}", "{table}"."{c}")' for c in update_cols)
            sql += f" ON CONFLICT({conflict_list}) DO UPDATE SET {set_clause}"
        else:
            sql += f" ON CONFLICT({conflict_list}) DO NOTHING"

        with self._conn() as c:
            c.executemany(sql, records)
        return len(records)

    def clear_table(self, table: str) -> None:
        """Empty a table ahead of an authoritative derived rebuild.

        Restricted to tables in TABLES so a typo can't wipe something outside
        the dataset contract.
        """
        if table not in TABLES:
            raise KeyError(f"unknown table {table!r}")
        with self._conn() as c:
            c.execute(f'DELETE FROM "{table}"')

    def log_ingest(self, source: str, status: str, http_status: int | None = None,
                   rows: int | None = None, notes: str | None = None) -> None:
        """Append a row to ingest_log (rate-limit/resume/gating audit trail)."""
        with self._conn() as c:
            c.execute(
                "INSERT INTO ingest_log (source, run_at, status, http_status, rows, notes) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (source, _now(), status, http_status, rows, notes),
            )

    def last_ingest_dates(
        self, statuses: tuple[str, ...] = ("ok", "empty", "partial"),
    ) -> dict[str, str]:
        """{source: MAX(run_at)} over ingest_log rows whose status counts as a
        completed run. error/gated rows are excluded so those sources stay due
        for the scheduler and retry on the next cycle."""
        qmarks = ", ".join("?" for _ in statuses)
        with self._conn() as c:
            rows = c.execute(
                f"SELECT source, MAX(run_at) AS run_at FROM ingest_log "
                f"WHERE status IN ({qmarks}) GROUP BY source", statuses).fetchall()
        return {r["source"]: r["run_at"] for r in rows}

    def counts(self) -> dict[str, int]:
        """Row count per data table — used by verification + smoke checks."""
        out: dict[str, int] = {}
        with self._conn() as c:
            for t in TABLES:
                out[t] = int(c.execute(f'SELECT COUNT(*) AS n FROM "{t}"').fetchone()["n"])
        return out

    # Sources kept OUT of the member_contacts "sphere" rollup. `lobbying` edges are
    # INDIRECT (member traded a ticker some firm lobbied — not a personal contact)
    # and their `date` is the lobbying-FILING date, not an interaction date (it can
    # predate the member's election), so they would both swamp the rollup and
    # corrupt its first_seen/last_seen relationship-length semantics. The raw edges
    # stay in member_interactions (tagged source=lobbying) for explicit querying.
    SPHERE_EXCLUDE_SOURCES = ("lobbying",)

    def rebuild_member_contacts(self) -> int:
        """Recompute the `member_contacts` sphere rollup from `member_interactions`.

        Authoritative DELETE + INSERT…SELECT (not an UPSERT) so first_seen /
        last_seen / interaction_count always reflect ALL history in the table,
        across every source and every prior run — the rollup can't drift. Mirrors
        how `holdings_from_trades` derives a "current state" view, but kept in SQL
        because it must span sources that land in separate loader runs. Indirect /
        non-interaction-dated sources (SPHERE_EXCLUDE_SOURCES) are left out so the
        rollup means what it claims: people the member personally interacts with.
        """
        placeholders = ", ".join("?" for _ in self.SPHERE_EXCLUDE_SOURCES)
        with self._conn() as c:
            c.execute("DELETE FROM member_contacts")
            c.execute(
                f"""INSERT INTO member_contacts
                   (bioguide_id, counterparty_type, counterparty_id, counterparty_name,
                    source, first_seen, last_seen, interaction_count)
                   SELECT bioguide_id, MAX(counterparty_type), counterparty_id,
                          MAX(counterparty_name), source,
                          MIN(date), MAX(date), COUNT(*)
                   FROM member_interactions
                   WHERE counterparty_id IS NOT NULL
                     AND source NOT IN ({placeholders})
                   GROUP BY bioguide_id, source, counterparty_id""",
                self.SPHERE_EXCLUDE_SOURCES)
            return int(c.execute("SELECT COUNT(*) AS n FROM member_contacts").fetchone()["n"])
