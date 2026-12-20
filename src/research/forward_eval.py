"""Rolling forward evaluation of the live paper pipeline.

Reads the accruing point-in-time record in agent.sqlite (`scores`, `subscores`,
`price_snapshots`, `paper_equity`) and answers the only question that matters for
going live: are the signals actually predictive going FORWARD, and is the paper
book beating SPY? Because the data is collected day-by-day with no revision, this
is lookahead-free in a way the shallow historical backtest could never be.

Outputs:
  - per-signal forward IC (composite + each sub-signal) at 5/20 snapshot-day
    horizons, with t-stats;
  - paper-book performance vs the SPY benchmark;
  - a graduation-gate verdict (enough data? IC positive+stable? paper > SPY?).

  python -m src.research.forward_eval        # writes data/research/forward_eval.md
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pandas as pd

from src.config import ROOT
from src.research import metrics

DB = ROOT / "data" / "agent.sqlite"
OUT = ROOT / "data" / "research" / "forward_eval.md"
HORIZONS = (5, 20)            # snapshot-days (~trading days, daily cadence)
GATE_MIN_SNAPSHOTS = 40       # ≈ 8 weeks of weekday runs before real money


def _load(db_path=DB):
    con = sqlite3.connect(str(db_path))
    try:
        scores = pd.read_sql_query(
            "SELECT run_id, ticker, composite, subscores, created_at FROM scores", con)
        prices = pd.read_sql_query("SELECT date, ticker, close FROM price_snapshots", con)
        equity = pd.read_sql_query(
            "SELECT date, equity, cash, invested, benchmark FROM paper_equity ORDER BY date", con)
    finally:
        con.close()
    if not scores.empty:
        scores["date"] = pd.to_datetime(scores["created_at"], errors="coerce").dt.strftime("%Y-%m-%d")
    return scores, prices, equity


def _signal_frames(scores: pd.DataFrame) -> dict:
    """{signal_name -> DataFrame[date,ticker,value]} for composite + each
    sub-signal, parsed from the per-row subscores JSON."""
    out: dict[str, list] = {"composite": []}
    for _, r in scores.iterrows():
        out["composite"].append((r["date"], r["ticker"], r["composite"]))
        try:
            subs = json.loads(r["subscores"]) if r["subscores"] else {}
        except (ValueError, TypeError):
            subs = {}
        for sig, val in (subs or {}).items():
            out.setdefault(sig, []).append((r["date"], r["ticker"], val))
    return {k: pd.DataFrame(v, columns=["date", "ticker", "value"]) for k, v in out.items()}


def _forward_ic(sig_df: pd.DataFrame, close: pd.DataFrame, horizons=HORIZONS) -> dict:
    """Per-horizon forward-IC summary for one signal over the snapshot panel."""
    dates = list(close.index)
    pos = {d: i for i, d in enumerate(dates)}
    per_h = {h: [] for h in horizons}
    for d, grp in sig_df.groupby("date"):
        if d not in pos:
            continue
        i = pos[d]
        sig = grp.set_index("ticker")["value"]
        for h in horizons:
            if i + h >= len(dates):
                continue
            fwd = close.iloc[i + h] / close.iloc[i] - 1.0
            per_h[h].append(metrics.spearman_ic(sig, fwd))
    return {h: metrics.ic_summary(pd.Series(per_h[h])) for h in horizons}


def forward_eval(db_path=DB) -> str:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    scores, prices, equity = _load(db_path)
    n_snap = prices["date"].nunique() if not prices.empty else 0

    close = (prices.pivot_table(index="date", columns="ticker", values="close", aggfunc="last")
             .sort_index() if not prices.empty else pd.DataFrame())

    ic_md = "_Not enough snapshots yet to compute forward IC._"
    if not scores.empty and not close.empty and len(close) > min(HORIZONS):
        sig_frames = _signal_frames(scores)
        lines = ["| signal | horizon | n | mean IC | t-stat | hit rate |",
                 "|---|--:|--:|--:|--:|--:|"]
        for name, sdf in sig_frames.items():
            for h, s in _forward_ic(sdf, close).items():
                ic = "—" if s["mean_ic"] != s["mean_ic"] else f"{s['mean_ic']:+.3f}"
                t = "—" if s["t_stat"] != s["t_stat"] else f"{s['t_stat']:+.2f}"
                hr = "—" if s["hit_rate"] != s["hit_rate"] else f"{s['hit_rate']:.2f}"
                lines.append(f"| {name} | {h}d | {s['n']} | {ic} | {t} | {hr} |")
        ic_md = "\n".join(lines)

    # paper performance vs SPY
    paper_md = "_No paper equity recorded yet._"
    gate_paper = False
    if not equity.empty and len(equity) >= 2:
        eq = equity.set_index("date")["equity"]
        bench = equity.set_index("date")["benchmark"].dropna()
        summ = metrics.perf_summary(eq, bench if len(bench) >= 2 else None,
                                    periods_per_year=252)
        bench_tr = summ.get("benchmark_total_return")
        paper_md = (
            f"- Paper total return: **{summ['total_return']*100:+.2f}%** over "
            f"{summ['n_periods']} marks; Sharpe {summ['sharpe']:.2f}, "
            f"maxDD {summ['max_drawdown']*100:+.1f}%.\n"
            f"- Benchmark (SPY) total return: "
            f"{bench_tr*100:+.2f}%." if bench_tr is not None else
            f"- Paper total return: **{summ['total_return']*100:+.2f}%** "
            f"(no benchmark yet).")
        gate_paper = (summ.get("excess_return", -1) or -1) > 0

    enough = n_snap >= GATE_MIN_SNAPSHOTS
    gate = ("**GO (gather more / review):** enough forward data — review IC + paper "
            "vs SPY above and, if the composite's forward IC is positive and stable "
            "and paper beat SPY, enable a tiny real allocation."
            if enough and gate_paper else
            f"**NOT YET:** {n_snap}/{GATE_MIN_SNAPSHOTS} snapshot-days collected"
            + ("" if enough else " — keep the daily paper run going.")
            + ("" if gate_paper else " Paper has not beaten SPY."))

    md = f"""# Forward Evaluation — Paper Pipeline ({datetime.now():%Y-%m-%d %H:%M})

Snapshot-days collected: **{n_snap}** (gate needs ≥ {GATE_MIN_SNAPSHOTS} ≈ 8 weeks).
This is the lookahead-free forward record; it grows one row per market day.

## Forward information coefficient (signal vs forward return)
{ic_md}

## Paper book vs benchmark
{paper_md}

## Graduation gate (paper → tiny real money)
{gate}

_Gate criteria: ≥ {GATE_MIN_SNAPSHOTS} snapshot-days; composite forward IC positive +
stable; paper Sharpe/return beats SPY net of cost; attended plumbing order passed._
"""
    OUT.write_text(md)
    return str(OUT)


if __name__ == "__main__":
    print(forward_eval())
