# Iteration 3 — Walk-Forward Validation & Ship Decision (2026-06-19 01:01)

Split: train 2025-08-08→2026-01-09 (23 pts) /
holdout 2026-01-09→2026-06-12 (23 pts).
Benchmark total return (full): +17.0%.

## Walk-forward (in- vs out-of-sample)
| method | train Sharpe | holdout Sharpe | train ret | holdout ret |
|---|--:|--:|--:|--:|
| M0 baseline (live logic) | 2.35 | -1.77 | +11.4% | -10.5% |
| M1 rank top-k | 2.86 | -1.72 | +13.8% | -10.2% |
| M2 IC-weighted | 2.84 | 2.83 | +14.2% | +16.7% |
| M3 vol-targeted | 2.84 | -1.98 | +21.8% | -11.3% |
| Mc contrarian (fade composite) | 2.09 | 2.27 | +8.9% | +18.4% |

A large train→holdout Sharpe drop = overfit. With only ~45 weekly
periods the halves are tiny, so treat this as a smell test.

## Slippage sensitivity (full-window Sharpe)
| method | 5bps | 15bps | 30bps |
|---|--:|--:|--:|
| M0 baseline (live logic) | 0.15 | -0.02 | -0.28 |
| M1 rank top-k | 0.32 | 0.14 | -0.14 |
| M2 IC-weighted | 2.93 | 2.74 | 2.46 |
| M3 vol-targeted | 0.70 | 0.56 | 0.35 |
| Mc contrarian (fade composite) | 2.14 | 2.00 | 1.78 |

## Ship decision
**Do NOT ship yet — investigate.** Mc contrarian (fade composite) survived out-of-sample (holdout Sharpe 2.27 vs M0 -1.77), and notably the surviving methods all *fade* the composite — consistent with Iteration-1's negative congress IC. But this is ~23 holdout periods over a single regime, after screening 5 methods (multiple testing); that is a HYPOTHESIS, not a validated edge. Flipping live trading to a contrarian congress strategy on this evidence would be reckless.

**Actionable & safe now:** the current live decision logic (M0) shows no positive edge — it lost and trailed SPY both in- and out-of-sample. Do NOT let congress-driven BUYS run in the live test. Recommended interim config: drop `scoring.weights.congress` toward 0 (or raise `strategy.buy_threshold` so the unproven signal rarely fires), so the attended live test validates ORDER PLUMBING — not this signal. Re-run all three iterations once Stock Watcher / multi-year Quiver / Tiingo deepen the history before trusting ANY direction (follow or fade).

## Statistical-power statement
This study ran on ~1 year of on-hand congress history (45 weekly
rebalances, single market regime). That is enough to *screen* and to *reject*
(Iteration 1 found congress IC ≈ 0 / mildly negative), but NOT enough to certify
a positive strategy. Deepening the signal history (House/Senate Stock Watcher
2020+, a wider Quiver pull, Tiingo adjusted prices) is the prerequisite for a
confident, tunable live decision config — re-run all three iterations once that
data lands.
