"""SQLite audit trail: every run, score, and order is persisted.

Also backs daily guardrail accounting (spend/trade counts per day). Orders are
recorded in BOTH dry-run and live mode; the dry_run flag distinguishes them, and
daily limits are counted only against orders matching the current mode.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    dry_run     INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'running',
    summary     TEXT
);

CREATE TABLE IF NOT EXISTS scores (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     INTEGER NOT NULL REFERENCES runs(id),
    ticker     TEXT NOT NULL,
    composite  REAL NOT NULL,
    subscores  TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    ticker      TEXT NOT NULL,
    side        TEXT NOT NULL,        -- buy | sell
    quantity    REAL NOT NULL,
    est_price   REAL,
    est_cost    REAL,                 -- signed-positive $ notional
    order_type  TEXT NOT NULL,
    status      TEXT NOT NULL,        -- proposed | rejected | submitted | filled | error
    reason      TEXT,                 -- guardrail rejection reason / notes
    dry_run     INTEGER NOT NULL,
    rh_order_id TEXT,
    created_at  TEXT NOT NULL,
    study_id    INTEGER,              -- action study that produced it (NULL = score-driven)
    instrument  TEXT,                 -- equity | inverse_etf | put
    family      TEXT,
    option_id   TEXT,                 -- RH option instrument id (puts)
    -- Fill sync (src/execution/fills.py): a broker READ mirrored into the audit
    -- trail. status gains 'cancelled' post-sync; broker_state is the raw string.
    fill_price  REAL,
    fill_qty    REAL,
    filled_at   TEXT,
    broker_state TEXT,
    synced_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_orders_day ON orders(created_at, dry_run, status);

-- Human-in-the-loop trade proposals. The agent proposes (guardrail-vetted)
-- trades; an operator approves/rejects/edits each before it executes. A
-- proposal that clears guardrails lands as 'proposed' (awaiting a human); a
-- guardrail-rejected one lands as 'rejected' (shown, not actionable). On
-- execute, the (possibly edited) proposal is re-vetted and an `orders` row is
-- written, then the proposal flips to 'executed'.
CREATE TABLE IF NOT EXISTS proposals (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES runs(id),
    ticker       TEXT NOT NULL,
    side         TEXT NOT NULL,        -- buy | sell
    composite    REAL,
    target_usd   REAL,                 -- proposed notional (buys)
    quantity     REAL,                 -- shares (sells)
    est_price    REAL,
    vet_reason   TEXT,                 -- guardrail note (capped/approved/reject reason)
    status       TEXT NOT NULL,        -- proposed | approved | rejected | executed | expired
    approved_usd REAL,                 -- operator-edited notional (NULL = use target_usd)
    note         TEXT,                 -- operator note at decision time
    order_id     INTEGER REFERENCES orders(id),
    decided_at   TEXT,                 -- when an operator acted
    created_at   TEXT NOT NULL,
    study_id     INTEGER,              -- action study that produced it (NULL = score-driven)
    instrument   TEXT,                 -- equity | inverse_etf | put
    family       TEXT                  -- hypothesis family of the study
);
CREATE INDEX IF NOT EXISTS idx_proposals_run ON proposals(run_id, status);

-- Free-text journal: notes attached to a run, a proposal, and/or a ticker.
-- The dissection tool attaches them to a LEDGER ROW instead (ref_kind:ref_id,
-- e.g. order:23 / skip:7), optionally with the operator's verdict.
CREATE TABLE IF NOT EXISTS annotations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER REFERENCES runs(id),
    proposal_id INTEGER REFERENCES proposals(id),
    ticker      TEXT,
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    ref_kind    TEXT,                 -- order | skip | exit_check | study | job_run | run
    ref_id      INTEGER,
    verdict     TEXT                  -- sound | lucky | wrong | NULL
);
CREATE INDEX IF NOT EXISTS idx_annotations_run ON annotations(run_id);
CREATE INDEX IF NOT EXISTS idx_annotations_ref ON annotations(ref_kind, ref_id);

-- Daily forward-data pipeline (paper-first go-live). All point-in-time and
-- immutable-by-day, so the accruing record validates signals with no lookahead.

-- One close per (day, ticker) for the scored universe -> forward returns later.
CREATE TABLE IF NOT EXISTS price_snapshots (
    date    TEXT NOT NULL,
    ticker  TEXT NOT NULL,
    close   REAL NOT NULL,
    PRIMARY KEY (date, ticker)
);

-- Shadow portfolio: what the funnel WOULD hold (no real money).
CREATE TABLE IF NOT EXISTS paper_positions (
    ticker    TEXT PRIMARY KEY,
    quantity  REAL NOT NULL,
    avg_price REAL NOT NULL,
    opened_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_orders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    ticker     TEXT NOT NULL,
    side       TEXT NOT NULL,
    quantity   REAL NOT NULL,
    price      REAL NOT NULL,
    reason     TEXT,
    created_at TEXT NOT NULL
);

-- Daily mark-to-market of the paper book vs the benchmark (SPY).
CREATE TABLE IF NOT EXISTS paper_equity (
    date      TEXT PRIMARY KEY,
    equity    REAL NOT NULL,   -- positions marked + cash
    cash      REAL NOT NULL,
    invested  REAL NOT NULL,   -- marked value of positions
    benchmark REAL             -- benchmark close (SPY) for the same day
);

-- Conductor job history: one row per job execution (loaders, merge, cycle,
-- risk_check, ...). Durations feed the pre-market start estimate T; the
-- daemon also reads it on restart to skip jobs that already ran today.
CREATE TABLE IF NOT EXISTS job_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job         TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    duration_s  REAL NOT NULL,
    status      TEXT NOT NULL,      -- ok | partial | empty | error | skipped
    notes       TEXT,
    slot_day    TEXT                -- conductor: the PLANNED local day of the slot
);
CREATE INDEX IF NOT EXISTS idx_job_runs_job ON job_runs(job, started_at);
CREATE INDEX IF NOT EXISTS idx_job_runs_slot ON job_runs(job, slot_day);

-- Watcher events: every news/social/data-landed hit, deduplicated by text_hash
-- and triaged to a 1-5 level. The research ladder consumes rows by status.
-- Text is DATA (stored verbatim), never executed or templated into commands.
CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT NOT NULL,        -- rss:<feed> | gdelt | bluesky | data_landed:<loader>
    kind         TEXT NOT NULL,        -- article | post | data_landed
    level        INTEGER NOT NULL DEFAULT 1,
    title        TEXT NOT NULL,
    url          TEXT,
    text         TEXT,
    text_hash    TEXT NOT NULL UNIQUE,
    cluster_key  TEXT,
    tickers      TEXT NOT NULL DEFAULT '[]',
    entities     TEXT NOT NULL DEFAULT '[]',
    meta         TEXT NOT NULL DEFAULT '{}',
    published_at TEXT,
    seen_at      TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'new',   -- new | queued | studied | ignored
    study_id     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_events_seen ON events(seen_at);
CREATE INDEX IF NOT EXISTS idx_events_cluster ON events(cluster_key, seen_at);
CREATE INDEX IF NOT EXISTS idx_events_status ON events(status, level);

-- Research ladder output: one row per action study (the full ActionStudy JSON
-- plus the L3+ research memo). status: new | executed | proposed | failed.
CREATE TABLE IF NOT EXISTS action_studies (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER,
    level       INTEGER NOT NULL,
    family      TEXT NOT NULL,
    thesis      TEXT NOT NULL,
    study_json  TEXT NOT NULL,
    memo        TEXT,
    model       TEXT,
    cost_usd    REAL NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'new',
    created_at  TEXT NOT NULL,
    notes       TEXT                  -- JSON list of validation/proposal notes
);
CREATE INDEX IF NOT EXISTS idx_studies_event ON action_studies(event_id);

-- LLM spend ledger (list prices from usage); the daily/weekend caps read it.
CREATE TABLE IF NOT EXISTS llm_spend (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    day                TEXT NOT NULL,      -- local (conductor tz) YYYY-MM-DD
    level              INTEGER,
    model              TEXT NOT NULL,
    input_tokens       INTEGER,
    output_tokens      INTEGER,
    cache_read_tokens  INTEGER,
    cache_write_tokens INTEGER,
    web_searches       INTEGER,
    usd                REAL NOT NULL,
    study_id           INTEGER,
    created_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_spend_day ON llm_spend(day);

-- Paper twin of every study position (executed or not): entry mark at study
-- time, horizon end, exit mark when closed. Size-independent forward record
-- the study evaluator reads (per family / level).
CREATE TABLE IF NOT EXISTS study_positions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    study_id      INTEGER NOT NULL,
    family        TEXT NOT NULL,
    level         INTEGER NOT NULL,
    ticker        TEXT NOT NULL,
    instrument    TEXT NOT NULL,      -- equity | inverse_etf | put
    direction     TEXT NOT NULL,      -- long | short
    conviction    REAL,
    entry_date    TEXT NOT NULL,
    entry_price   REAL,
    horizon_days  INTEGER NOT NULL,
    horizon_end   TEXT NOT NULL,
    invalidation  TEXT,
    executed      INTEGER NOT NULL DEFAULT 0,
    order_id      INTEGER,
    exit_date     TEXT,
    exit_price    REAL,
    exit_reason   TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_study_positions_open ON study_positions(exit_date, horizon_end);

-- Level-5 ties graph per study (nodes: parent NULL; edges: parent = from-node).
CREATE TABLE IF NOT EXISTS study_ties (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    study_id   INTEGER NOT NULL,
    node_type  TEXT NOT NULL,
    node_id    TEXT,
    parent_id  TEXT,
    edge_kind  TEXT,
    source     TEXT
);
CREATE INDEX IF NOT EXISTS idx_study_ties_study ON study_ties(study_id);

-- Per-family live/paper-only gate from study_eval (auto) — operator overrides
-- in config research.families win at execution time.
CREATE TABLE IF NOT EXISTS family_gates (
    family     TEXT PRIMARY KEY,
    live       INTEGER NOT NULL DEFAULT 1,
    n          INTEGER,
    mean_abn   REAL,
    hit_rate   REAL,
    reason     TEXT,
    updated_at TEXT NOT NULL
);

-- Per-position exit-engine state (agent-opened positions only). Derived from
-- broker truth except the ratcheting counters (HWM, tiers, score misses),
-- which must survive between runs. See src/strategy/exits.py.
CREATE TABLE IF NOT EXISTS position_state (
    ticker            TEXT PRIMARY KEY,
    opened_at         TEXT NOT NULL,      -- ISO date first seen held
    high_water_mark   REAL NOT NULL,
    hwm_date          TEXT,
    tp_tiers_fired    INTEGER NOT NULL DEFAULT 0,
    missed_score_runs INTEGER NOT NULL DEFAULT 0,
    updated_at        TEXT NOT NULL
);

-- ---- decision dissection (append-only side channels; orders/proposals stay
-- ---- the single source of truth for trades) ---------------------------------

-- One row per broker login inside a job: the account as the agent saw it.
CREATE TABLE IF NOT EXISTS account_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER,                 -- runs.id when inside a run (NULL for backfill)
    ts              TEXT NOT NULL,           -- ISO-8601 UTC
    kind            TEXT NOT NULL,           -- cycle | risk_check | snapshot | study | backfill
    dry_run         INTEGER NOT NULL,
    portfolio_value REAL NOT NULL,
    buying_power    REAL NOT NULL,
    n_positions     INTEGER NOT NULL,
    positions_json  TEXT NOT NULL            -- {ticker: {quantity, price, average_buy_price, equity}}
);
CREATE INDEX IF NOT EXISTS idx_account_snapshots_ts ON account_snapshots(ts);

-- One row per manageable position per exit evaluation (daily cycle AND every
-- intraday risk check). rule_fired NULL = the position was HELD.
CREATE TABLE IF NOT EXISTS exit_checks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           INTEGER NOT NULL,
    ts               TEXT NOT NULL,
    ticker           TEXT NOT NULL,
    intraday         INTEGER NOT NULL,       -- 1 = risk_check, 0 = daily cycle
    price            REAL,
    avg_price        REAL,
    quantity         REAL,
    hwm              REAL,
    pnl_pct          REAL,                   -- price/avg - 1
    dd_from_hwm_pct  REAL,                   -- price/hwm - 1 (<= 0)
    held_days        INTEGER,
    composite        REAL,                   -- NULL intraday
    missed_runs      INTEGER,
    tiers_fired      INTEGER,
    rule_fired       TEXT,                   -- NULL | stop_loss | trailing_stop | composite_exit | signal_loss | max_age | tp_tier:<n>
    dist_stop_pct    REAL,                   -- fractional price move (<= 0) to the hard stop; NULL if no stop
    dist_trail_pct   REAL,                   -- fractional move (<= 0) to the trailing stop; NULL when not armed
    dist_tp_pct      REAL,                   -- fractional move (>= 0) to the next unfired TP tier; NULL if none
    days_to_max_age  INTEGER                 -- max_holding_days - held_days; NULL if no max
);
CREATE INDEX IF NOT EXISTS idx_exit_checks_ticker_ts ON exit_checks(ticker, ts);
CREATE INDEX IF NOT EXISTS idx_exit_checks_run ON exit_checks(run_id);

-- Scored-but-not-proposed tickers per trading cycle (the persisted top-50).
CREATE TABLE IF NOT EXISTS skips (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL,
    ticker      TEXT NOT NULL,
    composite   REAL NOT NULL,
    rank        INTEGER NOT NULL,            -- 1-based rank in the run's scores
    reason      TEXT NOT NULL,               -- below_threshold | already_held | not_top_n | no_price
    detail      TEXT,                        -- e.g. "0.29 <= 0.30", "rank 12 > top_n 10"
    price       REAL,
    backfilled  INTEGER NOT NULL DEFAULT 0,  -- 1 = reconstructed by scripts/backfill_dissect.py
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_skips_run ON skips(run_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Store:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as c:
            self._migrate(c)          # before SCHEMA: its indexes need the new columns
            c.executescript(SCHEMA)

    @staticmethod
    def _migrate(c) -> None:
        """Additive column migrations for DBs created before a column existed
        (CREATE TABLE IF NOT EXISTS never alters an existing table)."""
        have = {r[1] for r in c.execute("PRAGMA table_info(job_runs)")}
        if have and "slot_day" not in have:
            c.execute("ALTER TABLE job_runs ADD COLUMN slot_day TEXT")
        for table in ("proposals", "orders"):
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            if not have:
                continue
            for col, typ in (("study_id", "INTEGER"), ("instrument", "TEXT"), ("family", "TEXT")):
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        have = {r[1] for r in c.execute("PRAGMA table_info(orders)")}
        if have and "option_id" not in have:
            c.execute("ALTER TABLE orders ADD COLUMN option_id TEXT")
        # dissect dashboard (2026-09-08): fill sync, study notes, ledger-anchored
        # annotations. All nullable, so existing rows need no backfill.
        for table, added in (
            ("orders", (("fill_price", "REAL"), ("fill_qty", "REAL"),
                        ("filled_at", "TEXT"), ("broker_state", "TEXT"),
                        ("synced_at", "TEXT"))),
            ("action_studies", (("notes", "TEXT"),)),
            ("annotations", (("ref_kind", "TEXT"), ("ref_id", "INTEGER"),
                             ("verdict", "TEXT"))),
        ):
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            if not have:
                continue
            for col, typ in added:
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")

    # ---- runs ----
    def start_run(self, dry_run: bool) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO runs (started_at, dry_run, status) VALUES (?, ?, 'running')",
                (_now(), int(dry_run)),
            )
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, summary: dict | None = None) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE runs SET finished_at=?, status=?, summary=? WHERE id=?",
                (_now(), status, json.dumps(summary or {}), run_id),
            )

    # ---- scores ----
    def record_score(self, run_id: int, ticker: str, composite: float, subscores: dict) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO scores (run_id, ticker, composite, subscores, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (run_id, ticker, float(composite), json.dumps(subscores), _now()),
            )

    # ---- orders ----
    def record_order(
        self,
        run_id: int,
        ticker: str,
        side: str,
        quantity: float,
        est_price: float | None,
        est_cost: float | None,
        order_type: str,
        status: str,
        dry_run: bool,
        reason: str | None = None,
        rh_order_id: str | None = None,
        study_id: int | None = None,
        instrument: str | None = None,
        family: str | None = None,
        option_id: str | None = None,
    ) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO orders (run_id, ticker, side, quantity, est_price, est_cost, "
                "order_type, status, reason, dry_run, rh_order_id, created_at, "
                "study_id, instrument, family, option_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id, ticker, side, float(quantity),
                    None if est_price is None else float(est_price),
                    None if est_cost is None else float(est_cost),
                    order_type, status, reason, int(dry_run), rh_order_id, _now(),
                    study_id, instrument, family, option_id,
                ),
            )
            return int(cur.lastrowid)

    # ---- options accounting ----
    def option_spend_today(self, dry_run: bool) -> float:
        """Premium committed today on put buys (mode-matched)."""
        with self._conn() as c:
            row = c.execute(
                "SELECT COALESCE(SUM(est_cost), 0) FROM orders WHERE side='buy' AND instrument='put' "
                "AND dry_run=? AND status IN ('submitted','filled','queued','confirmed') "
                "AND substr(created_at, 1, 10)=?", (int(dry_run), _today())).fetchone()
            return float(row[0] or 0.0)

    def agent_opened_options(self, dry_run: bool) -> dict:
        """option_id -> {ticker, quantity} for puts the agent bought (mode-matched)
        net of the agent's own closes. Only these may be closed by the exit pass."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT option_id, ticker, side, quantity FROM orders WHERE instrument='put' "
                "AND option_id IS NOT NULL AND dry_run=? "
                "AND status IN ('submitted','filled','queued','confirmed')", (int(dry_run),)).fetchall()
        out: dict[str, dict] = {}
        for r in rows:
            d = out.setdefault(r["option_id"], {"ticker": r["ticker"].upper(), "quantity": 0.0})
            d["quantity"] += float(r["quantity"]) if r["side"] == "buy" else -float(r["quantity"])
        return {k: v for k, v in out.items() if v["quantity"] > 0}

    # ---- proposals (human-in-the-loop) ----
    def record_proposal(
        self,
        run_id: int,
        ticker: str,
        side: str,
        composite: float | None,
        target_usd: float | None,
        quantity: float | None,
        est_price: float | None,
        vet_reason: str | None,
        status: str,
        study_id: int | None = None,
        instrument: str | None = None,
        family: str | None = None,
    ) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO proposals (run_id, ticker, side, composite, target_usd, quantity, "
                "est_price, vet_reason, status, created_at, study_id, instrument, family) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id, ticker.upper(), side,
                    None if composite is None else float(composite),
                    None if target_usd is None else float(target_usd),
                    None if quantity is None else float(quantity),
                    None if est_price is None else float(est_price),
                    vet_reason, status, _now(), study_id, instrument, family,
                ),
            )
            return int(cur.lastrowid)
    def list_proposals(self, run_id: int | None = None, status: str | None = None) -> list[dict]:
        q = "SELECT * FROM proposals"
        clauses, args = [], []
        if run_id is not None:
            clauses.append("run_id=?"); args.append(run_id)
        if status is not None:
            clauses.append("status=?"); args.append(status)
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id"
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    def get_proposal(self, proposal_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
            return dict(row) if row else None

    def update_proposal(
        self,
        proposal_id: int,
        status: str | None = None,
        approved_usd: float | None = None,
        note: str | None = None,
        order_id: int | None = None,
        mark_decided: bool = True,
    ) -> None:
        sets, args = [], []
        if status is not None:
            sets.append("status=?"); args.append(status)
        if approved_usd is not None:
            sets.append("approved_usd=?"); args.append(float(approved_usd))
        if note is not None:
            sets.append("note=?"); args.append(note)
        if order_id is not None:
            sets.append("order_id=?"); args.append(order_id)
        if mark_decided:
            sets.append("decided_at=?"); args.append(_now())
        if not sets:
            return
        args.append(proposal_id)
        with self._conn() as c:
            c.execute(f"UPDATE proposals SET {', '.join(sets)} WHERE id=?", args)

    # ---- annotations (journal) ----
    def add_annotation(
        self,
        text: str,
        run_id: int | None = None,
        proposal_id: int | None = None,
        ticker: str | None = None,
        ref_kind: str | None = None,
        ref_id: int | None = None,
        verdict: str | None = None,
    ) -> int:
        """Journal note. `ref_kind`/`ref_id` anchor it to a dissection ledger row
        ("order:23"); `verdict` is the operator's call on that decision."""
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO annotations (run_id, proposal_id, ticker, text, created_at, "
                "ref_kind, ref_id, verdict) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, proposal_id, ticker, text, _now(), ref_kind,
                 None if ref_id is None else int(ref_id), verdict),
            )
            return int(cur.lastrowid)

    def list_annotations(
        self, run_id: int | None = None, proposal_id: int | None = None,
        ticker: str | None = None, limit: int = 200,
        ref_kind: str | None = None, ref_id: int | None = None,
    ) -> list[dict]:
        q = "SELECT * FROM annotations"
        clauses, args = [], []
        if run_id is not None:
            clauses.append("run_id=?"); args.append(run_id)
        if proposal_id is not None:
            clauses.append("proposal_id=?"); args.append(proposal_id)
        if ticker is not None:
            clauses.append("ticker=?"); args.append(ticker.upper())
        if ref_kind is not None:
            clauses.append("ref_kind=?"); args.append(ref_kind)
        if ref_id is not None:
            clauses.append("ref_id=?"); args.append(int(ref_id))
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    def annotated_keys(self) -> dict[str, dict]:
        """"<ref_kind>:<ref_id>" -> the NEWEST annotation on that ledger row.

        One query so the ledger can flag annotated rows without an N+1."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT ref_kind, ref_id, verdict, text, created_at FROM annotations "
                "WHERE ref_kind IS NOT NULL AND ref_id IS NOT NULL ORDER BY id").fetchall()
        # ascending id: later rows overwrite earlier ones, so newest wins
        return {f"{r['ref_kind']}:{int(r['ref_id'])}":
                {"verdict": r["verdict"], "text": r["text"],
                 "created_at": r["created_at"]}
                for r in rows}

    # ---- read helpers (for the API) ----
    def latest_run(self) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            return dict(row) if row else None

    def list_runs(self, limit: int = 50) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
            return [dict(r) for r in rows]

    def get_run(self, run_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            return dict(row) if row else None

    def list_scores(self, run_id: int, limit: int = 100) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM scores WHERE run_id=? ORDER BY composite DESC LIMIT ?",
                (run_id, int(limit)),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_orders(self, run_id: int | None = None, ticker: str | None = None,
                    limit: int = 200) -> list[dict]:
        q = "SELECT * FROM orders"
        clauses, args = [], []
        if run_id is not None:
            clauses.append("run_id=?"); args.append(run_id)
        if ticker is not None:
            clauses.append("ticker=?"); args.append(ticker.upper())
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    # ---- daily guardrail accounting ----
    def spend_today(self, dry_run: bool) -> float:
        """Sum of buy notional already committed today in the current mode."""
        with self._conn() as c:
            row = c.execute(
                "SELECT COALESCE(SUM(est_cost), 0) AS s FROM orders "
                "WHERE side='buy' AND dry_run=? AND status IN ('submitted','filled') "
                "AND substr(created_at, 1, 10)=?",
                (int(dry_run), _today()),
            ).fetchone()
            return float(row["s"] or 0.0)

    def trades_today(self, dry_run: bool) -> int:
        with self._conn() as c:
            row = c.execute(
                "SELECT COUNT(*) AS n FROM orders "
                "WHERE dry_run=? AND status IN ('submitted','filled') "
                "AND substr(created_at, 1, 10)=?",
                (int(dry_run), _today()),
            ).fetchone()
            return int(row["n"] or 0)

    # ---- daily forward-data pipeline: price snapshots ----
    def snapshot_prices(self, prices: dict, day: str | None = None) -> int:
        """Persist {ticker: close} for `day` (default today, UTC). Immutable per
        day via INSERT OR REPLACE on the (date,ticker) PK. Returns rows written."""
        day = day or _today()
        rows = [(day, str(t).upper(), float(p)) for t, p in (prices or {}).items()
                if p is not None]
        if not rows:
            return 0
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO price_snapshots (date, ticker, close) "
                "VALUES (?, ?, ?)", rows)
        return len(rows)

    def price_on(self, ticker: str, day: str) -> float | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT close FROM price_snapshots WHERE ticker=? AND date=?",
                (ticker.upper(), day)).fetchone()
            return float(row["close"]) if row else None

    # ---- daily forward-data pipeline: paper book ----
    def get_paper_positions(self) -> dict:
        """ticker -> {quantity, avg_price, opened_at}."""
        with self._conn() as c:
            return {r["ticker"]: {"quantity": r["quantity"], "avg_price": r["avg_price"],
                                  "opened_at": r["opened_at"]}
                    for r in c.execute("SELECT * FROM paper_positions").fetchall()}

    def save_paper_position(self, ticker: str, quantity: float, avg_price: float,
                            opened_at: str | None = None) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO paper_positions (ticker, quantity, avg_price, opened_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(ticker) DO UPDATE SET "
                "quantity=excluded.quantity, avg_price=excluded.avg_price",
                (ticker.upper(), float(quantity), float(avg_price), opened_at or _now()))

    def delete_paper_position(self, ticker: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM paper_positions WHERE ticker=?", (ticker.upper(),))

    def record_paper_order(self, day: str, ticker: str, side: str, quantity: float,
                           price: float, reason: str | None = None) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO paper_orders (date, ticker, side, quantity, price, reason, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (day, ticker.upper(), side, float(quantity), float(price), reason, _now()))

    def record_paper_equity(self, day: str, equity: float, cash: float,
                            invested: float, benchmark: float | None) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO paper_equity (date, equity, cash, invested, "
                "benchmark) VALUES (?, ?, ?, ?, ?)",
                (day, float(equity), float(cash), float(invested),
                 None if benchmark is None else float(benchmark)))

    def latest_paper_equity(self) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM paper_equity ORDER BY date DESC LIMIT 1").fetchone()
            return dict(row) if row else None

    # ---- exit-engine position state ----
    def get_position_states(self) -> dict:
        """ticker -> {opened_at, high_water_mark, hwm_date, tp_tiers_fired,
        missed_score_runs}."""
        with self._conn() as c:
            return {r["ticker"]: {
                        "opened_at": r["opened_at"],
                        "high_water_mark": r["high_water_mark"],
                        "hwm_date": r["hwm_date"],
                        "tp_tiers_fired": r["tp_tiers_fired"],
                        "missed_score_runs": r["missed_score_runs"]}
                    for r in c.execute("SELECT * FROM position_state").fetchall()}

    def upsert_position_state(self, ticker: str, state: dict) -> None:
        """Insert/update one state row; keys absent from `state` keep their
        existing values, so partial updates are safe. Read-merge-write rather
        than a bare INSERT..ON CONFLICT because SQLite enforces the NOT NULL
        constraint on the VALUES clause before conflict resolution — a partial
        update with opened_at absent would raise. A fresh insert with no
        opened_at still (intentionally) raises: state creation must set it."""
        tkr = ticker.upper()
        with self._conn() as c:
            row = c.execute("SELECT * FROM position_state WHERE ticker=?",
                            (tkr,)).fetchone()
            prev = dict(row) if row else {}

            def keep(key, default=None):
                v = state.get(key)
                return v if v is not None else prev.get(key, default)

            c.execute(
                "INSERT OR REPLACE INTO position_state (ticker, opened_at,"
                " high_water_mark, hwm_date, tp_tiers_fired, missed_score_runs,"
                " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tkr, keep("opened_at"), keep("high_water_mark"),
                 keep("hwm_date"), keep("tp_tiers_fired", 0),
                 keep("missed_score_runs", 0), _now()))

    def delete_position_state(self, ticker: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM position_state WHERE ticker=?",
                      (ticker.upper(),))

    def increment_tp_tier(self, ticker: str, tier: int) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE position_state SET tp_tiers_fired=MAX(tp_tiers_fired, ?),"
                " updated_at=? WHERE ticker=?",
                (int(tier), _now(), ticker.upper()))

    def agent_opened_tickers(self, dry_run: bool) -> set[str]:
        """Tickers the agent itself bought (mode-matched) — the only positions
        the exit engine may sell. Manual holdings never appear here."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT DISTINCT ticker FROM orders WHERE side='buy'"
                " AND status IN ('submitted','filled') AND dry_run=?",
                (int(dry_run),)).fetchall()
            return {r["ticker"].upper() for r in rows}

    # ---- conductor job history ----
    JOB_RAN_STATUSES = ("ok", "partial", "empty")

    def record_job_run(self, job: str, started_at: str, finished_at: str,
                       status: str, notes: str | None = None,
                       slot_day: str | None = None, rows: int | None = None) -> int:
        """One row per job execution. Duration is derived here (clamped at 0
        so clock skew never yields a negative sample). `slot_day` is the
        conductor's PLANNED local day (YYYY-MM-DD) for slot-level rows; loader
        rows recorded from inside autopull leave it NULL."""
        t0 = datetime.fromisoformat(started_at)
        t1 = datetime.fromisoformat(finished_at)
        dur = max((t1 - t0).total_seconds(), 0.0)
        if rows is not None:
            notes = f"{notes or ''} rows={int(rows)}".strip()
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO job_runs (job, started_at, finished_at, duration_s, "
                "status, notes, slot_day) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (job, started_at, finished_at, dur, status, notes, slot_day))
            return int(cur.lastrowid)

    def job_durations(self, limit: int = 10) -> dict[str, list[float]]:
        """{job: [duration_s, ...]} NEWEST FIRST, completed runs only (error
        rows are not representative of a job's cost)."""
        qmarks = ", ".join("?" for _ in self.JOB_RAN_STATUSES)
        with self._conn() as c:
            rows = c.execute(
                f"SELECT job, duration_s FROM job_runs WHERE status IN ({qmarks}) "
                "ORDER BY started_at DESC, id DESC", self.JOB_RAN_STATUSES).fetchall()
        out: dict[str, list[float]] = {}
        for r in rows:
            lst = out.setdefault(r["job"], [])
            if len(lst) < limit:
                lst.append(float(r["duration_s"]))
        return out

    def recent_job_runs(self, limit: int = 25) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM job_runs ORDER BY started_at DESC, id DESC LIMIT ?", (int(limit),)).fetchall()]

    def job_ran_on(self, job: str, day: str) -> bool:
        """True if `job` has a completed run for `day` (YYYY-MM-DD): matched on
        the planned slot_day when recorded, else on started_at's stored (UTC)
        date. The daemon's restart-safe done-check."""
        qmarks = ", ".join("?" for _ in self.JOB_RAN_STATUSES)
        with self._conn() as c:
            row = c.execute(
                f"SELECT 1 FROM job_runs WHERE job=? AND status IN ({qmarks}) AND "
                f"(slot_day=? OR (slot_day IS NULL AND substr(started_at, 1, 10)=?)) "
                f"LIMIT 1", (job, *self.JOB_RAN_STATUSES, day, day)).fetchone()
        return row is not None

    # ---- watcher events ----
    def record_event(self, ev, seen_at: str | None = None) -> int | None:
        """Insert one watcher Event; None when its text_hash already exists."""
        from src.watch.events import cluster_key, text_hash
        with self._conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO events (source, kind, level, title, url, text, "
                "text_hash, cluster_key, tickers, entities, meta, published_at, seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ev.source, ev.kind, int(ev.level or 1), ev.title, ev.url, ev.text,
                 text_hash(ev), cluster_key(ev.title), json.dumps(list(ev.tickers)),
                 json.dumps(list(ev.entities)), json.dumps(ev.meta or {}),
                 ev.published_at, seen_at or _now()))
            return int(cur.lastrowid) if cur.rowcount == 1 else None

    @staticmethod
    def _event_row(r) -> dict:
        d = dict(r)
        for k in ("tickers", "entities", "meta"):
            try:
                d[k] = json.loads(d[k]) if d[k] else ([] if k != "meta" else {})
            except (TypeError, ValueError):
                d[k] = [] if k != "meta" else {}
        return d

    def list_events(self, limit: int = 100, level_min: int = 1,
                    status: str | None = None, since: str | None = None) -> list[dict]:
        q = "SELECT * FROM events WHERE level >= ?"
        args: list = [int(level_min)]
        if status:
            q += " AND status = ?"; args.append(status)
        if since:
            q += " AND seen_at >= ?"; args.append(since)
        q += " ORDER BY seen_at DESC, id DESC LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [self._event_row(r) for r in c.execute(q, args).fetchall()]

    def cluster_count(self, key: str, since: str) -> int:
        """How many events share the story signature `key` since `since`
        (velocity: the same story across outlets within a window)."""
        if not key:
            return 0
        with self._conn() as c:
            return int(c.execute(
                "SELECT COUNT(*) FROM events WHERE cluster_key = ? AND seen_at >= ?",
                (key, since)).fetchone()[0])

    def expire_events(self, before: str, min_level: int = 1, max_level: int = 5) -> int:
        """Mark still-unstudied events in [min_level, max_level] seen before
        `before` as ignored; returns how many. Deep (4-5) events get a longer
        window than shallow ones so the weekend pool can still study them."""
        with self._conn() as c:
            cur = c.execute(
                "UPDATE events SET status='ignored' WHERE status IN ('new','queued') "
                "AND seen_at < ? AND level >= ? AND level <= ?",
                (before, int(min_level), int(max_level)))
            return int(cur.rowcount or 0)

    def studied_clusters(self, since: str) -> dict:
        """{cluster_key: study_id} of stories already studied since `since`."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT cluster_key, study_id FROM events WHERE status='studied' AND study_id IS NOT NULL "
                "AND cluster_key IS NOT NULL AND cluster_key <> '' AND seen_at >= ?", (since,)).fetchall()
        return {r["cluster_key"]: int(r["study_id"]) for r in rows}

    def record_study_ties(self, study_id: int, graph: dict) -> int:
        """Persist a ties graph (nodes as rows with parent NULL; edges as rows
        with parent = from-node). Returns rows written."""
        rows = []
        for n in (graph or {}).get("nodes") or []:
            rows.append((int(study_id), n.get("kind"), n.get("id"), None, None, json.dumps(n, default=str)))
        for e in (graph or {}).get("edges") or []:
            rows.append((int(study_id), "edge", e.get("to"), e.get("from"), e.get("kind"),
                         json.dumps(e, default=str)))
        if not rows:
            return 0
        with self._conn() as c:
            c.executemany("INSERT INTO study_ties (study_id, node_type, node_id, parent_id, edge_kind, source) "
                          "VALUES (?, ?, ?, ?, ?, ?)", rows)
        return len(rows)

    def update_event(self, event_id: int, *, status: str | None = None,
                     level: int | None = None, study_id: int | None = None) -> None:
        sets, args = [], []
        if status is not None:
            sets.append("status = ?"); args.append(status)
        if level is not None:
            sets.append("level = ?"); args.append(int(level))
        if study_id is not None:
            sets.append("study_id = ?"); args.append(int(study_id))
        if not sets:
            return
        args.append(int(event_id))
        with self._conn() as c:
            c.execute(f"UPDATE events SET {', '.join(sets)} WHERE id = ?", args)

    # ---- research: studies, spend, paper twin ----
    def record_study(self, event_id: int | None, level: int, family: str, thesis: str,
                     study_json: str, memo: str | None, model: str | None,
                     cost_usd: float) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO action_studies (event_id, level, family, thesis, study_json, memo, "
                "model, cost_usd, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', ?)",
                (event_id, int(level), family, thesis, study_json, memo, model,
                 float(cost_usd or 0.0), _now()))
            return int(cur.lastrowid)

    @staticmethod
    def _study_row(r) -> dict:
        d = dict(r)
        try:
            d["study"] = json.loads(d.pop("study_json") or "{}")
        except ValueError:
            d["study"] = {}
        return d

    def get_study(self, study_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM action_studies WHERE id=?", (int(study_id),)).fetchone()
            return self._study_row(row) if row else None

    def list_studies(self, limit: int = 50, status: str | None = None,
                     event_id: int | None = None) -> list[dict]:
        q, args = "SELECT * FROM action_studies", []
        clauses = []
        if status:
            clauses.append("status=?"); args.append(status)
        if event_id is not None:
            clauses.append("event_id=?"); args.append(int(event_id))
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [self._study_row(r) for r in c.execute(q, args).fetchall()]

    def update_study(self, study_id: int, *, status: str | None = None,
                     cost_usd: float | None = None, notes: str | None = None) -> None:
        """`notes` is a JSON string (list of validation/proposal notes) — the
        dissection tool shows why a study produced fewer positions than it held."""
        sets, args = [], []
        if status is not None:
            sets.append("status=?"); args.append(status)
        if cost_usd is not None:
            sets.append("cost_usd=?"); args.append(float(cost_usd))
        if notes is not None:
            sets.append("notes=?"); args.append(notes)
        if not sets:
            return
        args.append(int(study_id))
        with self._conn() as c:
            c.execute(f"UPDATE action_studies SET {', '.join(sets)} WHERE id=?", args)

    def record_llm_spend(self, day: str, level: int | None, model: str, usage: dict,
                         usd: float, study_id: int | None = None) -> int:
        u = usage or {}
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO llm_spend (day, level, model, input_tokens, output_tokens, "
                "cache_read_tokens, cache_write_tokens, web_searches, usd, study_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (day, level, model, u.get("input_tokens"), u.get("output_tokens"),
                 u.get("cache_read_input_tokens"), u.get("cache_creation_input_tokens"),
                 u.get("web_search_requests"), float(usd), study_id, _now()))
            return int(cur.lastrowid)

    def llm_spend_between(self, day_from: str, day_to: str) -> float:
        with self._conn() as c:
            row = c.execute("SELECT COALESCE(SUM(usd), 0) FROM llm_spend WHERE day BETWEEN ? AND ?",
                            (day_from, day_to)).fetchone()
            return float(row[0] or 0.0)

    def record_study_position(self, *, study_id: int, family: str, level: int, ticker: str,
                              instrument: str, direction: str, conviction: float | None,
                              entry_date: str, entry_price: float | None, horizon_days: int,
                              horizon_end: str, invalidation: str | None,
                              executed: int = 0, order_id: int | None = None) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO study_positions (study_id, family, level, ticker, instrument, "
                "direction, conviction, entry_date, entry_price, horizon_days, horizon_end, "
                "invalidation, executed, order_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(study_id), family, int(level), ticker.upper(), instrument, direction,
                 None if conviction is None else float(conviction), entry_date,
                 None if entry_price is None else float(entry_price), int(horizon_days),
                 horizon_end, invalidation, int(executed), order_id, _now()))
            return int(cur.lastrowid)

    def open_study_positions(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM study_positions WHERE exit_date IS NULL ORDER BY id").fetchall()]

    def list_study_positions(self, study_id: int | None = None, limit: int = 500) -> list[dict]:
        q, args = "SELECT * FROM study_positions", []
        if study_id is not None:
            q += " WHERE study_id=?"; args.append(int(study_id))
        q += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    def close_study_position(self, position_id: int, exit_date: str, exit_price: float | None,
                             exit_reason: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE study_positions SET exit_date=?, exit_price=?, exit_reason=? WHERE id=?",
                      (exit_date, None if exit_price is None else float(exit_price), exit_reason,
                       int(position_id)))

    # ---- study evaluation: matured twins + family gates ----
    def matured_study_positions(self, today: str) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM study_positions WHERE exit_date IS NULL AND horizon_end <= ? ORDER BY id",
                (today,)).fetchall()]

    def set_family_gate(self, family: str, live: bool, n: int | None, mean_abn: float | None,
                        hit_rate: float | None, reason: str | None) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO family_gates (family, live, n, mean_abn, hit_rate, reason, updated_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (family, int(bool(live)), n, mean_abn, hit_rate, reason, _now()))

    def family_gates(self) -> dict:
        with self._conn() as c:
            return {r["family"]: dict(r) for r in c.execute("SELECT * FROM family_gates").fetchall()}

    def family_live(self, family: str, overrides: dict | None = None) -> bool:
        """Operator override (config research.families) wins; else the stored
        auto gate; else live."""
        o = (overrides or {}).get(family)
        if isinstance(o, dict) and "live" in o:
            return bool(o["live"])
        g = self.family_gates().get(family)
        return bool(g["live"]) if g else True

    # ---- decision dissection: account snapshots ----
    def snapshot_account(self, run_id: int | None, kind: str, acct: dict,
                         positions: dict, dry_run: bool) -> int:
        """Persist the account as the agent saw it at one broker login.

        `acct` is `broker.account_summary()`, `positions` is `broker.positions()`
        — stored verbatim so a decision can be replayed against the real state
        (buying power, exposure) it was made under."""
        pos = positions or {}
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO account_snapshots (run_id, ts, kind, dry_run, "
                "portfolio_value, buying_power, n_positions, positions_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, _now(), kind, int(dry_run),
                 float((acct or {}).get("portfolio_value") or 0.0),
                 float((acct or {}).get("buying_power") or 0.0),
                 len(pos), json.dumps(pos, default=str)))
            return int(cur.lastrowid)

    @staticmethod
    def _snapshot_row(r) -> dict:
        d = dict(r)
        try:
            d["positions"] = json.loads(d.pop("positions_json") or "{}")
        except ValueError:
            d["positions"] = {}
        return d

    def latest_account_snapshot(self, dry_run: bool | None = None) -> dict | None:
        q = "SELECT * FROM account_snapshots"
        args: list = []
        if dry_run is not None:
            q += " WHERE dry_run=?"; args.append(int(dry_run))
        q += " ORDER BY ts DESC, id DESC LIMIT 1"
        with self._conn() as c:
            row = c.execute(q, args).fetchone()
            return self._snapshot_row(row) if row else None

    def list_account_snapshots(self, since: str | None = None,
                               dry_run: bool | None = None,
                               limit: int = 5000) -> list[dict]:
        """Oldest first — these points ARE the equity curve."""
        q = "SELECT * FROM account_snapshots"
        clauses, args = [], []
        if since is not None:
            clauses.append("ts >= ?"); args.append(since)
        if dry_run is not None:
            clauses.append("dry_run=?"); args.append(int(dry_run))
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY ts, id LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [self._snapshot_row(r) for r in c.execute(q, args).fetchall()]

    # ---- decision dissection: exit checks ----
    EXIT_CHECK_FIELDS = ("price", "avg_price", "quantity", "hwm", "pnl_pct",
                         "dd_from_hwm_pct", "held_days", "composite", "missed_runs",
                         "tiers_fired", "rule_fired", "dist_stop_pct",
                         "dist_trail_pct", "dist_tp_pct", "days_to_max_age")

    def record_exit_checks(self, run_id: int, checks: list[dict], intraday: bool,
                           ts: str | None = None) -> int:
        """One row per manageable position per exit evaluation (see
        `exits.PositionCheck.as_row`). `rule_fired` NULL = the position was HELD;
        holds are otherwise invisible in the audit trail. Returns rows written."""
        rows = []
        stamp = ts or _now()
        for ch in checks or []:
            d = dict(ch)
            d.setdefault("rule_fired", d.get("rule"))   # PositionCheck names it `rule`
            rows.append((int(run_id), stamp, str(d.get("ticker") or "").upper(),
                         int(bool(intraday)), *(d.get(f) for f in self.EXIT_CHECK_FIELDS)))
        if not rows:
            return 0
        cols = ", ".join(self.EXIT_CHECK_FIELDS)
        marks = ", ".join("?" for _ in self.EXIT_CHECK_FIELDS)
        with self._conn() as c:
            c.executemany(
                f"INSERT INTO exit_checks (run_id, ts, ticker, intraday, {cols}) "
                f"VALUES (?, ?, ?, ?, {marks})", rows)
        return len(rows)

    def latest_exit_checks(self) -> dict[str, dict]:
        """ticker -> the newest exit_checks row (daily or intraday)."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT e.* FROM exit_checks e JOIN "
                "(SELECT ticker, MAX(ts) AS mts FROM exit_checks GROUP BY ticker) m "
                "ON e.ticker=m.ticker AND e.ts=m.mts ORDER BY e.id").fetchall()
        # ascending id breaks same-ts ties in favour of the later insert
        return {r["ticker"]: dict(r) for r in rows}

    def list_exit_checks(self, ticker: str | None = None, since: str | None = None,
                         holds_only: bool = False, limit: int = 2000) -> list[dict]:
        q = "SELECT * FROM exit_checks"
        clauses, args = [], []
        if ticker is not None:
            clauses.append("ticker=?"); args.append(ticker.upper())
        if since is not None:
            clauses.append("ts >= ?"); args.append(since)
        if holds_only:
            clauses.append("rule_fired IS NULL")
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY ts DESC, id DESC LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    # ---- decision dissection: skips ----
    def record_skips(self, run_id: int, skips: list[dict], backfilled: bool = False) -> int:
        """Scored-but-not-proposed tickers for one cycle (see
        `decide.explain_skips`) — the decisions the agent did NOT make."""
        rows = [(int(run_id), str(s.get("ticker") or "").upper(),
                 float(s.get("composite") or 0.0), int(s.get("rank") or 0),
                 s.get("reason"), s.get("detail"),
                 None if s.get("price") is None else float(s["price"]),
                 int(bool(backfilled)), _now())
                for s in skips or []]
        if not rows:
            return 0
        with self._conn() as c:
            c.executemany(
                "INSERT INTO skips (run_id, ticker, composite, rank, reason, detail, "
                "price, backfilled, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return len(rows)

    def list_skips(self, run_id: int | None = None, since: str | None = None,
                   limit: int = 2000) -> list[dict]:
        q = "SELECT * FROM skips"
        clauses, args = [], []
        if run_id is not None:
            clauses.append("run_id=?"); args.append(int(run_id))
        if since is not None:
            clauses.append("created_at >= ?"); args.append(since)
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY id LIMIT ?"; args.append(int(limit))
        with self._conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    def runs_without_skips(self, since: str) -> list[int]:
        """Run ids since `since` (ISO date, vs runs.started_at) that HAVE scores
        and NO skips — the backfill's work list. A run with no scores can't be
        reconstructed, so it never appears."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT r.id FROM runs r WHERE r.started_at >= ? "
                "AND EXISTS (SELECT 1 FROM scores s WHERE s.run_id = r.id) "
                "AND NOT EXISTS (SELECT 1 FROM skips k WHERE k.run_id = r.id) "
                "ORDER BY r.id", (since,)).fetchall()
        return [int(r["id"]) for r in rows]

    # ---- decision dissection: fill sync (audit-only; broker READ) ----
    def unsynced_orders(self, dry_run: bool = False) -> list[dict]:
        """Orders still sitting at 'submitted' with a broker id — the rows
        `src/execution/fills.py` asks the broker about."""
        with self._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM orders WHERE status='submitted' "
                "AND rh_order_id IS NOT NULL AND dry_run=? ORDER BY id",
                (int(dry_run),)).fetchall()]

    def update_order_fill(self, order_id: int, *, status: str,
                          fill_price: float | None, fill_qty: float | None,
                          filled_at: str | None, broker_state: str | None) -> None:
        """Mirror the broker's order state into the audit row. Audit-only: this
        never places, cancels or changes an order at the broker. Callers that
        only refresh `broker_state` pass the row's existing `status`."""
        with self._conn() as c:
            c.execute(
                "UPDATE orders SET status=?, fill_price=?, fill_qty=?, filled_at=?, "
                "broker_state=?, synced_at=? WHERE id=?",
                (status,
                 None if fill_price is None else float(fill_price),
                 None if fill_qty is None else float(fill_qty),
                 filled_at, broker_state, _now(), int(order_id)))
