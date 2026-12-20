"""Research harness CLI:  python -m src.research.run --iter 1|2|3

Iteration 1 (here): build historical panels from data/reference.sqlite (+ optional
free deepening), measure signal edge (IC / decile spread / congress event study),
and write data/research/iter1_signal_edge.md.

Iterations 2 (backtest decision methods) and 3 (walk-forward + ship config) build
on the same panels; see backtest.py / methods.py.
"""
from __future__ import annotations

import argparse
import logging
from datetime import datetime

import pandas as pd

from src.config import ROOT
from src.research import data_sources, panel, signal_eval
from src.scoring.congress import CongressScorer
from src.scoring.gov import GovScorer
from src.scoring.offexchange import OffExchangeScorer

log = logging.getLogger("agent.research.run")
OUT_DIR = ROOT / "data" / "research"
HORIZONS = signal_eval.HORIZONS


# ---------------------------------------------------------------- formatting
def _fmt(v, pct=False):
    if v is None or (isinstance(v, float) and (v != v)):
        return "—"
    return f"{v*100:+.2f}%" if pct else f"{v:+.3f}"


def _ic_table(name: str, per_h: dict) -> str:
    lines = [f"\n**{name}**\n",
             "| horizon | n | mean IC | t-stat | hit rate | decile spread |",
             "|--:|--:|--:|--:|--:|--:|"]
    for h, s in per_h.items():
        lines.append(f"| {h}d | {s['n']} | {_fmt(s['mean_ic'])} | "
                     f"{_fmt(s['t_stat'])} | {_fmt(s['hit_rate'])} | "
                     f"{_fmt(s.get('mean_decile_spread'), pct=True)} |")
    return "\n".join(lines)


def _event_table(es: dict) -> str:
    if not es or es.get("n") == 0 and "overall" not in es:
        return "\n_No event-study observations (insufficient price overlap)._\n"
    def block(title, d):
        out = [f"\n_{title}_ (n={d.get('n','?')}):", "",
               "| horizon | mean abnormal (sign-adj) | t-stat |", "|--:|--:|--:|"]
        for h in HORIZONS:
            out.append(f"| +{h}d | {_fmt(d.get(f'mean_abn_{h}'), pct=True)} | "
                       f"{_fmt(d.get(f't_{h}'))} |")
        return "\n".join(out)
    parts = [block("Overall", es["overall"])]
    for grp_key, grp_title in (("by_side", "By side"), ("by_size", "By dollar size"),
                               ("by_lag", "By disclosure lag")):
        for k, d in (es.get(grp_key) or {}).items():
            parts.append(block(f"{grp_title}: {k}", d))
    return "\n".join(parts)


# ---------------------------------------------------------------- iteration 1
def iter1(db, freq: str) -> str:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    cong = panel.congress_events(db)
    # Best-effort deepening: merge multi-year Stock Watcher if reachable.
    sw = data_sources.stock_watcher_congress()
    sw_note = sw.attrs.get("note", "")
    if not sw.empty:
        cols = ["ticker", "txn_date", "report_date", "value", "amount_mid",
                "disclosure_lag_days"]
        merged = pd.concat([cong, sw.reindex(columns=cong.columns)], ignore_index=True)
        cong = merged.drop_duplicates(subset=["ticker", "txn_date", "value"]).reset_index(drop=True)

    gov = panel.flow_events(db, "gov_contracts")
    lob = panel.flow_events(db, "lobbying")

    universe = panel.signal_universe({"congress": cong, "gov": gov})
    prices = panel.load_prices(db, tickers=universe)
    close = panel.price_panel(prices)
    if close.empty:
        raise SystemExit("no price panel — check data/reference.sqlite security_prices")

    # Rebalance dates: weekly, but only where a signal could exist (>= first
    # disclosure) and a full longest-horizon forward window is available.
    rebal = panel.rebalance_dates(close, freq)
    first_known = cong["report_date"].min() if not cong.empty else close.index.min()
    last_usable = close.index[-max(HORIZONS) - 1] if len(close.index) > max(HORIZONS) else close.index[-1]
    rebal = rebal[(rebal >= first_known) & (rebal <= last_usable)]

    cong_ic = signal_eval.signal_ic(CongressScorer(90), {"congress": cong}, close, rebal)
    gov_ic = (signal_eval.signal_ic(GovScorer(180), {"gov": gov, "lobbying": lob}, close, rebal)
              if not gov.empty or not lob.empty else None)
    es = signal_eval.congress_event_study(cong, close)

    # go/no-go heuristic: a tradeable signal wants mean IC > ~0.02 with |t| > 2
    # at some horizon, OR a positive sign-adjusted event-study CAR with |t| > 2.
    def verdict(per_h):
        if not per_h:
            return "n/a"
        good = any((s["mean_ic"] == s["mean_ic"]) and abs(s.get("t_stat") or 0) > 2
                   and s["mean_ic"] > 0.02 for s in per_h.values())
        return "**GO** (edge detected)" if good else "no-go (no robust edge at these horizons)"
    es_good = any(abs((es.get("overall", {}) or {}).get(f"t_{h}", 0) or 0) > 2
                  and ((es.get("overall", {}) or {}).get(f"mean_abn_{h}", 0) or 0) > 0
                  for h in HORIZONS) if es.get("overall") else False

    span = f"{cong['txn_date'].min():%Y-%m-%d} → {cong['txn_date'].max():%Y-%m-%d}" if not cong.empty else "n/a"
    md = f"""# Iteration 1 — Signal Edge ({datetime.now():%Y-%m-%d %H:%M})

## Data substrate
- Price panel: {close.shape[1]} tickers × {close.shape[0]} trading days
  ({close.index.min():%Y-%m-%d} → {close.index.max():%Y-%m-%d}); benchmark = {panel.BENCHMARK}.
- Congress events: {len(cong)} rows, txn span {span}.
- Gov-contract events: {len(gov)} · lobbying events: {len(lob)}.
- Deepening — Stock Watcher: {sw.attrs.get('status','?')} ({sw_note or 'n/a'}).
- Rebalance dates evaluated (weekly {freq}): {len(rebal)}.

> **Power caveat:** depth is the binding constraint. With ~1y of on-hand congress
> history these statistics are indicative, not conclusive — treat |t|>2 as a
> screen, not proof, and re-run when Stock Watcher / a wider Quiver pull deepens it.

## Information coefficient (Spearman score vs forward return)
{_ic_table('Congress (live-dominant signal)', cong_ic)}
{_ic_table('Gov (contracts + lobbying)', gov_ic) if gov_ic else ''}

## Congress event study (sign-adjusted abnormal return after disclosure, vs SPY)
{_event_table(es)}

## Verdicts
- **Congress:** {verdict(cong_ic)}
- **Gov:** {verdict(gov_ic) if gov_ic else 'n/a (no gov/lobbying overlap)'}
- **Congress event study:** {'**GO**' if es_good else 'inconclusive'}

## → Iteration 2 hypotheses
- Use the best-IC horizon above as the holding period for the M5 fixed-horizon method.
- If congress IC concentrates at a horizon, set `scoring.lookback_days.congress` near it.
- If gov adds no independent IC, the live `gov: 0.5` weight is unjustified → test 0.
- Carry the event-study size/lag splits into M4 (disclosure-aware) weighting.
"""
    path = OUT_DIR / "iter1_signal_edge.md"
    path.write_text(md)
    log.info("wrote %s", path)
    return str(path)


def main():
    ap = argparse.ArgumentParser(description="T2 decision-methods research harness")
    ap.add_argument("--iter", type=int, choices=[1, 2, 3])
    ap.add_argument("--study", choices=["sells", "insiders", "insiders_b"])
    ap.add_argument("--db", default=str(panel.DEFAULT_DB))
    ap.add_argument("--freq", default="W-FRI", help="rebalance frequency (pandas offset)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.study == "sells":
        from src.research import sell_study
        print(sell_study.run_study(args.db))
    elif args.study == "insiders":
        from src.research import insider_study
        print(insider_study.run_study(args.db))
    elif args.study == "insiders_b":
        from src.research import insider_study_b
        print(insider_study_b.run_study(args.db))
    elif args.iter == 1:
        print(iter1(args.db, args.freq))
    elif args.iter == 2:
        from src.research import backtest
        print(backtest.run_iter2(args.db, args.freq))
    elif args.iter == 3:
        from src.research import backtest
        print(backtest.run_iter3(args.db, args.freq))
    else:
        ap.error("pass --iter 1|2|3 or --study sells|insiders|insiders_b")


if __name__ == "__main__":
    main()
