# Congress Buy-Side Edge Study — Redesign (T3)

**Date:** 2026-07-09
**Status:** Proposed design, pre-implementation
**Supersedes:** the buy-side conclusion of the T2 study (`src/research/`,
reports in `data/research/iter{1,2,3}_*.md`) — which is hereby re-read as
"no edge *detectable on that sample*", not "no edge".

## 1. Why T2's "no edge" verdict over-claimed

Post-mortem of the T2 methodology against its own artifacts:

### 1a. Sample was ~7% of reality, one year, one regime (binding flaw)

KB `trades`: **952 trades, 59 members, 2025-07 → 2026-06**. Actual STOCK Act
disclosure flow is ~10–15k trades/yr from ~150 trading members. The Quiver
pull that feeds the KB captures a thin recent window; accumulation started
2025-07. 33 weekly rebalances cannot detect a realistic IC (0.02–0.05 needs
hundreds of periods). The T2 reports said this themselves ("depth is the
binding constraint… treat as screen, not proof"), but the verdict propagated
as "congress has no edge".

### 1b. It tested a different claim than the famous one

"Congress beat the S&P over 10 years" (Unusual Whales annuals, NANC ETF) is
**member portfolio return from transaction date, dollar-weighted, buy-and-hold,
concentrated in a few mega-cap-tech-heavy members**. T2 tested: pooled
composite score at weekly snapshots, entry at disclosure (median lag 8–30d),
horizons capped at **60 trading days**. That loses (a) the txn→disclosure
run-up, (b) any drift beyond 3 months — the literature places congress-buy
drift at 6–12 months — despite having 5 years of prices (2021-06→2026-06)
on hand.

### 1c. Signal construction diluted the one positive slice it found

- **Buys and sells pooled** in one signed composite. T2's own event study:
  buys **+1.21% @20d (t=1.63)** — positive, underpowered; sells
  *anti*-informative (sold names beat SPY +2.4% @60d, consistent with
  liquidity-driven selling). Sells dragged composite IC negative; the
  headline "congress IC −0.067" is substantially a sell artifact.
- **Dollar-magnitude weighting** (`value = sign × amount_mid`): whale trades
  dominate the score, and the ≥$100k buckets were the worst slice on that
  window (n=20 and n=9 — noise, but weighted hardest).
- **Member pooling**: all 59 members weighted alike; the famous edge is
  concentrated in top traders/committee members.
- **Recency decay from txn_date** (`CongressScorer(90)`): a trade enters the
  point-in-time frame only at report_date, by which time its recency weight
  is already ~⅓ decayed. Weekly-snapshot IC therefore measured a stale,
  decayed blend, not fresh events.
- **No clustering correction**: same-ticker same-week events inflate |t|
  (already identified and fixed in the sell-study design).

### 1d. What was NOT wrong

Point-in-time gating (report_date), next-open execution, slippage handling,
and the walk-forward mechanics are sound — reuse them. The `report_date
fillna(txn_date)` fallback is a mild leak *in favor of* the signal, so it
cannot explain a null.

## 2. Goal

Answer: **do congress BUY disclosures, properly sliced, predict
outperformance vs benchmark at any horizon up to 12 months — and does a
disclosure-following portfolio beat SPY after costs?** Pre-registered pass
criteria, per-slice verdicts, T2/sell-study house style.

Secondary: reconcile with the famous stat — measure how much of "congress
beats SPY" survives (a) the disclosure lag and (b) a beta-matched benchmark.

## 3. Data plan (prerequisite — the study is pointless without it)

Same deepening infra the approved sell-study design specifies; build once,
feed both studies.

| Source | Window | Size | Notes |
|---|---|---|---|
| Stock Watcher (`data_sources.stock_watcher_congress()`) | 2020+ | tens of thousands | name-only identity → bioguide bridge |
| KB `trades` | 2025-07+ | 952 | clean bioguide ids; dedup overlap, prefer KB |
| Quiver historical congress bulk | check tier | ? | audit why the live pull is thin; backfill if the sub allows |

- **Name→bioguide bridge** + audit CSV: exactly as sell-study §2.
- **Prices:** KB `security_prices` starts 2021-06 → usable event window
  **2021-07 → present** (~5 years, ≥3 regimes: 2022 bear, 2023–24 bull,
  2025–26). Fetch RH historicals for deepened-set tickers missing from the
  KB; Tiingo adjusted closes when `TIINGO_TOKEN` lands (dividend drag on
  12-month horizons is no longer negligible — document if unadjusted).
- **Completeness audit (new):** events/yr by source vs the ~10–15k/yr
  baseline; report coverage % so the verdict states what fraction of reality
  it saw.

## 4. Slice definitions (buys only)

| ID | Slice | Filter | Needs identity |
|---|---|---|---|
| B0 | Baseline | all buys | no |
| B1 | Track record | buyer's expanding-window past mean directed excess return (20d) > 0, ≥10 prior disclosed trades | yes |
| B2 | Committee relevance | committee jurisdiction covers ticker sector (as sell-study S2, same anachronism caveat) | yes |
| B3 | Cluster | ≥2 distinct members buy same ticker within 21 days | yes |
| B4 | Size / lag | (a) amount_mid ≥ $50k; (b) lag ≤ 15d; (c) both | no |
| B5 | Top-trader whitelist | buyer in top decile of prior-calendar-year directed excess return (recomputed each Jan 1 — point-in-time) | yes |

B1/B5 must use expanding windows over trades *disclosed before* the event —
never the KB `member_scores` table (full-sample leak).

## 5. Methodology

Event-level, not composite-snapshot — entry at first trading day ≥
report_date (the earliest actionable date), as in `congress_event_study`.

**Lens 1 — event study (primary).** Abnormal return vs benchmark at
**5/20/60/125/250 trading days**. Two benchmarks per event:
1. SPY (headline comparability), and
2. sector ETF from KB `securities.sector` (fallback SPY when unmapped) —
   separates stock-picking edge from "they just hold mega-cap tech".

Report raw and **ticker-week-collapsed** event sets; verdicts use collapsed
(adopts the sell-study clustering fix). Long horizons truncate late events —
report per-horizon n; events lacking the full window are excluded from that
horizon, not zero-filled.

**Lens 2 — copy-portfolio simulation (tradeable proxy).** Equal-weight long
each flagged ticker for h ∈ {20, 60, 125, 250} days from disclosure, 15 bps
slippage per side, weekly netting. Output: equity curve, Sharpe, excess vs
SPY buy-and-hold.

**Lens 3 — famous-stat reconciliation (descriptive, not a pass gate).**
Dollar-weighted portfolio, 12-month hold, entered at **txn_date** (the
non-tradeable oracle) vs at **report_date** (tradeable). The gap between the
two curves = how much of the "congress beats SPY" stat is eaten by the
disclosure lag. Compare the report_date curve against NANC's live record as
an external sanity check.

## 6. Pre-registered pass criteria

A slice PASSES only if **all** hold. No post-hoc threshold adjustment.

1. Collapsed event study: mean abnormal return vs **SPY** > 0 at 20d, 60d,
   or 125d with t ≥ 2, **and** vs the sector benchmark > 0 at the same
   horizon (t ≥ 1 suffices for the sector leg — it halves the sample noise
   bar but blocks pure-beta passes).
2. n ≥ 200 collapsed events for B0/B4; n ≥ 75 for identity slices
   (B1/B2/B3/B5).
3. Direction holds in both halves: 2021-07→2023-12 vs 2024-01→present.
4. Lens-2 portfolio at the passing horizon beats SPY after costs over the
   full window.
5. Multiple-testing note: 6 slices × 5 horizons ≈ 30 looks; verdict text
   must state that a lone marginal pass (t barely 2) is a re-test candidate,
   not a ship candidate.

Failing all slices with the deepened sample is a REAL null — then the
congress buy signal stays at weight 0 permanently and the supply-chain pivot
is the confirmed priority.

## 7. Module layout

```
src/research/buy_study.py       slice builders + runner + verdict (mirrors sell_study.py)
src/research/deepen.py          Stock Watcher merge + name→bioguide bridge +
                                completeness audit (SHARED with sell study)
src/research/run.py             add --study buys
data/research/buy_study.json    machine-readable results + printed report
tests/test_buy_study.py         network-free unit tests
```

Shared-first: `deepen.py` and the collapse/slice-builder helpers serve both
studies; build them once, then sell and buy studies are thin configuration
over the same machinery.

## 8. Testing (network-free)

- Slice builders on synthetic frames with known membership.
- B1/B5 leak tests: track-record value at date D identical with/without
  post-D rows.
- Horizon truncation: event 100 days before panel end has 20d/60d returns,
  NaN at 125d/250d (excluded, not zeroed).
- Sector-benchmark fallback to SPY when sector unmapped.
- Dedup: overlapping KB/Stock Watcher row keeps KB identity.
- Lens-3 gap: synthetic run-up between txn and report dates shows up as
  oracle-vs-tradeable spread.

## 9. Out of scope

- Any scorer/weight/config change (only after a PASS + forward eval).
- Execution work, UI.
- Sell-side slices — covered by the approved sell-study design; run on the
  same deepened data.

## 10. Known limitations

- Stock Watcher is community-maintained; amount ranges coarse (midpoints).
- Committee rosters current-only → B2 anachronism pre-2023.
- RH closes unadjusted until Tiingo lands — materially understates 250d
  total returns of dividend payers; flagged in the report if unadjusted.
- Even 5 years is few independent regime observations; a PASS ships to
  paper/forward-eval first, never straight to live weights.
