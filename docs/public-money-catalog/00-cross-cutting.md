# Chapter 00 — Cross-cutting: vendor→ticker mapping, materiality, fiscal calendars, shared infrastructure

Spec: `docs/superpowers/specs/2026-09-11-public-money-catalog-design.md` (§3 row 00, §5 rubric, §6 schema, §7 tables).
Manifest: [`manifests/00-cross-cutting.sources.yaml`](./manifests/00-cross-cutting.sources.yaml) (14 records, every §6 field).
Chapters 01–06 **cite this chapter by section and record id** instead of repeating mapping, materiality or calendar mechanics.

Everything here was fetched on 2026-09-11 with `curl` (anonymous unless stated); every dollar figure below is a real
row from that fetch, not an illustration. Nothing here is loader code; the SQL is a sketch for the build phase.

## 1. Purpose

Budgets name programs, not vendors, and cash only moves a stock when it is material. Chapters 01–06 therefore
need three shared things: (§2) a chain that turns a recipient name / UEI / program into a ticker, with the failure
modes measured; (§3) one materiality formula with the KB's `securities.market_cap` as denominator and a bucket
ladder so every chapter scores the `materiality` axis the same way; (§4) the fiscal calendars that say *when* each
upstream document appears and how far ahead of cash it is. §5 is the key/rate-limit/bulk-file table for every
provider the other chapters use; §6 refines the §7 tables and states how `data_landed` events actually work today;
§7 is the registry of the 14 infrastructure records; §8 caveats.

## 2. Vendor → ticker mapping chain

```
recipient name / UEI  ──(a)──►  parent recipient (UEI, name)  ──(b)──►  SEC title  ──(c)──►  ticker, CIK
   USAspending row            USAspending award detail /            company_tickers.json      KB securities
   SAM.gov award notice       recipient/children (free, works)     via src/data/resolve.py    (market_cap, cik)
   state/city vendor name     SAM.gov Entity API (keyed, 404 today)
                              EDGAR EX-21 alias table (parent's 10-K)
```

**(a) Parent step — mandatory, not optional.** The repo's `TickerResolver` (`src/data/resolve.py`) was run on the
real recipient names returned by USAspending on 2026-09-11 (threshold 88, `token_sort_ratio`):

| USAspending `Recipient Name` | `normalize_name()` key | `resolve()` | best fuzzy |
|---|---|---|---|
| LOCKHEED MARTIN CORPORATION | `lockheed martin` | **LMT** | LMT 100 |
| MAXIMUS, INC. / TELOS CORPORATION / UNISYS CORPORATION / BOWMAN CONSULTING GROUP LTD | exact | **MMS / TLS / UIS / BWMN** | 100 |
| SIKORSKY AIRCRAFT CORPORATION | `sikorsky aircraft` | None | HOVR 59 |
| MAXIMUS FEDERAL SERVICES, INC. | `maximus federal services` | None | TUSK 68 |
| DLH SOLUTIONS INC | `dlh solutions` | None | **PDFS 85** (near false positive) |
| PARSONS GOVERNMENT SERVICES INC. | `parsons government services` | None | DEA 67 |
| WIDEPOINT INTEGRATED SOLUTIONS CORP / GSIA-PARSONS JV LLC | | None | 66 / 64 |

Corporate-form words are stripped (`inc, corp, llc, holdings, group, international, technologies, ...`) but
`federal`, `government`, `services`, `solutions`, `systems` are **not**, so every operating subsidiary misses.
Do not lower the threshold — `DLH SOLUTIONS → PDFS` at 85 shows what happens. Resolve the **parent name** instead:

- **Federal (USAspending, free, verified):** every `spending_by_award` row carries `Recipient UEI` and
  `recipient_id` (a hash suffixed `-C` child / `-P` parent). `GET /api/v2/awards/<generated_internal_id>/`
  returns `recipient.parent_recipient_name` + `parent_recipient_uei`; `GET /api/v2/recipient/<hash>/?year=latest`
  returns `parents[]`; `GET /api/v2/recipient/children/<PARENT uei>/?year=latest` enumerates the family
  (33 children for Lockheed parent `JSQTW5L2SSM1`; passing a child UEI returns 400). Worked example:
  `91003126F0018` → `MAXIMUS EDUCATION LLC` (UEI `HSUVUJE1ESU7`) → parent `MAXIMUS, INC.` → `resolve()` → **MMS**
  (exact). Caveat: Lockheed's children point at **three** distinct parent hashes/UEIs (`JSQTW5L2SSM1`,
  `ZFN2JJXBLZT3`, and Sikorsky's) — key `vendor_map` on the resolved ticker, not on one parent UEI.
- **SAM.gov Entity API** would give the authoritative `highest-owner` UEI, but `api.sam.gov` answered an empty
  HTTP 404 to every variant tried (DEMO_KEY, no key, `X-Api-Key`; curl and browser UA). Keys are minted inside a
  SAM.gov account; the spec's "api.data.gov key covers SAM.gov" is **unconfirmed**. Not needed for federal — the
  USAspending chain above is free and works.
- **State / municipal vendor names** (chapters 04–06) have no UEI. Build an alias table from the parent's EDGAR
  **EX-21** (verified: LMT 10-K `0001628280-26-004195`, `ex21q42025.htm`, 14 subsidiaries incl. "Sikorsky Aircraft
  Corporation"). EX-21 lists only *significant* subsidiaries (Reg S-K 601(b)(21)): LMT has 33 USAspending children
  but 14 EX-21 names, so for federal vendors prefer the USAspending family; use EX-21 for DBA-style state names.
- **(c) SEC file:** `company_tickers.json` had 10,407 rows; the resolver caches it once per UTC day at
  `data/cache/sec_tickers_<date>.parquet`. `resolve()` returns only the ticker; the file also has `cik_str`, which
  the build should keep (join to KB `securities.cik` and to EDGAR `companyfacts` for revenue).
- **Programs, not vendors** (chapters 01, 04, 05): `program → incumbent table`: sum USAspending obligations by
  (awarding sub-agency, NAICS-4 / PSC-2, office) over the trailing 3 FY, resolved to parent tickers; a cell with one
  ticker holding ≥ 50 % is a "dominant incumbent". Sole-source justifications (SAM.gov `Type = Justification`) and
  DoD J-book line items that name the prime are the clean cases.

## 3. Materiality

```
annual_cash   = amount / max(1, years(period_of_performance))          # awards, pipeline est_value, budget lines
ratio         = annual_cash * incumbent_share / securities.market_cap  # share = 1 for a named award
event_ratio   = amount / market_cap                                    # headline figure, for the event study
```

Rubric bucket for the `materiality` axis (interpolating spec §5's endpoints ≥ 10 % = 5, < 0.1 % = 1):
**5:** ≥ 10 %  **4:** 3–10 %  **3:** 1–3 %  **2:** 0.1–1 %  **1:** < 0.1 % or market cap NULL (flag it; never assume 0).

Denominator: `data/reference.sqlite` `securities.market_cap` — 10,400 rows, **6,418 populated / 3,982 NULL**
(populated buckets: 3,616 under $1 B, 573 at $1–2 B, 1,208 at $2–10 B, 1,021 above $10 B); `updated_at` was
2026-06-19 on 2026-09-11 (~12 weeks stale; refresh before scoring). No market-cap history exists, so backtests
rebuild cap = `security_prices.close × shares` (EDGAR `dei:EntityCommonStockSharesOutstanding`).

Worked examples (all from `spending_by_award` with `date_type: "new_awards_only"`, window 2025-09-11 → 2026-09-11):

| Cap tier | Ticker (cap) | Award | Event ratio | Annualized |
|---|---|---|---|---|
| Mega | **LMT** ($117.77 B) | `W31P4Q26C0013` Army PATRIOT, $4.761 B, signed 2026-04-09, PoP to 2030-08-31 | **4.0 %** | 0.9 %/yr → score 2 |
| Mid | **MMS** ($2.925 B) | `91003126F0018` ED/FSA student-loan servicing O&M task order, $171.96 M, 2026-04-01, PoP to 2033-04-24 | **5.9 %** | 0.8 %/yr; but trailing-365 d federal obligations to the three Maximus children = **$1.31 B = 45 % of cap** → score 4 |
| Sub-$1 B | **BWMN** ($527.5 M) | `70B01C26C00000012` CBP Southwest Border real-estate support, $176.68 M, 2025-12-23, PoP to 2028-12-31 | **33.5 %** | 11 %/yr → score 5 |

Further sub-$1 B rows from the same pull: DLHC ($79.7 M) VA bridge staffing `36C77026N0014` $19.34 M = 24 %;
WYY ($131.1 M) TSA CWMS 2.0 `70T03026F7667N034` $17.99 M = 13.7 %; TLS ($335.9 M) FBI Xacta bridge $2.74 M = 0.8 %
(and only $7.25 M of federal obligations in the year — a "govcon" small cap that is not, by cash, a govcon).

**IDIQ ceiling vs obligated (latent cash).** `GET /api/v2/awards/<IDV id>/` gives `base_and_all_options` (ceiling)
but its `total_obligation` is the IDV's *own* obligation, not its orders; use `GET /api/v2/idvs/amounts/<IDV id>/`:

| IDV | Ceiling | Orders obligated | Orders outlaid | Last date to order | Remaining ceiling |
|---|---|---|---|---|---|
| `EDFSA09D0015` Maximus Education (ED FSA servicing) | $2.495 B | $1.782 B (19 orders) | $1.141 B | 2023-12-15 (expired) | $0.71 B (dead — vehicle closed) |
| `HHSM500200400007I` Maximus Federal (CMS Medicare 2nd-level appeals) | $1.500 B | $0.901 B (26 orders) | $0.186 B | **2028-09-13** | **$0.60 B ≈ 20 % of MMS cap** |

`latent_cash = (ceiling − child_award_total_obligation) × min(1, trailing-3-yr burn share)`, only while
`Last Date to Order` is in the future, and **ignore ceilings ≥ 1e11**: GSA MAS / OASIS+ multiple-award vehicles
carry `base_and_all_options = 999,999,999,999` placeholders (Parsons `47QFCA22D0479` verified). Only single-award
IDIQs (bulk column `multiple_or_single_award_idv`) make remaining ceiling a vendor-level number.

## 4. Fiscal calendars

**Federal (FY = Oct 1 – Sep 30, 31 U.S.C. §1102).** President's budget due the first Monday of February
(§1105(a); routinely late in transition years) — the DoD P-1/R-1/O-1/M-1 exhibits and J-books post with it
(chapter 01's lead source); CBO baseline Jan–Feb; budget resolution target Apr 15 (rarely met); House
Appropriations subcommittee marks May–Jul, Senate Jun–Jul (report tables = program-level dollars); Sep 30 deadline
→ continuing resolution (no on-time full-year appropriations since FY1997; CRs run to Nov/Dec, omnibus/minibus
Dec–Mar; anomalies in a CR are themselves signals); supplementals ad hoc. **Obligation spike:** agencies obligate a
disproportionate share of contract dollars in Q4 (Jul–Sep), September largest — event studies keyed on
`date_signed` must control for the Sep cluster, and `time_period` filters default to `action_date` (any
modification), so use `date_type: "new_awards_only"` (§7 `usaspending_api`).

**States (NASBO).** 46 states start FY on **Jul 1**; exceptions **NY Apr 1**, **TX Sep 1**, **AL and MI Oct 1**.
About 20 states budget biennially (TX: legislature meets Jan–May of odd years, budget covers two FYs from Sep 1).
Typical cycle: governor's budget Dec–Feb (CA by Jan 10 with a May Revision; NY mid-Jan; FL Dec/Jan) → committee
marks Mar–May → enacted May–Jun → FY start → agencies issue RFPs Q1–Q2 of the FY. Lead from governor's budget to
a state RFP ≈ 5–9 months; to vendor cash ≈ 9–18 months.

**Municipal (chapter 05).** Most large cities and school districts: FY Jul 1 (NYC: preliminary budget Jan,
executive Apr, adopted Jun; LA: mayor's proposal by Apr 20; Philadelphia, Houston, Phoenix Jul 1). Calendar-year
cities: Chicago (mayor's budget Oct, adopted by Dec 31). Oct 1: Harris County, Miami-Dade, most Texas counties;
Cook County Dec 1. Capital improvement plans (5-yr rolling) adopt with the budget; bond referendums cluster on
November general elections (plus May in TX, Mar/Jun primaries in CA); issuance follows 3–18 months; lettings
follow issuance 6–24 months.

**Medicaid MCO re-procurement (calendar class, chapter 04).** Contracts run 3–5 base years + options (5–8 total),
so each state re-procures every ~5–7 years; RFP → proposals ~60–90 d → intent to award 3–9 months after RFP →
protests 1–12 months (Texas 2024 awards litigated over a year) → go-live 9–18 months after award, usually Jan 1
or Jul 1. Named plans are listed (CNC, MOH, ELV, UNH, CVS, HUM); a single state contract is $1–10 B/yr, i.e.
10–100 % of MOH's $10.1 B cap — the most material dated event class in the catalog. Chapter 04 owns the per-state
schedule; the CMS Medicaid Managed Care dataset (§7 `cms_data_api`) gives the incumbent plan per state/county.

Rule for every chapter: **the event date is the document's publication date**, never the fiscal date it describes.

## 5. Keys, rate limits, bulk files (verified 2026-09-11 unless noted)

| Provider (record id) | Key | Rate limit | Bulk alternative | Verified |
|---|---|---|---|---|
| USAspending API v2 (`usaspending_api`) | none (anonymous POST/GET) | undocumented; repo ladder throttles 1 req/s (`src/research/ext_tools.py`); `limit ≤ 100` | monthly `FY<yyyy>_All_Contracts_Full_<date>.zip` + `FY(All)_..._Delta_<date>.zip` via `bulk_download/list_monthly_files/`; DB dump page (`usaspending_bulk`) | yes |
| SAM.gov Opportunities API v2 (`sam_opportunities_api`) | SAM.gov-issued personal key (account) | docs: ~10 req/day for non-federal personal keys; window ≤ 1 yr, `limit ≤ 1000` | **`ContractOpportunitiesFullCSV.csv`** — 249.7 MB, no key, rewritten nightly ~03:30 UTC, HTTP Range supported (`sam_opportunities_bulk`) | API **no** (empty 404); CSV yes |
| SAM.gov Entity API v3 (`sam_entity_api`) | same | same class | public monthly extract needs a SAM.gov login | no |
| SEC EDGAR (`sec_company_tickers_resolver`, `edgar_ex21_subsidiaries`) | none; descriptive `User-Agent` with contact **required** | 10 req/s fair-access | `company_tickers.json` daily; `submissions/CIK*.json`; `companyfacts` | yes |
| Congress.gov API v3 (chapter 01) | api.data.gov key (`https://api.data.gov/signup/` — page 200, no account created) | observed `x-ratelimit-limit: 10` with DEMO_KEY; registered keys 5,000/hr per docs | GovInfo bulk (BILLS, CRPT) | yes (DEMO_KEY 200 on `/v3/bill`, `/v3/committee-report`) |
| Grants.gov Search2 (`grants_gov_search2`) | none | undocumented | daily XML extract (`/xml-extract`, 200) | yes (21 hits for "broadband") |
| MSRB EMMA (`msrb_emma`) | none for browsing | no API; systematic scraping restricted by terms | paid MSRB data subscription | no |
| Socrata SODA 2.x (`socrata_soda`) | optional free app token (`X-App-Token`, per domain) | unkeyed = shared throttled pool; keyed limits per domain | per-dataset CSV export; `api.us.socrata.com/api/catalog/v1` discovery | yes (Chicago `rsxa-ify5`; `data.ny.gov` metadata) |
| FHWA notices (`fhwa_notices`) | none; **browser UA required** (curl UA → 404) | n/a (HTML) | none (HTML tables; 58-row state table on N 4510.901) | yes |
| CMS Data API v1 (`cms_data_api`) | none | undocumented; `size`/`offset` paging | per-dataset CSV; `data.json` catalog (159 datasets) | yes |
| Treasury Fiscal Data (chapter 06) | none | undocumented; `page[size] ≤ 10000` | full CSV per table | yes (`mts_table_5`, 109,352 rows) |

## 6. Tables and the ladder

Refined §7 sketches (types + the mapping/materiality columns every chapter fills; `uid` = sha1 of the natural key
for the DatasetStore's idempotent UPSERT; loaders write staging parquet only, `merge.py` is the sole writer):

```sql
gov_budget_lines (uid, level, jurisdiction, fiscal_year, agency, program, line_id,
                  stage,            -- request|house_mark|senate_mark|enacted|cr|supplemental|proposed|adopted|bond_approved
                  amount, prior_amount, doc_url, published_at,
                  incumbent_ticker, incumbent_share, map_method, materiality, source)
gov_pipeline     (uid, level, jurisdiction, agency, notice_id,
                  stage,            -- forecast|sources_sought|presolicitation|solicitation|award_notice|protest|recompete_due|grant_forecast|grant_posted
                  title, naics, psc, set_aside, est_value, est_award_date, pop_end,
                  incumbent_ticker, incumbent_uei, challenger_tickers, published_at, url, materiality, source)
gov_outlays      (uid, level, jurisdiction, agency, vendor_name, vendor_uei, ticker,
                  period,           -- 'YYYY-MM'
                  amount, cumulative, source)
vendor_map       (alias_norm PRIMARY KEY, alias_raw, uei, parent_uei, parent_name, cik, ticker,
                  method,           -- resolve_exact|resolve_fuzzy|usaspending_parent|ex21|manual
                  confidence, source_url, updated_at)
fiscal_calendar  (static YAML seed, not a fact table: level, jurisdiction, fy_start, budget_release_window,
                  enactment_window, notes)
```

Where each chapter's rows land: **01** → `gov_budget_lines` (federal; stage request → marks → enacted/CR).
**02** → `gov_pipeline` (SAM.gov stages, forecasts, `recompete_due` from PoP ends, protests) + awards into the
existing `gov_contracts` with `source='usaspending'` beside `quiver_bulk`. **03** → `gov_pipeline`
(`grant_forecast` / `grant_posted`) + assistance awards into `gov_contracts` (`source='usaspending_fabs'`).
**04** → `gov_budget_lines` (state), `gov_pipeline` (state RFPs, MCO re-procurements), `gov_outlays` (state
checkbooks). **05** → `gov_budget_lines` (CIP lines, bond measures, FHWA apportionments), `gov_pipeline`
(lettings). **06** → `gov_outlays`. `vendor_map` is written by 00's mapping loader and read by all. The signed,
dated per-ticker signal still lands in `security_sentiment` (raw-table vs signal split, as in the supply-chain catalog).

**How `data_landed` events work today** (so `ladder_fit` entries are realistic): the only emitter is
`src/conductor/jobs.py::make_recorder`, called by autopull for each loader run. If the loader name is in
`SIGNAL_LOADERS` and the run returned `rows > 0` with status `ok|partial`, it records one
`Event(source='data_landed:<loader>', kind='data_landed', level=2, title='<loader>: N rows staged (YYYY-MM-DD)',
meta={loader, rows})` into `events` (`src/storage/db.py`), deduplicated by `text_hash` of the normalized title
(so one per loader per day). `src/watch/service.py` ingests watcher events and triages them (`assign_level`);
`data_landed` events skip triage — their preset level 2 is a floor. `src/research/execute.py::run_study_cycle`
then studies `status new|queued`, `level ≥ research.min_level` (2), age ≤ 24 h (L1–3) / 96 h (L4–5), ordered by
`level*10 + min(velocity,5)*2 + 3 if tickers`, at the level `Budget.affordable_level` allows. Consequences:
(1) adding a loader to `SIGNAL_LOADERS` is all that exists today, giving a **row-count** event whose L2 parse sees
only the title; (2) `data_landed` events carry no tickers, so they sort last within level 2; (3) a **per-row**
event (`level=3|4`, `tickers=[T]`, title `'<agency> <stage> $X → T (r %)'`, `meta={uid}`) is a new emission
pattern for the build phase. Manifest `ladder_fit` strings use exactly those two forms: the L2 row-count form
(exists) and the per-row L3/L4 form (to build), the latter reserved for rows with materiality ≥ 5 % or an
unresolved vendor with est_value ≥ $50 M.

## 7. Registry (infrastructure records; P1 → P2)

Composite = 2·lead + 2·uniqueness + 2·materiality + cleanliness + build_cost (max 40). Infra records score as
infrastructure (spec §5); nothing here is P0 by design — the derived signals in chapters 01–06 are what get ranked.
Full fields for each record are in the manifest; the essentials:

### SAM.gov Contract Opportunities daily CSV `sam_opportunities_bulk` — P1 (26) — verified yes
`https://s3.amazonaws.com/falextracts/Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv`, listed by
`sam.gov/api/prod/fileextractservices/v1/api/listfiles?domain=Contract%20Opportunities/datagov&privacy=Public`.
No key, 249.7 MB, nightly, Range-able; columns `NoticeId, Title, Sol#, Department/Ind.Agency, Sub-Tier, Office,
PostedDate, Type, BaseType, ArchiveDate, SetASide, ResponseDeadLine, NaicsCode, ClassificationCode, PopState,
Active, AwardNumber, AwardDate, Award$, Awardee, Link, Description` (first row 2026-09-10: USSOCOM "MARFORSOC
Acquisition Forecast", Special Notice). Mechanisms pipeline/award/recompete_risk; lands in `gov_pipeline`; the
practical SAM.gov path while the API is unkeyed. Scores lead 4, uniq 3, mat 3, clean 2, build 4.

### USAspending API v2 `usaspending_api` — P1 (25) — verified yes
Endpoints, fields and worked rows in §2–§3. Mechanisms award/recompete_risk/outlay. Its value here is the
**incumbent table** and the **recompete calendar** (`Period of Performance Current End Date`), plus IDIQ latent
cash; awards themselves are coincident and already in `gov_contracts`. Caveats: `action_date` default (1993 award
returned for a 2025–26 window), fuzzy `recipient_search_text` (returns JVs), parent instability, DoD 90-day delay,
placeholder ceilings. Scores lead 3, uniq 2, mat 3, clean 4, build 5.

### Grants.gov Search2 `grants_gov_search2` — P1 (25) — verified yes
`POST https://api.grants.gov/v1/api/search2` (`{keyword, rows, oppStatuses}`) returned 21 forecasted/posted hits
for "broadband" (e.g. `2026-NTIA-TBCP`, open 2026-06-17, close 2026-11-17); `fetchOpportunity` adds ceilings and
estimated program funding. Chapter 03 maps ALN → habitual listed recipients. Scores lead 4, uniq 3, mat 2, clean 2, build 5.

### Socrata SODA `socrata_soda` — P1 (25) — verified yes
`https://<domain>/resource/<4x4>.json?$where&$order&$limit` — Chicago contracts `rsxa-ify5` returned vendor_name,
award_amount, department, procurement_type, contract_pdf. One client for chapters 04–06's registers and
checkbooks; schemas differ per dataset. Scores lead 3, uniq 4, mat 2, clean 3, build 4.

### Fiscal calendars `fiscal_calendars` — P1 (24) — verified no (reference table; NASBO page 200)
§4 in table form as a static seed; gives every `gov_budget_lines`/`gov_pipeline` row an expected publication and
cash date. Scores lead 5, uniq 2, mat 2, clean 2, build 4.

### SAM.gov Opportunities API v2 `sam_opportunities_api` — P1 (24) — verified **no**
`GET https://api.sam.gov/opportunities/v2/search?api_key=…&postedFrom=&postedTo=&ptype=&ncode=&limit=` — same
notices as the CSV plus `award.awardee.ueiSAM` (clean join to USAspending). Empty HTTP 404 for DEMO_KEY / no key /
header key; needs a SAM.gov-minted key; personal keys are quota-limited (~10/day per docs). Chapter 02 should
specify the L4 tool `sam_opportunities(query, naics, ptype, days)`. Scores lead 4, uniq 3, mat 3, clean 2, build 2.

### CMS Data API `cms_data_api` — P1 (24) — verified yes
`GET https://data.cms.gov/data-api/v1/dataset/<uuid>/data?size=&offset=&filter[col]=`; catalog `data.json` (159
datasets). Medicaid Managed Care `a93f5362-…` returned `State, County, MCO Name, Service Category, Number of
Providers, Calendar Year, Plan Category` — the incumbent-plan table for chapter 04; provider payments for chapter 06.
Trailing. Scores lead 2, uniq 3, mat 3, clean 3, build 5.

### MSRB EMMA `msrb_emma` — P1 (24) — verified no
No API; site 200 but JS-rendered (empty `<title>`), RSS 404, data-subscription page 404. Use-of-proceeds and named
contractors in official statements; chapter 05 should lean on Ballotpedia referendums and issuer CIPs as the free
upstream and treat EMMA as an L4 research look-up. Scores lead 4, uniq 4, mat 2, clean 3, build 1.

### USAspending bulk `usaspending_bulk` — P1 (22) — verified yes
`POST /api/v2/bulk_download/list_monthly_files/` → `FY2026_All_Contracts_Full_20260806.zip`,
`FY(All)_All_Contracts_Delta_20260806.zip` under `files.usaspending.gov/award_data_archive/`. The Full file has
`recipient_parent_uei`, `recipient_parent_name`, `base_and_all_options_value`, `period_of_performance_current_end_date`,
`multiple_or_single_award_idv` as columns — one pass builds `vendor_map`, the incumbent table and the recompete
calendar. Multi-GB; monthly rebuild + Delta top-up (the `prices_full` pattern). Scores lead 2, uniq 2, mat 3, clean 4, build 4.

### FHWA apportionment / redistribution notices `fhwa_notices` — P1 (22) — verified yes
`https://www.fhwa.dot.gov/legsregs/directives/notices/index.cfm`; N 4510.901 "Redistribution of Certain Authorized
Funds for FY2025" has a 58-row state table (Texas $60,060,280; California $56,563,816). Browser UA required.
Formula dollars → state DOT lettings 3–12 months later; chapter 05 maps state footprint → regional contractors.
Scores lead 4, uniq 4, mat 1, clean 1, build 3.

### EDGAR EX-21 subsidiaries `edgar_ex21_subsidiaries` — P2 (17) — verified yes
`data.sec.gov/submissions/CIK<10>.json` → latest 10-K accession → `Archives/edgar/data/<cik>/<acc>/index.json` →
`ex21*.htm`. Alias table for state/municipal vendor names; significant subsidiaries only. Scores lead 1, uniq 3, mat 1, clean 4, build 3.

### SAM.gov Entity API v3 `sam_entity_api` — P2 (17) — verified no
`GET https://api.sam.gov/entity-information/v3/entities?api_key=&legalBusinessName=|ueiSAM=` — highest-owner UEI,
CAGE, DBA, NAICS list. Same empty-404 as the opportunities API. Substitute: USAspending `recipient/children`.
Scores lead 1, uniq 3, mat 1, clean 5, build 2.

### SEC company_tickers.json + TickerResolver `sec_company_tickers_resolver` — P2 (16) — verified yes
§2 table. 10,407 rows; daily parquet cache; exact-then-fuzzy at 88; parent step first. Keep `cik_str`.
Scores lead 1, uniq 1, mat 1, clean 5, build 5.

### KB `securities.market_cap` `kb_securities_market_cap` — P2 (16) — verified yes
§3 denominator: 6,418 / 10,400 populated, `updated_at` 2026-06-19, no history, no revenue column.
Scores lead 1, uniq 1, mat 1, clean 5, build 5.

## 8. Caveats

- **Mapping quality bounds `cleanliness` everywhere.** Subsidiary names miss the resolver; the USAspending parent
  hop fixes federal rows (free) but parents are unstable across a family; EX-21 covers only significant subs; SAM.gov
  Entity data — the clean answer — was not reachable without a SAM.gov account. Keep `vendor_map.method`+`confidence`
  on every row so a study can drop fuzzy rows.
- **Market cap is stale and 38 % missing.** Refresh `securities` before any materiality scoring; NULL cap → score 1
  and flag, not 0. High-multiple names make cap-based ratios understate materiality — chapters may add a revenue
  ratio from EDGAR `companyfacts` (`Revenues`) as a second basis, stated in `materiality_basis`.
- **USAspending dating.** `action_date` default, DoD 90-day delay, September obligation spike, negative/NULL outlays
  on old awards, JVs and look-alikes from `recipient_search_text`, placeholder ceilings on multiple-award vehicles.
- **SAM.gov key assumption in the spec is unconfirmed.** Everything SAM.gov-shaped in chapter 02 should be planned on
  the nightly CSV (verified) with the API as a later incremental upgrade once an operator mints a key.
- **Calendars slip.** Federal appropriations have been late every year since FY1997; state sessions run over; MCO
  awards get protested for a year. Use the calendar to know *when to look*, never as the event date.
- **No ladder pattern yet for per-row events.** Today a loader can only announce "N rows staged" at level 2; the
  per-row, ticker-tagged L3/L4 event that makes `ladder_fit` useful for fuzzy program→company rows is build-phase work.
