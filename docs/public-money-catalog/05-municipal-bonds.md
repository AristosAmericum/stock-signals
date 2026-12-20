# Chapter 05 — Municipal capital + bonds

Local-government money (cities, counties, school districts, water districts,
transit agencies, port authorities) that ends up with listed vendors. The
channel is **big and almost entirely sector-level**: bond referendums, capital
plans, SRF lists and FHWA formula dollars name programs, never vendors, and the
vendors that do get named (paving, pipe, HVAC, radios) are mostly private or
too large for any one municipal contract to matter. The exceptions are
contractors and equipment makers whose market cap is smaller than a single
municipal award — those are where the chapter's edge lives, and the one P0
source below is the only feed that names vendor + dollar amount *before* the
cash moves.

Machine-readable records: [`manifests/05-municipal-bonds.sources.yaml`](./manifests/05-municipal-bonds.sources.yaml)
(15 records, every §6 field, `verified` per record). Mapping chain,
materiality formula and fiscal calendars are in `00-cross-cutting.md`; this
chapter cites the 00 infra ids `socrata_soda`, `msrb_emma`, `fhwa_notices`,
`usaspending_api`, `sec_company_tickers_resolver`, `edgar_ex21_subsidiaries`,
`kb_securities_market_cap`, `fiscal_calendars` instead of re-documenting them.

## Seller universe (KB `securities.market_cap`, 2026-06-19)

| Channel | Tickers (cap $B) | Mapping reality |
|---|---|---|
| Aggregates / paving / civil | VMC 39.3, MLM 36.6, STRL 26.5, KNF 4.9, ROAD 6.9, GVA 6.4, PRIM 5.5, ACA 6.7, EXP 6.9, TPC 4.1, ORN 0.64, SMID 0.16 | Lettings name the prime (KNF, ROAD via Lone Star Paving, GVA appear in TxDOT tabs; STRL does not); aggregates suppliers never appear. **SUM delisted (Quikrete 2025), absent from KB.** |
| Water / wastewater equipment | XYL 26.5, AWK 24.4, WTS 11.5, WMS 11.3, WTRG 10.4, CNM 9.4, ZWS 8.3, FELE 4.6, MWA 4.1, BMI 4.0, ITRI 3.6, GRC 2.3, NWPX 1.34, ERII 0.49, CWCO 0.48, CDZI 0.34 | Programs name the project class (transmission, treatment, meters); equipment awards surface only in board items and vendor press. AWK/WTRG/CWT/SJW are *buyers* (capex confirmation, not new cash). |
| Transit rolling stock | WAB 46.5, CMI 98.8; GBX 1.5 is freight only | **No US-listed transit-bus OEM in the KB**: NFI (TSX) absent, Gillig private, Proterra bankrupt, ENC's parent status unverified (REV Group announced an exit from ENC in 2024); rail cars are Alstom/Siemens/Stadler/Kawasaki/CAF. The channel is real and mostly untradeable here. |
| School construction / HVAC | TT 106.8, JCI 88.4, FIX 69.3, CARR 59.6, LII 18.5, MOD 15.7, IESC 14.2, AAON 11.2, LMB 0.95 | Bond → construction → HVAC is 12-30 months and diluted across national OEMs. |
| Engineering / PM | J 14.3, ACM 8.8, STN 7.8, TTEK 7.1, WLDN 1.34, BWMN 0.53 | Named in board items (design, CM); small-cap WLDN/BWMN can be material. |
| Municipal IT / public safety | MSI 65.6, AXON 34.1, TYL 11.8, LHX 54.9; micro REKR 0.10, GNSS 0.07, KSCP 0.03, EVLV 1.0 | Cleanest vendor naming in the whole chapter and the least material: a $280M county radio system is 0.4% of MSI. |
| Municipal broadband | CALX 2.4, ADTN 1.2, CLFD 0.55, HLIT 1.6, DY 13.7, MTZ 30.0 | Bond-funded city fiber; equipment share ~20-30% of a build; sector only. |
| Stadium beneficiaries | BATRA 3.5, MSGS 8.9, MSGE 3.5, SPHR 5.6 | Public subsidy flows to the owner; nearly all owners are private. |

**Mechanism legend (spec §4):** `authorization` (bond passed, plan adopted,
formula apportioned) · `pipeline` (dated forward item with $ and a short
bidder list) · `award` (board award / letting) · `outlay` (checkbook payment)
· `recompete_risk` (re-solicitation naming an incumbent).

## Where a municipal contract is material (numbers fetched 2026-09-11)

| Vendor (cap) | Municipal buyer | Award | Ratio | Source seen |
|---|---|---|---|---|
| **TPC** Tutor Perini ($4.10B) | NYC Dept of Design & Construction | $2.95B design-build, Brooklyn borough-based jail (May 2023) | 72% of today's cap (far more at the 2023 cap) | investors.tutorperini.com; NYC Checkbook shows DOC checks of $99,999,999.00 (2024-12-02) and $88,909,602.58 in FY2025 |
| **TPC** | Port Authority of NY & NJ (board vote 2025-06-30) / Honolulu HART (2024) | $1.871B Midtown Bus Terminal staging facility / $1.66B City Center Guideway | 46% / 40% | businesswire, investors.tutorperini.com |
| **CWCO** Consolidated Water ($0.48B) | Honolulu Board of Water Supply | $204M design-build-operate Kalaeloa desalination plant (20-yr O&M, ~$2.7M/yr fees); limited NTP 2026-07-22 released ~$6M | 42% | globenewswire 2026-07-22, SEC 8-K/EX-99 |
| **ORN** Orion Group ($0.64B) | South Carolina State Ports Authority (board approved 2024-11-19) | $88.5M Leatherman Terminal wharf extension, Port of Charleston | 14% | Post and Courier, WorkBoat, Orion PR 2024-11-21 |

Counter-examples that calibrate `materiality` = 1 for the big names: MSI ←
LA-RICS $280M multiyear radio system = 0.43%; MSI ← Chicago OEMC $24.5M paid in
2024 on contract 66808 = 0.04%; TYL ← eFileTexas ~$100M/5 yr ("largest in
company history") = 0.85%; AMRC ($1.52B) ← Portland, ME $9.4M ESPC = 0.6%.
NWPX pipe awards (Red River Valley 2022, Yadkin 2020) publish tonnage but not
dollars — the KB cannot size them without the board item.

The pattern: material events cluster in **sub-$5B contractors with lumpy
design-build backlogs** (TPC, ORN, CWCO, and by extension LMB, WLDN, BWMN,
SMID, NWPX) and are announced by the *buyer's board* days before the vendor's
press release. That is the P0 record.

---

# Registry (sorted P0 → P1 → P2)

## P0 — `legistar_board_awards` — Granicus Legistar Web API: council / transit-board contract awards

- **provider:** Granicus (Legistar InSite) — one `{client}` slug per council or board
- **endpoint:** `https://webapi.legistar.com/v1/{client}/matters?$filter=substringof('AWARD',MatterTitle) and MatterIntroDate ge datetime'2025-01-01'&$select=MatterFile,MatterTitle,MatterAgendaDate,MatterStatusName&$top=1000`; per-matter `/matters/{id}/texts/{v}`, `/attachments`; meetings `/events`
- **access:** free, no key (OData `$filter/$select/$top/$orderby`); NYC and Philadelphia return 403 without a Granicus token
- **verified:** yes 2026-09-11 — clients `metro` (LA Metro: 90 AWARD matters since 2025-01), `seattle`, `sfgov`, `pittsburgh`, `oakland`, `sanjose`, `alexandria`, `kingcounty`, `mtc` returned rows; `chicago`, `cookcounty`, `houston`, `sfmta`, `septa`, `mbta`, `wmata`, `cta` are not Legistar clients (500)
- **cadence / history:** continuous; agendas post 5-10 days before the vote; `MatterLastModifiedUtc` supports incremental pulls; ~2010+ per client
- **measures:** title carries verb + vendor + contract no. + amount + term. Verified LA Metro rows: 2025-0986 "AWARD ... Contract No. AE138681000 to Atlas Technical Consultants, Inc. ... total amount of $26,963,113" (agenda 2026-07-16); 2025-0787 "AWARD Contract No. OP118576(2)000 with El Dorado National (California), Inc. ... 220 Battery Electric Buses ... $337,698,727.58" (status **WITHDRAWN**, 2026-07-23 — statuses must be tracked)
- **mechanisms:** award, pipeline, recompete_risk · **levels:** municipal
- **lead_thesis:** the board item is the earliest dated, vendor-named, public record of a municipal award — posted before the vote, weeks-months before NTP, 6-24 months before revenue. Re-solicitation items name the incumbent at risk.
- **lead_time:** posting → vote 5-10 d; vote → NTP 2-12 wk; → revenue 6-24 mo
- **tickers:** TPC, GVA, STRL, PRIM, ROAD, KNF, ACM, J, TTEK, STN, WLDN, BWMN, MSI, TYL, AXON, XYL, BMI, ITRI, MWA, WAB, CMI, ORN, CWCO
- **mapping:** named in document → `vendor_name → resolve` with the EX-21 alias step (subsidiary names such as "Knife River Corporation - South", "Texas Sterling Construction"); unmatched = private (most rows)
- **materiality_basis:** bimodal — HART → TPC $1.66B = 40%, PANYNJ → TPC $1.871B = 46%; typical council items $1-30M vs $5B+ caps < 1% → score 3
- **signal_sketch:** daily poll per client since cursor → regex title for verb + vendor + `$` → resolve → `+1 × min(1, (amount/market_cap)/0.05)` dated at agenda posting, confirmed at `MatterPassedDate`, zeroed on Withdrawn; recompete items → −0.5 incumbent; drop rows < 0.5% of cap
- **pipeline_fit:** `gov_pipeline(level='municipal', jurisdiction=client, agency=MatterBodyName, notice_id=MatterFile, stage='board_award'|'board_solicitation', title, est_value, est_award_date=MatterAgendaDate, incumbent_ticker, published_at=MatterIntroDate, url=…/LegislationDetail.aspx?ID=&GUID=)`
- **ladder_fit:** `data_landed L2: "legistar: N new award matters ({client})"` per poll; per-row **L3** `"Board award: {vendor} {$} by {client}"` when amount/cap ≥ 5% or the vendor is sub-$2B; **L4** when the attachment lists bidders (two-sided recompete)
- **scores:** lead 4 · uniqueness 5 · materiality 3 · cleanliness 4 · build_cost 4 → **composite 32 → P0**
- **validation (spec §9):** CAR(−5,+20 td) around *agenda posting* (not vote) for resolved listed vendors with amount/cap ≥ 2% vs matched controls (same industry, 0.5-2× cap, no municipal item that month) on `security_prices`; lead-lag: quarterly board-approved $ per vendor vs next-4Q revenue surprise (EDGAR `companyfacts`) by materiality bucket; recompete: incumbent CAR from solicitation posting −90 d to award +30 d split by re-win; bar = momentum 12-1
- **caveats:** one client per call, slugs undocumented (guess from `{slug}.legistar.com`); the biggest buyers are *not* on Legistar (NY MTA, PANYNJ, CTA, SEPTA, MBTA, WMATA, Chicago) → roughly a third of the top-30 covered; amounts are free text (not-to-exceed, options, multi-year); most named vendors are private

## P1 — `tx_bond_elections` — Texas local bond election results (structured)

- **endpoint:** `https://data.texas.gov/resource/kbmc-qmvg.json?$where=electiondate >= '2025-01-01'` (SODA via 00 `socrata_soda`); 10,519 rows; BRB's own pages moved (404)
- **verified:** yes 2026-09-11 — rows: Montgomery County MUD 38, WD, 2026-05-02, $241,800,500, "Water, Sewer & Drainage", 2 for / 0 against, Carried; aggregate since 2025-01-01: Building/Carried 122 props **$18.44B**, Building/Defeated 80 $5.45B, Other/Carried 597 $105.2B (MUD water/sewer), Refund/Carried 243 $70.6B
- **measures:** governmentname, governmenttype (ISD/City/County/WD…), electiondate, amount, purpose, purposedescription (free text), votes, result
- **mechanisms:** authorization · **levels:** municipal · **lead_time:** election → issuance 3-12 mo → contracts 6-24 mo → revenue 12-36 mo
- **tickers:** JCI, TT, CARR, LII, AAON, FIX, LMB, IESC, APG, MWA, BMI, WMS, CNM, NWPX, ZWS, WTS, FELE, GRC, VMC, MLM, KNF, ROAD, STRL · **mapping:** sector → pure-plays by purpose text, Texas footprint weights from 10-Ks
- **materiality_basis:** $18.4B of school building bonds over ~3 yr vs JCI $88B / AAON $11B → single digits % even at 100% share → 1
- **signal_sketch:** monthly carried $ by class → YoY vs 3-yr same-cycle baseline → z → `+1 × z × footprint`, 12-mo decay; defeats = 0
- **pipeline_fit:** `gov_budget_lines(level='municipal', jurisdiction='TX:'+governmentname, program=purpose+':'+purposedescription, amount, published_at=electiondate)` · **ladder_fit:** L2 per election load only
- **scores:** 5 · 4 · 1 · 2 · 5 → **27 → P1** · **validation:** carried $ by class (12 m YoY) vs Texas-weighted sector revenue surprise; basket CAR around May/Nov election dates vs the pre-election Ballotpedia total
- **caveats:** Texas only; "Other" hides most water districts (classify on purposedescription); 2-voter MUD elections are developer formalities; Comptroller HB 103 database (Dec 2025) not fetched

## P1 — `txdot_bid_tabs` — TxDOT bid tabulations (every bidder, every letting)

- **endpoint:** `https://data.texas.gov/resource/de7b-7dna.json?$where=low_bidder_flag=true AND project_actual_let_date >= '2026-01-01'` — 1,059,031 rows (one per bid item per bidder; **dedupe on (project_id, vendor)**); dashboard on txdot.gov; old bid-tab pages 404
- **verified:** yes 2026-09-11 — fields vendor_name, low_bidder_flag, bid_total_amount, sealed_engineer_s_estimate, CSJ, county, district, project_type, let dates, per-item unit prices. Listed names as low bidders in the 24-mo window: Texas Materials Group (CRH) 3,979 item rows, Webber (Ferrovial FER) 2,687, **Knife River Corporation - South (KNF) 1,347**, **Lone Star Paving (ROAD) 1,273**, **Granite Construction (GVA) 350**; largest low bids belong to private Williams Brothers ($221.6M), Pulice (ACS) $205.8M, Indus $198.0M; **zero STRL low bids**
- **mechanisms:** award, outlay · **levels:** state, municipal · **lead_time:** letting → execution 2-6 wk → revenue 6-24 mo; bid/estimate ratio leads aggregates pricing 1-2 q
- **tickers:** ROAD, KNF, GVA, VMC, MLM, STRL, PRIM, ACA, EXP, USLM, ASTE · **mapping:** vendor → resolve with EX-21 aliases (Lone Star Paving → ROAD; Texas Materials → CRH); VMC/MLM are invisible (suppliers)
- **materiality_basis:** Webber $155.6M vs FER ~$30B < 1%; Lone Star $5-40M vs ROAD $6.9B < 1%; KNF South $2-20M vs $4.9B < 0.5% → 2 (volume matters, single jobs never)
- **signal_sketch:** per ticker trailing-3m low-bid $ YoY → z (award momentum); market-wide median(low bid / engineer's estimate) 3 m → +1 VMC/MLM/KNF/ROAD when rising (pricing power), −1 DOT-exposed contractors below 0.9 (underbidding)
- **pipeline_fit:** `gov_pipeline(level='state', jurisdiction='TX', agency='TxDOT:'+district, notice_id=project_id, stage='letting', naics='237310', est_value=low bid, est_award_date=let date, incumbent_ticker)` · **ladder_fit:** L2 per letting; L3 only for a resolved sub-$1B low bidder ≥ 2% of cap
- **scores:** 3 · 4 · 2 · 4 · 5 → **27 → P1** · **validation:** per-ticker 3m low-bid $ YoY vs next-2Q revenue surprise (ROAD/KNF/GVA, Texas share from 10-K); bid/estimate ratio vs VMC/MLM price/mix; CAR(−1,+10) around top-decile letting months
- **caveats:** one state (~10% of US lettings); other DOTs are PDF/Bidx/AASHTOWare (Caltrans `ppmoe.dot.ca.gov` is a JS portal) — chapter 04 owns state DOT portals; 24-month window; subs and aggregate suppliers invisible

## P1 — `city_cip_open_data` — capital improvement / commitment plans as open data

- **endpoint:** NYC Capital Commitment Plan `data.cityofnewyork.us/resource/2cmn-uidm.json` (pub_date, budline, 5-yr amounts $000) and **CPDB commitments** `djxg-kcfi.json` (`plancommdate` = planned commitment date per project, `totalcityplannedcommit`, ccpversion `fisa_2026`); MTA capital dashboard `data.ny.gov/resource/wcsa-vkhf.json`; MTA 2025-2029 ACEP `6ifx-7aaq.json` ("Purchase 355 New B-Division Cars" $1,775M; "Purchase New A-Division Cars" $3,950M); Austin Capital Open Budget `ad5y-pg42` + Public Improvement Bonds `s39q-8hvy`; Dallas CIP `vtsj-956s` (stale 2021) + Bond 2024 Locations `85fu-45q3`; Boston Capital Plan CSV (CKAN `capital-budget`); Montgomery County MD `626z-efrk` (stale 2023)
- **verified:** yes 2026-09-11 (NYC, MTA, Dallas, MoCo rows fetched). Of the top ~30 cities only NYC, NY MTA, Austin, Dallas, Boston publish structured plans; LA, Chicago (catalog returns only SSA boundaries), SF, Houston, Phoenix, Philadelphia, San Diego (`data.sandiego.gov` CIP page 404) are PDF / ArcGIS / custom
- **mechanisms:** authorization, pipeline · **levels:** municipal · **lead_time:** 12-60 mo to award; CPDB `plancommdate` → award 0-12 mo
- **tickers:** WAB, J, ACM, STN, TTEK, TPC, XYL, MWA, JCI, TT, CARR, VMC, MLM · **mapping:** program → incumbent table (agency + project type → prior awards from NYC Checkbook contracts) else sector; vendor never named
- **materiality_basis:** MTA A-Division cars $3.95B go to foreign builders; the $2.95B Brooklyn jail was a budget line for years before TPC was named → plan-stage materiality 1
- **signal_sketch:** diff successive plan versions → per (agency, program) next-24-mo planned commitment YoY → incumbent-share or sector map → `+1 × z` at pub_date; CPDB rows with `plancommdate` ≤ 6 mo → `gov_pipeline` stage `planned_commitment`
- **pipeline_fit:** `gov_budget_lines(level='municipal', jurisdiction='NYC'|'NYMTA'|…, program=budline/project_title, amount, prior_amount, published_at=pub_date)` · **ladder_fit:** L2 per publication; L3 for single lines ≥ $500M with a known incumbent
- **scores:** 5 · 4 · 1 · 2 · 3 → **25 → P1** · **validation:** planned-commitment YoY by class vs mapped basket next-4Q revenue surprise; incumbent CAR around plan publications with ≥ 20% line growth
- **caveats:** plans slip (commitment ≠ obligation); NYC amounts in $000; every city a different schema; PDF extraction for the rest

## P1 — `epa_wifia_loans` — EPA WIFIA closed loans (large dated water capital)

- **endpoint:** `https://www.epa.gov/wifia/wifia-closed-loans` — HTML table, 155 loan rows, per-loan fact-sheet PDFs · **verified:** yes 2026-09-11 — Grand Prairie Water Commission (IL) $610M closed 2026-03-26; Yorkville WaterLink (IL) $170M 2026-09-03; Amador Water Agency (CA) $58M; South Sioux City (NE) WWTP $40M
- **mechanisms:** authorization, pipeline · **levels:** municipal, state · **lead_time:** close → contracts 3-18 mo → equipment 6-30 mo
- **lead_thesis:** WIFIA funds ≤ 49% of eligible cost, so a close reveals a fully financed program ≈ 2× the loan that will be bid over 1-4 years: transmission pipe (NWPX), valves/hydrants (MWA), meters (BMI, ITRI), pumps/treatment (XYL, GRC, FELE, ERII, CWCO), distribution (CNM), engineering (J, ACM, TTEK, STN, BWMN); regulated utilities (AWK, WTRG, CWT, SJW) borrow directly
- **tickers:** NWPX, MWA, XYL, BMI, ITRI, CNM, GRC, FELE, ZWS, WTS, J, ACM, TTEK, STN, BWMN, AWK, WTRG, CWT, SJW, MSEX, ERII, CWCO · **mapping:** sector → pure-plays by project type; borrower → ticker for listed utilities
- **materiality_basis:** Grand Prairie ≈ $1.2B program; if 10% is steel pipe ($120M) vs NWPX $1.34B = 9%, but NWPX's share is unknowable ex ante → 1; the pipe award (board item / vendor PR) is the tradeable event
- **signal_sketch:** monthly closed $ × 2 by type → 12-mo YoY z → sub-sector basket, 18-mo decay; rows ≥ $250M also emitted as pipeline events
- **pipeline_fit:** `gov_pipeline(level='municipal', jurisdiction=state+':'+borrower, agency='EPA WIFIA', stage='financing_closed', naics='237110', est_value=loan×2, published_at=close date)` · **ladder_fit:** L2 per close; L3 ≥ $250M ("which pipe/treatment bidders?")
- **scores:** 4 · 4 · 1 · 2 · 4 → **24 → P1** · **validation:** 12-mo close $ by type vs NWPX/MWA/BMI next-4Q revenue surprise; NWPX CAR(−5,+20) around transmission-program closes ≥ $250M vs treatment-only closes (placebo)
- **caveats:** unversioned HTML; WIFIA is a slice of water capital (SRF, bonds fund the rest); "selected projects" page is the earlier, messier stage

## P1 — `school_construction_hvac` — bond-funded school building → HVAC/mechanical

- **endpoint:** `tx_bond_elections` filtered `purpose='Building' AND governmenttype='ISD'`; `https://ballotpedia.org/School_district_bonds_ballot_measures` (200, 1.4 MB list); `https://ballotpedia.org/School_bond_elections_in_California` (200) · **verified:** yes 2026-09-11
- **mechanisms:** authorization · **levels:** municipal · **lead_time:** 12-30 mo to HVAC orders, 18-36 mo to revenue
- **lead_thesis:** K-12 programs are ~40-50% MEP by value in renovation-heavy bonds; Texas alone carried $18.4B of Building bonds since 2025-01 (122 props; $5.4B defeated) → leads K-12 bookings at JCI/TT/CARR/LII/AAON and mechanical contractors FIX/LMB/IESC/APG
- **tickers:** JCI, TT, CARR, LII, AAON, MOD, FIX, LMB, IESC, APG, STRL · **mapping:** sector → pure-plays, K-12 weights from 10-K vertical disclosure (AAON, FIX cite education)
- **materiality_basis:** $18.4B × ~15% HVAC ≈ $0.9B/yr across all OEMs vs AAON $11.2B → ~1.6%/yr at 20% share → 1
- **signal_sketch:** 12-mo carried school-building $ (TX structured + Ballotpedia counts elsewhere) → YoY z → `+1 × z × K-12 weight`, 18-mo lag; defeat rate as negative modifier
- **pipeline_fit:** same `gov_budget_lines` rows as `tx_bond_elections` tagged `program='school_building'` · **ladder_fit:** none (L2 summary)
- **scores:** 5 · 3 · 1 · 1 · 4 → **23 → P1** · **validation:** TX+CA carried $ lagged 4-6 q vs AAON/FIX education-vertical growth and JCI/TT Americas commercial orders; placebo = residential HVAC
- **caveats:** only Texas is structured; Ballotpedia amounts live on per-measure pages; FIX/LMB/IESC are now data-center-driven, swamping K-12

## P1 — `city_checkbooks` — vendor-level payments (8 cities sampled)

| City | Endpoint | Vendor names? | API | Sample seen 2026-09-11 |
|---|---|---|---|---|
| NYC | `POST https://www.checkbooknyc.com/api` (XML) | yes, **exact match** on `payee_name` | yes | Tutor Perini Corporation FY2025: 176 records; DOC checks $99,999,999.00 and $88,909,602.58 |
| Chicago | `data.cityofchicago.org/resource/s4vu-giwb.json` | yes (6 cols) | SODA | Motorola Solutions Inc: $24.50M (2024) + $22.93M (2023) contract 66808 (OEMC); JCI Fire Protection LP $0.41M |
| Los Angeles | `controllerdata.lacity.org/resource/pggv-e4fn.json` (61 cols) | yes | SODA | Motorola FY2026: Fire $4.84M, Harbor $3.34M, Mayor $1.0M; rows dated 2026-09-01 |
| San Francisco | `data.sf.gov/resource/n9pm-xkyq.json` (old host redirects; `$group` on old host → 403) | yes (`vendor`, `contract_title`) | SODA | Motorola rows FY2027 (DT Technology) |
| Boston | CKAN `datastore_search?resource_id=7afd05bc-…&q=MOTOROLA` | yes ("Vendor Name") | CKAN | Motorola Solutions, Inc. $50,000, Emergency Preparedness, entered 2026-07-07 |
| Denver / Austin / Dallas | `wnau-xrqi` / `8c6z-qnmj` / `x5ih-idh7` | yes (payee / lgl_nm / vendor) | SODA | columns verified |
| Seattle | — | — | — | **no vendor-level checkbook on data.seattle.gov** (catalog: 0 hits) |

- **mechanisms:** outlay, award (NYC Contracts type = registered contracts, needs `category` + status pending/registered) · **levels:** municipal · **lead_time:** trailing 30-90 d; NYC registered contracts 0-30 d after award
- **tickers:** TPC, MSI, JCI, TYL, AXON, XYL, WAB, CMI, J, ACM, STN, AMRC, WLDN · **mapping:** vendor → resolve after per-city normalization ("MOTOROLA SOLUTIONS INC" / "Motorola Solutions, Inc." / "MOTOROLA INC FKA SUNCOAST"); NYC needs the alias list first (its exact-match API returned 0 for "MOTOROLA SOLUTIONS INC")
- **materiality_basis:** NYC → TPC $188.9M in two FY2025 checks = 4.6% of cap; Chicago → MSI 0.04%; LA → MSI 0.01% → 2
- **signal_sketch:** per (city, vendor) monthly paid $ → trailing-3m vs prior year and vs board-approved contract burn rate → +1 ahead of plan / −1 stalled; emit only when 12-mo receipts / cap ≥ 1%
- **pipeline_fit:** `gov_outlays(level='municipal', jurisdiction=city, agency=department, vendor_name, ticker, period=month, amount, source='checkbook:<city>/<dataset>')`; NYC Contracts → `gov_pipeline(stage='registered_contract')` · **ladder_fit:** L2 per load; L3 when 3-mo receipts ≥ 2% of cap
- **scores:** 2 · 4 · 2 · 4 · 3 → **23 → P1** · **validation:** per-vendor 3-mo municipal receipts (8 cities) YoY vs next-quarter revenue surprise for ≥ 20%-municipal names (TPC, AMRC, WLDN, TYL) — chapter 06 owns the cross-level outlay test
- **caveats:** 8 schemas; Chicago `check_date` is a bare year pre-2025; payments lag, so confirmation not lead; subsidiaries everywhere

## P1 — `ntd_fleet_inventory` — NTD vehicles by agency (replacement backlog + OEM map)

- **endpoint:** `https://datahub.transportation.gov/resource/nimp-626k.json` (2022-2024 vehicles by type and agency, with `*_ulb` = beyond useful-life counts), `6abt-uhgq` (age distribution), `3y6r-62w3` (2024 vehicles + energy); the full Revenue Vehicle Inventory with **manufacturer** is on transit.dot.gov (403 to automated clients; browser Excel) · **verified:** yes 2026-09-11 — King County Metro 2024: 516 buses (181 past ULB), 576 articulated (145), 174 trolleybuses
- **mechanisms:** pipeline · **levels:** municipal · **lead_time:** 12-36 mo
- **use:** backlog ratio per agency × grant $ (`fta_bus_grants_fr`) → expected orders by OEM (RVI share) — a **mapping table**, not a signal, because no transit-bus OEM is US-listed (see universe table)
- **tickers:** WAB, CMI, ALG, FSS · **scores:** 3 · 4 · 1 · 2 · 4 → **22 → P1** · **validation:** n/a standalone; the mapping layer for the two transit records
- **caveats:** annual, ~10 months stale; manufacturer only in the browser download; self-reported ULB counts

## P1 — `ballotpedia_local_measures` — national forward calendar of bond referendums

- **endpoint:** `https://ballotpedia.org/Local_ballot_measure_elections_in_2026` (200), `…/School_district_bonds_ballot_measures` (200: wikitext lists "District, State, Measure X, Bond Measure (Month Year) - On the ballot"; 1,777 school-bond mentions, 232 mentions of 2026); API `https://developer.ballotpedia.org/` is **paid** (GitBook docs point to a sales contact; not tested) · **verified:** yes 2026-09-11
- **mechanisms:** authorization · **levels:** municipal · **lead_time:** listing → election 2-6 mo; election → spend 12-36 mo
- **lead_thesis:** the only national list of *upcoming* bond votes with a known decision date, across school, transit, water and GO topics; amounts and project lists sit on per-measure pages
- **tickers:** JCI, TT, CARR, AAON, FIX, VMC, MLM, KNF, ROAD, XYL, MWA, BMI, WAB · **mapping:** sector by topic · **materiality_basis:** $10M rural ISD to $9B transit sales-tax measures vs $5-100B caps → 1
- **signal_sketch:** weekly low-rate scrape of topic pages → new measures (date, topic) → per-measure amount → forward calendar; on result, carried $ by topic → same transform as `tx_bond_elections`
- **pipeline_fit:** `gov_budget_lines(level='municipal', agency=topic, program=measure title, line_id=measure URL, amount, published_at=election date)` · **ladder_fit:** L2 weekly; L3 for single measures ≥ $1B
- **scores:** 5 · 3 · 1 · 2 · 2 → **22 → P1** · **validation:** sector basket CAR(−5,+20) around election dates conditioned on carried vs defeated for ≥ $500M measures; national carried $ by topic vs sector next-4Q revenue surprise
- **caveats:** no `<table>` markup (list parsing is brittle); second fetch per measure for amounts; partial coverage outside the top-100 cities; ToS forbids bulk automated extraction — the licensed API is the compliant route

## P1 — `fta_bus_grants_fr` — FTA bus grants + apportionments via Federal Register / USAspending

- **endpoint:** FR API `documents.json?conditions[agencies][]=federal-transit-administration&conditions[term]="apportionments, allocations, and program information"`; FY2026 Buses & Bus Facilities selections 2026-03-17 (doc 2026-05152; raw text: "$388,279,883 for 34" projects; Table 1 rows e.g. "AK | Manokotak Village | D2026-BUSC-100 | Purchase expansion bus | $205,000"); FY2025 apportionments notice 2025-09-15; USAspending `spending_by_award` with `program_numbers ['20.526']` → Chicago Transit Authority IL-2025-028 **$444,450,133** (2025-08-22; 100 clean-diesel buses + 17 railcars). **transit.dot.gov `/funding/apportionments` and `/lowno` return 403 to curl and WebFetch** · **verified:** yes 2026-09-11 (FR + USAspending)
- **mechanisms:** authorization, pipeline · **levels:** federal, municipal · **lead_time:** selection → board award 3-12 mo → delivery 12-30 mo
- **lead_thesis:** a grant is 80% of a specific agency's order — agency, vehicle count and fuel type are known; OEM resolves via NTD share or the later Legistar award. The FY2026 selections text names **no OEM** (0 mentions of New Flyer/Gillig/Proterra/Nova)
- **tickers:** WAB, CMI (BLBD is school buses — EPA Clean School Bus, chapter 03) · **materiality_basis:** LA Metro's 220-BEB $337.7M order would be 15%+ of NFI (TSX, not in KB) and ~0 for any KB name → 1
- **pipeline_fit:** `gov_pipeline(level='federal', agency='FTA', notice_id=D2026-BUSC-xxx, stage='grant_selected', naics='336120', est_value=amount/0.8, published_at=FR date)` · **ladder_fit:** L2 per notice; L3 ≥ $50M
- **scores:** 4 · 3 · 1 · 1 · 4 → **21 → P1** · **validation:** OEM-level and untradeable here — record the channel for a future universe expansion rather than validate now
- **caveats:** the tradeable OEMs are not US-listed; rail builders foreign; GBX is freight

## P1 — `msrb_emma_use_of_proceeds` — EMMA par by use of proceeds + OS naming (on 00 `msrb_emma`)

- **endpoint:** `https://emma.msrb.org/ToolsAndResources/NewIssueCalendar` — HTTP 200, 113 KB, **JS-rendered** (server HTML has an empty `<title>`, no issuer rows, cookie/Terms interstitial); `dataport.emma.msrb.org` is the issuer **upload** side, not a data API; bulk = paid MSRB subscriptions and the ICE Developer Portal MSRB feeds; the Bond Buyer calendar is paid; MSRB Terms of Use (2026-01-01) prohibit "data mining, crawling, scraping, robot or similar automated" access · **verified:** **no** (legal, not technical, blocker) → capped P1
- **FDTA status:** joint final rule published 2026-06-25 (SEC 33-11420) is principles-based; municipal data standards are deferred to a Phase-2 SEC rulemaking not yet proposed; EMMA Labs runs a structured-data prototype. Until then there is no lawful automated path to OS text.
- **mechanisms:** authorization, pipeline · **levels:** municipal · **lead_time:** 6-24 mo
- **lead_thesis:** priced par by use of proceeds is *funded* capital by class; OS project descriptions occasionally name the design-builder — the only pre-award vendor naming in the muni channel
- **tickers:** XYL, MWA, BMI, NWPX, CNM, JCI, TT, CARR, VMC, MLM, GVA, STRL, TPC, WAB, CALX, ADTN, CLFD · **materiality_basis:** a $600M water issue is 15% of MWA's cap in project value but MWA's share is unknowable → 1
- **pipeline_fit / ladder_fit:** `gov_budget_lines(level='municipal', jurisdiction=issuer, program=use_of_proceeds, line_id=CUSIP-6+sale date, amount=par, doc_url=OS)` if licensed; otherwise an **L4 manual tool** `emma_os_lookup(issuer)` invoked when a referendum or WIFIA close points at an issuer
- **scores:** 4 · 4 · 1 · 2 · 1 → **21 → P1** · **validation:** licensed data only
- **caveats:** do not scrape; free upstream substitutes = referendums and CIPs; free downstream = Legistar awards

## P1 — `fhwa_apportion_to_lettings` — FHWA formula dollars → state lettings (on 00 `fhwa_notices`)

- **endpoint:** Highway Statistics FA-4 obligations by state and program `https://www.fhwa.dot.gov/policyinformation/statistics/2023/fa4.cfm` (HTML 53 rows + `xls/fa4.xlsx`; FY2023 California $4,959,702K total, NHPP $2,509,055K); 104(g) semi-annual status `…/cfo/104g3a/20250331_104g3a/index.html`; FY2026 apportionment N 4510.905 (2025-10-01, $56,814,769,844) on highways.dot.gov (403 to automated fetch; legacy `fhwa.dot.gov/legsregs/directives/notices/n45108xx.cfm` pages return 200) · **verified:** yes 2026-09-11 (FA-4)
- **mechanisms:** authorization · **levels:** federal, state · **lead_time:** 6-24 mo to lettings, 12-30 mo to revenue
- **lead_thesis:** the formula is predictable; the information is in deviations — August redistribution winners, unobligated balances about to be let, and the **FY2027 reauthorization cliff** after IIJA's last year (FY2026), which is a crowded chapter-01 event
- **tickers:** VMC, MLM, KNF, ROAD, GVA, STRL, PRIM, ACA, EXP, USLM, ASTE, TEX · **mapping:** state footprint weights from 10-Ks · **materiality_basis:** TX ~$5B/yr vs ROAD $6.9B — a slice per contractor → 1
- **signal_sketch:** per state apportionment YoY + redistribution share + unobligated-balance change → footprint-weighted z → `+1 × z` at notice date; FA-4 calibrates the obligation lag
- **pipeline_fit:** `gov_budget_lines(level='federal', jurisdiction=state, agency='FHWA', program, amount, prior_amount, published_at)` · **ladder_fit:** none
- **scores:** 4 · 3 · 1 · 1 · 3 → **20 → P1** · **validation:** contractor/aggregates CAR around October apportionment and August redistribution by footprint-weighted surprise; state obligation YoY (104(g)) vs TxDOT letting $ 2-4 q later
- **caveats:** low surprise; FA-4 ~18 months stale; highways.dot.gov blocks non-browser UAs

## P1 — `epa_srf_public_portal` — SRF project-level agreements + Intended Use Plans

- **endpoint:** `https://sdwis.epa.gov/ords/sfdw_pub/r/sfdw/owsrf_public/{home,reports,srf-map}` (all 200; "detailed project specific data … signed or modified since 2021 … downloaded as excel files using the Download Report button"); CWSRF NIMS per-state PDFs (2024-05) on epa.gov; DWSRF reports page (the old NIMS URL is 404); IUPs = one PDF per state per year · **verified:** **no** — Oracle APEX interactive reports are session-bound; rows were not fetched by curl → capped P1
- **mechanisms:** authorization, pipeline · **levels:** state, municipal · **lead_time:** IUP → agreement 3-12 mo → construction 6-24 mo
- **lead_thesis:** the IUP is the state's ranked forward list (project, $, category, readiness) 6-18 months ahead; the portal's signed agreements are the award stage; category mix (lead service lines → MWA/CNM/ZWS; treatment → XYL/ERII; transmission → NWPX) leads sub-sector orders
- **tickers:** MWA, CNM, XYL, BMI, NWPX, ZWS, WTS, FELE, GRC, ERII, J, ACM, TTEK, STN, BWMN, AWK, WTRG · **materiality_basis:** BIL SRF ~$7B/yr across all water vendors → a few % of sector revenue, unattributable → 1
- **pipeline_fit:** `gov_pipeline(level='state', agency='SRF:'+program, stage='iup_listed'|'agreement_signed', naics='237110', est_value, published_at)` · **ladder_fit:** L2 per quarterly load; L3 ≥ $200M
- **scores:** 3 · 4 · 1 · 2 · 2 → **20 → P1** · **validation:** signed SRF $ by category (4q YoY) vs MWA/CNM/XYL next-4Q revenue surprise; IUP intended $ vs subsequent signed $
- **caveats:** APEX automation is fragile (browser or reversed ORDS calls); 50 IUP layouts; project-level only since 2021; vendor never named

## P1 — `municipal_it_broadband_public_safety` — Tyler / Motorola / Axon / city fiber

- **endpoint:** Legistar title matches (`substringof('Motorola',MatterTitle)` etc.), checkbook rows above, vendor press; `https://communitynets.org/content/community-network-map` (200, map only, no CSV/JSON); muni fiber bonds visible only on EMMA; BEAD is chapter 03 · **verified:** yes 2026-09-11 (checkbook + Legistar rows)
- **measures seen:** Chicago OEMC → Motorola $24.5M (2024) on 66808 + $12.3M on 33939; LA → Motorola ~$9M FY2026; LA-RICS → Motorola $280M multiyear LMR; Tyler eFileTexas ~$100M/5 yr (state); LA County → Tyler priority-based budgeting (2025-06, $ undisclosed)
- **mechanisms:** award, recompete_risk · **levels:** municipal · **lead_time:** 3-24 mo (systems), 6-36 mo (fiber)
- **tickers:** MSI, TYL, AXON, LHX, CALX, ADTN, CLFD, HLIT, GLW, DY, MTZ, REKR, GNSS, KSCP, EVLV · **materiality_basis:** $280M / MSI $65.6B = 0.43%; $24.5M/yr = 0.04%; $100M / TYL $11.8B = 0.85%; a $100M city fiber build with $25M of Clearfield gear = 4.5% of CLFD (rare); micro-caps REKR/GNSS/KSCP: a $5M contract = 5-15% → 1 for the names that matter
- **signal_sketch / ladder_fit:** same Legistar rows tagged `vertical='it_public_safety'|'broadband'`; L3 only for micro-caps ≥ 5% of cap; nothing for MSI/TYL/AXON
- **scores:** 3 · 3 · 1 · 3 · 3 → **20 → P1** · **validation:** REKR/GNSS/EVLV CAR around council postings ≥ 5% of cap vs micro-cap controls
- **caveats:** the cleanest vendor naming in the chapter is attached to the least material buyers — the textbook illustration of the materiality axis; micro-caps are illiquid (GNSS `rh_tradable` null)

## P2 — `stadium_convention_deals` — stadium / arena / convention-center subsidies

- **endpoint:** none single — Legistar stadium/arena items (verified feed), state legislatures (chapter 04), EMMA revenue-bond OS (unverified) · **verified:** no → P2 anyway
- **lead_thesis:** the subsidy is a transfer to the owner; listed owners are BATRA ($3.5B; Truist Park ~$392M Cobb County contribution, 2013), MSGS/MSGE (NY tax exemption), SPHR (Las Vegas); builders Mortenson / Turner (Hochtief-ACS) / Hunt / Clark / Populous are private or foreign; ACM/J appear only as program managers
- **tickers:** BATRA, MSGS, MSGE, SPHR, ACM, J, LYV · **scores:** 4 · 3 · 1 · 2 · 1 → **19 → P2** · **validation:** too few listed-owner events for a study; keep a case ledger
- **caveats:** headline (crowded); private beneficiaries; convention deals touch listed names only via ACM/J program management

---

## Pipeline fit summary (tables from spec §7; sketch only)

- `gov_budget_lines` ← `tx_bond_elections`, `ballotpedia_local_measures`, `school_construction_hvac`, `city_cip_open_data`, `fhwa_apportion_to_lettings`, `msrb_emma_use_of_proceeds` (if licensed), `stadium_convention_deals`
- `gov_pipeline` ← `legistar_board_awards` (stage `board_award` / `board_solicitation`), `txdot_bid_tabs` (`letting`), `city_cip_open_data` (`planned_commitment`), `epa_wifia_loans` (`financing_closed`), `epa_srf_public_portal` (`iup_listed` / `agreement_signed`), `fta_bus_grants_fr` (`grant_selected`), NYC Checkbook Contracts (`registered_contract`)
- `gov_outlays` ← `city_checkbooks`
- Incumbent tables: `ntd_fleet_inventory` (agency → OEM), NYC Checkbook contracts (agency + project type → prior vendor)
- Ladder: only `legistar_board_awards` earns per-row L3/L4 events by default; everything else is an L2 load summary plus threshold-gated L3 for very large single items.

## Gaps and caveats (read before building)

1. **Materiality is the binding constraint, not data access.** Of 15 sources, one is P0 and it is P0 only because sub-$5B design-build contractors (TPC, ORN, CWCO, LMB, WLDN, BWMN, NWPX, SMID) exist. Everything sector-level should be treated as an overlay to test against the momentum 12-1 bar, not as a standalone signal.
2. **Transit rolling stock is untradeable in this account.** NFI (TSX), Gillig (private), Proterra (bankrupt), ENC (listed-parent status unverified), and every rail-car builder (foreign) — the FTA/NTD records are kept for a future universe expansion and for OEM mapping, nothing more.
3. **EMMA is a legal blocker.** Terms prohibit automation; the calendar is JS-rendered; FDTA Phase 2 (muni standards) is not yet proposed. Use referendums + CIPs upstream and Legistar downstream; keep EMMA as a manual L4 lookup.
4. **Federal transit/highway sites block automated clients.** transit.dot.gov (apportionments, Low-No, NTD RVI) and highways.dot.gov (notices) return 403 to curl and WebFetch; Federal Register API, USAspending, datahub.transportation.gov and legacy fhwa.dot.gov paths are the substitutes.
5. **Structured referendum and letting data exist for Texas only.** Other states are Ballotpedia lists, PDFs or Bidx logins (chapter 04 covers state DOT portals). Texas is ~10% of the US market — enough for a pilot, not for a national scorer.
6. **Vendor-name hygiene dominates cleanliness.** The same vendor appears as "MOTOROLA SOLUTIONS INC", "Motorola Solutions, Inc.", "MOTOROLA INC FKA SUNCOAST", "Motorola Solutions Connectivity, Inc"; NYC's API is exact-match only. The EX-21 alias step from chapter 00 is a prerequisite, not an option.
7. **Legistar coverage is partial.** The biggest municipal buyers (NY MTA, PANYNJ, CTA, SEPTA, MBTA, WMATA, Chicago) are not Legistar clients; NYC and Philadelphia need a token. Roughly a third of the top-30 buyers are covered out of the box.
8. **Withdrawn / deferred items.** The LA Metro $337.7M bus award was withdrawn a week after posting. Every board-item signal must carry `MatterStatusName` and be reversible.
9. **Market caps are 12 weeks stale** (`securities.updated_at` 2026-06-19) and the KB has no cap history; historical materiality for backtests must be rebuilt from `security_prices` × shares (chapter 00).
10. Not done here: Caltrans/other DOT bid tabs (JS portals), the Comptroller's HB 103 Texas database (launched 2025-12), Seattle vendor payments (absent from Socrata), SRF project rows (APEX session), per-measure Ballotpedia amounts, and any paid feed (Bond Buyer, ICE MSRB, Ballotpedia API).
