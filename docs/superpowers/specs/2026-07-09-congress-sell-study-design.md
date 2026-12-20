# Congress Sell-Side Edge Study — Design

**Date:** 2026-07-09
**Status:** Approved design, pre-implementation
**Scope decision:** Research only (Approach A). No execution code, no scorer
registration, no UI. Next steps decided after results.

## 1. Motivation and goal

The live pipeline acts only on the positive (buy) tail of the composite score.
Congress SELL disclosures are already captured (signed negative in the congress
event schema) but never traded. The hypothesis: some slices of congressional
sells predict underperformance, which could be monetized via puts or inverse
ETFs (Robinhood does not support equity shorting).

Constraints this design honors:

- The T2 study (`src/research/`) found **no edge in either direction** on
  aggregate disclosed congress trades (`backtest.py:363`: "deepen the history
  before trusting ANY direction"). Aggregate sells are the known-dead baseline,
  not the hypothesis.
- Repo convention: paper-first, validate before any execution work.

**Goal:** answer one question — *do any slices of congress sell disclosures
predict underperformance vs SPY?* — with pre-registered pass criteria and a
written per-slice verdict, in the style of T2.

## 2. Data plan

Two event sources, merged and deduplicated:

| Source | Window | Identity | Size |
|---|---|---|---|
| KB `trades` (`data/reference.sqlite`) | 2025-07 → present | `bioguide_id` (clean) | 952 trades, 495 sells |
| Stock Watcher (`data_sources.stock_watcher_congress()`) | 2020+ | member **name only** | tens of thousands of rows |

- `_norm_watcher` currently drops the member name; extend it to keep
  `member_name` (House `representative` / Senate `senator` fields).
- **Name→bioguide bridge:** rapidfuzz match against the
  `unitedstates/congress-legislators` YAML (already fetched by
  `src/data/congress_gov.py`), which carries official + alternate names per
  bioguide. Output: cached map parquet under `data/cache/research/` plus an
  audit CSV (same pattern as `data/bluesky_handles_audit.csv`). Unmatched
  names: row is kept for aggregate slices, excluded from member-identity
  slices, and the unmatched count is logged in the report.
- **Dedup:** KB and Stock Watcher overlap in 2025+; dedupe on
  (bioguide/name-key, ticker, txn_date, amount bucket), preferring the KB row.
- **Prices:** KB `security_prices` (8.56M rows), with the existing optional
  Tiingo adjusted-close override. Benchmark: SPY, as in T2.

## 3. Slice definitions

Each slice is evaluated against the S0 baseline. All slices operate on sells
only.

| ID | Slice | Filter | Needs identity |
|---|---|---|---|
| S0 | Baseline | all sells (known-dead control) | no |
| S1 | Track record | seller's **expanding-window** past mean directed excess return (20d horizon) > 0, minimum 10 prior disclosed trades | yes |
| S2 | Committee relevance | member committee jurisdiction covers the ticker's sector (`member_committees` × KB `securities.sector` × `config.yaml` `external.committee_sectors`) | yes |
| S3 | Cluster | ≥ 2 distinct members sell the same ticker within a 21-day window | yes |
| S4 | Size / lag | (a) amount_mid ≥ $100k; (b) disclosure lag < 15 days; (c) both | no |

**Point-in-time discipline:**

- S1 must use an expanding window over trades *disclosed before* the
  evaluation date. It must NOT join the KB `member_scores` table — that is
  computed over the full sample and would leak the future.
- S2 uses current committee rosters. This is anachronistic for 2020–2022
  events (members change committees). Accepted, documented limitation; noted
  in the report.

## 4. Methodology

Two lenses, both point-in-time (entry at the first trading day ≥
`report_date`, the earliest actionable date):

**Lens 1 — event study (primary).** Reuse the `congress_event_study`
machinery, restricted to sells. Sign-adjusted abnormal return vs SPY so that
positive = the stock underperformed = the sell was informative. Horizons
5/20/60 trading days. Per slice: n, mean, t-stat.

Clustering correction (a gap in T2): many sells hit the same ticker in the
same week, inflating naive t-stats. Report both the raw event set and a
**ticker-week-collapsed** event set (one event per ticker per ISO week, values
aggregated). The verdict uses the collapsed set.

**Lens 2 — short-basket simulation (tradeable proxy).** For each slice:
equal-weight "short" every flagged ticker for h days from disclosure, return =
−(asset − SPY), with a 20 bps round-trip cost haircut per position. Output:
cumulative curve and Sharpe. Answers whether a statistically real effect
survives as a tradeable strategy.

## 5. Pre-registered pass criteria

A slice PASSES only if **all** of the following hold. Anything less is a FAIL.
No threshold adjustment after seeing results.

1. Collapsed event study: mean sign-adjusted abnormal return > 0 at the 20d or
   60d horizon with t ≥ 2.
2. n ≥ 100 collapsed events for aggregate slices (S0, S4); n ≥ 50 for
   member-identity slices (S1, S2, S3).
3. Direction holds in both sample halves (2020–2023 Stock Watcher era vs
   2025–26 KB era).
4. The short-basket simulation is positive after costs at the same horizon
   that passed criterion 1.

## 6. Module layout

```
src/research/sell_study.py     slice builders + study runner + verdict output
src/research/data_sources.py   _norm_watcher keeps member name (small edit)
                               name→bioguide bridge (cached map + audit CSV)
src/research/run.py            add a `--study sells` entrypoint
data/research/sell_study.json  machine-readable results + printed report
tests/test_sell_study.py       network-free unit tests
```

Design notes:

- Slice builders are pure functions over an event DataFrame → boolean mask
  (plus any per-event metadata such as S1 track-record value). Testable
  without network, composable in one runner pass.
- The runner degrades per the repo's STATUS_* philosophy: Stock Watcher
  unreachable → study runs on KB-only window with a loud note that criterion 3
  (split-sample) cannot be evaluated.

## 7. Testing

All network-free, matching `tests/test_research.py` conventions:

- Slice builders on synthetic event frames with known expected membership.
- **S1 leak test:** an event at date D must produce the same track-record
  value whether or not post-D trades exist in the frame.
- Name→bioguide bridge on fixture names (exact, fuzzy, unmatched).
- Sell sign-adjustment: a declining stock after a sell yields positive
  abnormal return.
- Ticker-week collapse: duplicate same-week events collapse to one.

## 8. Out of scope (follow-ups pending verdict)

- Execution mechanics (long puts via the RH MCP option tools, inverse ETFs).
- Scorer registration / forward-eval wiring (Approach C) — only if a slice
  passes.
- Guardrail extensions for short-side risk.
- Any UI surface.

## 9. Known limitations

- Committee rosters are current-only → S2 anachronism pre-2023.
- Stock Watcher data quality is community-maintained; amount ranges are
  coarse (midpoints used, same as T2).
- Options-implementability (liquidity, premium) is unmodeled; the 20 bps
  haircut is a placeholder for real cost modeling that only matters if a
  slice passes.
