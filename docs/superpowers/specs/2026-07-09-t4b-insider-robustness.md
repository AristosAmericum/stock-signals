# T4b — Insider Study Robustness Re-test — Design (pre-registered)

**Date:** 2026-07-09
**Status:** Pre-registered BEFORE any T4b computation was run. Criteria below
are frozen; do not tune after seeing results.
**Parent:** `2026-07-09-strategy-catalog-and-insider-study-design.md` (T4).
T4's verdict was "PASS under pre-registered criteria, pending
survivorship-robust re-test" with three named inflation channels deferred to
T4b (report `data/research/insider_study.md`, "Read this first" block).

## 1. Scope

Re-test T4's passing slices with each deferred inflation channel addressed by
a pre-registered remedy. Research only — no scorer, no execution, no UI.
Same KB event source (`insider_trades`), same price panel machinery
(`panel.load_prices` incl. corrupt-bar filter), same slice definitions.

| T4 channel | T4b remedy |
|---|---|
| Same-day entry untradeable for after-close filings | Entry = first trading day **strictly after** `filing_date` (T+1) |
| Naive t overstated (overlapping windows, cross-sectional correlation) | Verdict statistic = **calendar-time portfolio** daily excess return with **Newey–West (Bartlett, lag 5)** t — the Fama (1998) / Mitchell–Stafford (2001) remedy; overlap and cross-correlation are absorbed by construction |
| Survivor-only price panel | **Break-even imputation bound** x\* (below) + slice masks computed on the full pre-coverage buy universe |

Channels explicitly NOT addressed (carry over, restated in the report):
dividends unadjusted (SPY leg understated ~1.3%/yr), panel starts 2021-06,
no delisted price backfill (the bound quantifies exposure instead).

## 2. Design decisions

- **Slices:** I0–I4 (same builders, `insider_slices.py`). I5 excluded — it was
  SKIPPED in T4 (no offline mktcap) and would add a network dependency.
- **Slice masks on the full buy universe.** T4 computed masks after the price
  coverage filter, so cluster/routine detection ignored uncovered co-events.
  T4b computes masks once on all covered+uncovered buys, then splits: covered
  events → verdict stats; uncovered events → the survivorship bound only.
- **Judged horizons: {20, 60} trading days.** T4's 125/250d rows were flagged
  artifact-prone (and failed anyway); 5d is reported context, never judged.
  Event-level tables still report all five horizons.
- **Calendar-time portfolio.** For horizon h: on each trading day `pos`, hold
  equal-weight every collapsed event with `entry < pos <= entry + h` (row
  offsets, same active-set rule as `basket_sim`, no cost leg). Two daily
  series: SPY leg = mean(r_i) − r_SPY; sector leg = mean(r_i − r_bench2(i)).
  t = mean/SE with Newey–West lag 5. Days with zero active events are dropped
  (not zero-filled).
- **Survivorship break-even bound.** At horizon h with covered collapsed mean
  m_c over n_c events and n_u uncovered collapsed events (entry within the
  panel and ≥ h rows before panel end): x\* = −m_c·n_c/n_u is the mean
  abnormal return uncovered events would need for the pooled mean to hit 0.
  **Robust iff x\* ≤ −30%** (Shumway 1997 delisting-severity magnitude): even
  if every uncovered event were a performance-delisting, the mean survives.
  n_u = 0 → trivially robust.

## 3. Pre-registered pass criteria (per slice; ALL must hold)

1. **C1 (calendar-time):** at some h ∈ {20, 60}: SPY-leg daily mean > 0 with
   NW t ≥ 2, AND sector-leg daily mean > 0 with NW t ≥ 1. First qualifying h
   (20 before 60) = `best_h` for C3–C5.
2. **C2 (power):** collapsed covered n at 20d ≥ MIN_N — I0/I3: 200,
   I1/I2/I4: 75 (unchanged from T4).
3. **C3 (era stability):** event-level collapsed mean > 0 in both eras
   (boundary 2024-01-01, per-era n ≥ 20) at best_h (unchanged from T4).
4. **C4 (tradeable):** `basket_sim` with T+1 entries, 15 bps per side, at
   best_h beats SPY (excess > 0).
5. **C5 (survivorship):** break-even x\* ≤ −30% at best_h.

Verdict wording: a slice that passes C1–C4 but fails C5 is **"NOT
survivorship-robust — needs delisted price backfill"**, not a partial pass.
Multiple-testing note carries over: 5 slices × 2 judged horizons = 10 judged
looks; a lone marginal pass is a re-test candidate, not a ship candidate.

## 4. Module layout

```
src/research/study_common.py     + newey_west_t(x, lags), calendar_time_stats(ev, close, h, bench)
src/research/insider_study_b.py  T4b runner: T+1 entry, full-universe masks,
                                 calendar-time verdicts, break-even bound, report
src/research/run.py              add --study insiders_b
data/research/insider_study_b.{json,md}
tests/test_insider_study_b.py    network-free unit tests
```

Reuses from `insider_study.py`: `load_insider_events`, `load_sectors`,
`attach_bench2`, `SECTOR_ETF(S)`; from `study_common`: collapse, event
abnormal, basket sim, era split.

## 5. Testing (network-free)

- `newey_west_t`: ≈ naive t on iid data; strictly smaller on positively
  autocorrelated data; NaN-safe on n ≤ 1.
- `calendar_time_stats`: hand-computed daily excess on a tiny panel (one
  event, flat SPY); zero-active days dropped; sector leg uses bench2.
- T+1 entry: filing on trading day D → entry = next trading day (Friday →
  Monday across a weekend).
- Break-even bound: hand-computed x\*; n_u = 0 → robust; horizon-end
  truncation excludes uncovered events with < h rows remaining.
- Judge wiring: synthetic stats → expected pass/fail per criterion,
  including the C5-only-failure wording.

## 6. Out of scope

- Delisted price backfill / Tiingo dividend adjustment (separate data work).
- Any scorer/config/weight change (only after PASS + forward eval).
- Sell-side insider events.
