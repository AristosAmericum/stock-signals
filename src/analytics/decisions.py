"""Decision dissection: every decision the agent made, and every one it didn't.

Read-only analytics over the audit DB (`agent.sqlite` via `Store`) and the
knowledge base (`reference.sqlite` `security_prices`, opened with the URI
`mode=ro` flag so a bug here can never mutate either file). Nothing in this
module writes, trades, or touches the broker.

The ledger is a UNION over the tables that each hold one class of decision —
`orders` (trades, guardrail rejects, broker errors), `skips` (scored but not
proposed), `exit_checks` with no rule fired (holds), `action_studies` (research
that may or may not have produced a trade) and `job_runs`/`runs` failures
(cycles that did not complete). `orders`/`proposals` remain the single source
of truth for trades; the side channels only fill the gaps around them.

Outcome convention (spec 8.2): `r_n` is always the UNDERLYING's long return
over n trading days, so buys, holds, skips and rejects are directly comparable.
`instrument='put'` rows flip the sign (a short proxy, matching
`research/study_eval`) — and, because a put row's `price` is an option premium
rather than an underlying price, put rows anchor on the underlying's close on
the decision day instead of the row price.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("agent.analytics.decisions")

# The autonomous trial started 2026-09-08; the June-July dry-run era is a
# different regime and stays out of the ledger unless explicitly asked for.
TRIAL_START = "2026-09-08"

# Orders that represent a real decision (a 'proposed' row is not one).
LEDGER_ORDER_STATES = ("submitted", "filled", "rejected", "error", "cancelled")
# Orders that moved (or tried to move) real inventory — the FIFO input set.
POSITION_ORDER_STATES = ("submitted", "filled")

# Kinds that represent inventory (or an attempt at it) — the attribution buckets.
_TRADE_KINDS = ("buy", "sell", "reject", "error")

OPTION_MULTIPLIER = 100.0  # one put contract covers 100 shares


# A decision's DAY is the conductor's local calendar day (config
# `conductor.local_tz`), not UTC's: a study executed at 18:00 PT belongs to
# today's page and anchors its forward returns on today's close, whereas its
# UTC stamp already reads tomorrow. The routers pass the configured zone; this
# default only covers direct callers.
DEFAULT_TZ = ZoneInfo(os.environ.get("AGENT_LOCAL_TZ", "America/Los_Angeles"))


def _parse_ts(ts) -> datetime:
    d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def local_day(ts, tz: ZoneInfo | None = None) -> str:
    """YYYY-MM-DD of `ts` in the trading-day zone; falls back to the raw
    prefix for a stamp that does not parse."""
    try:
        return _parse_ts(ts).astimezone(tz or DEFAULT_TZ).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return (str(ts or ""))[:10]


def _today(tz: ZoneInfo | None = None) -> str:
    return datetime.now(tz or DEFAULT_TZ).strftime("%Y-%m-%d")


def _day_bounds(day_from, day_to, tz: ZoneInfo) -> tuple[str | None, str | None]:
    """[from 00:00 local, to + 1 day 00:00 local) as UTC ISO stamps in the
    same `isoformat()` shape every audit row is written with, so the SQL
    compares like with like."""
    def edge(day: str, plus_days: int = 0) -> str:
        wall = datetime.fromisoformat(day) + timedelta(days=plus_days)
        return wall.replace(tzinfo=tz).astimezone(timezone.utc).isoformat()
    return (edge(day_from) if day_from else None,
            edge(day_to, 1) if day_to else None)


@contextmanager
def _agent_conn(store):
    """Read-only cursor on the audit DB. `mode=ro` makes 'writes nothing' an
    invariant the database enforces, not a convention this module follows."""
    conn = sqlite3.connect(f"file:{store.db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------- price paths
def price_path(ref_db_path, ticker: str, day: str, before: int = 10,
               after: int = 30, cache: dict | None = None) -> list[dict]:
    """`[{date, close}]` around `day` from `security_prices`, oldest first.

    Trading days are simply the rows present for that ticker, so forward
    returns never count a weekend or holiday. Missing DB / ticker -> []."""
    key = (str(ticker).upper(), day, before, after)
    if cache is not None and key in cache:
        return cache[key]
    out: list[dict] = []
    try:
        conn = sqlite3.connect(f"file:{Path(ref_db_path)}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            past = conn.execute(
                "SELECT date, close FROM security_prices WHERE ticker=? AND date<=? "
                "AND close IS NOT NULL ORDER BY date DESC LIMIT ?",
                (key[0], day, int(before) + 1)).fetchall()
            fwd = conn.execute(
                "SELECT date, close FROM security_prices WHERE ticker=? AND date>? "
                "AND close IS NOT NULL ORDER BY date LIMIT ?",
                (key[0], day, int(after))).fetchall()
        finally:
            conn.close()
        out = [{"date": r["date"], "close": float(r["close"])}
               for r in list(reversed(past)) + list(fwd)]
    except sqlite3.Error as e:
        log.debug("price_path(%s, %s) unavailable: %s", ticker, day, e)
    if cache is not None:
        cache[key] = out
    return out


def forward_return(path: list[dict], day: str, n: int,
                   anchor: float | None = None) -> float | None:
    """close(day + n trading days) / anchor - 1, or None until it exists.

    `anchor` defaults to the close on (or last before) `day` — the decision's
    own price when the row carries one."""
    idx = None
    for i, p in enumerate(path):
        if p["date"] <= day:
            idx = i
        else:
            break
    if idx is None:
        return None
    base = anchor if anchor else path[idx]["close"]
    if not base:
        return None
    j = idx + int(n)
    if j >= len(path):
        return None
    return path[j]["close"] / float(base) - 1.0


# ------------------------------------------------------------------ FIFO lots
def _order_qty(o: dict) -> tuple[float, bool]:
    """(quantity, estimated?) for one order row. Notional buys store
    `quantity=0` and only the dollar amount, so the share count is derived."""
    if o.get("fill_qty"):
        return float(o["fill_qty"]), False
    q = float(o.get("quantity") or 0.0)
    if q > 0:
        return q, True
    cost, px = o.get("est_cost"), o.get("est_price")
    if cost and px:
        return float(cost) / float(px), True
    return 0.0, True


def _order_price(o: dict) -> tuple[float | None, bool]:
    if o.get("fill_price"):
        return float(o["fill_price"]), False
    px = o.get("est_price")
    return (float(px) if px is not None else None), True


def _order_source(o: dict) -> str:
    """Mirror of the ledger SQL's CASE — kept in sync by hand deliberately:
    the SQL version has to be expressible in the union, this one reads rows."""
    if o.get("study_id") is not None:
        return "study"
    if str(o.get("reason") or "").lower().startswith("manual"):
        return "manual"
    return "exit" if o.get("side") == "sell" else "score"


def _lot_key(o: dict) -> tuple[str, str]:
    """FIFO bucket: a put and the equity on the same underlying are different
    inventory and must never net against each other."""
    kind = "put" if o.get("instrument") == "put" else "equity"
    return (str(o.get("ticker") or "").upper(), kind)


def _fifo(store, dry_run: bool) -> tuple[list[dict], list[dict]]:
    """(closed round trips, still-open lots) over the agent's own orders."""
    marks = ", ".join("?" for _ in POSITION_ORDER_STATES)
    with _agent_conn(store) as c:
        rows = [dict(r) for r in c.execute(
            f"SELECT * FROM orders WHERE status IN ({marks}) AND dry_run=? "
            "ORDER BY created_at, id", (*POSITION_ORDER_STATES, int(dry_run))).fetchall()]
    open_lots: dict[tuple[str, str], list[dict]] = {}
    trips: list[dict] = []
    for o in rows:
        qty, qty_est = _order_qty(o)
        price, px_est = _order_price(o)
        if qty <= 0:
            continue
        key = _lot_key(o)
        if o.get("side") == "buy":
            open_lots.setdefault(key, []).append({
                "ticker": key[0], "instrument": key[1], "order_id": int(o["id"]),
                "ts": o["created_at"], "price": price, "qty": qty, "remaining": qty,
                "est": qty_est or px_est, "source": _order_source(o),
                "family": o.get("family"), "study_id": o.get("study_id")})
            continue
        left = qty
        lots = open_lots.get(key) or []
        while left > 1e-12 and lots:
            lot = lots[0]
            take = min(lot["remaining"], left)
            mult = OPTION_MULTIPLIER if key[1] == "put" else 1.0
            realized = (None if price is None or lot["price"] is None
                        else (price - lot["price"]) * take * mult)
            trips.append({
                "ticker": key[0], "instrument": key[1],
                "entry_ts": lot["ts"], "exit_ts": o["created_at"], "qty": take,
                "entry_price": lot["price"], "exit_price": price,
                "realized_usd": realized, "est": bool(lot["est"] or qty_est or px_est),
                "entry_order_id": lot["order_id"], "exit_order_id": int(o["id"]),
                "source": lot["source"], "family": lot["family"],
                "study_id": lot["study_id"]})
            lot["remaining"] -= take
            left -= take
            if lot["remaining"] <= 1e-12:
                lots.pop(0)
    still_open = [lot for lots in open_lots.values() for lot in lots
                  if lot["remaining"] > 1e-12]
    still_open.sort(key=lambda lot: (lot["ts"], lot["order_id"]))
    return trips, still_open


def round_trips(store, dry_run: bool) -> list[dict]:
    """FIFO buy->sell matches per (ticker, instrument). `est=True` means at
    least one leg had no broker fill and its quantity or price was inferred."""
    return _fifo(store, dry_run)[0]


def _realized_maps(trips: list[dict], open_lots: list[dict]) -> dict[str, float]:
    """order key -> realized $: every sell row, and every buy row whose lot is
    fully closed (a partially-sold buy has no single realized number)."""
    out: dict[str, float] = {}
    open_buy_ids = {lot["order_id"] for lot in open_lots}
    for t in trips:
        if t["realized_usd"] is None:
            continue
        out[f"order:{t['exit_order_id']}"] = (
            out.get(f"order:{t['exit_order_id']}", 0.0) + t["realized_usd"])
        if t["entry_order_id"] not in open_buy_ids:
            out[f"order:{t['entry_order_id']}"] = (
                out.get(f"order:{t['entry_order_id']}", 0.0) + t["realized_usd"])
    return out


# --------------------------------------------------------------- ledger union
_UNION = f"""
SELECT 'order' AS tbl, o.id AS id, o.created_at AS ts,
       CASE WHEN o.status='rejected' THEN 'reject'
            WHEN o.status IN ('error','cancelled') THEN 'error'
            WHEN o.side='sell' THEN 'sell' ELSE 'buy' END AS kind,
       o.ticker AS ticker,
       CASE WHEN o.study_id IS NOT NULL THEN 'study'
            WHEN LOWER(COALESCE(o.reason,'')) LIKE 'manual%' THEN 'manual'
            WHEN o.side='sell' THEN 'exit' ELSE 'score' END AS source,
       o.family AS family, o.study_id AS study_id, o.run_id AS run_id,
       o.side AS side, o.instrument AS instrument,
       COALESCE(o.reason, o.side || ' ' || o.ticker) AS why,
       o.est_cost AS amount_usd,
       -- notional buys store quantity=0, so fall back the same way
       -- round_trips does: the real fill, then the ordered size,
       -- then the implied shares. NULL beats a misleading 0.
       COALESCE(o.fill_qty, NULLIF(o.quantity, 0),
                CASE WHEN o.est_price > 0 THEN o.est_cost / o.est_price END) AS qty,
       COALESCE(o.fill_price, o.est_price) AS price,
       o.status AS status, o.dry_run AS dry_run
FROM orders o
WHERE o.status IN ({', '.join("'" + s + "'" for s in LEDGER_ORDER_STATES)})
UNION ALL
-- A backfilled skip is INSERTed days after the cycle it explains, so the
-- run's start (not created_at) is what dates it: the row must land on the
-- decision's day for the day filter and the forward-return anchor.
SELECT 'skip', k.id, COALESCE(r.started_at, k.created_at), 'skip', k.ticker, 'score',
       NULL, NULL, k.run_id, NULL, NULL,
       k.reason || COALESCE(' (' || k.detail || ')', ''),
       NULL, NULL, k.price, 'skipped', r.dry_run
FROM skips k LEFT JOIN runs r ON r.id = k.run_id
UNION ALL
SELECT 'exit_check', e.id, e.ts, 'hold', e.ticker, 'exit',
       NULL, NULL, e.run_id, NULL, NULL,
       'hold' || COALESCE(' ' || printf('%+.1f%%', e.pnl_pct * 100), ''),
       NULL, e.quantity, e.price,
       CASE WHEN e.intraday=1 THEN 'intraday' ELSE 'daily' END, r.dry_run
FROM exit_checks e LEFT JOIN runs r ON r.id = e.run_id
WHERE e.rule_fired IS NULL
UNION ALL
SELECT 'study', a.id, a.created_at, 'study',
       COALESCE((SELECT sp.ticker FROM study_positions sp WHERE sp.study_id=a.id
                 ORDER BY sp.id LIMIT 1),
                (SELECT o2.ticker FROM orders o2 WHERE o2.study_id=a.id
                 ORDER BY o2.id LIMIT 1)),
       'study', a.family, a.id, NULL, NULL, NULL,
       a.status || ': ' || substr(a.thesis, 1, 120),
       NULL, NULL, NULL, a.status, NULL
FROM action_studies a
UNION ALL
SELECT 'job_run', j.id, j.started_at, 'cycle', NULL, 'conductor',
       NULL, NULL, NULL, NULL, NULL,
       j.job || ' ' || j.status || COALESCE(': ' || j.notes, ''),
       NULL, NULL, NULL, j.status, NULL
FROM job_runs j WHERE j.status IN ('error','timeout')
UNION ALL
SELECT 'run', r.id, r.started_at, 'cycle', NULL, 'conductor',
       NULL, NULL, r.id, NULL, NULL, 'cycle ' || r.status,
       NULL, NULL, NULL, r.status, r.dry_run
FROM runs r WHERE r.status IN ('error','killed','skipped')
"""


def _filters(*, kinds, sources, ticker, day_from, day_to, annotated, dry_run,
             keys: list[str], tz: ZoneInfo | None = None) -> tuple[str, list]:
    clauses, args = [], []
    lo, hi = _day_bounds(day_from, day_to, tz or DEFAULT_TZ)

    def _in(col, values):
        vals = [v for v in values if v]
        if not vals:
            return
        clauses.append(f"u.{col} IN ({', '.join('?' for _ in vals)})")
        args.extend(vals)

    _in("kind", kinds or [])
    _in("source", sources or [])
    if ticker:
        clauses.append("u.ticker = ?"); args.append(str(ticker).upper())
    if lo:
        clauses.append("u.ts >= ?"); args.append(lo)
    if hi:
        clauses.append("u.ts < ?"); args.append(hi)
    if dry_run is not None:
        # Strict: rows with no mode of their own (studies, conductor failures)
        # drop out when the caller asks for one specific mode.
        clauses.append("u.dry_run = ?"); args.append(int(bool(dry_run)))
    if annotated is not None:
        if not keys:
            clauses.append("1=1" if not annotated else "1=0")
        else:
            marks = ", ".join("?" for _ in keys)
            clauses.append(f"(u.tbl || ':' || u.id) {'' if annotated else 'NOT '}"
                           f"IN ({marks})")
            args.extend(keys)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, args


def _base_row(r: sqlite3.Row, notes: dict, tz: ZoneInfo | None = None) -> dict:
    key = f"{r['tbl']}:{int(r['id'])}"
    note = notes.get(key)
    return {
        "key": key, "ts": r["ts"], "day": local_day(r["ts"], tz), "kind": r["kind"],
        "ticker": r["ticker"], "source": r["source"], "family": r["family"],
        "study_id": None if r["study_id"] is None else int(r["study_id"]),
        "run_id": None if r["run_id"] is None else int(r["run_id"]),
        "side": r["side"], "instrument": r["instrument"], "why": r["why"],
        "amount_usd": r["amount_usd"], "qty": r["qty"], "price": r["price"],
        "status": r["status"],
        "dry_run": None if r["dry_run"] is None else int(r["dry_run"]),
        "outcome": {"r1": None, "r5": None, "r20": None, "realized_usd": None},
        "annotated": note is not None,
        "verdict": (note or {}).get("verdict"),
    }


def _fill_outcome(row: dict, ref_db_path, cache: dict, realized: dict) -> None:
    """Attach forward returns + realized $ to one page row (mutates in place)."""
    tkr, day = row.get("ticker"), row.get("day")
    is_put = row.get("instrument") == "put"
    if tkr and day:
        path = price_path(ref_db_path, tkr, day, cache=cache)
        # a put row's price is a premium, not an underlying price
        anchor = None if is_put else row.get("price")
        for n, field in ((1, "r1"), (5, "r5"), (20, "r20")):
            v = forward_return(path, day, n, anchor=anchor)
            row["outcome"][field] = (-v if (v is not None and is_put) else v)
    row["outcome"]["realized_usd"] = realized.get(row["key"])


def ledger(store, ref_db_path, *, kinds=None, sources=None, ticker=None,
           day_from=None, day_to=None, annotated=None, dry_run=None,
           limit: int = 100, offset: int = 0,
           tz: ZoneInfo | None = None) -> tuple[list[dict], int]:
    """One page of the decision ledger, newest first, plus the filtered total.

    Outcomes are computed only for the page: `r_n` needs a price path per row
    and the whole point of paging is to not pay for rows nobody looks at."""
    day_from = TRIAL_START if day_from is None else day_from
    tz = tz or DEFAULT_TZ
    notes = store.annotated_keys()
    where, args = _filters(kinds=kinds, sources=sources, ticker=ticker,
                           day_from=day_from, day_to=day_to, annotated=annotated,
                           dry_run=dry_run, keys=sorted(notes), tz=tz)
    with _agent_conn(store) as c:
        total = int(c.execute(
            f"SELECT COUNT(*) FROM ({_UNION}) u{where}", args).fetchone()[0])
        rows = c.execute(
            f"SELECT * FROM ({_UNION}) u{where} ORDER BY u.ts DESC, u.id DESC "
            "LIMIT ? OFFSET ?", [*args, int(limit), int(offset)]).fetchall()
    out = [_base_row(r, notes, tz) for r in rows]
    if not out:
        return out, total
    # realized $ needs the whole FIFO history, not just the page; with no mode
    # filter the live book is the one that has real money in it.
    trips, open_lots = _fifo(store, bool(dry_run) if dry_run is not None else False)
    realized = _realized_maps(trips, open_lots)
    cache: dict = {}
    for row in out:
        if row["ticker"] is None and row["kind"] == "study":
            row["ticker"] = _study_ticker(store, row["study_id"])
        _fill_outcome(row, ref_db_path, cache, realized)
    return out, total


def _study_ticker(store, study_id) -> str | None:
    """Fallback for a study that produced neither a twin nor an order: the
    first position in the study JSON itself."""
    if study_id is None:
        return None
    row = store.get_study(int(study_id))
    positions = ((row or {}).get("study") or {}).get("positions") or []
    return (positions[0].get("ticker") if positions else None)


# ------------------------------------------------------------------- evidence
def _one(store, sql: str, args: tuple = ()) -> dict | None:
    with _agent_conn(store) as c:
        r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


def _many(store, sql: str, args: tuple = ()) -> list[dict]:
    with _agent_conn(store) as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def _loads(raw, default):
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _rank_and_scores(store, run_id, ticker) -> tuple[int | None, float | None, dict]:
    """1-based rank of `ticker` in that run's persisted scores, + its parts."""
    if run_id is None or not ticker:
        return None, None, {}
    rows = _many(store, "SELECT ticker, composite, subscores FROM scores WHERE run_id=? "
                        "ORDER BY composite DESC, id", (int(run_id),))
    for i, r in enumerate(rows, start=1):
        if str(r["ticker"]).upper() == str(ticker).upper():
            return i, float(r["composite"]), _loads(r["subscores"], {})
    return None, None, {}


def _study_evidence(store, study_id) -> dict:
    study = store.get_study(int(study_id)) if study_id is not None else None
    if study is None:
        return {"study": None, "event": None, "twins": []}
    study["notes"] = _loads(study.get("notes"), [])
    event = (_one(store, "SELECT * FROM events WHERE id=?", (int(study["event_id"]),))
             if study.get("event_id") is not None else None)
    twins = store.list_study_positions(study_id=int(study["id"]))
    return {"study": study, "event": event, "twins": sorted(twins, key=lambda t: t["id"])}


def _account_then(store, ts: str | None) -> dict | None:
    if not ts:
        return None
    row = _one(store, "SELECT * FROM account_snapshots WHERE ts <= ? "
                      "ORDER BY ts DESC, id DESC LIMIT 1", (ts,))
    if row:
        row["positions"] = _loads(row.pop("positions_json", None), {})
    return row


def _order_evidence(store, order: dict, row: dict) -> dict:
    proposal = _one(store, "SELECT * FROM proposals WHERE order_id=?", (order["id"],))
    if proposal is None:
        proposal = _one(store, "SELECT * FROM proposals WHERE run_id=? AND ticker=? "
                               "AND side=? ORDER BY id DESC LIMIT 1",
                        (order["run_id"], order["ticker"], order["side"]))
    if row["kind"] == "sell":
        reason = order.get("reason") or ""
        return {
            "order": order, "proposal": proposal,
            "exit_rule": reason.split(":")[0].strip() if ":" in reason else None,
            "last_exit_check": _one(
                store, "SELECT * FROM exit_checks WHERE ticker=? AND ts <= ? "
                       "ORDER BY ts DESC, id DESC LIMIT 1",
                (order["ticker"], order["created_at"])),
            "position_state": _one(store, "SELECT * FROM position_state WHERE ticker=?",
                                   (order["ticker"],)),
        }
    if row["source"] == "study":
        return {"order": order, "proposal": proposal, **_study_evidence(store, order.get("study_id"))}
    rank, composite, subscores = _rank_and_scores(store, order["run_id"], order["ticker"])
    run = store.get_run(int(order["run_id"])) if order.get("run_id") else None
    return {
        "order": order, "proposal": proposal, "rank": rank, "composite": composite,
        "subscores": subscores,
        "buy_threshold_reason": (proposal or {}).get("vet_reason") or order.get("reason"),
        "run_summary": _loads((run or {}).get("summary"), {}),
    }


def _evidence(store, row: dict) -> dict:
    tbl, rid = row["key"].split(":", 1)
    if tbl == "order":
        order = _one(store, "SELECT * FROM orders WHERE id=?", (int(rid),))
        return _order_evidence(store, order, row)
    if tbl == "exit_check":
        check = _one(store, "SELECT * FROM exit_checks WHERE id=?", (int(rid),))
        marks = ", ".join("?" for _ in POSITION_ORDER_STATES)
        entry = _one(store, "SELECT * FROM orders WHERE ticker=? AND side='buy' AND "
                            f"status IN ({marks}) AND created_at <= ? "
                            "ORDER BY created_at DESC, id DESC LIMIT 1",
                     (check["ticker"], *POSITION_ORDER_STATES, check["ts"]))
        return {"exit_check": check, "entry_order": entry,
                "position_state": _one(store, "SELECT * FROM position_state WHERE ticker=?",
                                       (check["ticker"],))}
    if tbl == "skip":
        skip = _one(store, "SELECT * FROM skips WHERE id=?", (int(rid),))
        _, _, subscores = _rank_and_scores(store, skip["run_id"], skip["ticker"])
        run = store.get_run(int(skip["run_id"])) if skip.get("run_id") else None
        return {"skip": skip, "composite": skip["composite"], "rank": skip["rank"],
                "subscores": subscores, "run_summary": _loads((run or {}).get("summary"), {})}
    if tbl == "study":
        ev = _study_evidence(store, int(rid))
        ev["orders"] = _many(store, "SELECT * FROM orders WHERE study_id=? ORDER BY id",
                             (int(rid),))
        return ev
    if tbl == "job_run":
        return {"job_run": _one(store, "SELECT * FROM job_runs WHERE id=?", (int(rid),))}
    return {"run": store.get_run(int(rid))}


def decision_detail(store, ref_db_path, key: str, tz: ZoneInfo | None = None) -> dict:
    """One decision with everything the agent knew and what happened next.

    Raises KeyError for an unknown key (the API turns that into a 404)."""
    if ":" not in str(key):
        raise KeyError(key)
    tbl, _, rid = str(key).partition(":")
    if tbl not in ("order", "skip", "exit_check", "study", "job_run", "run") \
            or not rid.isdigit():
        raise KeyError(key)
    notes = store.annotated_keys()
    with _agent_conn(store) as c:
        raw = c.execute(f"SELECT * FROM ({_UNION}) u WHERE u.tbl=? AND u.id=?",
                        (tbl, int(rid))).fetchone()
    if raw is None:
        raise KeyError(key)
    row = _base_row(raw, notes, tz)
    if row["ticker"] is None and row["kind"] == "study":
        row["ticker"] = _study_ticker(store, row["study_id"])
    trips, open_lots = _fifo(store, bool(row["dry_run"]))
    _fill_outcome(row, ref_db_path, {}, _realized_maps(trips, open_lots))
    intraday = ([] if not row["ticker"] else
                [{"ts": r["ts"], "price": r["price"]} for r in _many(
                    store, "SELECT ts, price FROM exit_checks WHERE ticker=? AND "
                           "intraday=1 ORDER BY ts", (row["ticker"],))])
    daily = (price_path(ref_db_path, row["ticker"], row["day"])
             if row["ticker"] and row["day"] else [])
    return {
        "row": row,
        "evidence": _evidence(store, row),
        "account_then": _account_then(store, row["ts"]),
        "price_path": {"daily": daily, "intraday": intraday},
        "annotations": store.list_annotations(ref_kind=tbl, ref_id=int(rid)),
    }


# ---------------------------------------------------------------- attribution
def _mean(vals: list[float]) -> float | None:
    return (sum(vals) / len(vals)) if vals else None


def _last_close(ref_db_path, ticker: str, cache: dict) -> float | None:
    path = price_path(ref_db_path, ticker, _today(), before=5, after=0, cache=cache)
    return path[-1]["close"] if path else None


def attribution(store, ref_db_path, *, day_from=None, day_to=None,
                dry_run=None, tz: ZoneInfo | None = None) -> dict:
    """P&L + forward-return attribution by decision source (spec 9.2).

    Buckets are (source, family) over the TRADE kinds; skips and LLM spend are
    reported separately because they are costs/counterfactuals, not trades."""
    tz = tz or DEFAULT_TZ
    day_from = TRIAL_START if day_from is None else day_from
    day_to = day_to or _today(tz)
    rows, _ = ledger(store, ref_db_path, day_from=day_from, day_to=day_to,
                     dry_run=dry_run, limit=100000, tz=tz)
    cache: dict = {}
    trips, open_lots = _fifo(store, bool(dry_run) if dry_run is not None else False)

    def in_range(ts: str | None) -> bool:
        return bool(ts) and day_from <= local_day(ts, tz) <= day_to

    buckets: dict[tuple, dict] = {}

    def bucket(source, family) -> dict:
        return buckets.setdefault((source, family), {
            "source": source, "family": family, "n_buys": 0, "n_sells": 0,
            "n_open": 0, "n_closed": 0, "realized_usd": 0.0, "unrealized_usd": 0.0,
            "_buys_r5": [], "_would_r5": [], "hit_rate_r5": None, "mean_r5": None,
            "would_be": {"n": 0, "mean_r5": None}})

    for r in rows:
        if r["kind"] not in _TRADE_KINDS:
            continue
        b = bucket(r["source"], r["family"])
        r5 = r["outcome"]["r5"]
        if r["kind"] == "buy":
            b["n_buys"] += 1
            if r5 is not None:
                b["_buys_r5"].append(r5)
        elif r["kind"] == "sell":
            b["n_sells"] += 1
        else:                                    # reject / error: the road not taken
            if r5 is not None:
                b["_would_r5"].append(r5)
            b["would_be"]["n"] += 1
    for t in trips:
        if not in_range(t["entry_ts"]):
            continue
        b = bucket(t["source"], t["family"])
        b["n_closed"] += 1
        b["realized_usd"] += t["realized_usd"] or 0.0
    for lot in open_lots:
        if not in_range(lot["ts"]):
            continue
        b = bucket(lot["source"], lot["family"])
        b["n_open"] += 1
        if lot["instrument"] == "put":
            continue                             # no option mark available offline
        last = _last_close(ref_db_path, lot["ticker"], cache)
        if last is not None and lot["price"]:
            b["unrealized_usd"] += (last - lot["price"]) * lot["remaining"]
    for b in buckets.values():
        buys = b.pop("_buys_r5")
        b["mean_r5"] = _mean(buys)
        b["hit_rate_r5"] = (sum(1 for v in buys if v > 0) / len(buys)) if buys else None
        b["would_be"]["mean_r5"] = _mean(b.pop("_would_r5"))

    skip_rows = [r for r in rows if r["kind"] == "skip"]
    scored = [(r["outcome"]["r5"], r["ticker"]) for r in skip_rows
              if r["outcome"]["r5"] is not None]
    best = max(scored, default=None)
    with _agent_conn(store) as c:
        spend = float(c.execute(
            "SELECT COALESCE(SUM(usd), 0) FROM llm_spend WHERE day BETWEEN ? AND ?",
            (day_from, day_to)).fetchone()[0] or 0.0)
    try:
        from src.research import study_eval
        twins = study_eval.evaluate(store).get("by_family") or []
    except Exception:                            # offline / schema mismatch: not fatal
        log.exception("attribution: study twin evaluation unavailable")
        twins = []                               # same shape as the happy path
    return {
        "from": day_from, "to": day_to,
        "buckets": sorted(buckets.values(), key=lambda b: (b["source"], b["family"] or "")),
        "skips": {"n": len(skip_rows), "mean_r5": _mean([v for v, _ in scored]),
                  "best": ({"ticker": best[1], "r5": best[0]} if best else None)},
        "llm_spend_usd": spend, "twins": twins,
    }


# ----------------------------------------------------------------- positions
# Distances/ages are only known from the last exit evaluation; the HWM and the
# tier counter are ratchets, so `position_state` wins over the stale check row.
_LIFECYCLE_CHECK_FIELDS = ("dd_from_hwm_pct", "held_days", "dist_stop_pct",
                           "dist_trail_pct", "dist_tp_pct", "days_to_max_age")


def positions_lifecycle(store, ref_db_path, positions: dict, dry_run: bool) -> list[dict]:
    """Live holdings joined with what the agent knows about each one.

    Manual (non-agent) holdings are listed too, with `agent_opened=False` and
    empty lifecycle fields — they are never managed by the exit engine."""
    agent = store.agent_opened_tickers(dry_run)
    states = store.get_position_states()
    checks = store.latest_exit_checks()
    _, open_lots = _fifo(store, dry_run)
    entries: dict[str, dict] = {}
    for lot in open_lots:                        # oldest open lot per ticker
        entries.setdefault(lot["ticker"], lot)
    out = []
    for ticker, pos in (positions or {}).items():
        tkr = str(ticker).upper()
        price = pos.get("price")
        avg = pos.get("average_buy_price")
        entry = entries.get(tkr)
        if entry is None and tkr in agent:
            # FIFO can run dry when a fill is missing from the audit trail;
            # the most recent buy is still the best available entry evidence.
            marks = ", ".join("?" for _ in POSITION_ORDER_STATES)
            o = _one(store, "SELECT * FROM orders WHERE ticker=? AND side='buy' AND "
                            f"status IN ({marks}) AND dry_run=? "
                            "ORDER BY created_at DESC, id DESC LIMIT 1",
                     (tkr, *POSITION_ORDER_STATES, int(dry_run)))
            if o:
                entry = {"order_id": int(o["id"]), "ts": o["created_at"],
                         "source": _order_source(o), "family": o.get("family"),
                         "study_id": o.get("study_id")}
        st = states.get(tkr) or {}
        ck = checks.get(tkr) or {}
        row = {
            "ticker": tkr, "quantity": pos.get("quantity"), "price": price,
            "average_buy_price": avg, "equity": pos.get("equity"),
            "pnl_pct": (float(price) / float(avg) - 1.0) if price and avg else None,
            "agent_opened": tkr in agent,
            "source": (entry or {}).get("source") or ("score" if tkr in agent else "manual"),
            "family": (entry or {}).get("family"),
            "study_id": (entry or {}).get("study_id"),
            "entry_ts": (entry or {}).get("ts"),
            "entry_order_id": (entry or {}).get("order_id"),
            "hwm": st.get("high_water_mark", ck.get("hwm")),
            "tiers_fired": st.get("tp_tiers_fired", ck.get("tiers_fired")),
            "last_check_ts": ck.get("ts"),
        }
        for f in _LIFECYCLE_CHECK_FIELDS:
            row[f] = ck.get(f)
        if not row["agent_opened"]:
            row["source"] = "manual"
            for f in ("family", "study_id", "entry_ts", "entry_order_id", "hwm",
                      "tiers_fired", "last_check_ts", *_LIFECYCLE_CHECK_FIELDS):
                row[f] = None
        out.append(row)
    return sorted(out, key=lambda r: r["ticker"])


def account_curve(store, since: str | None, dry_run: bool) -> dict:
    """The live account's equity points, SPY closes and trade markers.

    Nothing is rebased here — the client rebases SPY onto the first point so
    the two series share an origin without this module inventing a base."""
    since = since or TRIAL_START
    points = [{"ts": s["ts"], "portfolio_value": s["portfolio_value"],
               "buying_power": s["buying_power"]}
              for s in store.list_account_snapshots(since=since, dry_run=dry_run)]
    day = since[:10]
    spy = [{"date": r["date"], "close": float(r["close"])} for r in _many(
        store, "SELECT date, close FROM price_snapshots WHERE ticker='SPY' AND date >= ? "
               "ORDER BY date", (day,))]
    marks = ", ".join("?" for _ in POSITION_ORDER_STATES)
    markers = [{"ts": o["created_at"], "side": o["side"], "ticker": o["ticker"],
                "order_id": int(o["id"]), "source": _order_source(o)}
               for o in _many(store,
                              f"SELECT * FROM orders WHERE status IN ({marks}) AND "
                              "dry_run=? AND created_at >= ? ORDER BY created_at, id",
                              (*POSITION_ORDER_STATES, int(dry_run), day))]
    return {"points": points, "spy": spy, "markers": markers}
