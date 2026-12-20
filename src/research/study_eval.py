"""Study evaluation — the instrument that tests the data edge.

Every action study leaves a paper twin (`study_positions`: entry mark at
study time, horizon). This module (1) marks twins at their horizon
(`mark_matured`, run daily from the post-close snapshot), (2) computes
per-family / per-level forward statistics against SPY (`evaluate`),
(3) applies the demotion rule — a hypothesis family with >= min_n matured
twins and mean abnormal return <= 0 becomes paper-only until it recovers
(`apply_gates`, Sunday `weekend_eval`), and (4) writes the report.

Return convention (directional, on the UNDERLYING):
  long equity / inverse ETF : exit / entry - 1
  put (short view)          : -(exit / entry - 1) of the underlying — a
                              short PROXY, not option P&L (premium decay,
                              strike, IV are ignored on purpose so families
                              stay comparable).
Abnormal = return - SPY return over the same dates (price_snapshots), when
both SPY marks exist.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("agent.research.study_eval")

DEFAULT_REPORT = Path("data/research/study_eval.md")
BENCHMARK = "SPY"


def mark_matured(store, price_fn, today: str) -> int:
    """Close twins whose horizon_end <= today at price_fn's current price;
    a twin without a price stays open for the next pass."""
    rows = store.matured_study_positions(today)
    if not rows:
        return 0
    tickers = sorted({r["ticker"] for r in rows})
    try:
        prices = {str(t).upper(): p for t, p in (price_fn(tickers) or {}).items() if p}
    except Exception as e:
        log.warning("mark_matured: price fetch failed: %s", e)
        return 0
    n = 0
    for r in rows:
        px = prices.get(str(r["ticker"]).upper())
        if not px:
            continue
        store.close_study_position(r["id"], today, float(px), "horizon")
        n += 1
    if n:
        log.info("study twins marked at horizon: %d", n)
    return n


def _ret(row: dict) -> float | None:
    e, x = row.get("entry_price"), row.get("exit_price")
    if not e or x is None:
        return None
    raw = float(x) / float(e) - 1.0
    return -raw if row.get("instrument") == "put" else raw


def position_returns(store) -> list[dict]:
    out = []
    for r in store.list_study_positions(limit=100000):
        if not r.get("exit_date"):
            continue
        ret = _ret(r)
        if ret is None:
            continue
        b0 = store.price_on(BENCHMARK, r["entry_date"])
        b1 = store.price_on(BENCHMARK, r["exit_date"])
        abn = ret - (b1 / b0 - 1.0) if b0 and b1 else None
        out.append({**r, "ret": ret, "abn": abn})
    return out


def _stats(rows: list[dict], key: str, value) -> dict:
    rets = [r["ret"] for r in rows]
    abns = [r["abn"] for r in rows if r["abn"] is not None]
    n = len(rets)
    mean_ret = sum(rets) / n if n else 0.0
    mean_abn = sum(abns) / len(abns) if abns else None
    hit = sum(1 for x in rets if x > 0) / n if n else 0.0
    t = None
    if n >= 2:
        series = abns if abns and len(abns) == n else rets
        m = sum(series) / len(series)
        var = sum((x - m) ** 2 for x in series) / (len(series) - 1)
        sd = math.sqrt(var)
        if sd > 0:
            t = m / (sd / math.sqrt(len(series)))
    return {key: value, "n": n, "mean_ret": mean_ret, "mean_abn": mean_abn, "hit_rate": hit, "t_stat": t}


def evaluate(store) -> dict:
    rows = position_returns(store)
    fams = sorted({r["family"] for r in rows})
    levels = sorted({int(r["level"]) for r in rows})
    all_rows = store.list_study_positions(limit=100000)
    return {
        "by_family": [_stats([r for r in rows if r["family"] == f], "family", f) for f in fams],
        "by_level": [_stats([r for r in rows if int(r["level"]) == l], "level", l) for l in levels],
        "closed": sum(1 for r in all_rows if r.get("exit_date")),
        "open": sum(1 for r in all_rows if not r.get("exit_date")),
    }


def apply_gates(store, stats: dict, min_n: int = 20, alert=None) -> list[str]:
    """Demote families with enough evidence and no edge; re-enable recovered
    ones. Returns the families set to paper-only in this pass."""
    demoted: list[str] = []
    current = store.family_gates()
    for s in stats.get("by_family") or []:
        if s["n"] < int(min_n):
            continue
        metric = s["mean_abn"] if s["mean_abn"] is not None else s["mean_ret"]
        was_live = current.get(s["family"], {}).get("live", 1)
        if metric <= 0:
            reason = f"auto: n={s['n']} mean_abn={metric:+.4f} hit={s['hit_rate']:.2f} <= 0 at horizon"
            store.set_family_gate(s["family"], False, s["n"], metric, s["hit_rate"], reason)
            demoted.append(s["family"])
            if was_live and alert:
                alert(f"research family demoted to paper-only: {s['family']}", reason)
        else:
            store.set_family_gate(s["family"], True, s["n"], metric, s["hit_rate"],
                                  f"auto: n={s['n']} mean_abn={metric:+.4f} > 0")
    return demoted


def write_report(path, stats: dict, gates: dict, today: str) -> str:
    def fmt(x, pct=True):
        if x is None:
            return "—"
        return f"{x*100:+.2f}%" if pct else f"{x:+.2f}"
    lines = [f"# Study evaluation — {today}", "",
             f"Matured twins: **{stats.get('closed', 0)}**, still open: {stats.get('open', 0)}. "
             "Returns are directional on the underlying at the study horizon; puts use a short proxy "
             "(-underlying return), not option P&L. Abnormal = return - SPY over the same dates.", "",
             "## By hypothesis family", "",
             "| family | n | mean ret | mean abnormal | hit rate | t | gate |", "|---|--:|--:|--:|--:|--:|---|"]
    for s in stats.get("by_family") or []:
        g = gates.get(s["family"])
        gate = ("paper-only" if g and not g.get("live", 1) else "live") + (f" ({g['reason']})" if g and g.get("reason") else "")
        lines.append(f"| {s['family']} | {s['n']} | {fmt(s['mean_ret'])} | {fmt(s['mean_abn'])} | "
                     f"{s['hit_rate']:.2f} | {fmt(s['t_stat'], pct=False)} | {gate} |")
    lines += ["", "## By ladder level", "", "| level | n | mean ret | mean abnormal | hit rate | t |",
              "|--:|--:|--:|--:|--:|--:|"]
    for s in stats.get("by_level") or []:
        lines.append(f"| {s['level']} | {s['n']} | {fmt(s['mean_ret'])} | {fmt(s['mean_abn'])} | "
                     f"{s['hit_rate']:.2f} | {fmt(s['t_stat'], pct=False)} |")
    lines += ["", "_Demotion rule: n >= min_n matured twins and mean abnormal <= 0 -> paper-only; "
              "re-enabled automatically when the metric turns positive; `research.families.<f>.live` "
              "overrides either way._", ""]
    text = "\n".join(lines)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)


def run(store, price_fn, today: str | None = None, report_path=DEFAULT_REPORT, min_n: int = 20,
        alert=None) -> dict:
    today = today or datetime.now(timezone.utc).date().isoformat()
    marked = mark_matured(store, price_fn, today)
    stats = evaluate(store)
    demoted = apply_gates(store, stats, min_n=min_n, alert=alert)
    report = write_report(report_path, stats, store.family_gates(), today)
    log.info("study_eval: marked=%d closed=%d open=%d demoted=%s", marked, stats["closed"],
             stats["open"], demoted)
    return {"marked": marked, "stats": stats, "demoted": demoted, "report": report}
