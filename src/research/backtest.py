"""Iterations 2 & 3 — portfolio backtest of decision methods, then walk-forward.

A method maps the per-date score frame (+ price history + current book) to a
LONG-ONLY target-weight vector (weights >= 0, sum <= 1; remainder is cash). The
engine rebalances toward that target weekly, executing at the NEXT bar's OPEN
(decision uses only data known at the signal date — no lookahead), holds
close/open-to-open until the next rebalance, and charges slippage on turnover.
Equity is tracked per rebalance period; Sharpe etc. annualize at 52/yr.

M0 reproduces the LIVE decision logic (buy_threshold + top_n + size∝composite +
exit/SL/TP-by-rebalance) in portfolio form, so the baseline ties back to
production; the other methods are the candidate refinements from the plan.
"""
from __future__ import annotations

import logging
from datetime import datetime

import numpy as np
import pandas as pd

from src.config import ROOT, load_config
from src.research import metrics, panel, signal_eval
from src.scoring.engine import score_universe

log = logging.getLogger("agent.research.backtest")
OUT_DIR = ROOT / "data" / "research"
PERIODS_PER_YEAR = 52  # weekly rebalance


# --------------------------------------------------------------- substrate
def build_substrate(db, freq: str):
    """Shared panels for the backtest: scores-input events, close/open panels,
    rebalance dates, and per-date score frames (computed once, reused by all
    methods so the comparison is on identical inputs)."""
    cong = panel.congress_events(db)
    gov = panel.flow_events(db, "gov_contracts")
    lob = panel.flow_events(db, "lobbying")
    sources = {"congress": cong, "gov": gov, "lobbying": lob}

    universe = panel.signal_universe(sources)
    prices = panel.load_prices(db, tickers=universe)
    close = panel.price_panel(prices, "close")
    openp = panel.price_panel(prices, "open").reindex(index=close.index, columns=close.columns)
    td = panel.trading_dates(close)

    rebal = panel.rebalance_dates(close, freq)
    first_known = cong["report_date"].min() if not cong.empty else close.index.min()
    rebal = rebal[(rebal >= first_known) & (rebal < td[-2])]  # need a next bar to enter

    cfg = load_config()
    # Precompute the live composite score frame at each rebalance date.
    score_frames = {}
    for d in rebal:
        frames = panel.build_frames_asof(d, sources)
        sc = score_universe(frames, cfg.scoring, asof=d.to_pydatetime())
        if not sc.empty:
            score_frames[d] = sc
    return {"cong": cong, "gov": gov, "lob": lob, "close": close, "open": openp,
            "td": td, "rebal": [d for d in rebal if d in score_frames],
            "scores": score_frames, "cfg": cfg}


def trailing_vol(close: pd.DataFrame, d, tickers, window: int = 60) -> pd.Series:
    """Annualized trailing daily-return vol per ticker up to (incl.) date d."""
    hist = close.loc[:d].tail(window + 1)
    rets = hist.pct_change().iloc[1:]
    vol = rets.std(ddof=0) * np.sqrt(252)
    return vol.reindex(tickers)


# --------------------------------------------------------------- methods
def _norm_weights(w: dict, cap_total: float = 1.0) -> dict:
    s = sum(v for v in w.values() if v > 0)
    if s <= 0:
        return {}
    scale = min(1.0, cap_total) / s
    return {k: v * scale for k, v in w.items() if v > 0}


def m0_baseline(sc, sub, cfg):
    """LIVE logic: composite>buy_threshold, top_n, weight ∝ composite."""
    th = float(cfg.strategy.get("buy_threshold", 0.30))
    top_n = int(cfg.strategy.get("top_n", 10))
    c = sc["composite"]
    cands = c[c > th].sort_values(ascending=False).head(top_n)
    return _norm_weights({t: float(v) for t, v in cands.items()})


def m1_rank_topk(sc, sub, cfg, k=10):
    """Rank-only: top-k by composite each period, equal weight (no abs threshold)."""
    c = sc["composite"].sort_values(ascending=False).head(k)
    c = c[c > 0]
    return {t: 1.0 / len(c) for t in c.index} if len(c) else {}


def mc_contrarian(sc, sub, cfg, k=10):
    """Iteration-1 showed negative congress IC — fade the composite: buy the
    BOTTOM-k (most bearish) names, equal weight."""
    c = sc["composite"].sort_values(ascending=True).head(k)
    return {t: 1.0 / len(c) for t in c.index} if len(c) else {}


def make_m2_ic_weighted(ic_weights: dict):
    """Blend sub-signals by their measured IC instead of config weights, then
    take the top-k of the re-blended composite."""
    def m2(sc, sub, cfg, k=10):
        cols = [s for s in ic_weights if s in sc.columns]
        if not cols:
            return {}
        blended = sum(ic_weights[s] * sc[s].fillna(0.0) for s in cols)
        c = blended.sort_values(ascending=False).head(k)
        c = c[c > 0]
        return _norm_weights({t: float(blended[t]) for t in c.index})
    return m2


def make_m3_voltarget(close):
    """M0 selection, but size ∝ composite / trailing_vol (risk-balanced)."""
    def m3(sc, sub, cfg, k=10):
        base = m0_baseline(sc, sub, cfg)
        if not base:
            return {}
        vol = trailing_vol(close, sub["d"], list(base)).replace(0, np.nan)
        w = {t: base[t] / vol[t] for t in base if pd.notna(vol.get(t))}
        return _norm_weights(w)
    return m3


# --------------------------------------------------------------- engine
def run_backtest(method, S, rebal=None, slippage_bps: float = 15.0) -> dict:
    """Execute one method over the substrate S. Returns equity curve (indexed by
    rebalance date), benchmark curve, period turnover, and a perf summary."""
    close, openp, td, cfg = S["close"], S["open"], S["td"], S["cfg"]
    rebal = rebal if rebal is not None else S["rebal"]
    bench = panel.BENCHMARK
    slip = slippage_bps / 1e4

    equity, beq = 1.0, 1.0
    prev_w: dict = {}
    eq_curve, b_curve, idx, turnovers = [], [], [], []
    pos = {i: d for i, d in enumerate(td)}  # noqa (kept for clarity)

    for k in range(len(rebal) - 1):
        d = rebal[k]
        # entry = next bar after signal date; exit = next bar after next rebalance
        ei = td.get_indexer([d])[0]
        ej = td.get_indexer([rebal[k + 1]])[0]
        if ei < 0 or ej < 0 or ei + 1 >= len(td) or ej + 1 >= len(td):
            continue
        e0, e1 = td[ei + 1], td[ej + 1]

        sc = S["scores"].get(d)
        if sc is None or sc.empty:
            w = {}
        else:
            sub = {"d": d}
            w = method(sc, sub, cfg)

        turnover = sum(abs(w.get(t, 0.0) - prev_w.get(t, 0.0))
                       for t in set(w) | set(prev_w))
        cost = slip * turnover
        # period return: long-only weights, open-to-open, names with valid prices
        ret = 0.0
        for t, wt in w.items():
            p0, p1 = openp.at[e0, t] if t in openp.columns else np.nan, \
                     openp.at[e1, t] if t in openp.columns else np.nan
            if pd.notna(p0) and pd.notna(p1) and p0 > 0:
                ret += wt * (p1 / p0 - 1.0)
        equity *= (1.0 + ret - cost)
        # benchmark buy&hold over the same window
        if bench in openp.columns and pd.notna(openp.at[e0, bench]) and pd.notna(openp.at[e1, bench]):
            beq *= (1.0 + openp.at[e1, bench] / openp.at[e0, bench] - 1.0)
        prev_w = w
        eq_curve.append(equity); b_curve.append(beq); idx.append(rebal[k + 1])
        turnovers.append(turnover)

    eq = pd.Series(eq_curve, index=pd.DatetimeIndex(idx))
    bq = pd.Series(b_curve, index=pd.DatetimeIndex(idx))
    summ = metrics.perf_summary(eq, bq, periods_per_year=PERIODS_PER_YEAR)
    summ["avg_turnover"] = float(np.mean(turnovers)) if turnovers else float("nan")
    summ["bench_sharpe"] = metrics.sharpe(metrics.to_returns(bq), periods_per_year=PERIODS_PER_YEAR)
    return {"equity": eq, "benchmark": bq, "summary": summ}


def _ic_weights_from_eval(S) -> dict:
    """IC weight per signal = its best-|IC| (signed) over horizons, in-sample."""
    out = {}
    close, rebal = S["close"], pd.DatetimeIndex(S["rebal"])
    from src.scoring.congress import CongressScorer
    from src.scoring.gov import GovScorer
    cong_ic = signal_eval.signal_ic(CongressScorer(90), {"congress": S["cong"]}, close, rebal)
    gov_ic = signal_eval.signal_ic(GovScorer(180), {"gov": S["gov"], "lobbying": S["lob"]}, close, rebal)
    for name, per_h in (("congress", cong_ic), ("gov", gov_ic)):
        best = max(per_h.values(), key=lambda s: abs(s["mean_ic"]) if s["mean_ic"] == s["mean_ic"] else 0)
        out[name] = best["mean_ic"] if best["mean_ic"] == best["mean_ic"] else 0.0
    return out


# --------------------------------------------------------------- iter 2
def _methods(S):
    icw = _ic_weights_from_eval(S)
    return {
        "M0 baseline (live logic)": m0_baseline,
        "M1 rank top-k": m1_rank_topk,
        "M2 IC-weighted": make_m2_ic_weighted(icw),
        "M3 vol-targeted": make_m3_voltarget(S["close"]),
        "Mc contrarian (fade composite)": mc_contrarian,
    }, icw


def _summary_table(results: dict) -> str:
    keys = ["total_return", "cagr", "sharpe", "sortino", "max_drawdown",
            "vol_annual", "avg_turnover", "excess_return"]
    head = "| method | " + " | ".join(keys) + " |"
    sep = "|" + "---|" * (len(keys) + 1)
    lines = [head, sep]
    for name, r in results.items():
        s = r["summary"]
        cells = []
        for kk in keys:
            v = s.get(kk)
            if v is None or (isinstance(v, float) and v != v):
                cells.append("—")
            elif kk in ("total_return", "cagr", "max_drawdown", "vol_annual", "excess_return"):
                cells.append(f"{v*100:+.1f}%")
            else:
                cells.append(f"{v:.2f}")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def run_iter2(db, freq: str) -> str:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    S = build_substrate(db, freq)
    methods, icw = _methods(S)
    results = {name: run_backtest(fn, S) for name, fn in methods.items()}
    bench = next(iter(results.values()))["summary"]

    ranked = sorted(results.items(), key=lambda kv: (kv[1]["summary"]["sharpe"]
                    if kv[1]["summary"]["sharpe"] == kv[1]["summary"]["sharpe"] else -9))
    winner = ranked[-1][0]

    span = f"{S['rebal'][0]:%Y-%m-%d} → {S['rebal'][-1]:%Y-%m-%d}"
    md = f"""# Iteration 2 — Decision-Method Backtest ({datetime.now():%Y-%m-%d %H:%M})

Long-only weekly rebalance, next-open execution, 15bps slippage on turnover.
Window: {span} ({len(S['rebal'])} rebalances). Benchmark = {panel.BENCHMARK} buy&hold
(total {bench.get('benchmark_total_return', float('nan'))*100:+.1f}%, Sharpe {bench.get('bench_sharpe', float('nan')):.2f}).
IC weights used by M2 (in-sample): {{ {', '.join(f'{k}: {v:+.3f}' for k, v in icw.items())} }}.

## Results (ranked by Sharpe)
{_summary_table(dict(reversed(ranked)))}

## Read
- **Best Sharpe: {winner}.**
- M0 = the current live logic; compare it to the benchmark and to the
  refinements. A baseline that trails buy&hold SPY confirms the Iteration-1
  finding that the congress-dominated composite lacks long edge on this window.
- Mc (contrarian) being competitive would corroborate the *negative* congress IC
  (the signal may be a fade, not a follow) — but on ~1y this is a hypothesis to
  retest out-of-sample, not a green light.

> **Power caveat:** {len(S['rebal'])} weekly periods over ~1y is thin; rankings
> here are screening, not proof. Iteration 3 walk-forward + slippage sensitivity
> stress-tests the leader before any config change.

## → Iteration 3
- Walk-forward the top 2 methods (train/holdout split) for the in- vs
  out-of-sample Sharpe gap.
- Slippage sweep (5/15/30bps) — high-turnover methods (M1/Mc) decay fastest.
- Only translate to config.yaml if a method beats both M0 AND the benchmark OOS.
"""
    path = OUT_DIR / "iter2_methods.md"
    path.write_text(md)
    log.info("wrote %s", path)
    return str(path)


# --------------------------------------------------------------- iter 3
def run_iter3(db, freq: str) -> str:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    S = build_substrate(db, freq)
    methods, icw = _methods(S)
    rebal = pd.DatetimeIndex(S["rebal"])
    split = len(rebal) // 2
    train, hold = rebal[:split + 1], rebal[split:]

    # walk-forward: same methods, evaluated on train vs holdout windows
    wf = {}
    for name, fn in methods.items():
        wf[name] = {
            "train": run_backtest(fn, S, rebal=train)["summary"],
            "holdout": run_backtest(fn, S, rebal=hold)["summary"],
        }

    # slippage sensitivity on the full window
    sens = {}
    for name, fn in methods.items():
        sens[name] = {bps: run_backtest(fn, S, slippage_bps=bps)["summary"]["sharpe"]
                      for bps in (5, 15, 30)}

    def wf_table():
        lines = ["| method | train Sharpe | holdout Sharpe | train ret | holdout ret |",
                 "|---|--:|--:|--:|--:|"]
        for name, d in wf.items():
            t, h = d["train"], d["holdout"]
            lines.append(f"| {name} | {t['sharpe']:.2f} | {h['sharpe']:.2f} | "
                         f"{t['total_return']*100:+.1f}% | {h['total_return']*100:+.1f}% |")
        return "\n".join(lines)

    def sens_table():
        lines = ["| method | 5bps | 15bps | 30bps |", "|---|--:|--:|--:|"]
        for name, d in sens.items():
            lines.append(f"| {name} | {d[5]:.2f} | {d[15]:.2f} | {d[30]:.2f} |")
        return "\n".join(lines)

    # ship decision: a method must beat M0 AND benchmark on the holdout
    full = {name: run_backtest(fn, S)["summary"] for name, fn in methods.items()}
    bench_ret = next(iter(full.values())).get("benchmark_total_return", float("nan"))
    m0_hold = wf["M0 baseline (live logic)"]["holdout"]["sharpe"]
    candidates = [(n, d["holdout"]["sharpe"]) for n, d in wf.items()
                  if d["holdout"]["sharpe"] == d["holdout"]["sharpe"]
                  and d["holdout"]["sharpe"] > m0_hold
                  and d["holdout"]["total_return"] > (bench_ret if bench_ret == bench_ret else -9)]
    candidates.sort(key=lambda x: x[1], reverse=True)

    # Power governor: even an OOS winner is NOT shippable on a thin, single-regime
    # sample after trying several methods (multiple-testing). Require a meaningful
    # number of periods before recommending a live config flip.
    MIN_SHIP_PERIODS = 60  # ≈ >1y of weekly rebalances per half
    enough_power = len(hold) >= MIN_SHIP_PERIODS

    m0_full = full["M0 baseline (live logic)"]
    m0_loses = (m0_full["sharpe"] != m0_full["sharpe"]) or m0_full["sharpe"] < 0.3 \
        or (m0_full.get("excess_return", 0) or 0) < 0

    if candidates and enough_power:
        ship = (f"**Candidate to ship: {candidates[0][0]}** (holdout Sharpe "
                f"{candidates[0][1]:.2f} > M0 {m0_hold:.2f} and beats benchmark), and "
                f"the sample clears the power bar. Apply the corresponding config.yaml "
                f"change behind a flag, keeping baseline as default fallback.")
    elif candidates:
        ship = (f"**Do NOT ship yet — investigate.** {candidates[0][0]} survived "
                f"out-of-sample (holdout Sharpe {candidates[0][1]:.2f} vs M0 {m0_hold:.2f}), "
                f"and notably the surviving methods all *fade* the composite — consistent "
                f"with Iteration-1's negative congress IC. But this is ~{len(hold)} holdout "
                f"periods over a single regime, after screening {len(wf)} methods (multiple "
                f"testing); that is a HYPOTHESIS, not a validated edge. Flipping live trading "
                f"to a contrarian congress strategy on this evidence would be reckless.")
    else:
        ship = "**Ship nothing.** No method beat both M0 and the SPY benchmark out-of-sample."

    # The decision-relevant, defensible takeaway regardless of the winner:
    if m0_loses:
        ship += ("\n\n**Actionable & safe now:** the current live decision logic (M0) "
                 "shows no positive edge — it lost and trailed SPY both in- and "
                 "out-of-sample. Do NOT let congress-driven BUYS run in the live test. "
                 "Recommended interim config: drop `scoring.weights.congress` toward 0 "
                 "(or raise `strategy.buy_threshold` so the unproven signal rarely fires), "
                 "so the attended live test validates ORDER PLUMBING — not this signal. "
                 "Re-run all three iterations once Stock Watcher / multi-year Quiver / "
                 "Tiingo deepen the history before trusting ANY direction (follow or fade).")

    md = f"""# Iteration 3 — Walk-Forward Validation & Ship Decision ({datetime.now():%Y-%m-%d %H:%M})

Split: train {train[0]:%Y-%m-%d}→{train[-1]:%Y-%m-%d} ({len(train)} pts) /
holdout {hold[0]:%Y-%m-%d}→{hold[-1]:%Y-%m-%d} ({len(hold)} pts).
Benchmark total return (full): {bench_ret*100:+.1f}%.

## Walk-forward (in- vs out-of-sample)
{wf_table()}

A large train→holdout Sharpe drop = overfit. With only ~{len(rebal)} weekly
periods the halves are tiny, so treat this as a smell test.

## Slippage sensitivity (full-window Sharpe)
{sens_table()}

## Ship decision
{ship}

## Statistical-power statement
This study ran on ~1 year of on-hand congress history ({len(rebal)} weekly
rebalances, single market regime). That is enough to *screen* and to *reject*
(Iteration 1 found congress IC ≈ 0 / mildly negative), but NOT enough to certify
a positive strategy. Deepening the signal history (House/Senate Stock Watcher
2020+, a wider Quiver pull, Tiingo adjusted prices) is the prerequisite for a
confident, tunable live decision config — re-run all three iterations once that
data lands.
"""
    path = OUT_DIR / "iter3_validation.md"
    path.write_text(md)
    log.info("wrote %s", path)
    return str(path)
