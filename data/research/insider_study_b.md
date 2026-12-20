# T4b Insider Robustness Re-test (2026-07-09 18:18)

Buys in KB (raw): 169061 · price coverage: 72.7% · sells (reported, not judged): 500742

## Read this first — what T4b does and does not fix

Pre-registered re-test of T4 (spec `2026-07-09-t4b-insider-robustness.md`,
criteria frozen before the run). Remedies applied: **T+1 entry** (first
trading day strictly after filing), **calendar-time portfolio Newey–West t**
as the verdict statistic (overlap + cross-sectional correlation absorbed by
construction), **slice masks on the full pre-coverage buy universe**, and a
**survivorship break-even bound** x\* (the mean abnormal return uncovered
events would need to drag the pooled mean to zero; robust iff x\* <= -30%,
Shumway-severity delisting on every uncovered event).

Still NOT fixed (carried over from T4): dividends unadjusted (SPY leg
understated ~1.3%/yr — positive tilt toward passing), panel starts 2021-06
(few regimes), no delisted price backfill (the bound quantifies exposure,
it does not repair the panel). I5 excluded (SKIPPED in T4; network mktcap).

Multiple-testing note: 5 slices x 2 judged horizons = 10 judged looks; a
lone marginal pass is a re-test candidate, NOT a ship candidate.

## I0 — **FAIL**
raw n=169061 · covered n=122885 · uncovered n=46176 · collapsed n=28179

| h | cal-time mean/day | NW t | sector NW t | collapsed mean | naive t | basket excess | x* | uncovered n |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 20d | +0.000% | +0.01 | +0.39 | +0.14% | +1.07 | -61.1% | -0.4% | 10126 |
| 60d | +0.005% | +0.24 | +0.56 | -0.46% | -2.10 | -23.4% | +1.3% | 10126 |

criteria: c1_stat=False c2_n=True era_ok=False c4_basket=False c5_survivorship=False best_h=None

## I1 — **FAIL**
raw n=123322 · covered n=88703 · uncovered n=34619 · collapsed n=12939

| h | cal-time mean/day | NW t | sector NW t | collapsed mean | naive t | basket excess | x* | uncovered n |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 20d | -0.009% | -0.33 | +0.07 | -0.01% | -0.06 | -69.4% | +0.0% | 4962 |
| 60d | -0.007% | -0.28 | -0.04 | -0.68% | -2.11 | -40.6% | +1.8% | 4962 |

criteria: c1_stat=False c2_n=True era_ok=False c4_basket=False c5_survivorship=False best_h=None

## I2 — **FAIL**
raw n=43125 · covered n=32935 · uncovered n=10190 · collapsed n=12045

| h | cal-time mean/day | NW t | sector NW t | collapsed mean | naive t | basket excess | x* | uncovered n |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 20d | +0.008% | +0.30 | +0.65 | +0.44% | +2.26 | -38.2% | -1.2% | 4431 |
| 60d | +0.006% | +0.26 | +0.60 | -0.49% | -1.41 | +27.8% | +1.3% | 4431 |

criteria: c1_stat=False c2_n=True era_ok=False c4_basket=False c5_survivorship=False best_h=None

## I3 — **FAIL**
raw n=77138 · covered n=56031 · uncovered n=21107 · collapsed n=14495

| h | cal-time mean/day | NW t | sector NW t | collapsed mean | naive t | basket excess | x* | uncovered n |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 20d | -0.026% | -1.03 | -0.76 | -0.20% | -1.36 | -99.6% | +0.6% | 4667 |
| 60d | -0.011% | -0.47 | -0.26 | -0.84% | -3.07 | -79.9% | +2.6% | 4667 |

criteria: c1_stat=False c2_n=True era_ok=False c4_basket=False c5_survivorship=False best_h=None

## I4 — **FAIL**
raw n=161483 · covered n=116653 · uncovered n=44830 · collapsed n=27585

| h | cal-time mean/day | NW t | sector NW t | collapsed mean | naive t | basket excess | x* | uncovered n |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 20d | -0.001% | -0.03 | +0.33 | +0.13% | +0.98 | -67.6% | -0.4% | 9866 |
| 60d | +0.006% | +0.25 | +0.56 | -0.49% | -2.21 | -22.5% | +1.4% | 9866 |

criteria: c1_stat=False c2_n=True era_ok=False c4_basket=False c5_survivorship=False best_h=None
