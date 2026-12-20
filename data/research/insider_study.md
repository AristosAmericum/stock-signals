# T4 Insider Study (2026-07-09 16:33)

Buys in KB (raw): 169061 · covered buys (analysis set, post price-coverage filter): 122885 (72.7% coverage) · sells in KB (raw, reported not judged): 500742

## Read this first — known inflation channels (pre-registered criteria unchanged)

The pass/fail criteria below (`PASS_T`, `JUDGED_HORIZONS`, `MIN_N`, `ERA_SPLIT`,
`MIN_ERA_N`, `COST_BPS`, `SECTOR_T`) are pre-registered and unchanged. The
known channels below can each inflate the reported abnormal returns by an
unquantified amount, so every verdict is **"PASS under pre-registered
criteria, pending survivorship-robust re-test"** rather than a standalone
claim of edge:

- **Survivorship.** The price panel is survivor-only — every ticker's history
  in `security_prices` ends at present, so delisted/acquired names are
  under-represented. Buy-event price coverage rises from 59.4% (2021) to
  91.2% (2026); the uncovered ~27% skews toward delistings, which mechanically
  inflates mean abnormal returns by an unquantified positive amount.
- **t-stat independence.** Ticker-week collapse removes same-week duplicate
  filings only. Overlapping 20d/60d/125d/250d windows and cross-sectional
  correlation across concurrent events are NOT accounted for, so the naive
  t-statistics reported here are overstated relative to a clustered-SE
  estimate. A clustered-SE re-test is deferred to a follow-up study (T4b).
- **Entry timing.** Entry is the first trading day on/after `filing_date`.
  Form 4s filed after market close make that same-day close untradeable in
  practice; a next-day-entry re-test is deferred to T4b (pre-registered
  separately).
- **Prices.** Splits are adjusted; dividends are NOT (the SPY benchmark leg
  is understated by roughly 1.3%/yr, a small positive tilt toward passing).
  This run's corrupt-bar filter nullifies zero closes and >50x day-over-day
  jumps on sub-$1 closes (see `panel.load_prices`), but does not adjust for
  dividends.
- **125d/250d rows** should be read with extra suspicion — the long windows
  give more room for residual data artifacts (delistings, corporate actions,
  stale/corrupt bars) to accumulate before being caught.

Multiple-testing note: 6 slices x 3 judged horizons (5 horizons reported per slice) ~= 18 judged looks across the study — a lone marginal pass (t barely 2) is a re-test candidate, NOT a ship candidate (spec §7.5).

## I0 — **PASS**
raw n=122885 · collapsed n=28087

| horizon | collapsed mean | t | vs sector t | basket excess |
|--:|--:|--:|--:|--:|
| 5d | +1.61% | +18.56 | +19.17 | — |
| 20d | +1.53% | +10.88 | +12.05 | +144.2% |
| 60d | +0.98% | +4.36 | +6.49 | +50.8% |
| 125d | +12.32% | +0.94 | +1.01 | -1.6% |
| 250d | +12.30% | +0.78 | +0.94 | — |

## I1 — **PASS**
raw n=88703 · collapsed n=12899

| horizon | collapsed mean | t | vs sector t | basket excess |
|--:|--:|--:|--:|--:|
| 5d | +1.53% | +17.08 | +17.84 | — |
| 20d | +1.45% | +7.97 | +9.13 | +151.0% |
| 60d | +0.76% | +2.30 | +4.03 | +30.5% |
| 125d | -1.25% | -2.45 | -0.38 | -18.0% |
| 250d | -5.31% | -5.86 | -2.83 | — |

## I2 — **PASS**
raw n=32935 · collapsed n=11992

| horizon | collapsed mean | t | vs sector t | basket excess |
|--:|--:|--:|--:|--:|
| 5d | +1.92% | +18.02 | +18.56 | — |
| 20d | +2.07% | +9.67 | +10.49 | +190.2% |
| 60d | +1.16% | +3.19 | +4.75 | +130.1% |
| 125d | -1.40% | -2.73 | -0.56 | +61.7% |
| 250d | -6.25% | -6.27 | -3.28 | — |

## I3 — **PASS**
raw n=56031 · collapsed n=14468

| horizon | collapsed mean | t | vs sector t | basket excess |
|--:|--:|--:|--:|--:|
| 5d | +2.04% | +21.70 | +22.17 | — |
| 20d | +1.74% | +10.66 | +11.49 | +111.7% |
| 60d | +1.19% | +4.07 | +5.68 | -8.7% |
| 125d | +24.65% | +0.96 | +0.99 | -34.0% |
| 250d | +28.24% | +0.90 | +0.98 | — |

## I4 — **PASS**
raw n=117344 · collapsed n=27629

| horizon | collapsed mean | t | vs sector t | basket excess |
|--:|--:|--:|--:|--:|
| 5d | +1.63% | +18.50 | +19.12 | — |
| 20d | +1.54% | +10.77 | +11.93 | +147.4% |
| 60d | +0.95% | +4.15 | +6.25 | +55.4% |
| 125d | +12.49% | +0.94 | +1.01 | -1.6% |
| 250d | +12.52% | +0.78 | +0.95 | — |

## I5 — **SKIPPED**
raw n=0 · collapsed n=0

| horizon | collapsed mean | t | vs sector t | basket excess |
|--:|--:|--:|--:|--:|
| 5d | — | — | — | — |
| 20d | — | — | — | — |
| 60d | — | — | — | — |
| 125d | — | — | — | — |
| 250d | — | — | — | — |
