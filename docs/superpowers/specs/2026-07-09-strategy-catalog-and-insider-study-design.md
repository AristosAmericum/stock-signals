# Strategy Catalog + Insider-Cluster Study (T4) — Design

**Date:** 2026-07-09
**Status:** Approved design, pre-implementation
**Scope decision:** (a) unified ranked catalog of candidate strategy families
(new + in-flight, one rubric), (b) full study design for the top pick —
insider Form 4 cluster buys. Research only: no scorer registration, no
execution code, no UI.

## 1. Motivation

The T2 post-mortem (`2026-07-09-congress-buy-study-redesign.md` §1) showed the
congress verdict was underpowered, and separately that the agent's strategy
universe was chosen bottom-up (what Quiver's tier exposes) rather than top-down
(what free data + documented anomalies support). This document is the top-down
pass: enumerate candidate strategy families under the binding constraints,
rank them on one rubric, and design a study for the winner.

**Binding constraints (user-set):** free/public data only; backtestable on
historical data before any paper/live run; daily-or-slower cadence.
Robinhood-executability is explicitly NOT binding (short-side ideas may use
puts/inverse ETFs or a future broker).

## 2. Rubric

Score 1–5 per dimension, weighted sum, max 55. Higher = better on every
dimension (risk/cost dimensions inverted at scoring time).

| Dimension | Weight | Meaning |
|---|--:|---|
| Edge evidence | 3× | Published/replicated anomaly; survival post-publication |
| Backtest depth | 2× | Years of free history on hand or fetchable |
| Ticker cleanliness | 2× | Signal→ticker mapping direct vs fuzzy |
| Crowding risk (inv) | 2× | 5 = uncrowded; 1 = fully arbed |
| Build cost (inv) | 1× | 5 = trivial on existing infra; 1 = new subsystem |
| Execution fit | 1× | Long-only daily-cycle friendly |

## 3. Ranked catalog

| # | Family | E×3 | D×2 | T×2 | C×2 | B×1 | F×1 | Total |
|---|---|--:|--:|--:|--:|--:|--:|--:|
| 1 | **Insider Form 4 cluster buys** | 5 | 5 | 5 | 3 | 3 | 5 | **49** |
| 2 | Cross-sectional momentum 12-1 | 4 | 5 | 5 | 2 | 3 | 5 | **44** |
| 3 | 13F cloning | 4 | 5 | 4 | 3 | 3 | 5 | **44** |
| 4 | 8-K event drift | 3 | 5 | 5 | 3 | 2 | 4 | **41** |
| 5 | XBRL fundamental factor tilts | 3 | 5 | 5 | 2 | 3 | 5 | **41** |
| 6 | Gov contracts standalone | 3 | 3 | 4 | 4 | 4 | 5 | **40** |
| 7 | PEAD (earnings-surprise drift) | 3 | 4 | 5 | 2 | 3 | 4 | **38** |
| 8 | FINRA short interest | 3 | 4 | 5 | 3 | 3 | 2 | **38** |
| 9 | Lobbying spikes standalone | 2 | 4 | 3 | 4 | 4 | 5 | **37** |
| 10 | Supply-chain indicators (in-flight) | 3 | 4 | 2 | 4 | 2 | 5 | **36** |
| 11 | FDA catalysts | 3 | 3 | 5 | 3 | 2 | 3 | **36** |
| 12 | Congress buys T3 (in-flight) | 2 | 3 | 5 | 2 | 4 | 5 | **35** |
| 13 | Congress sells (approved spec) | 1 | 3 | 5 | 4 | 4 | 2 | **33** |
| 14 | Index reconstitution | 2 | 4 | 5 | 1 | 3 | 3 | **32** |
| 15 | Retail attention fade | 3 | 2 | 3 | 3 | 3 | 3 | **31** |

### Family notes (why each scored as it did)

1. **Insider Form 4 clusters** — decades of replicated evidence that
   opportunistic/cluster open-market insider *purchases* predict abnormal
   returns (sales are noise — mirrors the congress buy/sell asymmetry). SEC
   publishes **pre-parsed quarterly flat files** ("Insider Transactions Data
   Sets"), so no XML parsing. 2-business-day filing deadline — signal fresh,
   unlike congress's 30–45d lag. Was written off only because Quiver gates
   `insiders`; source data is free.
2. **Momentum 12-1** — century of evidence, prices already in KB, but the KB
   universe (539 signal-tickers) is not a valid cross-section; needs
   survivorship-safe constituents (free: fja05680/sp500 since 1996 + delisted
   price backfill). Crowded, crash-prone — but doubles as **the benchmark
   every alt-signal study must beat**, worth building for that alone.
3. **13F cloning** — documented "best ideas" alpha in high-conviction manager
   holdings; quarterly XML since 2013; 45-day lag suits slow cadence; needs
   CUSIP→ticker bridge (OpenFIGI free).
4. **8-K event drift** — item-coded material events, free full-text EDGAR;
   heavy parse/taxonomy build.
5. **XBRL factor tilts** — free `companyfacts`/frames; commoditized premia;
   portfolio ballast, not edge.
6. **Gov contracts standalone** — 10.9k events already in KB and iter1 showed
   the only *positive* hint of T2 (+IC @60d, t=1.27, hit 0.606) but was never
   studied in isolation; USAspending API deepens to FY2001 free. Cheapest
   study on this list.
7. **PEAD** — alive mostly in small caps; earnings history via RH MCP
   `get_earnings_results` or EDGAR press releases.
8. **FINRA short interest** — biweekly, free; main documented edge is the
   short side (high SI underperforms) → poor execution fit.
9. **Lobbying spikes** — 92.5k KB events, LDA filings 1999+, but
   client-name→ticker fuzzy and literature diffuse/slow.
10. **Supply-chain (in-flight)** — economically sound, uncrowded, but
    sector-level not ticker-level, and 7/12 loaders + full study remain. Sunk
    cost of 5 built loaders is deliberately NOT scored; finishing Round 2 is
    still rational.
11. **FDA catalysts** — big binary moves but direction hard (vol trade, not
    drift); historical PDUFA calendar reconstruction painful.
12. **Congress buys T3** — crowded (NANC, copy apps), weak post-STOCK-Act
    copy-at-disclosure literature; cheap to run since deepening infra is
    shared with the sell study, so still worth executing — but not the next
    big investment.
13. **Congress sells** — own event study showed sells anti-informative;
    approved spec runs as designed (baseline expected dead; slices are the
    hypothesis).
14. **Index reconstitution** — effect has decayed toward zero; short windows.
15. **Retail attention fade** — Reddit/Trends historical data patchy
    (Pushshift dead, Trends rescaling); weakest backtestability.

### Verification pass (approach B, done 2026-07-09)

- SEC Insider Transactions Data Sets: quarterly flat files derived from
  Form 3/4/5 XML — confirmed on sec.gov.
- USAspending API: free, POST-based v2, award data to FY2001 — confirmed.
- EDGAR full-text (efts.sec.gov), 13F XML, XBRL frames: free, 10 req/s
  fair-use limit (same limit the repo's EDGAR client already respects).
- Survivorship-safe S&P constituents: fja05680/sp500 (1996+),
  teddykoker/survivorship-free-spy — confirmed free.

### How to read the ranking

Marginal value of NEXT effort, not a verdict on in-flight work. Congress
T3 + sell study run cheaply on shared deepening infra; supply-chain Round 2
completes its remaining loaders. The catalog's claim: the next NEW study
dollar goes to insider clusters, and gov-contracts-standalone is the cheapest
quick win (data already in KB).

## 4. T4 insider-cluster study — data plan

- **Loader** `src/dataset/insider_form345.py`: download SEC quarterly insider
  flat files → staging parquet → merge into new KB table `insider_trades`
  (idempotent UPSERT, uid hash, `ingest_log` — house pattern).
- **Filter at normalize time:** non-derivative table only; transaction codes
  **P** (open-market purchase) and **S** (open-market sale); drop awards (A),
  option exercises (M/X), gifts (G). Keep: ticker/issuer CIK, insider CIK,
  role flags (officer/director/10%), title string, transaction date, filing
  date, shares, price (exact value = shares × price — no range midpoints).
- **Window:** files exist ~2006+; KB prices start 2021-06 → study window
  **2021-07 → present** (~5y, ≥3 regimes). Extension via free EOD sources is
  a follow-up, not a blocker.
- **Prices:** KB `security_prices`; fetch RH historicals for flagged tickers
  missing from the KB (existing fetch loop). Unadjusted-close caveat carries
  over from T3 (§10) — flag in report until Tiingo lands.

## 5. Slice definitions (buys primary; S0-style sell baseline reported only)

| ID | Slice | Filter | 
|---|---|---|
| I0 | Baseline | all open-market buys |
| I1 | Cluster | ≥2 distinct insider CIKs buy same ticker within 21 days |
| I2 | Role | CEO/CFO/officer buys (directors and 10% owners excluded) |
| I3 | Size | transaction value ≥ $50k |
| I4 | Opportunistic | exclude routine buyers — insider bought in same calendar month in ≥3 consecutive prior years (Cohen–Malloy–Pomorski); expanding-window, point-in-time |
| I5 | Small-cap cluster | I1 ∩ below-median market cap, median taken over the study's buy-event universe in the event's calendar year (shares outstanding × price, point-in-time) |

I4's routine detection must use only trades filed before the evaluation date
(leak test mirrors T3 B1/B5).

## 6. Methodology

Identical machinery to the T3 buy-study spec (§5), swapped event source:

- **Lens 1 — event study (primary).** Entry first trading day ≥ **filing
  date** (earliest actionable). Horizons 5/20/60/125/250 trading days. Dual
  benchmark: SPY + sector ETF (blocks pure-beta passes). Raw AND
  ticker-week-collapsed event sets; verdicts on collapsed.
- **Lens 2 — copy-portfolio sim.** Equal-weight long flagged tickers h ∈
  {20, 60, 125, 250} days from filing, 15 bps per side, weekly netting;
  equity curve, Sharpe, excess vs SPY.

## 7. Pre-registered pass criteria

Identical structure to T3 (§6). A slice PASSES only if all hold; no post-hoc
adjustment:

1. Collapsed mean abnormal vs SPY > 0 at 20/60/125d with t ≥ 2, and vs
   sector benchmark > 0 at the same horizon (t ≥ 1).
2. n ≥ 200 collapsed events (I0/I3); n ≥ 75 (I1/I2/I4/I5).
3. Direction holds in both halves: 2021-07→2023-12 vs 2024-01→present.
4. Lens-2 portfolio at the passing horizon beats SPY after costs.
5. Multiple-testing note in verdict: 6 slices × 5 horizons; lone marginal
   pass = re-test candidate, not ship candidate.

## 8. Module layout

```
src/dataset/insider_form345.py   loader: SEC quarterly flat files -> staging
src/dataset/merge.py             register insider_trades table (sole DB writer)
src/research/insider_study.py    slice builders + runner + verdict
src/research/run.py              add --study insiders
data/research/insider_study.json machine-readable results + printed report
tests/test_insider_study.py      network-free unit tests
```

Slice builders stay pure functions over an event DataFrame → boolean mask,
same contract as the sell/buy studies, so collapse/verdict helpers are shared.

## 9. Testing (network-free)

- Loader normalize on fixture flat-file rows: code filtering (P/S kept, A/M/X/G
  dropped), role flags, exact value computation.
- I4 leak test: routine flag at date D identical with/without post-D rows.
- Cluster window: 2 insiders 20 days apart flagged; 22 days apart not.
- Small-cap point-in-time: market cap computed from data known at event date.
- Horizon truncation: late events NaN (excluded) at long horizons, not zeroed.
- Merge idempotency: re-ingesting same quarter file adds zero rows.

## 10. Out of scope (follow-ups pending verdict)

- Scorer registration / config weights (only after PASS + forward eval).
- Momentum benchmark harness (#2) — separate design doc when picked up.
- Gov-contracts-standalone quick study (#6) — cheap follow-up, own mini-spec.
- Sell-side insider deep-dive; execution mechanics; UI.

## 11. Known limitations

- 2021-07+ window = few regimes (same power caveat discipline as T2/T3:
  reject/screen, don't certify).
- Unadjusted RH closes until Tiingo lands — understates 250d dividend-payer
  returns; flagged in report.
- SEC flat files lag the current quarter; live scoring (if ever shipped) would
  need the daily-index path — irrelevant to the study.
- Insider anomaly is known/crowded in large caps; the design's answer is the
  small-cap and opportunistic slices, where literature says the edge persists.
