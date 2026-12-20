# Chapter 02 — Federal procurement pipeline (the forward calendar of awards)

Free/public sources for the stage between an appropriation (chapter 01) and
the award the market already sees (Quiver `gov_contracts`, weight 0.5). The
question for this chapter: **can a listed company's next material federal
award — or the loss of its current one — be dated and sized before the award
notice?** The answer from the verification pass is yes for four sources, with
one recurring catch: the signal is only material for the small-cap tail of
incumbents, and that tail is exactly where the vendor→ticker mapping (chapter
00) is thinnest.

```
agency forecast row (incumbent, $ band, award qtr)   <- months ahead     [pipeline / recompete_risk]
  -> SAM.gov sources sought / presolicitation         <- 3-9 months       [pipeline]
    -> SAM.gov solicitation (Sol#)                    <- 1-4 months       [recompete_risk dated]
      -> (GAO protest: stay + 100-day decision)       <- 0-100 days       [recompete_risk two-sided]
        -> award: SAM award notice / DoD $7.5M+ daily / USAspending task order   [award, day 0]
          -> period-of-performance end (+ option years)  <- known 1-5 yrs early  [recompete_risk]
```

Every record is a **derived signal** on chapter-00 infrastructure (USAspending
API + archive, SAM.gov data services, the recipient → UEI → parent →
`resolve.py` chain, `securities.market_cap`); this chapter says which fields,
which stage, and what the row becomes.

**Mechanism legend (spec §4):** `pipeline` (dated forward calendar item with
value + incumbent) · `recompete_risk` (incumbency at risk; TWO-SIDED) · `award`
(day-0 event) · `authorization` (money approved, no award) · `outlay` (trailing
confirmation).

**Materiality with real numbers** (KB `securities.market_cap`, 2026-06-19;
awards from USAspending `spending_by_award`, verified 2026-09-11):

| Case | Award (PIID) | $ | Cap | Ratio | Read |
|---|---|---|---|---|---|
| **WYY** WidePoint | DHS CWMS task order `70CTD021FR0000053`, PoP ends **2026-09-13**; USCG CWMS `70Z04422FUCPL0001` ends 2026-10-31 | $102.7M / $96.6M | $131M | **0.78 / 0.74** | recompete calendar flags both inside 60 days; existential either way |
| **DLHC** DLH Holdings | VA CMOP pharmacy bridge `36C77023F0041` (2023) | $107.9M | $80M | **1.35** | the CMOP recompete loss is the cautionary two-sided case (health-IT / staffing) |
| **ORN** Orion Group | USACE Mouth of Colorado River dredging `W912HY26CA008` (2025-12) | $86.3M | $643M | **0.13** | marine construction; announced same day on the DoD feed |
| LMT (crowded) | Lockheed Martin RMS, DoD announcement 2026-09-10 | $17.4M | $117.8B | 0.00015 | a prime's typical daily line; F-35 LRIP-15 mod `N0001920C0009` $30.1B looks like 0.26 but is multi-year and fully telegraphed |
| ACN (crowded) | Accenture Federal, Army JETMS `W519TC-26-C-A059`, 2026-09-10 | $480.4M | $78.8B | 0.006 | headline-sized, immaterial |
| BBAI (trap) | Army GFIM "up to $165M" headline vs `W519TC24C0040` | $3.9M obligated | $1.87B | 0.002 real | ceiling ≠ cash — see `idiq_ceiling_headroom` |

**Chapter 00 dependencies (cited, not re-documented):** USAspending API
(anonymous POST, `time_period` floor 2007-10-01, FPDS lag ≤ 30 d) and monthly
award archive; SAM.gov data services (no key) and the SAM.gov API key model;
the mapping chain and JV/subsidiary handling; fiscal calendar (federal Q4 =
Jul–Sep is when forecasts bunch and awards spike).

---

# Registry (sorted P0 → P2)

Spec §5 rubric (max 40; P0 ≥ 30; unverified capped at P1). Full records:
[`manifests/02-federal-pipeline.sources.yaml`](./manifests/02-federal-pipeline.sources.yaml).

## P0 — `usaspending_recompete_calendar` — FPDS/USAspending recompete calendar (33)

- **endpoint:** `POST api.usaspending.gov/api/v2/search/spending_by_award/`
  returning `Period of Performance Current End Date` and `End Date`
  (= potential end incl. options); bulk `award_data_archive/FY2026_All_Contracts_Full_20260806.zip`
  (`period_of_performance_potential_end_date`, `base_and_all_options_value`)
- **access / cadence / history:** free, anonymous · nightly API, monthly archive · FY2008+ (API), FY2001+ (bulk)
- **mechanisms:** recompete_risk, pipeline · **levels:** federal
- **lead_thesis:** a listed incumbent's contract end date is public 1–5 years
  early. In the 6–18-month window the incumbent either re-wins (continuity),
  loses (cliff) or is bridged (delay). Two-sided: bearish the incumbent into the
  decision, bullish a named challenger.
- **lead_time:** 6–18 months (calendar); 0–90 days once a forecast/solicitation names the recompete
- **tickers:** WYY, DLHC, ORN, VVX, KBR, LDOS, SAIC, CACI
- **mapping:** recipient name/UEI/parent → chapter 00 resolver (`WIDEPOINT INTEGRATED SOLUTIONS CORP` → WYY, `DLH SOLUTIONS INC` → DLHC, `ORION MARINE CONSTRUCTION, INC.` → ORN)
- **materiality_basis:** table above — WYY 0.78/0.74, DLHC 1.35, ORN 0.13 vs LMT 0.00015
- **signal_sketch:** per ticker, exposure `e = Σ obligated of contracts with
  potential_end ∈ [T+6mo, T+18mo] / cap`; emit `−1·min(1, e/0.25)` as a
  decaying recompete_risk dummy from 180 d before `potential_end`, ×1.5 when a
  forecast row is flagged REC; flip to `+e` on a re-win (award notice/new PIID
  to the same UEI within 120 d) or to a named challenger.
- **pipeline_fit:** new `gov_pipeline(stage='pop_end', notice_id=PIID,
  est_value=base_and_all_options_value, est_award_date=potential_end, incumbent_ticker …)`
  → derived rows in `security_sentiment(source='recompete_calendar')`
- **ladder_fit:** `data_landed L3: "Recompete window: {ticker} {piid} ({sub_agency}) ${obligated}M ends {potential_end} = {pct}% of cap"` for pct ≥ 5; L2 for 1–5%; none below 1%
- **scores:** lead 5 · uniqueness 4 · materiality 4 · cleanliness 3 · build_cost 4 → **33 → P0**
- **validation (spec §9 recompete design):** incumbent CAR from `potential_end`
  −90 d to +30 d vs matched controls (same NAICS-2 sector, cap decile, no
  expiring contract), split re-win / loss / bridge, bucketed by e (>25%, 5–25%,
  1–5%). Pre-register: loss-bucket CAR < 0, re-win ≥ 0. Seed the incumbent
  table from the KB's 10.9k `gov_contracts` rows.
- **verified:** yes 2026-09-11 (PoP dates returned for WYY/DLHC/ORN/GLDD/LUNR; archive list returned the 2026-08-06 full + delta zips)
- **caveats:** PoP end is **not filterable/sortable** on `spending_by_award`
  (the error lists the sortable fields) → pull per recipient or scan the
  multi-GB monthly archive; ceilings overstate cash (BBAI); recipient names messy; GLDD missing from the KB.

## P0 — `dhs_apfs` — DHS Acquisition Planning Forecast System, public JSON API (33)

- **endpoint:** `GET https://apfs-cloud.dhs.gov/api/forecast/` — full dump, 2.3 MB, **923 records** on 2026-09-11
- **access / cadence / history:** free, no key · continuous (`publish_date`, `previous_publish_date`, `last_updated_date`) · rolling current + next FY, **no archive** (snapshot daily)
- **measures:** `apfs_number`, component (USCG 416 rows, FEMA 56, USCIS 55, CISA 52, CBP 54, ICE 38…), title + text, NAICS, `dollar_range` (9 bands; 74 "Over $100M"), vehicle, `contract_status` (NEW 650 / REC 266), set-aside, **`contractor` (incumbent, 266 rows)**, **`contract_number`**, `anticipated_award_date`, `estimated_solicitation_release_date`, PoP start/end
- **mechanisms:** pipeline, recompete_risk · **levels:** federal
- **lead_thesis:** a row names incumbent + contract number + band + solicitation
  and award dates months ahead. For a small listed incumbent an "Over $100M"
  REC row is a dated two-sided event; a NEW row in a niche NAICS is a pipeline
  event for the dominant listed supplier.
- **lead_time:** 3–12 months (`publish_date` → `anticipated_award_date`)
- **tickers:** LDOS, SAIC, CACI, GD, BAH, LMT, WYY, TLS
- **mapping:** `contractor` free text → resolver; `contract_number` → USAspending PIID → UEI/parent for subsidiaries and JVs ("HID Global and General Dynamics (GDIT)")
- **materiality_basis:** live rows skew to primes — Leidos on two "Over $100M"
  recompetes (CBP CSOS `F2025070806`, award 2026-09-23; CISA COSS `F2026074811`,
  2027-01-02) vs LDOS $13.5B → ≤ 0.01; CACI ICE Tactical Comms → ~0.01; GDIT TSA
  SST vs GD → 0.001. The material hits are the small-cap tail (WidePoint's CWMS
  orders are exactly the row class APFS dates). Materiality 3.
- **signal_sketch:** `est_value` = band midpoint ("Over $100M" → $150M floor);
  `e = est_value / cap`; REC → `−1·min(1, e/0.25)` from `publish_date` decaying
  to `anticipated_award_date`; NEW → `+1·min(1, e/0.1)` for the NAICS-dominant
  listed supplier; resolve on the award notice.
- **pipeline_fit:** `gov_pipeline(agency='DHS/'+organization, notice_id=apfs_number, stage=contract_status, est_value=band midpoint, est_award_date=anticipated_award_date, incumbent_ticker, published_at=publish_date)`
- **ladder_fit:** `data_landed L2: "DHS APFS {apfs_number}: {title} [{dollar_range}] incumbent {contractor}->{ticker}, sol {sol_date}, award {award_date}"`; L3 when "Over $100M" and cap < $5B
- **scores:** lead 5 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 5 → **33 → P0**
- **validation:** CAR(−5, +20) around `publish_date` and around each change of
  `anticipated_award_date` for mapped incumbents vs matched controls, split
  REC vs NEW and by e bucket; secondary: abnormal volatility into the award
  date for sub-$5B incumbents on "Over $100M" REC rows.
- **verified:** yes 2026-09-11 (sample: `F2026074190` CBP Sierra Partner checkpoint $50–100M, award 2026-09-25; `F2025070806` Leidos CSOS recompete)
- **caveats:** bands not numbers; no archive; free-text contractor; dates slip
  (diff `previous_publish_date`); DHS is ~7% of federal contract $; undocumented API; GovWin already indexes it.

## P0 — `nasa_acq_forecast` — NASA Agency Acquisition Forecast xlsx (32)

- **endpoint:** `https://www.hq.nasa.gov/office/procurement/forecast/Agencyforecast.xlsx` (94 KB, ~300 rows; landing `NAF.html`)
- **access / cadence / history:** free · annual + quarterly updates (NFS 1807.72), file overwritten in place · current only
- **measures:** Buying Office, Acquisition Status (New/Revised/Awarded/Withdrawn),
  Title, NAICS, PSC, Anticipated FY + Qtr of Award, Value band ($250K–$1M …
  $250M–$500M), Competition, sol-release FY/Qtr, PoP, synopsis, **Incumbent
  Contractor, Incumbent Contract #, Awarded Contractor Name, Awarded Contract #, Award Date**
- **mechanisms:** pipeline, recompete_risk · **levels:** federal
- **lead_thesis:** NASA is the buyer where listed small/mid caps carry
  single-award exposure (LUNR, RDW, SPIR, FLY, RKLB, KBR, J); the file names the
  incumbent and award quarter and later flips to Awarded with the winner.
- **lead_time:** 2–4 quarters
- **tickers:** LUNR, RDW, SPIR, FLY, RKLB, KBR, J, LDOS
- **mapping:** Incumbent / Awarded Contractor Name → resolver; Incumbent Contract # → PIID
- **materiality_basis:** CLPS task orders to Intuitive Machines `80JSC024F0079`
  $88.0M and `80JSC019F0165` $116.9M vs LUNR $4.96B → 0.018–0.024 (was > 0.10
  at the 2024 cap); a "$50M–$100M" row vs SPIR $752M → 0.07–0.13, vs RDW $3.4B → 0.015–0.03.
- **signal_sketch:** diff the xlsx per fetch; incumbent rows → `−1·min(1, e/0.25)`
  from file date to award-quarter end; Awarded rows → `+1·min(1, e/0.1)` for the
  winner on Award Date; Withdrawn → cancel.
- **pipeline_fit:** `gov_pipeline(agency='NASA/'+buying_office, notice_id=ID, stage=acquisition_status, est_value=band midpoint, est_award_date=quarter end, incumbent_ticker, published_at=file mtime)`
- **ladder_fit:** `data_landed L2: "NASA forecast {id}: {title} [{band}] incumbent {name}->{ticker} award FY{fy} Q{q}"`; L3 when band ≥ $50M and cap < $5B
- **scores:** lead 5 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 4 → **32 → P0**
- **validation:** CAR(−5, +20) around each file revision (Last-Modified) for
  mapped incumbents vs space/defense small-cap controls; recompete design on
  award-quarter end split by re-win (Awarded Contractor == incumbent).
- **verified:** yes 2026-09-11 (HTTP 200; column set confirmed from the workbook's shared strings)
- **caveats:** xlsx not API (`openpyxl`; pandas is not in the venv); must snapshot; band values; quarter not date; NASA is ~$20B/yr so few large rows.

## P0 — `doe_osbp_forecast` — DOE OSBP Acquisition Forecast CSV (30)

- **endpoint:** landing `https://www.energy.gov/osbp/acquisition-forecast` →
  `…/2026-08/OSBP Acquisition Forecast Public Version for Web 2026-08-18.csv`
  (**823 rows**) + `DOE_OSBP_Acquisition_Forecast_README.txt`
- **access / cadence / history:** free (path changes monthly — scrape the landing page) · monthly · current only
- **measures:** **Performance End Date (month)**, NAICS, Program Office,
  **Current Incumbent, Current Contract Number**, Acquisition Description,
  **Estimated Value Range** (R1 $25K–$250K 351 rows … R6 $100M+ 41 rows), size
  selection, set-aside, contract type, state
- **mechanisms:** recompete_risk, pipeline · **levels:** federal
- **lead_thesis:** every row is a *current* award with its end month, incumbent
  and band — a ready recompete calendar for DOE/NNSA/EM. ~80% of DOE $ runs
  through M&O/cleanup primes (Amentum, BWXT, Fluor, Jacobs, Parsons, Honeywell;
  Bechtel/Battelle private) where site contracts are material to AMTM/BWXT/FLR.
- **lead_time:** 6–24 months (105 rows end Dec-2026, 98 Sep-2027)
- **tickers:** AMTM, BWXT, FLR, J, PSN, MMS, LEU
- **mapping:** Current Incumbent → resolver with JV unpacking (`NEWPORT NEWS NUCLEAR BWXT-LOS ALAMOS` → HII + BWXT; `FPM-AECOM JV1` → ACM); contract number → PIID
- **materiality_basis:** R6 rows on 2026-09-11: Los Alamos Legacy Cleanup (N3B
  JV, ends Apr-2028), Hanford WTP (Bechtel), EM TAC (FPM-AECOM); R5 Parsons
  Y-12 vs PSN $5.6B → 0.01–0.02; Maximus ITSS2 vs MMS $2.9B → 0.02–0.03. Listed
  exposures are mostly 1–3% of cap; the material M&O recompetes (Amentum ~$1B/yr
  vs $5.3B cap → ~0.2) are not reliably in this file. Materiality 2.
- **signal_sketch:** monthly diff; mapped rows with band ≥ R4 → `−1·min(1, e/0.25)`
  from 180 d before Performance End Date; new rows without incumbent → `+1` for
  the NAICS-dominant listed name; resolve via SAM award notices.
- **pipeline_fit:** `gov_pipeline(agency='DOE/'+program_office, notice_id=current_contract_number, stage='pop_end', est_value=band midpoint, est_award_date=performance_end_date, incumbent_ticker, published_at=file date)`
- **ladder_fit:** `data_landed L2` for R4+ rows with a mapped ticker; L3 for R6 rows where cap < $10B
- **scores:** lead 5 · uniqueness 4 · materiality 2 · cleanliness 3 · build_cost 5 → **30 → P0**
- **validation:** recompete design on Performance End Date split by re-win (new
  PIID to same parent in USAspending); lead-lag of per-incumbent R6 count vs
  next-4Q revenue surprise (XBRL `companyfacts`) for AMTM/BWXT/FLR.
- **verified:** yes 2026-09-11 (CSV 200, 823 rows, columns confirmed; README fetched)
- **caveats:** bands; month granularity; JV/M&O-subsidiary names; README warns
  rows ≠ unique solicitations and may be cancelled; the giant M&O recompetes may
  appear only as "Management and Operating" rows or not at all.

## P1 — `sam_opportunities_bulk` — SAM.gov Contract Opportunities daily CSV/XML + FY archives (29)

- **endpoint:** `sam.gov/api/prod/fileextractservices/v1/api/download/Contract Opportunities/datagov/ContractOpportunitiesFullCSV.csv?privacy=Public`
  (303 → presigned S3, 45-min URL); archives `…/Archived Data/FY2019_archived_opportunities.csv` (FY2019+)
- **access / cadence / history:** free, no key · daily full refresh of ACTIVE notices · FY2019+ archives (this is the FedBizOpps history)
- **measures:** NoticeId, Title, Sol#, Department/Sub-Tier/Office, PostedDate,
  Type/BaseType (Sources Sought, Presolicitation, Solicitation, Combined
  Synopsis, Award Notice, Special Notice, J&A), SetASide, ResponseDeadLine,
  NaicsCode, PSC, place of performance, **AwardNumber, AwardDate, Award$, Awardee**, Link, Description
- **mechanisms:** pipeline, award, recompete_risk · **levels:** federal
- **lead_thesis:** two derived signals. (1) **Notice velocity** — sources-sought
  + presolicitation count per NAICS-6 (and per incumbent via Sol#/recompete
  text) vs a 52-week baseline = demand pipeline for the dominant listed
  supplier. (2) **Award notices** — Awardee + Award$ the same day, including
  task orders and sub-$7.5M awards the DoD feed never carries. Command-level
  DoD forecasts also arrive here as Special Notices ("MARFORSOC Acquisition
  Forecast", 2026-09-10) — the one verified route to DoD component forecasts.
- **lead_time:** sources sought → award 3–9 months; solicitation → award 1–4 months; award notice day 0
- **tickers:** WYY, DLHC, ORN, TLS, VVX, KBR, AMRC, BBAI
- **mapping:** Awardee → resolver; Sol#/AwardNumber → PIID; NAICS → pure-plays pre-award; recompete incumbent from Description or from the recompete calendar by Sol#
- **materiality_basis:** the small-cap award notices (WYY 0.78, ORN 0.13, DLHC 1.35) first surface here; for primes the same feed is noise (LDOS 0.01). Velocity is diffuse → materiality 3 overall.
- **signal_sketch:** velocity `z` per NAICS-6 week → `+tanh(z/2)` for the top
  listed supplier; award `e = Award$/cap` → `+min(1, e/0.1)` (decay 20 d);
  solicitation matching an incumbent's expiring PIID → `−1` until award.
  Lands in `gov_pipeline`; award notices also in `gov_contracts`.
- **ladder_fit:** `data_landed L2: "SAM award notice: {awardee}->{ticker} ${award}M {title} ({sub_tier})"` when e ≥ 2%; L3 at e ≥ 10%; velocity z ≥ 2 with a listed dominant supplier → L2
- **scores:** lead 4 · uniqueness 4 · materiality 3 · cleanliness 3 · build_cost 4 → **29 → P1** (one point short; a chapter-00 Sol#→incumbent table lifts cleanliness to 4 → P0)
- **validation:** CAR(−5, +20) around PostedDate of award notices for mapped
  small-cap awardees (e ≥ 2%) vs controls; IC of NAICS-6 sources-sought z vs 60 d
  forward return of the dominant listed supplier; solicitation date for an
  expiring PIID → CAR to award.
- **verified:** yes 2026-09-11 (real rows: header + the MARFORSOC special notice posted 2026-09-10; FY2019 archive redirects to S3)
- **caveats:** hundreds of MB, presigned URL expires (HEAD is 403 — use GET);
  only active notices in the daily file; Award$/Awardee only on award notices
  and often blank for IDIQ ceilings; Description truncated; `listdir` API flaky;
  sources sought name no vendor.

## P1 — `idiq_ceiling_headroom` — IDIQ/GWAC ceiling vs obligated via USAspending IDV endpoints (29)

- **endpoint:** `GET api.usaspending.gov/api/v2/idvs/amounts/{generated_unique_award_id}/`
  (`child_award_base_and_all_options_value`, `child_award_total_obligation`,
  `child_award_total_outlay`, `child_award_count`); `GET /api/v2/awards/CONT_IDV_{PIID}_{agency}/`
- **access / cadence / history:** free · nightly · FY2008+
- **mechanisms:** pipeline, authorization · **levels:** federal
- **lead_thesis:** ceiling − obligated is the cash still orderable without a
  new competition; a fresh multi-award seat for a small cap is latent upside
  that headlines mis-price both ways. A **feature** (capacity) on other events, not a trigger.
- **lead_time:** 0–36 months (no date)
- **tickers:** LDOS, SAIC, CACI, BAH, WYY, TLS, BBAI, DLHC
- **materiality_basis:** Leidos Alliant 2 seat `CONT_IDV_47QTCK18D0008_4732`:
  43 orders, **$3.85B base+options vs $2.44B obligated** → $1.4B headroom =
  0.10 of LDOS cap over years; SEWP V `NNG15SC03B` (one holder): 1,408 orders,
  $1.40B vs $1.09B. Trap: BigBear.ai GFIM "up to $165M" (0.09 of cap) shows
  $3.9M obligated.
- **signal_sketch:** `headroom = Σ(ceiling − obligated)/cap` monthly (one
  `gov_pipeline` row per holder-IDV); multiply pipeline/recompete magnitudes by
  `1 + min(1, headroom)`; flag ceiling-only headlines (obligated/ceiling < 10% at 90 d) as `−0.5` fades.
- **ladder_fit:** none as trigger; L4 tool input `idv_headroom(piid)`; L2 only for a new seat to a sub-$2B holder with ceiling ≥ 25% of cap
- **scores:** lead 3 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 5 → **29 → P1**
- **validation:** 12-mo forward return of small-cap holders sorted by
  headroom/cap controlling for momentum 12-1; CAR around seat-award dates;
  CAR(0, +60) fade test for ceiling-only headlines.
- **verified:** yes 2026-09-11 (both `idvs/amounts` calls returned totals; `awards/` returned the SEWP V GWAC record)
- **caveats:** no explicit vehicle-level ceiling field (children base+options
  only counts placed orders; true program ceilings are on GSA/NASA pages);
  keyword search for vehicle names is unreliable ("ALLIANT 2" returned junk —
  use PIID patterns / holder lists); multiple-award ceilings are shared.

## P1 — `acq_gateway_forecast` — GSA gov-wide Forecast of Contracting Opportunities (27, unverified)

- **endpoint:** `https://acquisitiongateway.gov/forecast` (Angular SPA; bundle
  names backend `ag-backend-v3.prod.dxcore.dx.mcaas.fcs.gsa.gov`, paths `/api/`,
  `api/v3.0/export`); `forecast.gsa.gov` DNS is retired. Hosts GSA, HHS, VA TAC
  and others since 2025-10-01.
- **mechanisms:** pipeline, recompete_risk · **tickers:** MMS, CNDT, ICFI, DLHC, BAH, LDOS, SAIC
- **lead_thesis / signal / ladder:** as `dhs_apfs` — one export now covers the
  civilian health-IT buyers (VA, HHS/CMS) where MMS, CNDT, DLHC carry material
  contracts (VA CMOP vs DLHC → 1.35; CMS call-center recompetes vs CNDT $216M → > 1).
- **scores:** lead 5 · uniqueness 3 · materiality 3 · cleanliness 3 · build_cost 2 → **27 → P1**
- **verified:** no — HTML shell loads, backend host does not resolve from
  here, export route undiscovered, no browser available. Confirming this API
  is the highest-value follow-up in the chapter: it would replace four agency records.
- **caveats:** undocumented, probably session/CSRF-bound backend; VA's own FCO and HHS's old page are gone or login-walled.

## P1 — `dod_component_forecasts` — Army LRAF / Navy LRAE / AF forecast / SOCOM notices (27, unverified)

- **endpoint:** `osbp.army.mil/Resources/Army-Long-Range-Acquisition-Forecasts`;
  `secnav.navy.mil/smallbusiness/Pages/lrae.aspx`; `navair.navy.mil/LRAF`;
  `airforcesmallbiz.af.mil/Small-Business/Business-Opportunities/`; command
  forecasts as SAM.gov Special Notices (MARFORSOC 2026-09-10; NAWCAD-PAX LRAF notice `e7dffb10…`)
- **mechanisms:** pipeline, recompete_risk · **tickers:** VVX, KBR, KTOS, MRCY, ATRO, VTSI, CTM, OPXS
- **lead_thesis:** DoD is 60%+ of federal contract $; component forecasts are
  the only pre-solicitation view of Army/Navy/AF services + sustainment where
  sub-$5B names are incumbents (award-side comparables: V2X LOGCAP orders
  $100M–$1B vs VVX $2.7B → 0.04–0.4; Accenture $480M JETMS vs ACN → 0.006).
- **scores:** lead 5 · uniqueness 4 · materiality 3 · cleanliness 2 · build_cost 1 → **27 → P1**
- **verified:** no — `.mil` hosts fail DNS / 403 non-browser clients; SECNAV
  renders links client-side. The SAM.gov special-notice channel **is** verified and is the practical ingestion route.
- **caveats:** scattered xlsx/pdf per command; small-business orientation (set-asides irrelevant to listed names).

## P1 — `idiq_task_orders` — task/delivery orders under IDIQs (27)

- **endpoint:** `POST api.usaspending.gov/api/v2/idvs/awards/ {award_id, type:'child_awards'}`; `spending_by_award` with `award_type_codes ['C','A']`
- **mechanisms:** award, outlay · **lead_time:** 0 to −30 d (FPDS lag; trailing)
- **lead_thesis:** GWAC task orders are cash events invisible in press —
  civilian agencies announce nothing and DoD only at ≥ $7.5M; for a small-cap
  holder a $50M order is 10%+ of cap and appears only here or as a SAM award notice.
- **materiality_basis:** Leidos Alliant 2 children: DOJ ESA V $626.8M
  (2020–2027), DHS HEITSS $329.3M (2023–2030), Army $235.2M (2020–2026) → 0.02–0.05 of LDOS each; WYY's CWMS orders → 0.5–0.8 each.
- **signal_sketch:** first-seen order with mapped recipient, `e = obligated/cap` → `+min(1, e/0.1)` (decay 20 d); feeds re-win detection for the recompete calendar.
- **pipeline_fit:** existing `gov_contracts(source='usaspending_task_order')` · **ladder_fit:** L2 at e ≥ 2%, L3 at e ≥ 10%
- **scores:** lead 2 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 5 → **27 → P1**
- **validation:** CAR(−1, +10) around first-seen date for e ≥ 2% orders to sub-$5B recipients; compare with the SAM award-notice date to learn which channel (if either) the market reacts to.
- **verified:** yes 2026-09-11 (43 Leidos Alliant 2 child orders with PoP dates)
- **caveats:** trailing; obligation ≠ order ceiling; pagination.

## P1 — `sam_opportunities_api` — SAM.gov Get Opportunities Public API v2 (26, unverified)

- **endpoint:** `GET https://api.sam.gov/opportunities/v2/search?api_key=KEY&postedFrom=MM/dd/yyyy&postedTo=…&ptype=r|p|o|k|a|s|u&ncode=NAICS&limit=1000`
  (docs `open.gsa.gov/api/get-opportunities-public-api/`)
- **access:** free key from a SAM.gov user account (Account Details) — **not**
  api.data.gov: `api_key=DEMO_KEY` → HTTP 404, `content-length: 0` on both
  `/opportunities/v2` and `/prod/opportunities/v2`; no key → 404. No account was created.
- **mechanisms / tickers / signal / pipeline:** as `sam_opportunities_bulk`;
  the API is for incremental pulls and the ladder tool, the bulk file for scans.
  `award.awardee.ueiSAM` makes award notices the cleanest mapping in the chapter.
- **scores:** lead 4 · uniqueness 3 · materiality 3 · cleanliness 3 · build_cost 3 → **26 → P1**
- **caveats:** daily quota by role (third-party docs: ~10/day public, 1,000/day
  registered non-federal, 10,000 federal); 1-year max window; description is a link; key rotates with the account.

## P1 — `gao_bid_protests` — GAO bid-protest docket + decisions (25)

- **endpoint:** `https://www.gao.gov/legal/bid-protests/search?processed=1`
  (docket: past 12 months, "updated once a day"); decisions at `gao.gov/products/b-XXXXXX.N`
- **access:** free, but Akamai returns **403 to curl/WebFetch even with browser headers** — needs a real browser session or a reader proxy (build_cost 2)
- **measures:** B-number (+ .N supplements), protester, agency, solicitation/contract
  number, filed date, decision due date, status (Sustained / Denied / Dismissed / Withdrawn), decision text
- **mechanisms:** recompete_risk, award · **lead_time:** 0–100 days (statutory)
- **lead_thesis:** a filing triggers the CICA stay (cash to the awardee stops);
  a sustained protest (~15% of merit decisions, ~50% "effectiveness" including
  corrective action) re-opens the award — bearish the awardee, bullish the
  protester when either is a small listed name.
- **tickers:** WYY, TLS, DLHC, VVX, KBR, LDOS, SAIC, CACI, BAH
- **mapping:** protester → resolver; awardee via solicitation number → SAM award notice / PIID → recipient
- **materiality_basis:** docket sample 2026-09-11 (via proxy): `B-423829.2/.3/.5/.7`, `B-424214.3`, statuses Sustained/Denied/Dismissed. Materiality inherits the award: sustained on a $100M WYY award (0.78) is existential; on a Leidos $100M award 0.007.
- **signal_sketch:** filing `−0.3·min(1, e/0.1)` awardee / `+0.2·e` listed protester; Sustained → `−1·min(1, e/0.1)` / `+1`; Denied/Dismissed → unwind to `+0.3`; decay 30 d; lands in `security_sentiment(source='gao_protest')` joined to `gov_pipeline` by solicitation number
- **ladder_fit:** `data_landed L3: "GAO protest {status}: B-{n} {protester} vs {agency} on {solicitation} — awardee {ticker} (${award}M, {pct}% of cap)"` for Sustained decisions and for filings touching a sub-$5B listed name; L2 otherwise
- **scores:** lead 3 · uniqueness 4 · materiality 3 · cleanliness 3 · build_cost 2 → **25 → P1**
- **validation:** CAR(−1, +10) around filing and around decision for mapped
  awardees (Sustained vs Denied/Dismissed) and protesters vs controls, e ≥ 2%;
  GAO's annual bid-protest report supplies the base rates for the prior.
- **verified:** yes 2026-09-11 (docket content seen through a public reader proxy after direct 403s)
- **caveats:** 12-month docket only; most dismissals (corrective action) are
  unpublished → outcome censoring; COFC protests not covered; solicitation→awardee join required.

## P1 — `dod_contract_announcements` — DoD daily $7.5M+ contract announcements (22)

- **endpoint:** RSS `https://www.war.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=400&Site=945&max=10`
  (defense.gov 301s to war.gov — the Department was renamed); articles
  `war.gov/News/Contracts/Contract/Article/{id}/contracts-for-{mon}-{d}-{yyyy}/`
- **access / cadence:** free; RSS works for curl, article/index HTML is 403 to
  non-browser clients · every business day ~17:00 ET (RSS pubDate 21:00 GMT), after the close
- **measures:** prose per award: vendor + city, amount (ceiling or obligation), type, purpose, completion date, bids received / sole source, funds obligated at award, contracting activity, **PIID**
- **mechanisms:** award, outlay · **lead_time:** 0 (overnight drift)
- **lead_thesis:** published after the close → first tradable reaction is the
  next open (drift for small caps with USACE/Army/Navy awards; noise for primes).
  Main role here: **confirmation** — the PIID closes a forecast/recompete row — and the ch06 outlay link.
- **tickers:** ORN, VVX, KTOS, ATRO, OPXS, VTSI, LMT, GD, RTX, NOC, ACN
- **materiality_basis:** 2026-09-10 issue, 13 items: EY $990M DFAS audit
  (private); Accenture Federal $480.4M JETMS → 0.006 of ACN; Harper
  Construction $223.6M and Manson $22.8M USACE (private); Lockheed RMS $17.4M →
  0.00015 of LMT. The material class (ORN $86.3M → 0.13; GLDD $219M) is announced here the same day.
- **signal_sketch:** parse items → `(vendor, amount, obligated_now, agency, PIID, competed, completion)`; `e = amount/cap` → `+min(1, e/0.1)` dated next trading day (decay 10 d); modification ×0.5; sole-source ×1.2; lands in `gov_contracts`; PIID join flips a recompete window on re-win.
- **ladder_fit:** L2 at e ≥ 2%; L3 at e ≥ 10% or when the award closes a recompete window for a *different* incumbent (a loss)
- **scores:** lead 2 · uniqueness 2 · materiality 3 · cleanliness 5 · build_cost 3 → **22 → P1**
- **validation:** CAR(+1, +5) next-open entry for sub-$5B vendors with e ≥ 2%;
  reconcile against Quiver `gov_contracts` (already scored at weight 0.5) to
  measure whether the KB feed lags this by days — if it does, this is the faster source for the same signal.
- **verified:** yes 2026-09-11 (RSS items for Sept 4/8/9/10 2026; article body with amounts, PIIDs and bid counts read via a public reader proxy)
- **caveats:** prose parsing; "maximum value" vs "obligated at time of award"
  ambiguity; $7.5M floor; no civilian equivalent; HTML needs a browser session; URLs may move again after the rename.

## P2 — `other_agency_forecasts` — VA FCO, State, Treasury, DOT, USDA, ED pages (19, unverified)

- **endpoint:** VA `vendorportal.ecms.va.gov/evp/fco/EntireVA.aspx?Type=Complete`
  (search form; `ReportViewer.aspx` returns the vendor-portal login); State
  `state.gov/procurement-forecast/` (returned "Exception: forbidden"); Treasury
  FY26 page (HTML, no table/xlsx found); DOT / USDA / HHS pages 403 to non-browser clients
- **lead_thesis:** VA is the one that matters (DLHC 1.35 on CMOP; MMS, CNDT,
  ICFI); since FY26 VA TAC and HHS post to `acq_gateway_forecast`, so this is the residual.
- **scores:** lead 4 · uniqueness 2 · materiality 2 · cleanliness 2 · build_cost 1 → **19 → P2**
- **verified:** no (reasons above) · **ladder_fit:** none until verified

---

# Research-ladder fit: which notices become events, and the missing L4 tools

**Events (`data_landed`)** — emit only when a row maps to a ticker *and*
`e = value / market_cap` clears a floor, so the $1/day budget is spent on
the small-cap tail, not on Leidos:

| Source | L2 (context) | L3 (Opus tool run) |
|---|---|---|
| `usaspending_recompete_calendar` | 1% ≤ e < 5% | e ≥ 5% |
| `dhs_apfs`, `nasa_acq_forecast`, `doe_osbp_forecast` | mapped row, band ≥ $50M / R4 | "Over $100M" / R6 and cap < $5–10B |
| `sam_opportunities_bulk` award notices | e ≥ 2% | e ≥ 10% |
| `gao_bid_protests` | mapped filing | Sustained, or filing touching a sub-$5B name |
| `dod_contract_announcements` | e ≥ 2% | e ≥ 10%, or a loss closing another incumbent's window |

**L4 tools** (read-only, same shape as `usaspending_awards` in
`src/research/ext_tools.py`: docstring with `Args:`, `th_*.acquire()` throttle,
`MAX_ROWS`, `_js`/`_err` returns):

```python
def sam_opportunities(query: str, naics: str = "", ptype: str = "r,p,o,k,a", days: int = 90) -> str:
    """SAM.gov notices matching `query` (keyword / Sol# / incumbent contract #) and/or a NAICS,
    posted in the last `days` days (<= 365), newest first; awardee + amount on award notices."""
def agency_forecasts(incumbent_or_keyword: str) -> str:
    """Cached DHS APFS / DOE / NASA forecast rows naming this incumbent (fuzzy) or keyword:
    title, dollar band, NEW/REC, incumbent contract #, anticipated solicitation + award dates."""
def usaspending_recompetes(recipient: str, months_ahead: int = 18) -> str:
    """Contracts held by `recipient` whose PoP (incl. options) ends within `months_ahead` months:
    PIID, agency, obligated $, potential end date, $ as % of market cap."""
def idv_headroom(piid: str) -> str:
    """IDIQ/GWAC seat headroom from USAspending idvs/amounts: children base+all-options value
    minus obligations, order count, last date to order."""
```

`sam_opportunities` is the one that changes the ladder's behaviour: an L3 run
on a recompete-window event can today only see past awards; with it the model
can check whether the recompete is already solicited, whom the set-aside
excludes, and whether an award notice already closed the window. It needs the
SAM.gov key (`sam_opportunities_api`). The other three read the `gov_pipeline`
table the loaders would populate — no network calls.

# Caveats (chapter-wide)

- **Materiality lives in the tail, and the tail is under-mapped.** Verified
  forecast rows name primes far more often than small caps (APFS: Leidos, CACI,
  GDIT, SAIC, Sikorsky); the material cases (WYY, DLHC, ORN) were found by
  starting from the ticker and querying USAspending. The build must map *from
  the KB universe outward* (ticker → UEI/parent → contracts → expiring PoP).
  And the universe has holes: **GLDD (Great Lakes Dredge & Dock) is not in
  `securities`** despite being a top USACE recipient ($219M Sabine-Neches `W912HY24C0016`).
- **Bands, not numbers.** APFS, NASA and DOE publish value bands; "Over $100M"
  has no ceiling. Use band midpoints with a floor and treat `e` as ordinal.
- **Ceilings are not cash.** IDIQ ceilings and "up to $X" headlines (BBAI GFIM
  $165M vs $3.9M obligated) must be scored on obligations; `idiq_ceiling_headroom` is a feature, never a trigger.
- **Dates slip.** Anticipated award dates move by quarters; the recompete
  calendar's `potential_end` is firmer than any forecast date. Diff on every snapshot; none of the forecast sources keep an archive.
- **Bot-blocking is the real build cost.** GAO, war.gov article HTML, `.mil`
  forecast hosts, DOT/USDA/HHS pages all refuse non-browser clients; the SAM.gov
  API refuses `DEMO_KEY`. A headless browser or a SAM.gov account is a prerequisite for three P1 sources.
- **Crowding.** GovWin/Deltek and Bloomberg Government index every forecast
  and SAM notice for sales teams; the edge claim is only that equity holders of
  sub-$5B contractors do not price it — which is what the validation designs test.
- **Two-sided by construction.** A recompete event closes only on re-win
  resolution (award notice / new PIID); an unclosed window at `potential_end` + 120 d is a bridge, not a loss.
