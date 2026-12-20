"""T4b insider robustness re-test: do T4's passing slices survive tradeable
entry, overlap-robust statistics, and a survivorship bound?

Spec: docs/superpowers/specs/2026-07-09-t4b-insider-robustness.md (pre-registered
BEFORE this module ran; do NOT tune the constants after seeing results).

Changes vs insider_study (T4):
- entry = first trading day STRICTLY AFTER filing_date (T+1);
- verdict statistic = calendar-time portfolio with Newey–West t (spec §2);
- slice masks computed on the full pre-coverage buy universe;
- survivorship break-even bound x* per judged horizon (robust iff x* <= -30%);
- slices I0–I4 (I5 was SKIPPED in T4 and needs a network mktcap fetch);
- judged horizons {20, 60} only — 125/250d were artifact-flagged in T4.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

import numpy as np
import pandas as pd

from src.config import ROOT
from src.research import insider_slices as sl
from src.research import panel, study_common as sc
from src.research.insider_study import (
    HORIZONS, attach_bench2, load_insider_events, load_sectors, _fmt)

log = logging.getLogger("agent.research.insider_study_b")

OUT_DIR = ROOT / "data" / "research"

# --- pre-registered criteria (spec §3) — do not tune after seeing results ---
JUDGED_HORIZONS = (20, 60)
PASS_T = 2.0                         # C1: SPY leg, NW t
SECTOR_T = 1.0                       # C1: sector leg, NW t
MIN_N = {"I0": 200, "I3": 200, "I1": 75, "I2": 75, "I4": 75}
ERA_SPLIT = pd.Timestamp("2024-01-01")   # C3
MIN_ERA_N = 20                       # C3: per-era floor
COST_BPS = 15.0                      # C4: per side
XSTAR_ROBUST = -0.30                 # C5: Shumway (1997) delisting severity
NW_LAGS = 5

SLICES = {
    "I0": sl.i0_baseline,
    "I1": sl.i1_cluster,
    "I2": sl.i2_officer,
    "I3": sl.i3_size,
    "I4": sl.i4_opportunistic,
}


# ------------------------------------------------------------ survivorship
def break_even_x(mean_c: float, n_c: int, n_u: int) -> float:
    """Mean abnormal return the n_u uncovered events would need for the
    pooled mean to hit zero. -inf when nothing is uncovered."""
    if n_u <= 0:
        return float("-inf")
    return float(-mean_c * n_c / n_u)


def is_survivorship_robust(xstar: float) -> bool:
    """Robust iff even Shumway-severity delisting returns on every uncovered
    event could not drag the pooled mean to zero."""
    return xstar <= XSTAR_ROBUST


def uncovered_collapsed_n(ev: pd.DataFrame, td: pd.DatetimeIndex,
                          horizon: int) -> int:
    """Collapsed count of uncovered events whose entry sits inside the panel
    with a full `horizon` forward window (mirrors the NaN-truncation rule
    covered events get in event_abnormal)."""
    ok = ev.dropna(subset=["entry"])
    ok = ok[ok["entry"].isin(td)]
    if ok.empty:
        return 0
    pos = td.get_indexer(ok["entry"])
    ok = ok[pos <= len(td) - 1 - horizon]
    if ok.empty:
        return 0
    return int(len(sc.collapse_ticker_week(ok)))


# ------------------------------------------------------------------ verdict
def _judge_b(slice_id: str, cal: dict, n20: int, era_a: dict, era_b: dict,
             baskets: dict, xstar: dict) -> dict:
    """Apply spec §3. cal: {h: {"spy": {...}, "sector": {...}}} calendar-time
    stats; era_*: event-level collapsed stats; xstar: {h: break-even}."""
    best_h, c1 = None, False
    for h in JUDGED_HORIZONS:
        s, x = cal[h]["spy"], cal[h]["sector"]
        spy_ok = s["t"] == s["t"] and s["t"] >= PASS_T and s["mean"] > 0
        sec_ok = x["t"] == x["t"] and x["t"] >= SECTOR_T and x["mean"] > 0
        if spy_ok and sec_ok:
            best_h, c1 = h, True
            break
    c2 = n20 >= MIN_N[slice_id]
    era_ok = False
    if best_h is not None:
        a, b = era_a.get(best_h, {}), era_b.get(best_h, {})
        era_ok = (a.get("n", 0) >= MIN_ERA_N and b.get("n", 0) >= MIN_ERA_N
                  and (a.get("mean") or 0) > 0 and (b.get("mean") or 0) > 0)
    c4 = bool(best_h and baskets.get(best_h, {}).get("excess_return", 0) > 0)
    xs = xstar.get(best_h, float("nan")) if best_h is not None else float("nan")
    c5 = bool(best_h is not None and xs == xs and is_survivorship_robust(xs))
    reason = ""
    if c1 and c2 and era_ok and c4 and not c5:
        reason = ("NOT survivorship-robust — needs delisted price backfill "
                  f"(break-even x*={xs:+.1%} vs {XSTAR_ROBUST:+.0%} threshold)")
    return {"pass": bool(c1 and c2 and era_ok and c4 and c5),
            "best_h": best_h, "c1_stat": c1, "c2_n": c2, "era_ok": era_ok,
            "c4_basket": c4, "c5_survivorship": c5, "n_collapsed": n20,
            "xstar_best": None if best_h is None or xs != xs else float(xs),
            "reason": reason}


# ------------------------------------------------------------------ lenses
def analyze_b(ev: pd.DataFrame, close: pd.DataFrame) -> dict:
    """Pure lens computation: event frame + close panel -> results dict.
    Masks run on the FULL buy universe; covered subset feeds the verdict
    stats, the uncovered subset feeds the survivorship bound."""
    buys = ev[ev["txn_code"] == "P"].reset_index(drop=True)
    td = pd.DatetimeIndex(close.index)
    buys = buys.assign(entry=sc.first_trading_after(td, buys["filing_date"]))
    if "bench2" not in buys:
        buys["bench2"] = "SPY"
    covered = buys["ticker"].isin(close.columns)
    results = {"n_buys_raw": int(len(buys)),
               "price_coverage": float(covered.mean()) if len(buys) else 0.0,
               "n_sells": int((ev["txn_code"] == "S").sum()),
               "slices": {}}
    for sid, fn in SLICES.items():
        mask = fn(buys)
        sub = buys[mask].reset_index(drop=True)
        cov = sub["ticker"].isin(close.columns)
        sub_c = sub[cov & sub["entry"].notna()].reset_index(drop=True)
        sub_u = sub[~cov].reset_index(drop=True)
        collapsed_ev = sc.collapse_ticker_week(sub_c)
        abn = sc.event_abnormal(collapsed_ev, close, HORIZONS)
        a, b = sc.era_split(abn, ERA_SPLIT)
        collapsed = sc.slice_stats(abn, HORIZONS, "abn")
        cal = {h: sc.calendar_time_stats(collapsed_ev, close, h, lags=NW_LAGS)
               for h in JUDGED_HORIZONS}
        baskets = {h: {k: v for k, v in
                       sc.basket_sim(sub_c, close, h, COST_BPS).items()
                       if k in ("sharpe", "excess_return", "n_events")}
                   for h in JUDGED_HORIZONS}
        xstar = {h: break_even_x(collapsed[h]["mean"], collapsed[h]["n"],
                                 uncovered_collapsed_n(sub_u, td, h))
                 for h in JUDGED_HORIZONS}
        n_u = {h: uncovered_collapsed_n(sub_u, td, h) for h in JUDGED_HORIZONS}
        era_a_stats = sc.slice_stats(a, HORIZONS, "abn")
        era_b_stats = sc.slice_stats(b, HORIZONS, "abn")
        results["slices"][sid] = {
            "n_raw": int(len(sub)), "n_covered": int(len(sub_c)),
            "n_uncovered": int(len(sub_u)),
            "collapsed": collapsed,
            "collapsed_sector": sc.slice_stats(abn, HORIZONS, "abn2"),
            "calendar_time": cal,
            "era_a": era_a_stats, "era_b": era_b_stats,
            "baskets": baskets,
            "xstar": {str(h): (None if xstar[h] != xstar[h] else xstar[h])
                      for h in JUDGED_HORIZONS},
            "n_uncovered_collapsed": {str(h): n_u[h] for h in JUDGED_HORIZONS},
            "verdict": _judge_b(sid, cal, collapsed[JUDGED_HORIZONS[0]]["n"],
                                era_a_stats, era_b_stats, baskets, xstar),
        }
    return results


# ------------------------------------------------------------------ report
READ_FIRST = """## Read this first — what T4b does and does not fix

Pre-registered re-test of T4 (spec `2026-07-09-t4b-insider-robustness.md`,
criteria frozen before the run). Remedies applied: **T+1 entry** (first
trading day strictly after filing), **calendar-time portfolio Newey–West t**
as the verdict statistic (overlap + cross-sectional correlation absorbed by
construction), **slice masks on the full pre-coverage buy universe**, and a
**survivorship break-even bound** x\\* (the mean abnormal return uncovered
events would need to drag the pooled mean to zero; robust iff x\\* <= -30%,
Shumway-severity delisting on every uncovered event).

Still NOT fixed (carried over from T4): dividends unadjusted (SPY leg
understated ~1.3%/yr — positive tilt toward passing), panel starts 2021-06
(few regimes), no delisted price backfill (the bound quantifies exposure,
it does not repair the panel). I5 excluded (SKIPPED in T4; network mktcap).

Multiple-testing note: 5 slices x 2 judged horizons = 10 judged looks; a
lone marginal pass is a re-test candidate, NOT a ship candidate.
"""


def _report_md(res: dict) -> str:
    lines = [f"# T4b Insider Robustness Re-test ({datetime.now():%Y-%m-%d %H:%M})",
             "",
             f"Buys in KB (raw): {res['n_buys_raw']} · price coverage: "
             f"{res['price_coverage']*100:.1f}% · sells (reported, not judged): "
             f"{res['n_sells']}", "", READ_FIRST]
    for sid, s in res["slices"].items():
        v = s["verdict"]
        head = "PASS" if v["pass"] else "FAIL"
        lines += [f"## {sid} — **{head}**"
                  + (f" — {v['reason']}" if v.get("reason") else ""),
                  f"raw n={s['n_raw']} · covered n={s['n_covered']} · "
                  f"uncovered n={s['n_uncovered']} · collapsed n={v['n_collapsed']}",
                  "",
                  "| h | cal-time mean/day | NW t | sector NW t | collapsed mean | naive t | basket excess | x* | uncovered n |",
                  "|--:|--:|--:|--:|--:|--:|--:|--:|--:|"]
        for h in JUDGED_HORIZONS:
            c = s["collapsed"][h]
            ct, cs = s["calendar_time"][h]["spy"], s["calendar_time"][h]["sector"]
            bk = s["baskets"].get(h, {})
            xs = s["xstar"][str(h)]
            lines.append(
                f"| {h}d | {_fmt(ct['mean'], 3)} | {_fmt(ct['t'], 2, pct=False)} | "
                f"{_fmt(cs['t'], 2, pct=False)} | {_fmt(c['mean'], 2)} | "
                f"{_fmt(c['t'], 2, pct=False)} | {_fmt(bk.get('excess_return'), 1)} | "
                f"{_fmt(xs, 1)} | {s['n_uncovered_collapsed'][str(h)]} |")
        lines += ["",
                  f"criteria: c1_stat={v['c1_stat']} c2_n={v['c2_n']} "
                  f"era_ok={v['era_ok']} c4_basket={v['c4_basket']} "
                  f"c5_survivorship={v['c5_survivorship']} best_h={v['best_h']}",
                  ""]
    return "\n".join(lines)


def run_study(db=panel.DEFAULT_DB) -> str:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ev = load_insider_events(db)
    if ev.empty:
        raise SystemExit("insider_trades is empty — run: "
                         "python -m src.dataset.build --source insider_form345 "
                         "then --source merge")
    ev = attach_bench2(ev, load_sectors(db))
    from src.research.insider_study import SECTOR_ETFS
    tickers = sorted(set(ev["ticker"])) + SECTOR_ETFS
    prices = panel.load_prices(db, tickers=tickers)
    close = panel.price_panel(prices, "close")
    res = analyze_b(ev, close)
    (OUT_DIR / "insider_study_b.json").write_text(
        json.dumps(res, indent=2, default=str))
    path = OUT_DIR / "insider_study_b.md"
    path.write_text(_report_md(res))
    log.info("wrote %s", path)
    return str(path)
