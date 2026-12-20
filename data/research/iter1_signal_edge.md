# Iteration 1 — Signal Edge (2026-06-19 00:55)

## Data substrate
- Price panel: 539 tickers × 1255 trading days
  (2021-06-21 → 2026-06-18); benchmark = SPY.
- Congress events: 952 rows, txn span 2025-07-01 → 2026-06-16.
- Gov-contract events: 10936 · lobbying events: 92538.
- Deepening — Stock Watcher: unavailable (stock watcher unreachable (offline/blocked)).
- Rebalance dates evaluated (weekly W-FRI): 33.

> **Power caveat:** depth is the binding constraint. With ~1y of on-hand congress
> history these statistics are indicative, not conclusive — treat |t|>2 as a
> screen, not proof, and re-run when Stock Watcher / a wider Quiver pull deepens it.

## Information coefficient (Spearman score vs forward return)

**Congress (live-dominant signal)**

| horizon | n | mean IC | t-stat | hit rate | decile spread |
|--:|--:|--:|--:|--:|--:|
| 5d | 33 | -0.028 | -1.024 | +0.424 | -0.47% |
| 20d | 33 | -0.016 | -0.553 | +0.455 | -1.01% |
| 60d | 33 | -0.067 | -2.423 | +0.424 | -9.15% |

**Gov (contracts + lobbying)**

| horizon | n | mean IC | t-stat | hit rate | decile spread |
|--:|--:|--:|--:|--:|--:|
| 5d | 33 | +0.014 | +0.900 | +0.576 | -0.04% |
| 20d | 33 | +0.008 | +0.513 | +0.576 | -0.80% |
| 60d | 33 | +0.012 | +1.273 | +0.606 | -1.97% |

## Congress event study (sign-adjusted abnormal return after disclosure, vs SPY)

_Overall_ (n=773):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | +0.20% | +0.962 |
| +20d | +0.28% | +0.592 |
| +60d | -1.17% | -0.955 |

_By side: buy_ (n=366):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | +0.20% | +0.675 |
| +20d | +1.21% | +1.625 |
| +60d | +0.20% | +0.131 |

_By side: sell_ (n=407):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | +0.20% | +0.686 |
| +20d | -0.53% | -0.887 |
| +60d | -2.39% | -1.273 |

_By dollar size: <=15k_ (n=565):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | +0.21% | +0.835 |
| +20d | +0.55% | +0.988 |
| +60d | +0.51% | +0.330 |

_By dollar size: 15k-100k_ (n=179):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | +0.46% | +1.129 |
| +20d | +0.38% | +0.389 |
| +60d | -3.42% | -1.555 |

_By dollar size: 100k-250k_ (n=20):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | -0.76% | -0.751 |
| +20d | -6.19% | -2.252 |
| +60d | -3.77% | -1.822 |

_By dollar size: >250k_ (n=9):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | -3.26% | -1.088 |
| +20d | -1.41% | -0.839 |
| +60d | -6.27% | -0.863 |

_By disclosure lag: <=7d_ (n=81):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | -0.70% | -1.303 |
| +20d | -0.29% | -0.197 |
| +60d | -0.49% | -0.128 |

_By disclosure lag: 8-30d_ (n=569):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | +0.40% | +1.632 |
| +20d | +0.26% | +0.510 |
| +60d | -1.27% | -0.882 |

_By disclosure lag: 31-45d_ (n=111):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | -0.15% | -0.240 |
| +20d | +0.78% | +0.458 |
| +60d | -0.53% | -0.155 |

_By disclosure lag: >45d_ (n=12):

| horizon | mean abnormal (sign-adj) | t-stat |
|--:|--:|--:|
| +5d | +0.15% | +0.142 |
| +20d | +1.66% | +0.584 |
| +60d | -5.07% | -3.712 |

## Verdicts
- **Congress:** no-go (no robust edge at these horizons)
- **Gov:** no-go (no robust edge at these horizons)
- **Congress event study:** inconclusive

## → Iteration 2 hypotheses
- Use the best-IC horizon above as the holding period for the M5 fixed-horizon method.
- If congress IC concentrates at a horizon, set `scoring.lookback_days.congress` near it.
- If gov adds no independent IC, the live `gov: 0.5` weight is unjustified → test 0.
- Carry the event-study size/lag splits into M4 (disclosure-aware) weighting.
