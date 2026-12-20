# Iteration 2 — Decision-Method Backtest (2026-06-19 00:59)

Long-only weekly rebalance, next-open execution, 15bps slippage on turnover.
Window: 2025-08-08 → 2026-06-12 (45 rebalances). Benchmark = SPY buy&hold
(total +17.0%, Sharpe 1.79).
IC weights used by M2 (in-sample): { congress: -0.067, gov: +0.006 }.

## Results (ranked by Sharpe)
| method | total_return | cagr | sharpe | sortino | max_drawdown | vol_annual | avg_turnover | excess_return |
|---|---|---|---|---|---|---|---|---|
| M2 IC-weighted | +32.4% | +39.3% | 2.74 | 4.74 | -3.7% | +12.7% | 0.43 | +15.4% |
| Mc contrarian (fade composite) | +27.5% | +33.2% | 2.00 | 4.64 | -4.4% | +15.3% | 0.42 | +10.5% |
| M3 vol-targeted | +6.9% | +8.2% | 0.56 | 1.18 | -18.9% | +16.8% | 0.46 | -10.1% |
| M1 rank top-k | +0.8% | +0.9% | 0.14 | 0.25 | -17.1% | +13.6% | 0.49 | -16.2% |
| M0 baseline (live logic) | -1.0% | -1.2% | -0.02 | -0.04 | -17.0% | +13.6% | 0.47 | -17.9% |

## Read
- **Best Sharpe: M2 IC-weighted.**
- M0 = the current live logic; compare it to the benchmark and to the
  refinements. A baseline that trails buy&hold SPY confirms the Iteration-1
  finding that the congress-dominated composite lacks long edge on this window.
- Mc (contrarian) being competitive would corroborate the *negative* congress IC
  (the signal may be a fade, not a follow) — but on ~1y this is a hypothesis to
  retest out-of-sample, not a green light.

> **Power caveat:** 45 weekly periods over ~1y is thin; rankings
> here are screening, not proof. Iteration 3 walk-forward + slippage sensitivity
> stress-tests the leader before any config change.

## → Iteration 3
- Walk-forward the top 2 methods (train/holdout split) for the in- vs
  out-of-sample Sharpe gap.
- Slippage sweep (5/15/30bps) — high-turnover methods (M1/Mc) decay fastest.
- Only translate to config.yaml if a method beats both M0 AND the benchmark OOS.
