# First mini-study — PM1: the first agency-named stage of a federal non-procurement award

Modelled on the T4 insider study (`docs/superpowers/specs/2026-07-09-strategy-catalog-and-insider-study-design.md`
§4–7) and its T4b re-test (tradeable T+1 entry, calendar-time Newey–West t). Pre-registered here; the constants
below are not to be tuned after the results are seen. Docs only — nothing in this file is implemented.

## 1. Hypothesis (one)

**H-PM1.** When a federal agency first names a US-listed company as the recipient of a non-procurement award —
an EXIM Federal Register final-commitment notice, a DOE "selected for award negotiation" release, a DOE/EDF
conditional commitment, or a CHIPS preliminary memorandum of terms / letter of intent — and the announced amount
is ≥ 10% of the company's prior-day market cap, the stock earns a positive abnormal return over trading days
(+1, +20) net of matched controls. The pre-registered alternative is the **fade**: the same events are followed by
a negative abnormal return because the announcement funds a dilutive raise or the ceiling is a multiple of the
funded tranche. The verdict labels the channel LONG, FADE or NULL. Sources: `exim_pipeline` (35),
`doe_grant_selections` (34), `doe_lpo_edf` (32), `chips_awards` (31) — the four P0s of chapter 03, pooled under
the stage model in `03-federal-grants.md` ("Stage model used by every record").

### Why this and not the other three candidates

| Candidate | Expected N (events ≥ 10% of cap, 2021-06 → 2026-07) | Distinct tickers | Materiality | Mapping | Sign already known? | Critical-path data | Build |
|---|---|---|---|---|---|---|---|
| **PM1 pooled grant/loan/EXIM/CHIPS first stage** | **~55–75** (100–130 all sizes; 20–30 cancellations) | ~60 | 0.4–6× cap | named in document (5) | **no** — measured +32/+13/+12% and −24/−14% | FR API, energy.gov + nist.gov listings, USAspending — all verified | ~20 agent-h |
| State Medicaid MCO NOIAs (`medicaid_mco_reprocurement`) | 18–25 dates, ~8–10 in the > 10% bucket (~60 ticker-events) | 6 | 4–55% | named (5) | mostly yes (FL, GA, IL measured) | 10 agency pages + trade press, hand-curated | ~8 agent-h |
| DoD / agency budget-line growth → sub-$5B primes (`dod_jbooks`, `dod_p1_r1_o1`, `hhs_aspr_cj`, `dhs_cj`) | ~10 mapped lines × 2–3 stages × 5 FYs ≈ 50–100 ticker-events, annual | ~10 | 1–15%, incumbent share unmeasured (NPK) | program → incumbent (3) | unknown; headline lines crowded | XLSX + PDF grids + account bridge; Army/AF hosts blocked | ~30 agent-h |
| Recompete calendar for small-cap incumbents (`usaspending_recompete_calendar`, `dhs_apfs`) | unknown until the incumbent table exists; plausibly 100–300 PoP ends ≥ 1% of cap | ~150 | 0.1–1.35× | UEI → parent (3–4) | conditional on an ex-post outcome | per-recipient USAspending pulls; re-win/loss/bridge classifier | ~40 agent-h |

PM1 has the largest verdict-grade N, the most tickers (weakest cross-sectional correlation — the MCO study is six
stocks on the same days), the highest materiality, the cleanest mapping, no blocked host on the critical path, and
a sign that the catalog cannot state. It also builds what every later study needs: the `gov_pipeline` stage rows,
the historical-cap rebuild and the `vendor_map` aliases. The MCO list should still be hand-seeded as the second
study (cheap; the IN 2027-07 award is the first out-of-sample point); the recompete calendar is the second *build*.

## 2. Data plan

**Event sources (from `manifests/03-federal-grants.sources.yaml`), and what is called vs scraped:**

| Channel / stage | Endpoint | Called or scraped | History used |
|---|---|---|---|
| EXIM `fr_notice` | `GET https://www.federalregister.gov/api/v1/documents.json?conditions[term]="Application for Final Commitment"&conditions[agencies][]=export-import-bank` → `full_text/text/<yyyy/mm/dd>/<docnum>.txt` (obligor, guarantor, principal supplier, comment deadline) | **called** (anonymous, 1,000 req/hr) — the one machine-readable stage; a small loader | 2019 → (prices cut it to 2021-06 →) |
| EXIM `loi`, `approval` | applicant 8-K / press release (EXIM does not publish LOIs); authorizations CSV on data.gov (404 from the laptop — retry from the mini, else manual) | hand-curated | same |
| DOE grant `selection`, `cancellation` | `https://www.energy.gov/cmei/oced/listings/oced-news` + program pages (IDP, MESC battery rounds 1–2, ARDP, hydrogen hubs); May/Oct-2025 cancellation lists | **scraped / hand-curated** (HTML press listing, no JSON; URLs moved after the CMEI reorg) | 2022 → |
| DOE grant `award` (confirmation) | `POST https://api.usaspending.gov/api/v2/search/spending_by_award/` award_type_codes 02–05, awarding toptier DOE, `recipient_type_names` small_business / other_than_small_business | **called** | FY2022 → |
| DOE/EDF `conditional_commitment`, `close`, `withdrawn/restructured` | `https://www.energy.gov/edf/listings/edf-news` + per-borrower pages; USAspending loans 07/08 whose description carries "CONDITIONAL COMMITMENT"; 2026-01-22 rein-in list | **scraped / hand-curated** + called | 2021 → (2009–2016 ATVM/1705 era optional extension) |
| CHIPS `pmt`/`loi`, `final`, `terminated` | `https://www.nist.gov/chips/chips-program-office-awards` (undated) + `chips-news-releases` (dated) + NIST RSS | **scraped / hand-curated** | 2023-12 → |

One hand-curated, versioned seed — `data/research/pm1_events.csv`, one row per (transaction, stage): `channel,
stage, recipient_name, ticker, cik, jv_share, published_at (ET date; time where the release shows it), amount_usd,
amount_basis (loi | federal_share | principal | ceiling | funded_tranche), url, notes`. Curation is the study's
main cost and is done from the listings above; the EXIM loader is the only automated feed. Every row must cite a
URL fetched by the agent; rows without a dated agency document are excluded.

**Incumbent / materiality table.** For each event: `market_cap_prev = shares × close(t−1)` with shares from EDGAR
`companyfacts` `dei:EntityCommonStockSharesOutstanding` (latest 10-Q/10-K cover date before the event; CIK from
`company_tickers.json` — `resolve()` does not return it, so add the lookup) and the close from KB
`security_prices`; `event_ratio = amount_usd × jv_share / market_cap_prev`. `securities.market_cap` (2026-06-19
snapshot, 38% NULL) is never used for historical materiality. Repeat-recipient flag: a prior FABS award under the
same CFDA family (81.xxx) or an earlier public stage of the same transaction (EXIM LOI before the FR notice).

**Confound flag (equity raise).** From `https://data.sec.gov/submissions/CIK##########.json` `filings.recent`:
any 424B4/424B5/FWP filing, or an 8-K carrying Item 3.02, dated within (−5, +30) calendar days of the event →
`raise_within_30d = 1`. Descriptive SEC User-Agent required (10 req/s). EDGAR full-text search is not used
(efts.sec.gov 403 from this box).

**Prices.** KB `security_prices` (unadjusted close — the T3/T4 caveat carries over). The laptop copy ends
2026-07-09; run on the mini or refresh first. Benchmarks: SPY and the sector ETF via `insider_study.load_sectors`
(KB `securities.sector`); momentum 12-1 built from the same panel.

## 3. Event definition and timestamp rule

- **Event date = the agency document's publication date** (Federal Register `publication_date`; energy.gov /
  nist.gov release date), never the fiscal date, the vote date or the applicant's own press date. When two
  documents exist on the same day the agency's wins.
- **Entry = first trading day strictly after the event date** (`study_common.first_trading_after`), the T4b
  lesson: T4's only pass was the untradeable day-0 pop. CAR(0, +20) is reported, CAR(+1, +20) is judged; (+1, +5)
  and (+1, +60) reported. Releases time-stamped before 09:30 ET are flagged so a secondary (0, +20) read is possible.
- One row per (ticker, stage); a transaction contributes up to four stage rows (LOI / first-named / agreement /
  cancellation) but only the **first agency-named stage** enters the judged slices. Rows are collapsed to
  ticker-week (`study_common.collapse_ticker_week`) before any verdict.

## 4. Universe and controls

- Universe: KB `securities` with `rh_tradable = 1` and a `security_prices` history covering (−250, +60); recipients
  named as project SPVs or JVs resolve to the listed parent (chapter 00 chain) with `jv_share` from the release.
  Foreign-listed and private recipients are logged but excluded (they are most of CHIPS).
- Controls: for each event, the three tickers in the same KB `sector`/`industry` with historical cap within
  0.5–2× of the event ticker, no PM1 event of their own within ±60 trading days, and no `gov_contracts` row in the
  window; control CAR = their mean. Effect = event CAR − control CAR. SPY and sector-ETF abnormal returns are
  reported alongside (dual benchmark, as T4).
- Bar: the momentum 12-1 top-decile portfolio's CAR over the same windows, as the July catalog set.

## 5. Slices

| ID | Slice | Filter |
|---|---|---|
| S0 | Baseline | all first-agency-named-stage events, any size |
| **S1** | **Material (judged)** | `event_ratio ≥ 10%` |
| S2 | Mid | 1% ≤ `event_ratio` < 10% |
| S3 | Immaterial (expected null) | `event_ratio` < 1% |
| S4 | Incumbent vs challenger | repeat recipient (prior FABS award in the same CFDA family within 5 yrs, or an earlier public stage) vs first-ever naming |
| S5 | Stage | first-named stage vs later stage (FR notice after an LOI; close; final award) vs cancellation / withdrawal / stop-work (expected < 0) |
| S6 | Channel | EXIM / DOE grant / DOE loan / CHIPS, each reported |
| S7 | Raise flag | `raise_within_30d` = 0 vs 1 |
| S8 | Cap bucket | historical cap < $1B / $1–5B / > $5B |
| S9 | Amount basis | funded tranche or federal share known vs "up to" ceiling only |

## 6. Methodology

Identical machinery to T4/T4b, swapped event source: `study_common.event_abnormal` (SPY + sector ETF),
`collapse_ticker_week`, `calendar_time_stats` with `newey_west_t` (lags 5) as the verdict statistic,
`era_split` at 2024-07-01 (2021-06 → 2024-06 vs 2024-07 → 2026-07), `basket_sim` as Lens 2 (equal-weight long S1
at h = 20 and 60, 15 bps per side, weekly netting). Matched-control differences are the primary effect size;
CAR(−5, +20) is computed for the pre-event drift check (spec §9) but not judged. The fade hypothesis is evaluated
with signs flipped on the same slices (short basket in Lens 2). Cancellation rows (S5) are a separate one-sided
test. Report per slice: N raw, N collapsed, mean and median CAR, hit rate, NW t vs SPY / sector / controls, both
eras, and the momentum bar.

## 7. Pre-registered PASS / FAIL

**LONG-PASS (S1)** only if all hold:
1. Collapsed mean CAR(+1, +20) vs matched controls > **+3%** and vs SPY > **+4%**, and vs the sector ETF > 0.
2. Calendar-time NW t ≥ **2** vs SPY and ≥ 1 vs sector at h = 20.
3. Hit rate (share of events with positive control-adjusted CAR) ≥ **55%**.
4. **N ≥ 40 collapsed events** in S1 with ≥ 15 in each era, and the direction holds in both eras.
5. The result survives S7 = 0 (no-raise events alone still clear criterion 1).
6. Lens-2 basket at h = 20 beats SPY after costs and beats the momentum 12-1 bar.

**FADE-PASS (S1)** mirrors it: mean < −3% / < −4%, NW t ≤ −2, hit rate ≤ 45%, same N floor, both eras negative,
short basket beats SPY after costs. Criterion 5 does not apply (the raise is not knowable at event time; a fade
driven by raises is still a fade). **NULL** otherwise. If S1 has fewer than 40 collapsed events the study reports
descriptive statistics with no verdict. Multiple testing: 10 slices × 4 windows × 2 directions — a lone marginal
pass in any slice other than S1 is a re-test candidate, never a ship candidate.

**Power caveat.** Micro-cap 20-day CARs have a standard deviation of roughly 15–20%. With N ≈ 60 in S1 the standard
error is ≈ 2.3%, so the study has ~80% power for a true effect of ≈ 6.5% and will read NULL for a true +3%. That is
acceptable: only an effect large enough to survive small-cap spreads is worth shipping. Expected N, honestly:
EXIM 12–18 listed-obligor events in the price window, DOE grants ~25 at ≥ 10%, DOE loans ~15 (utilities are
immaterial), CHIPS ~8–10 → **S1 ≈ 55–75**; S0 ≈ 100–130; cancellations ≈ 20–30. The 40 floor is reachable, not
comfortable; the 2023–24 flow dominates and the forward event rate will be lower (regime caveat, chapter 03).

## 8. Build cost and layout

~20 agent-hours: event curation 8 h (four channels, 2021-06 → 2026-07, URL per row); EXIM Federal Register loader
2 h; CIK + historical-cap helper 2 h; raise detector 2 h; controls, slices and runner on `study_common` 4 h; tests
and report 2 h. Compare: MCO pilot ~8 h, budget-line lead-lag ~30 h, recompete calendar ~40 h (table build first).

```
data/research/pm1_events.csv           hand-curated seed, one row per (transaction, stage), URL per row
src/dataset/exim_fr_notices.py         loader: FR API -> staging parquet (stage='fr_notice'); cadence weekly
src/dataset/merge.py                   register gov_pipeline + vendor_map (chapter 00 §6 columns; uid hash UPSERT;
                                       ingest_log) — merge stays the sole DB writer (CLAUDE.md)
src/research/public_money_study.py     events (seed + gov_pipeline) -> cap rebuild -> raise flag -> controls ->
                                       slices -> verdict; pure slice builders (event DataFrame -> mask)
src/research/run.py                    add --study public_money
data/research/public_money_study.{json,md}   machine-readable results + printed report
tests/test_public_money_study.py       network-free: fixture events, synthetic prices, slice masks, verdict rules
```

KB tables touched: `gov_pipeline(level='federal', agency in {EXIM, DOE-CMEI, DOE-EDF, DOC-CHIPS}, stage,
est_value, incumbent_ticker, published_at, url, materiality, source)` per chapter 00 §6; `vendor_map` rows for
the recipient/SPV aliases (`method='manual'|'resolve_exact'`, with `confidence`); optionally `gov_contracts
(source='usaspending_fabs')` for the confirmation stage. No scorer, config weight or ladder change.

## 9. Out of scope

- Any scorer, `config.yaml` weight, ladder tool or per-row `data_landed` emission — build phase, own spec.
- BARDA / RRPV awards (`barda_aspr_nextgen`, P1): the award is the first public stage, so it is a different
  hypothesis (day-0 hazard feed); report as an unjudged baseline slice only if the seed is free, else study 2b.
- IRA credits (no public per-company record), NIH SBIR, FEMA, BEAD, DOT discretionary, USDA/HUD.
- The state Medicaid MCO study (study 2, hand-seeded), the recompete calendar (build 2), the budget-line lead-lag.
- Intraday timestamps beyond the ET date; options; live trading; paid data (GovWin, HMAIS, Bond Buyer).
- The 2009–2016 LPO/ATVM history (an optional extension if S1 falls short of 40 — it must be declared before the
  extension is run, and the era split then moves to the extension boundary).
