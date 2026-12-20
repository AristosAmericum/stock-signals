# Chapter 6 — Payments + Outlays (the confirmation layer)

Chapters 01–05 read money BEFORE it moves (budget line → pipeline → award). This
chapter reads the cash after it moves and does two jobs:

1. **Validate** the upstream signals — did the appropriation / award actually turn
   into payments to the mapped vendor, and how fast?
2. **Accelerate** — payments running ahead of or behind plan are a revenue nowcast
   that lands 1–2.5 months before the vendor reports the quarter.

Every source here is post-award by construction, so on the spec §5 rubric (`lead`
is scored against the award) nothing reaches P0. **Convention for this chapter:**
`lead = 2` when the cadence lets the series front-run the recipient's next
earnings print by ≥ 1 month, `lead = 1` otherwise. The ranking that matters is
therefore the composite *within* the chapter, and the honest headline is: 12 × P1,
2 × P2, 0 × P0. The top four (USAspending award outlays, CA Open FI$Cal vendor
files, CMS MA enrollment, state MCO plan enrollment) are the ones worth a study.

**Frequency is the whole game.** Monthly data revealed ≤ 30 days after month-end is
usable before earnings (2 of 3 months of a quarter are known before the print).
Daily data (DTS) is only usable at sector level. Annual data (CMS provider files,
~20-month lag) is validation/mapping only, never a nowcast.

Manifest: [`manifests/06-outlays.sources.yaml`](./manifests/06-outlays.sources.yaml)
(14 records, every §6 field, all endpoints fetched 2026-09-11). Mapping chain,
materiality formula and fiscal calendars: see `00-cross-cutting.md` — not repeated.

## Universe (who the cash reaches)

Market caps from the KB (`securities.market_cap`, Aug-2026 snapshot).

| Channel | Listed recipients (cap) | Best confirmation source |
|---|---|---|
| Federal services / BPO | MMS $2.9B · CNDT $0.2B · SAIC $4.3B · CACI $10.3B · BAH $8.0B · LDOS $13.5B · PSN $5.6B · VVX $2.7B · KBR $4.2B | USAspending award outlays (civilian agencies report File C outlays; DoD does not) |
| Defense hardware | HII $11.2B · GD $94.6B · LMT $118B · NOC $74B · LHX $55B · KTOS $10.2B · MRCY $6.8B · AVAV $8.5B | MTS Table 5 (Navy/AF/Army procurement, RDT&E) + DTS "DoD – misc"; NOT File C |
| Medicare Advantage / Part D | UNH $364B · HUM $43B · CVS $125B · ELV $84B · CNC $30B · ALHC $4.5B · CLOV $2.6B | CMS monthly enrollment by contract (parent org) + DTS first-business-day HI+SMI |
| Medicaid MCOs | CNC · MOH $10.1B · ELV · UNH · CVS · HUM | State plan-level enrollment (CA/TX/FL) + Medicaid.gov monthly + DTS/MTS Medicaid grants |
| Post-acute (hospice, home health) | CHE $5.8B · EHAB · ADUS $1.8B · PNTG $1.2B · AVAH $1.7B · HUM (CenterWell) · UNH (Amedisys) | CMS provider payment files (annual — mapping/validation only) |
| Dialysis | DVA $13.4B · FMS $12.9B | CMS dialysis facilities (chain patient counts) — weak |
| State IT / corrections / roads | TYL $11.8B · GEO $3.9B · CXW $2.9B · GVA $6.4B · STRL $26B · JCI $88B | State checkbooks (CA bulk; NY export; TX/OH/FL dashboards) |

**Mechanism legend:** `outlay` (payments accelerating/decelerating vs plan — trailing;
confirmation and revenue-surprise use) · `recompete_risk` (obligated-but-not-outlaid
balance running out with the period of performance) · `award` (DoD announcements
as the join key only).

---

# Registry (sorted by composite; P1 → P2)

## P1 (26) — `usaspending_award_outlays_api` — USAspending award-level outlays + per-period File C

- **endpoint:** `POST /api/v2/search/spending_by_award/` (field `Total Outlays`, sortable) · `GET /api/v2/awards/{id}/` (`total_obligation`, `total_outlay`, `period_of_performance`, parent recipient) · `POST /api/v2/awards/funding/` (per `reporting_fiscal_year/month`: `federal_account`, `transaction_obligated_amount`, `gross_outlay_amount` = FYTD-cumulative) · `GET /api/v2/references/submission_periods/` (reveal dates) — all on `https://api.usaspending.gov`
- **access / cadence:** free, anonymous JSON POST · monthly; month *m* revealed ~30 days after month-end (Jul-2026 = FY26 P10 revealed 2026-09-01), quarter-end periods ~45 days
- **history:** File C since FY2017; quarterly to ~FY2020, monthly since
- **measures:** cumulative outlays per award; FYTD-cumulative gross outlay per award × TAS × object class × program activity per period; obligations per period; recipient UEI + parent
- **mechanisms:** outlay, recompete_risk · **levels:** federal
- **lead_thesis:** outlays are the invoices the government paid = recognized revenue (cost-plus/T&M) or milestone revenue (FFP); trailing-90-day outlay YoY nowcasts federal revenue growth 1–2 months before the print; obligated-not-outlaid ÷ burn = runway → an expiring/under-funded contract shows up before the period-of-performance end.
- **tickers:** MMS, SAIC, CACI, LDOS, BAH, PSN, VVX, KBR, CNDT (civilian-heavy first); GD, LHX, HII only for their civilian/other-agency work
- **mapping:** recipient UEI + `parent_recipient_name` → chapter 00 chain; children (`MAXIMUS FEDERAL SERVICES, INC.`, `MAXIMUS EDUCATION LLC`) roll up by parent UEI
- **materiality_basis:** MMS (cap $2.93B): CMS contact-center contract `75FCMC22C0038` obligated $2,779.7M / outlaid $2,583.2M through FY26 P10; FY26 FYTD outlays $620.3M ≈ 21% of cap, ~12% of revenue → a ±10% swing ≈ 2% of cap. CNDT ($216M): any $50M/yr contract = 23% of cap. GD ($94.6B): a $1B swing = 1%. → materiality 3
- **signal_sketch:** see "The acceleration signal" below (worked with real numbers).
- **pipeline_fit:** `gov_outlays('federal','US','HHS-CMS','MAXIMUS FEDERAL SERVICES, INC.','MMS','2026-07', 47.69e6,'usaspending_file_c')` — one row per award × period delta; ticker-level signal → `security_sentiment`
- **ladder_fit:** `data_landed L2: "Federal outlays to {ticker} {±X}% YoY (trailing 90d, ${A90}M); obligated-not-outlaid runway {N} months"` only when |YoY| > 25% and A90×4 > 2% of cap, or runway < 3 months on a contract > 5% of revenue; else none
- **scores:** lead 2 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 4 → **26 → P1**
- **validation:** lead-lag: ~60 mapped federal-services tickers, quarterly outlay growth (monthly deltas re-binned to the vendor's fiscal quarter) vs next reported revenue growth and vs a surprise proxy (reported − trailing-4q trend) from EDGAR XBRL `companyfacts` (`Revenues` / `RevenueFromContractWithCustomerExcludingAssessedTax`), FY2021–FY2025 (~1,000 vendor-quarters), by materiality bucket (outlays/revenue > 30%, 10–30%, < 10%); pass Spearman ρ > 0.3 in the top bucket, sign agreement > 60%. Event study: CAR(−5,+20) around `submission_reveal_date` for top vs bottom quintile of trailing-90d outlay YoY (cap < $10B) vs matched controls; pass spread > 1.5%, t > 2, ≥ momentum 12-1. Recompete leg: low-runway incumbents, CAR from PoP end −90d to +30d split by re-win.
- **verified:** yes 2026-09-11
- **caveats:** DoD File C outlays are sparse — HII's DDG-51 contract `N0002416C2116` shows $12.8B obligated and **$26.0M** outlays (27 rows); use MTS/DTS for defense. `gross_outlay_amount` is FYTD-cumulative (diff within FY; Oct row is its own value; negative deltas = corrections). Rows are per TAS × object class × program activity (sum per period). No per-recipient outlay rollup endpoint (`spending_by_category/recipient` returns `total_outlays: null`) → paginate `awards/funding` per award or use the bulk File C download.

## P1 (26) — `ca_open_fiscal_vendor_txns` — California Open FI$Cal monthly vendor transaction files

- **endpoint:** pointer `https://adwoutputfilesadlsstore.blob.core.windows.net/transparency/MonthlyVendorTransactionPointer/MonthlyVendorTransactionPointer.csv` → `…/MonthlyVendorTransactionFiles/Vendor_FY{yy}P{pp}.csv` (`Vendor_FY25P11.csv` = May 2026, 127 MB; HTTP Range works); by-department variant via `open.fiscal.ca.gov/dept_vendor_transaction.html`
- **access / cadence:** free direct download · monthly; May-2026 uploaded 2026-08-01 (~2-month lag); history re-uploaded on each refresh
- **history:** Jul 2015 → present, 119 files (4 MB → ~130 MB each)
- **measures:** one row per transaction: department, `accounting_date`, `accounting_period`, `VENDOR_NAME`, account category, fund, program, `monetary_amount` — e.g. `CONDUENT STATE & LOCAL SOL INC`, Office of Systems Integration, 2016-07-31, $1,712,904.73
- **mechanisms:** outlay, recompete_risk · **levels:** state
- **lead_thesis:** the largest state buyer, vendor-named, monthly: a revenue nowcast for Medi-Cal plans, IT/BPO, corrections health and road builders 1–2 months before their quarter; a stream that stops is a contract transition realized.
- **tickers:** CNC (Health Net), MOH, CNDT, MMS, TYL, GVA, STRL, DVA, JCI, GEO, CXW, ELV
- **mapping:** `VENDOR_NAME` → `src/data/resolve.py` + alias table for subsidiaries/DBAs
- **materiality_basis:** Molina Healthcare of California ~0.6M members (Jul-2026: San Diego 244,222, Sacramento 62,319, + LA/Inland Empire/Imperial) × ~$4k/yr ≈ $2.5B/yr ≈ 25% of MOH cap; CNDT: one $50M/yr CA contract = 23% of cap → materiality 3
- **signal_sketch:** per alias group → ticker: monthly Σ amount by `accounting_period`; trailing-3-month sum YoY; z vs trailing-3y; drop refund/pass-through categories; `tanh(YoY/0.2)`; dated on `UploadDate`
- **pipeline_fit:** `gov_outlays('state','CA', department, VENDOR_NAME, ticker, '2026-05', amount, 'ca_open_fiscal')`
- **ladder_fit:** none (KB table; a future `kb_tools` reader exposes it to the ladder)
- **scores:** lead 2 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 4 → **26 → P1**
- **validation:** lead-lag CA payments YoY (3-mo) vs next-quarter revenue growth for the ~12 mapped tickers, FY2016–FY2025 (~450 ticker-quarters); pass ρ > 0.3 where CA share > 10% of revenue (MOH, CNDT). Event study around upload dates — expect null; the lead-lag is the test.
- **verified:** yes 2026-09-11 (pointer + FY16P01 rows incl. CONDUENT + FY25P11 rows via Range)
- **caveats:** ~8 GB history, regenerated wholesale; `accounting_date` ≠ cash date; capitation rows are grants (flag by category); ALL-CAPS abbreviated names; CA FY Jul–Jun (P11 = May).

## P1 (26) — `cms_ma_enrollment_monthly` — CMS Medicare Advantage / Part D enrollment by contract

- **endpoint:** index `cms.gov/…/monthly-enrollment-contract` → month page `…/enrollment-contract-2026-08` → `https://www.cms.gov/files/zip/monthly-enrollment-contract-august-2026.zip` (`Monthly_Report_By_Contract_2026_08.csv`: Contract Number, Organization Type, Plan Type, Organization Name, **Parent Organization**, MAOnly, PartD, Enrollment)
- **access / cadence:** free zip/CSV · monthly, posted ~7th–10th FOR that month (Aug file dated 2026-08-07)
- **history:** by-contract zips from 2007
- **measures:** enrollment per contract with parent org; cells < 11 suppressed
- **mechanisms:** outlay · **levels:** federal
- **lead_thesis:** MA capitation = members × benchmark PMPM; monthly membership by parent nowcasts MA premium revenue (≥ 50% of revenue for HUM/ALHC/CLOV) 1–2 months before the quarter; the DTS first-business-day HI+SMI withdrawal is the cash-side cross-check.
- **tickers:** UNH, HUM, CVS, ELV, CNC, MOH, ALHC, CLOV
- **mapping:** Parent Organization → ticker (hand table; merged parents like `Elevance Health, Inc. & BCBSMA & BCBSRI & BCBSVT` need a rule)
- **materiality_basis:** Aug-2026 vs Aug-2025, MA-only (Local/Regional CCP, PFFS, MSA; PDP excluded): ALHC 296,228 vs 226,182 (**+31.0%** ≈ +$1.0B revenue on a $4.5B cap); CLOV +47.0%; HUM 7,201,837 vs 5,808,333 (+24.0%); UNH 9,336,283 vs 10,219,007 (−8.6%); ELV −15.7%; CNC −5.5%; MOH +2.1%; CVS −0.4%; total MA 35,941,076 (+2.7%) → materiality 4
- **signal_sketch:** per parent: MA-only m/m and YoY; surprise = m/m − trailing-6-month mean (January = AEP step, model separately); z vs own history; `tanh(z/2)` dated on posting date; cross-check DTS HI+SMI first-business-day YoY (Apr-1-2026 $45,572M vs Apr-1-2025 $41,569M = +9.6%)
- **pipeline_fit:** `commodity_series`-style panel (source `cms_ma_enrollment`, series = parent, unit members) per the July catalog; signed per-ticker value → `security_sentiment`
- **ladder_fit:** none
- **scores:** lead 2 · uniqueness 2 · materiality 4 · cleanliness 5 · build_cost 5 → **26 → P1**
- **validation:** lead-lag is mechanical (expect ρ > 0.5 vs XBRL MA premium revenue, 2010–2025). The trading test is CAR(−1,+5) around the posting date for top/bottom-decile m/m surprise vs other parents; pass spread > 1%, t > 2. H0 (no edge) is the likely result — the sell side tracks this file.
- **verified:** yes 2026-09-11 (Aug-2026 + Aug-2025 zips parsed, 968 / 983 rows)
- **caveats:** widely followed; Enrollment mixes PDP/employer contracts → filter Organization Type; parent labels shift with M&A (re-map by contract number); membership ≠ revenue (risk scores, Stars).

## P1 (25) — `state_mco_plan_enrollment` — State Medicaid managed-care enrollment by plan (CA / TX / FL)

- **endpoint:** CA CKAN `data.chhs.ca.gov/api/3/action/package_show?id=medi-cal-managed-care-enrollment-report` → CSV `…/open-data-portal-managed-care-enrollment-count-july-2026.csv` (Enrollment Month, Plan Type, County, Plan Name, Count of Enrollees; 31,372 rows 2007-01 → 2026-07) · TX `hhs.texas.gov/sites/default/files/documents/mco-enrollment-by-sda-prelim.xlsx` ("HHSC Forecasting, May 2026"; Molina Healthcare of Texas, Superior, Wellpoint, Aetna, Community Health Choice) · FL `ahca.myflorida.com/…/medicaid-monthly-enrollment-report.html` (`ENR_YYYYMM.xls`, latest `ENR_202607`)
- **access / cadence:** free · CA ~6 weeks after month; TX prelim ~3 months; FL ~6 weeks
- **history:** CA 2007 →; TX SFY2022 →; FL 2015 →
- **measures:** enrollees per plan × county/region × month; CA also publishes capitation rates by plan model
- **mechanisms:** outlay, recompete_risk · **levels:** state
- **lead_thesis:** plan members × capitation rate = monthly Medicaid revenue per parent per state 1–2 months before the print; a step change is a chapter-04 re-procurement taking effect.
- **tickers:** MOH, CNC, ELV, CVS, UNH, HUM
- **mapping:** plan name → parent hand table (Health Net/CalViva → CNC; Molina → MOH; Superior → CNC; Wellpoint & Simply → ELV; Sunshine → CNC; Aetna Better Health → CVS; UHC Community Plan → UNH; Humana Healthy Horizons → HUM)
- **materiality_basis:** MOH (cap $10.1B): CA rows above ≈ 0.6M members ≈ $2.5B/yr ≈ 25% of cap; the Jan-2024 CA re-procurement moved hundreds of thousands of members between Health Net and Molina in one month → materiality 4
- **signal_sketch:** per (state, parent): m/m and YoY; transition detector |m/m| > 10% on a plan > 100k members → ±1 gainer/loser event; run-rate Σ members × capitation → revenue nowcast; `tanh(YoY/0.1)`
- **pipeline_fit:** `commodity_series`-style panel (state|plan, members); transition events → `security_sentiment(±1, detail='CA Medi-Cal Jan-2024: Health Net −X, Molina +Y')`
- **ladder_fit:** `data_landed L2: "{state} Medicaid plan enrollment: {plan} ({ticker}) {±X}% m/m ({N} members)"` when |m/m| > 10% on a plan > 100k members; else none
- **scores:** lead 2 · uniqueness 3 · materiality 4 · cleanliness 5 · build_cost 2 → **25 → P1**
- **validation:** lead-lag: per parent, Σ CA+TX+FL plan members (~35% of listed-MCO Medicaid membership) YoY vs next-quarter Medicaid premium revenue growth (XBRL) 2016–2025 (~200 parent-quarters); pass ρ > 0.4. Event study on the first file showing a > 10% plan step, gainer vs loser vs matched MCO control; n ≈ 15 transitions — descriptive.
- **verified:** yes 2026-09-11 (CA rows through 2026-07; TX xlsx plan names read; FL file list seen, not parsed)
- **caveats:** three formats and ~10 more states needed (OH, MI, WA, NY, IL, GA…); plan renames; county splits; capitation annual and risk-adjusted; TX prelim overwritten in place — archive every pull.

## P1 (25) — `cms_hospice_hha_provider_payments` — CMS hospice / home-health Medicare payments by provider (annual)

- **endpoint:** hospice `https://data.cms.gov/data-api/v1/dataset/4e73f1b5-82cb-4682-8ad2-28493f0b6840/data?size=2000&keyword=VITAS` · home health `…/dataset/43ef03ce-2b60-40a8-958e-146195b5fec7/data?size=2000&keyword=ENHABIT` · ownership: Hospice All Owners `e983965e-…`, HHA All Owners `fc009b2d-…` · catalog `data.cms.gov/data.json`
- **access / cadence:** free JSON (size ≤ 5000, `keyword`/`filter`) · annual; FY2024 posted 2026-08-11 (~20-month lag)
- **history:** 2014–2024
- **measures:** per provider: beneficiaries, episodes, days, charges, allowed, `TOT_MDCR_PYMT_AMT`, standardized payment, case mix; national FY2024 hospice Medicare payments $27,688,802,062
- **mechanisms:** outlay · **levels:** federal
- **lead_thesis:** none — the audited ground truth for chain mapping and each operator's Medicare share; it validates whether any monthly proxy tracks realized payments.
- **tickers:** CHE (VITAS), EHAB, ADUS, PNTG, AVAH, HUM (CenterWell), UNH (Amedisys)
- **mapping:** `PRVDR_NAME` keyword → chain; Addus/Pennant use local brands → roll up via All Owners
- **materiality_basis:** FY2024 Medicare payments — VITAS 32 providers **$1,409.8M** / 73,632 benes (24% of CHE cap); Amedisys hospice $580.4M + HHA $810.2M; Enhabit hospice $183.6M + HHA $444.9M; CenterWell HHA $603.5M; Aveanna HHA $86.9M (5% of AVAH cap); private comps Gentiva $954.0M, Compassus $495.5M, BAYADA HHA $353.0M → materiality 3
- **signal_sketch:** none as a signal; chain totals → Medicare-share weights for the DTS/MTS baskets and a FY-over-FY sanity check of reported revenue
- **pipeline_fit:** `gov_outlays('federal','US','HHS-CMS-Medicare', chain, ticker, 'FY2024', amount, 'cms_pac_provider')`
- **ladder_fit:** none
- **scores:** lead 1 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 5 → **25 → P1** (the composite overstates it — annual, 20-month lag; mapping/validation use only)
- **validation:** dependent variable, not a predictor: chain Medicare payment growth FY→FY vs reported segment revenue growth (XBRL); expect ρ > 0.8 for CHE/EHAB as a mapping-quality check.
- **verified:** yes 2026-09-11 (VITAS 32; ENHABIT 57/139; AMEDISYS 82/175; CENTERWELL 226; AVEANNA 44 rows)
- **caveats:** FFS only (MA hospice carve-in/VBID); names vary by CCN; Addus/Pennant invisible by name; suppression.

## P1 (24) — `usaspending_file_c_account_download` — Custom Account Data (File C) monthly bulk

- **endpoint:** `POST https://api.usaspending.gov/api/v2/download/accounts/` `{account_level, filters:{fy, period|quarter, submission_types:['award_financial'], agency…}, file_format}` → async job; `GET /api/v2/download/status/?file_name=…`; agencies `POST /api/v2/bulk_download/list_agencies/ {type:'account_agencies'}`
- **access / cadence:** free · same monthly reveal calendar; monthly full DB dumps also exist
- **history:** FY2017 → (quarterly to ~FY2020, monthly after)
- **measures:** File C per award × TAS × object class × program activity × DEFC: `transaction_obligated_amount`, `gross_outlay_amount_FYB_to_period_end`; Files A/B in the same request
- **mechanisms:** outlay · **levels:** federal · **tickers:** [] (universe-wide; join award ids to D1 for UEI)
- **lead_thesis / lead_time:** as the API record — this is the whole-universe panel for the backtest.
- **mapping:** award id (PIID + agency) → award → recipient UEI/parent → resolve; File C has no recipient name
- **materiality_basis:** infra record (same data as above)
- **signal_sketch:** none directly — produces the vendor × period outlay panel the API signal reads
- **pipeline_fit:** staging parquet per agency × period → merge into `gov_outlays` (uid = hash(award_id, TAS, period))
- **ladder_fit:** none
- **scores:** lead 2 · uniqueness 4 · materiality 3 · cleanliness 3 · build_cost 3 → **24 → P1**
- **validation:** same as the API record (5 FYs × 24 CFO Act agencies is the data path)
- **verified:** yes 2026-09-11 (endpoint live — incomplete request returns 422 `filters|fy is a required field`; agency list fetched; File C rows verified through `awards/funding`; no bulk job was generated)
- **caveats:** async, multi-100 MB CSVs; DoD `award_financial` is mostly obligations; column names differ from API field names; period/quarter semantics changed in 2020.

## P1 (24) — `ny_open_book_checkbook` — Open Book New York state checkbook (payee) + spending exports

- **endpoint:** `https://wwe2.osc.state.ny.us/transparency/checkbook/chkbkMain.cfm` (payee form → `checkBookRpt.cfm`; tab-delimited "Export Data" incl. full file) · `…/spending/spndMain.cfm` · `…/contracts/contractsearch.cfm` · data.ny.gov only has narrow sets (e.g. `rb9h-9fit` DASNY capital-project vendor payments, quarterly)
- **access / cadence:** free, ColdFusion POST forms, no API · continuous; NY FY Apr–Mar
- **history:** SFY2012-13 →; contracts since 2008
- **measures:** payee, agency, purpose, date, amount; contract number, value, dates
- **mechanisms:** outlay, recompete_risk · **levels:** state · **tickers:** CNC (Fidelis), MOH, CNDT, MMS, TYL, GVA
- **lead_thesis:** as CA — NY ($230B) pays Medicaid plans, IT/BPO, construction, testing vendors monthly.
- **mapping:** payee → resolve (+ alias `FIDELIS CARE` → CNC)
- **materiality_basis:** Fidelis Care ~2.5M members ≈ $12B/yr ≈ 40% of CNC cap (partly via Medicaid, not the vendor checkbook); CNDT NY contracts ~$100M+/yr vs a $216M cap → materiality 3
- **signal_sketch / pipeline_fit:** as CA; `gov_outlays('state','NY',…,'ny_open_book')` · **ladder_fit:** none
- **scores:** lead 2 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 2 → **24 → P1**
- **validation:** as CA, SFY2013–2025
- **verified:** no: pages and export options load, but a scripted POST was rejected (HTTP 411 on redirect) — rows not fetched
- **caveats:** no API; UI-rate-limited exports; old `wwe1` URLs 404 (moved to `wwe2`); free-text payees.

## P1 (23) — `cms_medicaid_enrollment_monthly` — Medicaid & CHIP monthly enrollment by state + annual plan/parent file

- **endpoint:** `https://data.medicaid.gov/api/1/datastore/query/6165f45b-ca93-5bb5-9d06-db29c692a360/0?limit=100&sorts[0][property]=reporting_period&sorts[0][order]=desc` (11,016 rows since 2013-09; `total_medicaid_enrollment`, `preliminary_or_updated`) · annual plan-level `…/query/0bef7b8a-c663-5b14-9a46-0b5c2b86b0fe/0?conditions[0][property]=plan_name&conditions[0][value]=%25Molina%25&conditions[0][operator]=like` (7,804 rows 2016–2024, `parent_organization` populated for 2024)
- **access / cadence:** free DKAN JSON (`curl -g`) · state file ~3–4 months after month (latest 202605 'P'); plan file annual
- **measures:** state enrollment (Medicaid, CHIP, child, adult, applications, determinations); plan enrollment with parent
- **mechanisms:** outlay · **levels:** federal, state · **tickers:** CNC, MOH, ELV, UNH, CVS, HUM
- **lead_thesis:** state enrollment × annual plan share = per-parent membership nowcast; the federal cash side is DTS "HHS – Grants to States for Medicaid" (FYTD $680,310M vs $626,103M, **+8.7%**) and MTS line 2788 (+8.1%).
- **mapping:** state → plan shares (annual file) → parent; monthly plan-level from `state_mco_plan_enrollment` where published
- **materiality_basis:** MOH (cap $10.1B): 2024 file shows Molina Illinois 296,965, Iowa 177,800 … (~5M members, ~$30B revenue); a 5% state-level miss ≈ $1.5B ≈ 15% of cap → materiality 3 (state-level, lagged)
- **signal_sketch:** per state m/m and YoY ('U' rows for history, 'P' for latest); per parent Σ share × Δ → members; z vs trailing-3y; `tanh(z/2)` dated on the dataset `modified` date
- **pipeline_fit:** `commodity_series`-style panel (state|parent, members); DTS/MTS Medicaid lines → `gov_outlays` · **ladder_fit:** none
- **scores:** lead 2 · uniqueness 3 · materiality 3 · cleanliness 2 · build_cost 5 → **23 → P1**
- **validation:** parent-weighted state enrollment YoY vs next-quarter Medicaid premium revenue growth (XBRL) for CNC/MOH/ELV 2016–2025; pass ρ > 0.3 with the 2023–24 unwinding as a regime dummy; event study — expect null.
- **verified:** yes 2026-09-11
- **caveats:** 3–4-month lag and P→U revisions; annual plan shares; PMPM differs by eligibility group; unwinding dominates recent history.

## P1 (22) — `state_checkbooks_tx_oh_fl` — Texas / Ohio / Florida vendor-payment lookups

- **endpoint:** TX `comptroller.texas.gov/transparency/open-data/dashboards.php` → QlikView "Payments to Payee" (`bivisual.cpa.texas.gov/CPA/opendocnotoolbar.htm?document=documents%5CTR_Master_UI.qvw`); data.texas.gov has only county/category aggregates (`2zpi-yjjs`) · OH `https://checkbook.ohio.gov/` ("Search Expenses Paid"; Downloads page renders no links without JS) · FL `https://fs.fldfs.com/dispub2/cvphsrch.htm` (Vendor Payment Search) and `https://facts.fldfs.com/Search/ContractSearch.aspx` (FACTS: contract paid-to-date)
- **access / cadence:** free, interactive only · daily–monthly inside the apps
- **history:** TX FY2010 →; OH FY2008 →; FL FY2010 → (FACTS 2013 →)
- **measures:** payee, agency, category, amount, date; FACTS contract id, vendor, value, paid-to-date
- **mechanisms:** outlay · **levels:** state · **tickers:** CNC, MOH, ELV, HUM, CVS, MMS, CNDT, GEO, CXW, TYL
- **lead_thesis:** TX ($150B) and FL ($117B) are the #2/#3 Medicaid MCO payers; TX/FL corrections and IT vendors are listed.
- **mapping:** vendor → resolve (+ alias table)
- **materiality_basis:** Molina Healthcare of Texas ~400k members ≈ $2B/yr ≈ 20% of MOH cap; GEO/CXW FL+TX contracts $100–300M/yr vs $3.9B/$2.9B caps → materiality 3
- **signal_sketch / pipeline_fit:** as CA if a bulk path appears; else FACTS paid-to-date as per-contract burn · **ladder_fit:** none
- **scores:** lead 2 · uniqueness 4 · materiality 3 · cleanliness 3 · build_cost 1 → **22 → P1**
- **validation:** as CA, per state, only once a bulk path exists
- **verified:** no: pages load (TX QlikView, OH app, FL DFS + FACTS) but no rows fetched; no bulk/API found
- **caveats:** QlikView/ASP.NET automation is brittle; OH downloads semi-annual; for MCO exposure use `state_mco_plan_enrollment`.

## P1 (21) — `dts_daily_withdrawals` — Daily Treasury Statement Table II withdrawals by agency/program

- **endpoint:** `https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/deposits_withdrawals_operating_cash?filter=transaction_type:eq:Withdrawals&sort=-record_date&page[size]=100` (`curl -g`; `transaction_catg`, `transaction_today_amt`, `_mtd_amt`, `_fytd_amt`, $ millions)
- **access / cadence:** free · each business day ~16:00 ET for the prior day
- **history:** 2005-10-03 → (281,942 rows). Categories re-cut 2023-10-02: `Defense Vendor Payments (EFT)` last seen 2023-09-29 (FYTD $382,713M) → `Dept of Defense (DoD) - misc` from FY2024.
- **measures:** ~90 withdrawal lines: DoD misc / Health / Active Duty Pay / Retirement; HHS HI & SMI trust funds, Grants to States for Medicaid, Marketplace, Part D, NIH; VA; FHWA/FTA/FAA; Education; NASA; DOE …
- **mechanisms:** outlay · **levels:** federal · **tickers:** [] (baskets: defense, MA/PD, Medicaid MCOs, highway, ED servicers)
- **lead_thesis:** daily agency cash run-rate weeks before the MTS and months before the vendor's quarter; the first-business-day HI+SMI spike is the monthly MA/Part D capitation payment.
- **mapping:** sector → pure-plays by 10-K segment mix; no vendor names
- **materiality_basis:** `DoD - misc` FYTD $474,395M (2026-09-09) vs $440,757M (2025-09-09) = **+7.6%**; ~$34B/yr spread over ~$700B of prime market cap → < 5% even if fully attributed; per-ticker attribution impossible → materiality 2. Same-day FYTD YoY elsewhere: Medicaid grants +8.7%; VA +3.6%; FHWA −4.6%; NASA −4.2%; Education −11.8%.
- **signal_sketch:** per category: FYTD YoY on the same fiscal day + 20-business-day rolling-sum YoY; z vs trailing-3y; first-business-day rule for HI+SMI (Apr-1-2026 $45,572M vs Apr-1-2025 $41,569M = +9.6%; Jul-31-2026 $48,180M for August); per basket ticker × exposure weight; `tanh(z/2)`
- **pipeline_fit:** `gov_outlays('federal','US', category, NULL, NULL, record_date, today_$M, 'dts')` · **ladder_fit:** none
- **scores:** lead 2 · uniqueness 3 · materiality 2 · cleanliness 2 · build_cost 5 → **21 → P1**
- **validation:** category FYTD YoY at each fiscal-quarter end vs next-quarter aggregate revenue growth of the basket (XBRL), FY2006–FY2025 (~75 quarters); pass ρ > 0.3 for DoD-misc → primes and Medicaid grants → MCOs.
- **verified:** yes 2026-09-11
- **caveats:** aggregate only; Oct-2023 re-cut breaks continuity; FYTD resets Oct 1; payment-day calendar effects; "misc" mixes vendor payments with grants; `curl -g` for the bracketed parameter.

## P1 (21) — `mts_table5_outlays` — Monthly Treasury Statement Table 5 outlays by agency / bureau / appropriation title

- **endpoint:** `https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/mts/mts_table_5?filter=record_date:eq:2026-07-31&page[size]=1000` (804 rows/month; hierarchy via `classification_id`/`parent_id`; `current_month_net_outly_amt`, `current_fytd_net_outly_amt`, `prior_fytd_net_outly_amt`); one line over time: `filter=line_code_nbr:eq:2110`
- **access / cadence:** free · monthly, 8th business day after month-end
- **history:** API ~FY2015 → (109,352 rows); PDFs back decades
- **measures:** e.g. DoD–Military Programs > Procurement > Department of the Navy (line 2110); CMS Grants to States for Medicaid (2788), HI benefits (2794), SMI benefits (2800); VA Medical Services (4206)
- **mechanisms:** outlay · **levels:** federal · **tickers:** [] (Navy procurement → HII/GD; AF → LMT/NOC; RDT&E → NOC/LMT/KTOS/MRCY; Medicaid → CNC/MOH/ELV)
- **lead_thesis:** shows whether chapter-01 authorizations are turning into cash 2–3 months before the primes report; Treasury puts prior-FYTD on every row, so no vintage math.
- **mapping:** sector → pure-plays; line → program → incumbent table (chapter 00) splits ships from aircraft
- **materiality_basis:** Navy procurement FYTD Jul-2026 **$61.29B vs $55.70B (+10.0%)**, July $5.80B; HII (cap $11.2B) takes ~15% of it, so a 10% swing ≈ $0.9B ≈ 8% of cap; at GD (< 1%) → materiality 2. Other lines: AF procurement +8.7%; Army procurement +9.1%; Navy RDT&E +7.9%; AF RDT&E +8.9%; Army O&M −4.7%; VA Medical Services $75.00B vs $77.78B (−3.6%); Medicaid grants +8.1%; HI benefits +11.2%; SMI benefits +13.7%.
- **signal_sketch:** per line: `current_fytd/prior_fytd − 1`; month YoY vs the prior-year row; z vs trailing-5y; basket weights; `tanh(z/2)` on release day
- **pipeline_fit:** `gov_outlays('federal','US','DoD/Procurement/Navy', NULL, NULL, '2026-07', 5.80e9, 'mts_t5')` · **ladder_fit:** none
- **scores:** lead 2 · uniqueness 3 · materiality 2 · cleanliness 2 · build_cost 5 → **21 → P1**
- **validation:** line FYTD YoY at quarter end vs next-quarter segment revenue growth (XBRL) for HII/GD/LMT/NOC and CNC/MOH, FY2015–2025; pass ρ > 0.3. CAR(−5,+20) around release for the defense basket — a null is informative.
- **verified:** yes 2026-09-11
- **caveats:** bureau × title only (no "Shipbuilding and Conversion" sub-account in Table 5); repeated `classification_desc` → walk `parent_id`; header rows carry the string `null`; September carries adjustments.

## P1 (21) — `cms_dialysis_medicare_patients` — CMS dialysis facilities by chain + monthly ESRD beneficiaries

- **endpoint:** `https://data.cms.gov/data-api/v1/dataset/f8610e87-ba25-43a3-a49e-927dbc8701ae/data?size=3000&keyword=DAVITA` (`Chain`, `Measure_ID allmcpaty{1..4}_f` = Medicare dialysis patients 2021–2024) · monthly ESRD `…/dataset/d7fabe1e-d19b-4333-9eff-e80e0643f2fd/data?filter[BENE_GEO_LVL]=National&filter[YEAR]=2026`
- **access / cadence:** free · facility file annual (2026-01-27); monthly enrollment ~3 months after month
- **measures:** Medicare patients per facility-year with chain; national/state monthly beneficiaries incl. ESRD and MA splits
- **mechanisms:** outlay · **levels:** federal · **tickers:** DVA, FMS · **mapping:** `Chain` → ticker
- **lead_thesis:** chain patient counts give DaVita's share of the ESRD population; the monthly ESRD series would be the volume nowcast but recent months are understated by entitlement backfill (Jan→May 2026 aged-ESRD 334,759 → 312,534 is the artifact), so only vintage-corrected YoY is usable.
- **materiality_basis:** DVA cap $13.35B, revenue ~$13.3B (Q2-2026 $3.55B per XBRL); Medicare FFS ~30% of revenue; a 2% volume miss ≈ $260M ≈ 2% of cap → materiality 2
- **signal_sketch:** annual share drift (±1); monthly ESRD YoY on rows ≥ 6 months old only — a regime flag
- **pipeline_fit:** `commodity_series`-style panel (`national_esrd` | chain, patients) · **ladder_fit:** none
- **scores:** lead 1 · uniqueness 3 · materiality 2 · cleanliness 5 · build_cost 4 → **21 → P1**
- **validation:** vintage-corrected ESRD YoY (quarter avg) vs DVA next-quarter US treatment growth (10-Q KPI) 2014–2025; pass ρ > 0.4; if the backfill cannot be corrected the series fails.
- **verified:** yes 2026-09-11
- **caveats:** never use the latest vintage raw; long-format quality file; no dollars per facility (HCRIS renal cost reports exist, annual, not fetched); DVA revenue is commercial-mix driven.

## P2 (19) — `dod_contract_announcements_confirmation` — DoD daily contract announcements (join key only)

- **endpoint:** RSS `https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=400&Site=945&max=10` (now titled "Contracts – U.S. Dept. of War"; items at `war.gov/News/Contracts/Contract/Article/…`)
- **access / cadence:** free · each business day ~17:00 ET, awards ≥ $7.5M · **history:** 1994 →
- **measures:** awardee, ceiling, contract number, description, completion date, **funds obligated at award**, contracting activity
- **mechanisms:** award, outlay · **levels:** federal · **tickers:** [] (chapter 02 maps)
- **lead_thesis:** confirmation only: hit rate/latency of chapter-01/02 items becoming awards; obligated-at-award vs ceiling seeds the obligated-not-outlaid balance; the same award reaches USAspending ~90 days later.
- **signal_sketch / pipeline_fit:** none new — `gov_pipeline.confirmed_at`; `gov_outlays` joins on award id · **ladder_fit:** none
- **scores:** lead 1 · uniqueness 1 · materiality 3 · cleanliness 5 · build_cost 4 → **19 → P2** (as confirmation)
- **validation:** share of chapter-02 pipeline items announced within ±60 days of `est_award_date`; obligated-at-award vs first-year File C outlays
- **verified:** yes 2026-09-11 (items for Sept 8–10, 2026)
- **caveats:** prose (regex); ≥ $7.5M only; multi-award IDIQs share one ceiling; DoD FPDS 90-day lag.

## P2 (17) — `gsa_smartpay_stats` — GSA SmartPay card spend by agency (monthly panel)

- **endpoint:** `https://smartpay.gsa.gov/about/statistics/` → `https://smartpay.gsa.gov/files/StatsTool_FY26MAR.xlsx` (sheets "Spend Data By Program" etc.: FiscalYear, CalendarMonth, Agency, Bank, Cards, Spend, Transactions, ProgramId)
- **access / cadence:** free · quarterly-ish refresh, latest through Mar-2026 (~5-month lag) · **history:** FY2009 →
- **measures:** spend, transactions, cardholders by agency × program (purchase/travel/fleet) × bank
- **mechanisms:** outlay · **levels:** federal · **tickers:** [] · **mapping:** sector → pure-plays (weak)
- **lead_thesis:** micro-purchase spend never reaches FPDS; agency card spend YoY is a small-ticket demand overlay — no merchant dimension.
- **materiality_basis:** ~$40B/yr total, no vendor cut → < 0.1% of any cap → materiality 1
- **signal_sketch / pipeline_fit:** agency × program YoY z-score overlay; `commodity_series`-style panel · **ladder_fit:** none
- **scores:** lead 1 · uniqueness 4 · materiality 1 · cleanliness 1 · build_cost 4 → **17 → P2**
- **validation:** none worth running · **verified:** yes 2026-09-11 (xlsx, 23 sheets)
- **caveats:** no merchant/vendor detail; > $10k card actions already in FPDS; layout changes.

---

## The acceleration signal (worked example)

**Definition** (per mapped ticker, federal level; the state version is identical on
`gov_outlays` rows from CA/NY):

```
m_t      = monthly outlay = Δ(FYTD-cumulative gross_outlay_amount) within the FY   (Oct = own value)
A90      = Σ last 3 revealed months                                                  (trailing 90d)
YoY      = A90 / A90(same 3 periods, prior FY) − 1
runway   = (Σ total_obligation − Σ total_outlay) / (A90 × 4)                          (years of burn left)
signal   = clip( tanh(YoY / 0.15) − 0.5 · [runway < 0.5 ∧ no new obligation in 90d], −1, 1 )
dated on submission_reveal_date of the latest period
```

**MAXIMUS (MMS), award `75FCMC22C0038` (CMS contact-center operations), File C via `awards/funding`:**

| FY | FYTD outlays through P9 (Jun) | through P10 (Jul) | P8–P10 (May–Jul) | obligations in FY |
|---|---|---|---|---|
| FY2024 | $532.5M | $578.3M | $206.3M | $659.5M |
| FY2025 | $608.6M | $614.9M | $232.2M | $844.9M |
| FY2026 | $572.6M | $620.3M | **$219.9M** | $138.3M (P7 only) |

- Trailing-90d YoY = 219.9 / 232.2 − 1 = **−5.3%**; FYTD through July +0.9%.
- Obligated-not-outlaid = $2,779.7M − $2,583.2M = **$196.5M**; burn ≈ $74M/month → **runway 2.7 months**, and the period of performance ends **2026-09-10** with only $138M of new obligations this FY.
- Signal ≈ tanh(−0.35) − 0.5 = **−0.84** → a flat-to-slipping revenue stream on a contract that is ending: the outlay layer says "confirm chapter 02's recompete flag, do not extrapolate FY25 growth".
- Timing: P10 (July) was revealed 2026-09-01; MMS's FY ends Sep 30 and reports mid-November → the nowcast lands ~2.5 months before the print. Materiality: this one award is ~21% of MMS's cap per year.

**Sector level (defense, same date):** DTS `DoD – misc` FYTD +7.6% (2026-09-09) and MTS Navy
procurement FYTD +10.0% through July (vs +8.7% AF, +9.1% Army) — cash is following the FY26
appropriation growth into hardware; the confirmation for a chapter-01 J-book thesis on shipbuilders
is positive. Contrast Army O&M −4.7% and VA Medical Services −3.6%: those baskets get no confirmation.

**MCO level:** DTS Medicaid grants FYTD +8.7% and MA-only enrollment +2.7% YoY (Aug) are the cash
and volume checks on chapter 04's re-procurement calls; the parent split (ALHC +31%, HUM +24%,
UNH −8.6%, ELV −15.7%) is where the per-ticker information is.

## Evaluated and excluded

- **FRB / Treasury aggregates** (FRED `WTREGEN` TGA balance, H.4.1): weekly, no program detail — the DTS supersedes it. BEA NIPA government consumption: quarterly, lagged, no vendor.
- **DFAS payment data:** nothing vendor-level is public (only prompt-payment interest statistics); DoD cash confirmation has to come from DTS/MTS, and award-level File C outlays for DoD are unreliable.
- **USAspending `spending_by_category/recipient`:** returns `total_outlays: null` — no per-recipient outlay rollup exists; use per-award funding calls or the File C bulk download.
- **PaymentAccuracy.gov / improper-payment reports:** annual program-level rates, no vendor.

## Mechanism × Source matrix

| Source | outlay | recompete_risk | award |
|---|---|---|---|
| usaspending_award_outlays_api | X | X | |
| ca_open_fiscal_vendor_txns | X | X | |
| cms_ma_enrollment_monthly | X | | |
| state_mco_plan_enrollment | X | X | |
| cms_hospice_hha_provider_payments | X | | |
| usaspending_file_c_account_download | X | | |
| ny_open_book_checkbook | X | X | |
| cms_medicaid_enrollment_monthly | X | | |
| state_checkbooks_tx_oh_fl | X | | |
| dts_daily_withdrawals | X | | |
| mts_table5_outlays | X | | |
| cms_dialysis_medicare_patients | X | | |
| dod_contract_announcements_confirmation | X | | X |
| gsa_smartpay_stats | X | | |

## Seller sector × Source matrix

| Source | Fed services | Defense hw | MA/PD | Medicaid MCO | Post-acute | Dialysis | State IT/corr/roads |
|---|---|---|---|---|---|---|---|
| usaspending_award_outlays_api | X | (weak) | | | | | |
| usaspending_file_c_account_download | X | (weak) | | | | | |
| dts_daily_withdrawals | | X | X | X | | | |
| mts_table5_outlays | | X | X | X | | | |
| ca_open_fiscal_vendor_txns | X | | | X | | X | X |
| ny_open_book_checkbook | X | | | X | | | X |
| state_checkbooks_tx_oh_fl | X | | | X | | | X |
| cms_ma_enrollment_monthly | | | X | | | | |
| cms_medicaid_enrollment_monthly | | | | X | | | |
| state_mco_plan_enrollment | | | | X | | | |
| cms_hospice_hha_provider_payments | | | | | X | | |
| cms_dialysis_medicare_patients | | | | | | X | |
| dod_contract_announcements_confirmation | | X | | | | | |
| gsa_smartpay_stats | (overlay) | | | | | | |

## Caveats (chapter-wide)

- **Outlay ≠ obligation, and the timing gap is the signal.** Obligation is the promise (award day, chapter 02); outlay is the invoice paid, months to years later. A contract can be 100% obligated and 2% outlaid (HII's DDG-51 award). Only the outlay series says whether work is being billed.
- **DoD is a hole in File C.** Award-level outlays for DoD are sparse; every defense confirmation in this chapter runs on the Treasury aggregates (DTS/MTS), which name no vendor.
- **Vintages.** DTS categories were re-cut Oct 2023; Medicaid monthly rows go P→U; CMS ESRD counts backfill for 6+ months; CA regenerates its whole history each refresh. Store every pull with its fetch date and compute YoY on like-for-like vintages.
- **Mapping bounds cleanliness.** Federal recipients need the UEI/parent chain; state vendor names are free text with subsidiaries and DBAs; Medicaid plans are branded (Superior, Sunshine, CalViva). Chapter 00's alias table is a prerequisite for every vendor-level source here.
- **Nothing here is a lead on the award.** The composite ranks confirmation quality; the study-worthy question is narrower — does trailing-90d federal outlay growth predict the revenue surprise of small/mid-cap federal-services names — and the USAspending records are the cheapest place to ask it.
