"""Data-health status module over every store the pipeline reads (read-only).

Summarizes how fresh each data source is on two axes: PULL recency (when a
loader last ingested, from ingest_log) and DATA recency (the newest row date
inside each table). Also infers Quiver live-cache freshness from parquet file
mtimes (never instantiating QuiverClient — its __init__ mkdirs and wants a
token) and reports the last agent cycle from the audit DB. Same mode=ro
connection discipline as members.py: this router can never mutate the KB.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ..deps import get_config, get_store, reference_db_path

router = APIRouter(prefix="/api/status", tags=["status"])

# Table -> column whose MAX() is "newest data inside the table". None means the
# table has no usable date axis (integer `cycle` or pure dimension) — row count
# only. Freshness semantics deliberately diverge from the inspect CLI's
# PRIMARY_DATE_COLUMN (a *filter* map: e.g. members filters on term_start, but
# recency there is updated_at), so this registry lives here and the anti-drift
# test in tests/test_status_api.py pins it to the dataset contract.
DATA_DATE_COLUMN: dict[str, str | None] = {
    "members": "updated_at",
    "securities": "updated_at",
    "trades": "txn_date",
    "security_prices": "date",  # 8.5M rows — special-cased correlated query
    "gov_contracts": "date",
    "lobbying": "date",
    "security_sentiment": "date",
    "member_holdings": "as_of",
    "member_interactions": "date",
    "member_contacts": "last_seen",
    "member_posts": "created_at",
    "commodity_series": "date",
    "import_flow": "date",
    "insider_trades": "filing_date",
    "supply_shortage": "date_added",
    "fec_totals": None,   # integer `cycle` only — surfaced as extra.max_cycle
    "donors": None,       # integer `cycle` only
    "trade_returns": "computed_at",
    "member_scores": "computed_at",
    "principal_trades": "date",
    "principal_mentions": "date",
    "principal_filings": "filed_date",
    # pure dimensions — row count only
    "member_committees": None,
    "member_social": None,
    "member_associates": None,
    "principals": None,
    "principal_associates": None,
    "principal_social": None,
}

# ingest_log.source (loader name) -> tables that loader feeds. One loader can
# stage several tables and one table can be fed by several loaders (members +
# member_detail; security_sentiment by three). bluesky_resolve stages a JSON
# sidecar, no DB table.
LOADER_TABLES: dict[str, list[str]] = {
    "members": ["members", "member_committees", "member_social"],
    "universe": ["securities"],
    "trades": ["trades", "member_holdings"],
    "donors": ["donors"],
    "fec_donations": ["fec_totals"],
    "trump": ["principals", "principal_associates", "principal_social",
              "principal_trades", "principal_mentions"],
    "oge_disclosures": ["principal_filings"],
    "sec_person_filings": ["principal_filings", "insider_trades"],
    "member_detail": ["members"],
    "associates": ["member_associates"],
    "contracts": ["gov_contracts"],
    "lobbying": ["lobbying"],
    "cosponsors": ["member_interactions"],
    "bluesky_resolve": [],
    "bluesky": ["member_interactions", "member_posts"],
    "contacts": ["member_interactions", "member_contacts"],
    "prices": ["security_prices"],
    "sentiment": ["security_sentiment"],
    "fred_series": ["commodity_series"],
    "census_imports": ["import_flow"],
    "openfda_enforcement": ["security_sentiment"],
    "fda_drug_shortages": ["supply_shortage"],
    "cbp_uflpa": ["security_sentiment"],
    "insider_form345": ["insider_trades"],
}

# Expected re-ingest cadence per loader (days). Overridable via a `status:`
# section in config.yaml ({pull_budget_days: {...}, data_budget_days: {...}})
# merged over these defaults; keys starting with "_" are internal.
DEFAULT_PULL_BUDGET_DAYS: dict[str, float] = {
    "prices": 3, "trades": 7, "bluesky": 7, "contacts": 14, "cosponsors": 14,
    "contracts": 7, "lobbying": 7, "sentiment": 30, "members": 30,
    "universe": 30, "member_detail": 30, "associates": 30, "donors": 30,
    "fec_donations": 30, "trump": 2, "bluesky_resolve": 30, "fred_series": 35,
    "census_imports": 45, "openfda_enforcement": 30, "fda_drug_shortages": 30,
    "cbp_uflpa": 30, "merge": 7, "scores": 7, "autopull": 2,
    # daily Trump-family trackers: budget 2 >= cadence 1 (ok <=2d, warn <=4d)
    "oge_disclosures": 2, "sec_person_filings": 2,
    "_agent_run": 3, "_quiver_cache": 4, "_default": 30,
}

# How new the newest ROW should be (days) — distinct from pull cadence: trades
# carry the STOCK Act ~45-day disclosure lag, lobbying files quarterly, etc.
DEFAULT_DATA_BUDGET_DAYS: dict[str, float] = {
    "security_prices": 5, "trades": 45, "member_posts": 7,
    "member_interactions": 30, "member_contacts": 30, "gov_contracts": 30,
    "lobbying": 120, "commodity_series": 45, "import_flow": 75,
    "supply_shortage": 45, "trade_returns": 7, "member_scores": 7,
    "insider_trades": 135,  # quarterly source; newest filing_date legitimately
                            # 45-120d stale mid-quarter
    "principal_filings": 60,  # PTR batches episodic; annuals yearly
    "_default": 45,
}


def _classify(age_days: float | None, budget_days: float) -> str:
    """Freshness state from age vs budget: within budget ok, within twice the
    budget warn, beyond that stale; no timestamp at all means never."""
    if age_days is None:
        return "never"
    ratio = age_days / budget_days
    if ratio <= 1:
        return "ok"
    if ratio <= 2:
        return "warn"
    return "stale"


def _ro_conn() -> sqlite3.Connection:
    path = reference_db_path()
    if not path.exists():
        raise HTTPException(503, "reference.sqlite not found")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _cache_dir() -> Path:
    cfg = get_config()
    return cfg.path(cfg.data.get("cache_dir", "data/cache"))


def _budgets() -> tuple[dict, dict]:
    status_cfg = get_config().section("status")
    pull = {**DEFAULT_PULL_BUDGET_DAYS, **(status_cfg.get("pull_budget_days") or {})}
    data = {**DEFAULT_DATA_BUDGET_DAYS, **(status_cfg.get("data_budget_days") or {})}
    return pull, data


def _age_days(ts, now: datetime) -> float | None:
    """Days since `ts`, which may be a full ISO timestamp or a bare date.
    Naive timestamps are treated as UTC (every writer in this repo stamps
    timezone-aware UTC; bare dates carry ±1 day ambiguity regardless)."""
    if ts is None or ts == "":
        return None
    try:
        dt = datetime.fromisoformat(str(ts))
    except ValueError:
        try:
            dt = datetime.fromisoformat(str(ts)[:10])
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return round(max((now - dt).total_seconds() / 86400.0, 0.0), 1)


# --------------------------------------------------------------------------- #
# summary
# --------------------------------------------------------------------------- #
_CACHE: dict = {"at": 0.0, "payload": None}
_CACHE_TTL_S = 120.0

_CACHE_FILE_RE = re.compile(r"^(?P<name>.+)_(?P<date>\d{4}-\d{2}-\d{2})\.parquet$")


def _latest_ingest_per_source(conn: sqlite3.Connection) -> dict[str, dict]:
    # SQLite's documented bare-column-with-MAX behavior: the non-aggregate
    # columns come from the row that holds the MAX(run_at).
    try:
        rows = conn.execute(
            "SELECT source, MAX(run_at) AS run_at, status, http_status, rows, "
            "notes FROM ingest_log GROUP BY source").fetchall()
    except sqlite3.OperationalError:
        return {}  # pre-migration DB without ingest_log
    return {r["source"]: dict(r) for r in rows}


def _table_stats(conn: sqlite3.Connection, table: str, now: datetime,
                 data_budgets: dict) -> dict:
    col = DATA_DATE_COLUMN.get(table)
    # PRAGMA-check first: SQLite's double-quoted-identifier fallback would turn
    # MAX("missing_col") into a string literal instead of erroring, so a
    # pre-migration table would silently report garbage rather than degrade.
    have = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
    if not have or (col is not None and col not in have):
        return {"table": table, "error": "missing"}
    try:
        if table == "security_prices":
            # 8.5M rows: MIN/MAX(date) via one index seek per ticker instead of
            # a full scan (~0.8s cold vs ~5s); COUNT is a full index scan but
            # runs at most once per TTL window.
            n = conn.execute("SELECT COUNT(*) FROM security_prices").fetchone()[0]
            max_d = conn.execute(
                "SELECT MAX(d) FROM (SELECT (SELECT MAX(date) FROM security_prices p"
                " WHERE p.ticker = s.ticker) AS d FROM securities s)").fetchone()[0]
            min_d = conn.execute(
                "SELECT MIN(d) FROM (SELECT (SELECT MIN(date) FROM security_prices p"
                " WHERE p.ticker = s.ticker) AS d FROM securities s)").fetchone()[0]
        elif col:
            n, min_d, max_d = conn.execute(
                f'SELECT COUNT(*), MIN("{col}"), MAX("{col}") FROM "{table}"'
            ).fetchone()
        else:
            n = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            min_d = max_d = None
    except sqlite3.OperationalError:
        # table (or the expected column) predates the current DDL
        return {"table": table, "error": "missing"}

    extra = None
    if table in ("fec_totals", "donors") and n and "cycle" in have:
        extra = {"max_cycle": conn.execute(
            f'SELECT MAX(cycle) FROM "{table}"').fetchone()[0]}

    if col is None:
        age = budget = state = None  # no date axis — row count only
    else:
        age = _age_days(max_d, now)
        budget = data_budgets.get(table, data_budgets["_default"])
        state = _classify(age, budget)
    return {"table": table, "rows": n, "date_column": col,
            "min_date": min_d, "max_date": max_d, "data_age_days": age,
            "data_budget_days": budget, "data_state": state, "extra": extra}


def _pseudo_source(name: str, ingest: dict, now: datetime, pull_budgets: dict,
                   tables: list[dict]) -> dict:
    last = ingest.get(name)
    age = _age_days(last["run_at"], now) if last else None
    budget = pull_budgets.get(name, pull_budgets["_default"])
    return {"last_run_at": last["run_at"] if last else None,
            "status": last["status"] if last else None,
            "rows": last["rows"] if last else None,
            "age_days": age, "budget_days": budget,
            "state": _classify(age, budget), "tables": tables}


def _reference_section(now: datetime, pull_budgets: dict,
                       data_budgets: dict) -> dict:
    from src.dataset.build import LOADERS

    path = reference_db_path()
    conn = _ro_conn()
    try:
        ingest = _latest_ingest_per_source(conn)
        # compute each table's stats once, then share across feeding loaders
        all_tables = sorted({t for ts in LOADER_TABLES.values() for t in ts})
        stats = {t: _table_stats(conn, t, now, data_budgets) for t in all_tables}
        derived = {t: _table_stats(conn, t, now, data_budgets)
                   for t in ("trade_returns", "member_scores")}
    finally:
        conn.close()

    sources = []
    for loader in LOADERS:
        last = ingest.get(loader)
        age = _age_days(last["run_at"], now) if last else None
        budget = pull_budgets.get(loader, pull_budgets["_default"])
        sources.append({
            "source": loader,
            "last_run_at": last["run_at"] if last else None,
            "last_status": last["status"] if last else None,
            "last_rows": last["rows"] if last else None,
            "last_http_status": last["http_status"] if last else None,
            "notes": last["notes"] if last else None,
            "pull_age_days": age, "pull_budget_days": budget,
            "pull_state": _classify(age, budget),
            "tables": [stats[t] for t in LOADER_TABLES[loader]],
        })

    return {
        "db_path": str(path),
        "db_size_bytes": path.stat().st_size if path.exists() else None,
        "sources": sources,
        "merge": _pseudo_source("merge", ingest, now, pull_budgets, []),
        "scores": _pseudo_source("scores", ingest, now, pull_budgets,
                                 list(derived.values())),
        "autopull": _pseudo_source("autopull", ingest, now, pull_budgets, []),
        "_table_stats": {**stats, **derived},  # stripped before response
    }


def _quiver_section(now: datetime, pull_budgets: dict) -> dict:
    from src.agent.run import SCORER_DATASETS
    from src.data.quiver import DATASETS as QUIVER_DATASETS

    weights = get_config().scoring.get("weights", {}) or {}
    consumers: dict[str, list[str]] = {}
    for scorer, ds_names in SCORER_DATASETS.items():
        for d in ds_names:
            if d in QUIVER_DATASETS:
                consumers.setdefault(d, []).append(scorer)

    cache = _cache_dir()
    files: dict[str, dict] = {}
    error = None
    if cache.is_dir():
        for f in cache.iterdir():
            m = _CACHE_FILE_RE.match(f.name)
            if not m or not f.is_file():
                continue  # loader raw-cache subdirs etc. — covered by ingest_log
            name, day = m.group("name"), m.group("date")
            cur = files.get(name)
            if cur is None or day > cur["date"]:
                st = f.stat()
                files[name] = {
                    "date": day, "size": st.st_size,
                    "mtime": datetime.fromtimestamp(
                        st.st_mtime, tz=timezone.utc).isoformat()}
    else:
        error = "cache dir not found"

    budget = pull_budgets.get("_quiver_cache", pull_budgets["_default"])
    datasets = []
    for name in sorted(QUIVER_DATASETS):
        scorers = sorted(consumers.get(name, []))
        weight = max((float(weights.get(s) or 0.0) for s in scorers), default=0.0)
        f = files.pop(name, None)
        age = _age_days(f["date"], now) if f else None
        datasets.append({
            "name": name, "weight": weight, "enabled": weight > 0,
            "scorers": scorers,
            "latest_cache_date": f["date"] if f else None,
            "cache_mtime": f["mtime"] if f else None,
            "file_size": f["size"] if f else None,
            "age_days": age,
            "state": "disabled" if weight == 0 else _classify(age, budget),
        })
    other = [{"prefix": k, "latest_cache_date": v["date"],
              "age_days": _age_days(v["date"], now)}
             for k, v in sorted(files.items())]
    return {"cache_dir": str(cache), "datasets": datasets,
            "other_files": other, "error": error}


def _agent_section(now: datetime, pull_budgets: dict) -> dict:
    budget = pull_budgets.get("_agent_run", pull_budgets["_default"])
    try:
        run = get_store().latest_run()
    except Exception:
        return {"latest_run": None, "age_days": None, "budget_days": budget,
                "state": "never", "error": "audit db unavailable"}
    if run and run.get("summary"):
        try:
            run["summary"] = json.loads(run["summary"])
        except Exception:
            pass
    age = _age_days(run["started_at"], now) if run else None
    return {"latest_run": run, "age_days": age, "budget_days": budget,
            "state": _classify(age, budget)}


def _build_status() -> dict:
    now = datetime.now(timezone.utc)
    pull_budgets, data_budgets = _budgets()
    reference = _reference_section(now, pull_budgets, data_budgets)
    table_stats = reference.pop("_table_stats")

    states = [s["pull_state"] for s in reference["sources"]]
    totals = {
        "tables": len(table_stats),
        "rows": sum(t.get("rows") or 0 for t in table_stats.values()),
        "sources_ok": states.count("ok"),
        "sources_warn": states.count("warn"),
        "sources_stale": states.count("stale"),
        "sources_never": states.count("never"),
    }
    return {"generated_at": now.isoformat(),
            "reference": reference,
            "quiver": _quiver_section(now, pull_budgets),
            "agent": _agent_section(now, pull_budgets),
            "totals": totals}


@router.get("")
def status(refresh: bool = False) -> dict:
    mono = time.monotonic()
    if (not refresh and _CACHE["payload"] is not None
            and mono - _CACHE["at"] < _CACHE_TTL_S):
        return _CACHE["payload"]
    payload = _build_status()
    _CACHE.update(at=mono, payload=payload)
    return payload


# --------------------------------------------------------------------------- #
# entity drill-downs
# --------------------------------------------------------------------------- #
MAX_LIMIT = 200

TICKER_SORTS = {"last_price_date", "last_trade_date"}
TICKER_UNIVERSES = {"all": "", "sp500": " WHERE s.in_sp500 = 1",
                    "nasdaq100": " WHERE s.in_nasdaq100 = 1"}
MEMBER_SORTS = {"last_trade_date", "last_post_at", "last_interaction_date"}


@router.get("/stale-tickers")
def stale_tickers(limit: int = 25, universe: str = "all",
                  sort: str = "last_price_date") -> dict:
    if sort not in TICKER_SORTS:
        raise HTTPException(400, f"bad sort; allowed: {sorted(TICKER_SORTS)}")
    if universe not in TICKER_UNIVERSES:
        raise HTTPException(400,
                            f"bad universe; allowed: {sorted(TICKER_UNIVERSES)}")
    limit = max(1, min(int(limit), MAX_LIMIT))
    cond = TICKER_UNIVERSES[universe]
    now = datetime.now(timezone.utc)
    conn = _ro_conn()
    try:
        universe_size = conn.execute(
            f"SELECT COUNT(*) FROM securities s{cond}").fetchone()[0]
        # correlated subqueries = one index seek per ticker on the (ticker,date)
        # PK — the shape measured at ~0.8s cold over the full 10k universe.
        rows = conn.execute(f"""
            SELECT s.ticker, s.name, s.sector, s.in_sp500,
                   (SELECT MAX(date)     FROM security_prices p
                    WHERE p.ticker = s.ticker) AS last_price_date,
                   (SELECT COUNT(*)      FROM security_prices p
                    WHERE p.ticker = s.ticker) AS price_rows,
                   (SELECT MAX(txn_date) FROM trades t
                    WHERE t.ticker = s.ticker) AS last_trade_date
            FROM securities s{cond}
            ORDER BY ({sort} IS NULL) DESC, {sort} ASC
            LIMIT ?""", (limit,)).fetchall()
        tickers = []
        for r in rows:
            d = dict(r)
            d["price_age_days"] = _age_days(d["last_price_date"], now)
            tickers.append(d)
        return {"tickers": tickers, "universe_size": universe_size,
                "limit": limit, "universe": universe, "sort": sort}
    finally:
        conn.close()


@router.get("/stale-members")
def stale_members(limit: int = 25, sort: str = "last_trade_date",
                  traded_only: bool = False) -> dict:
    if sort not in MEMBER_SORTS:
        raise HTTPException(400, f"bad sort; allowed: {sorted(MEMBER_SORTS)}")
    limit = max(1, min(int(limit), MAX_LIMIT))
    having = " HAVING trade_count > 0" if traded_only else ""
    now = datetime.now(timezone.utc)
    conn = _ro_conn()
    try:
        rows = conn.execute(f"""
            SELECT m.bioguide_id, m.full_name, m.party, m.chamber, m.state,
                   (SELECT COUNT(*)        FROM trades t
                    WHERE t.bioguide_id = m.bioguide_id) AS trade_count,
                   (SELECT MAX(txn_date)   FROM trades t
                    WHERE t.bioguide_id = m.bioguide_id) AS last_trade_date,
                   (SELECT MAX(created_at) FROM member_posts p
                    WHERE p.bioguide_id = m.bioguide_id) AS last_post_at,
                   (SELECT MAX(date)       FROM member_interactions i
                    WHERE i.bioguide_id = m.bioguide_id) AS last_interaction_date
            FROM members m
            WHERE m.in_office = 1
            GROUP BY m.bioguide_id{having}
            ORDER BY ({sort} IS NULL) DESC, {sort} ASC
            LIMIT ?""", (limit,)).fetchall()
        members = []
        for r in rows:
            d = dict(r)
            d["trade_age_days"] = _age_days(d["last_trade_date"], now)
            members.append(d)
        return {"members": members, "limit": limit, "sort": sort,
                "traded_only": traded_only}
    finally:
        conn.close()


@router.get("/rh-token")
def rh_token_status() -> dict:
    """Robinhood OAuth token health for the Health tab: ages and booleans only,
    never token material. remaining_s < 0 (or tokens_present false) renders as
    'reconnect needed'; the rhrefresh job normally keeps remaining_s above its
    36h margin."""
    from src.config import ROOT
    from src.execution.mcp_client import resolve_token_dir, rh_host_allowed
    from src.execution.rh_token import token_status

    cfg = get_config()
    st = token_status(resolve_token_dir(cfg.execution, root=ROOT))
    st["rh_host_allowed"] = rh_host_allowed()
    return st
