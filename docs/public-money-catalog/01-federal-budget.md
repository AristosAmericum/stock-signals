# Chapter 01 — Federal budget + appropriations

**Question.** Can program-level dollars in budget documents, published months
before awards, be mapped to listed incumbents early enough to matter?

**Short answer from this survey.** Yes for a narrow tail, no for the headline.
The federal budget cycle publishes the same program line four to five times
before a dollar is obligated — President's Budget exhibit (Feb–Apr), House
committee report (Apr–Jul), Senate report (Jul–Aug), joint explanatory
statement (at enactment), then the agency spend plan — and every stage is free
and, for DoD, machine-readable (XLSX/XML). The catch is mapping and
materiality: budgets name programs, not vendors, and the lines everyone can map
(F-35, Columbia, PrSM) are 0.1–1% of a $100B+ prime's cap and fully crowded.
The edge candidates are lines under ~$300M that map to a sub-$5B incumbent
because the J-book *names the contractor* or the product is sole-source:
40mm ammunition → National Presto ($0.94B), Navy aerial targets → Kratos,
Project BioShield → SIGA ($0.31B)/Emergent ($0.41B), TSA checkpoint CT →
OSI Systems ($3.7B), ICE detention beds → GEO/CoreCivic, Naval Reactors → BWXT.

Mechanism legend (spec §4): `authorization` (money approved before any award)
· `pipeline` · `award` · `outlay` · `recompete_risk` (two-sided). This chapter
is almost entirely `authorization`; `recompete_risk` appears where a line is
zeroed, a CR blocks a ramp, or a J-book contractor field changes.

Mapping chain, materiality formula and the fiscal/appropriations calendar are
in `00-cross-cutting.md` — not repeated here. This chapter adds two
budget-specific mapping tools:

1. **J-book contractor fields.** DoD P-5a/P-21 exhibits print "Contractor and
   Location", contract method, award date and first-delivery date per line
   (verified: Navy SCN book lists General Dynamics Electric Boat per hull,
   SSBN 826–833, with construction start and delivery dates). NASA's CJ prints
   vendor + location for some elements ("Orion Main Engine — L3Harris,
   Redmond, WA"). Where the field exists, `cleanliness` is 5.
2. **USAspending account bridge** (`usaspending_account_bridge`). Any budget
   account (agency-bureau-account = Treasury main account) resolves to its
   trailing obligation share by recipient with one POST
   (`treasury_account_components`; the documented `tas_codes` filter returned
   nothing). Verified: SCN 017-1611 FY2024 → HII $1.86B + $1.29B, Fluor Marine
   Propulsion $1.62B, Electric Boat $1.42B, Marinette Marine $1.12B.

**Verification note.** The DoD Comptroller site moved to `comptroller.war.gov`;
the legacy `comptroller.defense.gov` returns 403 to non-browser clients. Army
(`asafm.army.mil`) serves an HTML interstitial and Air Force (`saffm.hq.af.mil`)
is unreachable from this box; `hhs.gov`, `cbo.gov`, `crsreports.congress.gov`
and `gao.gov` bot-block both curl and WebFetch. Everything else below was
fetched on 2026-09-11 and the numbers quoted were read from the documents.
The FY2027 President's Budget was released 2026-04-03; the FY2027 House
Defense report is H.Rept 119-715 (2026-06-26).

## Incumbent universe (examples with fetched numbers)

| Ticker | Cap (KB) | Budget line(s) | Line $ | Line / cap | Crowding |
|---|---|---|---|---|---|
| NPK | $0.94B | Army 'CTG, 40mm, All Types' (P-1 2034A-9) | FY25 $151.2M → FY27 req $146.1M | ~15% if AMTEC-dominant | few watch |
| SIGA / EBS | $0.31B / $0.41B | ASPR Project BioShield; SNS | $850.0M → $725.0M (−$125M); SNS $938.2M flat | SIGA TPOXX orders ≈ 30%+ of cap/yr | few watch |
| KTOS | $10.2B | Navy WPN 'Aerial Targets' (41 BQM-177A + 2 BQM-167A + BQM-34S restart) | $180.2M / $182.7M / $179.9M FY25/26/27 | 1.8% of cap, ~15% of revenue | moderate |
| OSIS | $3.7B | TSA 'Checkpoint Support' ($225.9M CT) + 'Screening Tech Maintenance' | $40.7M → $286.9M (7.1x); $595.5M → $810.0M | 2–6% | few watch |
| GEO / CXW | $3.9B / $2.9B | ICE 'Custody Operations' (41,500 beds) + P.L. 119-21 $45B detention | $3,840.5M → $3,687.4M; +$45B FY25–29 | >100% of combined cap | headline since Nov-2024 |
| BWXT | $18.8B | DOE NNSA 'Naval Reactors' | $1,946M → $2,346M (+20.6%) → $2,394M | 2.1% of cap, ~14% of revenue | moderate |
| HII / GD | $11.2B / $94.6B | SCN Columbia $10.23B + $4.84B AP; Virginia $8.40B + $4.14B AP (FY27) | $27.6B | HII ~30% share ≈ 70% of cap/yr | fully crowded |
| LMT | $117.8B | PrSM (338 units $491.5M FY25 → $1,226.5M FY27) | +150% | 1.0% | fully crowded |

---

# Registry (sorted P0 → P2)

## P0 — `dod_jbooks` — Component J-books (P-40/P-5a/P-21, R-2, OP-5)

- **provider / endpoint:** Navy FMB `secnav.navy.mil/fmc/fmb/Documents/27pres/{WPN,SCN,APN,OPN,PMC,PANMC}_Book.pdf`;
  Defense-Wide index `comptroller.war.gov/BudgetMaterials/FY2027budgetjustification.aspx`
  with **PDF + XML per book** (DTIC `jb` schema; OP-5 also JSON); Army/AF hosts unverified.
- **access / cadence / history:** free · annual with the PB (FY2027 dated April 2026), re-issued after reconciliation · PB2010+.
- **measures:** per line item: quantity, unit cost, $K by FY; P-5a/P-21 contractor, location, award and delivery dates; R-2 project $ and milestones.
- **mechanisms:** authorization, pipeline, recompete_risk · **levels:** federal
- **lead_thesis:** the only budget document that names the vendor and the award month — 12–30 months before the obligation appears in USAspending. Quantity ramps (LRIP→FRP), restarts and cuts are dated, signed events for the named contractor.
- **lead_time:** 12–30 months to award; 2–6 months to the committee mark.
- **tickers:** KTOS, GD, HII, TXT, LMT, RTX, NOC, DRS, AVAV, OSK, NPK, OLN, CW, BWXT, MRCY, KRMN
- **mapping:** named in document → resolve; else program → incumbent table (bridge).
- **materiality_basis:** WPN FY2027 line 15 'Aerial Targets' $179.9M; the P-40 narrative says FY27 buys 41 BQM-177A ($37.2M at $906.8K each), 2 BQM-167A and restarts BQM-34S — all Kratos builds → ~whole line to KTOS: 1.8% of cap, ~15% of revenue. SCN book names Electric Boat per Columbia hull; Columbia FY27 $10.23B + $4.84B AP vs GD $94.6B = 16%, crowded.
- **signal_sketch:** rows → `(fy, account, line_id, title, qty, amount, contractor, award_date)`; value = tanh(YoY/50%) signed for the named contractor, scaled by line $ × share / cap; separate ±1 dummies for LRIP→FRP, new start, termination, contractor change (− old / + new).
- **pipeline_fit:** `gov_budget_lines(federal, DoD, 2027, Navy, 'Aerial Targets', '1507N-15-2280', 179931, 182704, url, 2026-04-03, KTOS)`.
- **ladder_fit:** `data_landed L3: "FY27 <component> J-book: <line> <qty> units $<X>M (<YoY>%), contractor <name> → <ticker>, award <mon-yr>"` for |YoY| ≥ 25% or a contractor change with line $ ≥ 1% of cap; L4 when the contractor field is blank/TBD.
- **scores:** lead 5 · uniqueness 4 · materiality 3 · cleanliness 5 · build_cost 3 → **composite 32 → P0**
- **validation:** CAR(−5,+20) around the J-book posting date for P-5a-named tickers with line ≥ 1% of cap vs matched controls; lead–lag BY1 line YoY vs incumbent next-4Q revenue surprise by materiality bucket; recompete CAR from contractor-field change to award date.
- **verified:** yes 2026-09-11 (Navy WPN 620 pp + SCN 504 pp; Defense-Wide DLA XML; Army/AF not reachable).
- **caveats:** PDF grids need a layout-aware parser (pypdf is fine for P-1-style rows, fragile for P-5a); XML/JSON only for OSD agencies; prime only, subs invisible; version rows by `SubmissionDate` (p1r re-issues).

## P0 — `hhs_aspr_cj` — ASPR Congressional Justification (BioShield, SNS, BARDA)

- **endpoint:** `aspr.gov/sites/default/files/2026-04/ASPR-cj_0.pdf` (62 pp); index `aspr.gov/about/budget`. `hhs.gov` 403.
- **access / cadence / history:** free · annual (FY2027 posted 2026-04-03) · FY2015+.
- **measures:** BA by line (Project BioShield, SNS, BARDA, Pandemic Influenza) + threat-area narrative (smallpox therapeutics/vaccines incl. TPOXX and JYNNEOS, anthrax, Ebola, botulinum antitoxin).
- **mechanisms:** authorization, recompete_risk · **levels:** federal
- **lead_thesis:** BioShield/SNS is the *only* customer for a few micro-cap MCM makers; the April line and the June–Sep marks bound option exercises 6–18 months out; a cut is a dated bearish event for the basket.
- **lead_time:** 6–18 months to procurement; ~9 months to enactment.
- **tickers:** SIGA, EBS, DVAX · **mapping:** program → incumbent table by threat area (SIGA = smallpox antiviral; EBS = anthrax/ACAM2000/BAT; Bavarian Nordic non-US).
- **materiality_basis:** Project BioShield $825.0M (FY25) → $850.0M (FY26) → **$725.0M FY27 request (−$125.0M, −14.7%)**; SNS $918.2M → $938.2M → $938.2M. SIGA's TPOXX deliveries have run ~$100M+/yr ≈ 30%+ of its $0.31B cap → a 15% program cut is a ≥10%-of-cap event.
- **signal_sketch:** line YoY vs enacted → tanh(YoY/25%) × exposure (SIGA 1.0, EBS 0.7, DVAX 0.3); event dummies on CJ date and each mark; 90-day decay.
- **pipeline_fit:** `gov_budget_lines(federal, HHS, 2027, ASPR, 'Project BioShield', 'PHSSEF-PBS', 725000, 850000, url, 2026-04-03, NULL)` + one `security_sentiment` row per exposed ticker.
- **ladder_fit:** `data_landed L3: "FY27 ASPR CJ: Project BioShield −$125M (−14.7%) to $725M; SNS flat — exposure SIGA/EBS"`; L4 when a new threat-area procurement is named.
- **scores:** lead 4 · uniqueness 4 · materiality 5 · cleanliness 3 · build_cost 2 → **composite 31 → P0**
- **validation:** CAR(−5,+20) for SIGA/EBS/DVAX around the CJ posting and the LHHS report dates (FY2026: S.Rept 119-55 2025-08-01, H.Rept 119-271 2025-09-11; FY2027: H.Rept 119-696 2026-06-11), signed by the BioShield change, vs a small-cap biotech control; lead–lag enacted BioShield YoY vs SIGA/EBS product-revenue surprise.
- **verified:** yes 2026-09-11 (table on p.10 read).
- **caveats:** PDF; ~10 products share the line (hand-maintained weights); multi-year money can be absorbed by carryover; illiquid micro-caps; non-US incumbents outside the universe.

## P0 — `dod_p1_r1_o1` — DoD Comptroller P-1 / R-1 / O-1 exhibits (XLSX)

- **endpoint:** `comptroller.war.gov/Portals/45/Documents/defbudget/FY2027/{p1,p1r,r1,o1,m1,c1,rf1}_display.xlsx`; PDFs `FY2027_p1.pdf` etc.; 'Program Acquisition Cost by Weapon System' `FY2027_Weapons.pdf`.
- **access / cadence / history:** free · annual (FY2027 2026-04-03; FY2026 June 2025) · PDFs FY1998+, XLSX recent years.
- **measures:** P-1 1,140 rows × {account, org, BA, BSA, line, BLI code/title, cost type, FY25 actual qty/$K, FY25 reconciliation, FY26 enacted, FY26 P.L. 119-21 spend plan, FY27 request}; R-1 1,166 PE rows; O-1 398 SAG rows (no vendor granularity).
- **mechanisms:** authorization, recompete_risk · **levels:** federal
- **lead_thesis:** BY1 line dollars and quantities are the earliest public statement of how much of a program will be bought; YoY line growth leads obligations by 12–30 months; zeroed lines are dated cuts (E-7: R-1 $1,097M FY26 enacted → blank FY27 request).
- **lead_time:** 12–30 months to award; 2–3 months to the House mark.
- **tickers:** NPK, KTOS, OLN, HII, GD, LMT, RTX, NOC, TXT, AVAV, DRS, OSK, LHX, BA · **mapping:** program → incumbent table (BLI → contractor via J-book or bridge); some lines single-vendor by construction.
- **materiality_basis:** 'CTG, 40mm, All Types' FY25 $151.2M, FY27 $146.1M (House recommends $146.1M) → NPK ~15% of cap if AMTEC-dominant. 'Aerial Targets' → KTOS 1.8%. PrSM 338 units $491.5M → $1,226.5M (+150%) → LMT 1.0%. Javelin $417.0M → <0.5%. Golden Dome Fund (3007D): FY26 spend plan $10.62B space + $3.60B MDA RDT&E; FY27 MDA RDT&E $4.13B, space $4.54B, MDA procurement $1.78B — primes crowded, small-cap subs (KRMN, VOYG, BKSY) unmapped.
- **signal_sketch:** per BLI (cost type 'A' only): yoy = (BY1 − PY enacted)/PY; value = tanh(yoy/50%); m = line $ × share / cap; emit per incumbent when m ≥ 0.5%; zeroed line → −m; date = posting date.
- **pipeline_fit:** `gov_budget_lines(federal, DoD, 2027, Army, 'CTG, 40mm, All Types', '2034A-9-3222ER8001', 146105, 151217, p1_display.xlsx, 2026-04-03, NPK)`.
- **ladder_fit:** L2 for mapped lines with |yoy| ≥ 25% and m ≥ 1%; L3 for unmapped lines ≥ $100M and for zeroed lines.
- **scores:** lead 5 · uniqueness 3 · materiality 3 · cleanliness 3 · build_cost 5 → **composite 30 → P0**
- **validation:** CAR(−5,+20) around posting date by materiality bucket (<1%, 1–10%, >10%), top-6 primes excluded to isolate the tail; lead–lag BLI YoY (request and enacted) vs next-4Q revenue surprise; benchmark momentum 12-1; incremental test vs the House mark.
- **verified:** yes 2026-09-11 (three FY2027 XLSX parsed; FY2026/FY2027 PDFs fetched).
- **caveats:** history is PDF; O-1 useless for mapping; base vs reconciliation columns must be versioned; titles get renamed (codes are stable within a component); headline lines are fully crowded.

## P0 — `dhs_cj` — DHS Congressional Budget Justification (per component)

- **endpoint:** `dhs.gov/publication/congressional-budget-justification-fiscal-year-fy-2027` → `dhs.gov/sites/default/files/2026-04/26_0403_ocfo_fy27-budget-{immigration-and-customs-enforcement,transportation-security-administration,customs-and-border-protection,...}.pdf`.
- **access / cadence / history:** free · annual (2026-04-03) · per-component CJs FY2015+.
- **measures:** PPA Level II BA (FY25 enacted / FY26 enacted / FY27 request), quantities (beds, ADP, CT units), performance measures.
- **mechanisms:** authorization, recompete_risk · **levels:** federal
- **lead_thesis:** DHS PPAs map to unusually concentrated listed vendor sets (detention → GEO/CXW; checkpoint CT → OSIS/Leidos/Smiths); request and unit counts precede task orders by 6–18 months.
- **lead_time:** 6–18 months; ~3 months to the House DHS mark (FY2026 H.Rept 119-173, 2025-06-26).
- **tickers:** GEO, CXW, OSIS, LDOS, PLTR, ESLT · **mapping:** program → incumbent table; vendor share by PSC/NAICS under the DHS TAS.
- **materiality_basis:** TSA 'Checkpoint Support' $40.7M → **$286.9M (7.1x)** incl. $225.9M CT; 'Screening Technology Maintenance' $595.5M → $810.0M (+36%) — OSIS 6.2% of cap if it won all, 2–3% at a plausible share. ICE 'Custody Operations' $3,840.5M → $3,687.4M (−4.0%) for 41,500 beds; ADP 48,706 end-FY25 (+29%).
- **signal_sketch:** PPA YoY → tanh(yoy/50%) × exposure (GEO 0.6/CXW 0.4; OSIS 0.4); bed/unit deltas as a second feature; re-emit at marks.
- **pipeline_fit:** `gov_budget_lines(federal, DHS, 2027, TSA, 'Checkpoint Support', 'TSA-PPA-CheckpointSupport', 286910, 40678, url, 2026-04-03, NULL)` + `security_sentiment` rows.
- **ladder_fit:** `data_landed L3: "FY27 DHS CJ: TSA Checkpoint Support +$246M (7x) incl. $225.9M CT — who holds the CT IDIQ?"`; L2 for Custody Operations / bed counts → GEO, CXW.
- **scores:** lead 4 · uniqueness 4 · materiality 4 · cleanliness 4 · build_cost 2 → **composite 30 → P0**
- **validation:** CAR(−5,+20) for GEO/CXW around CJ + DHS report dates signed by Custody Ops/bed change, and OSIS around TSA technology lines, vs matched controls; lead–lag Custody Ops enacted YoY vs GEO/CXW revenue surprise; pre-register the post-2025 window (the Nov-2024 election repricing dominates history).
- **verified:** yes 2026-09-11 (ICE 161 pp, TSA 247 pp).
- **caveats:** PDF; PPA restructures between years; detention money increasingly via reconciliation, read both; CBP incumbents private/foreign; CR-funded stretches mute the enacted column.

## P1 — `approps_supplemental_reconciliation` — Supplemental + reconciliation bill text (composite 28)

- **endpoint:** `api.congress.gov/v3/bill/{c}/{t}/{n}/text` → enrolled XML/HTML (e.g. `/bill/119/hr/1/text`), `/law/119/pub/21`; GovInfo PLAW.
- **access / cadence:** free-key (repo `CONGRESS_GOV_API_KEY`) · event-driven.
- **mechanisms:** authorization, pipeline · **tickers:** GEO, CXW, HII, GD, KTOS, AVAV, LMT, RTX, LHX, ONDS, RCAT
- **materiality_basis:** P.L. 119-21: "**$45,000,000,000** … for single adult alien detention capacity and family residential center capacity", FY2025–2029 (~$11B/yr) vs GEO + CXW $6.8B combined cap; defense title: $1.534B small-USV production, $2.1B medium USVs, $1.3B UUV production, $5.6B space-based/boost-phase intercept, $7.2B space-based sensors, $380M LRASM capacity, $250M shipbuilding turbine generators.
- **signal_sketch / pipeline_fit / ladder_fit:** paragraph $ / mapped caps → event dummy at each text version (introduced, passed, enrolled); `gov_budget_lines` row per paragraph + `security_sentiment` per mapped ticker; `data_landed L4: "Bill text <n> v<ver>: $<X>B for <purpose> — map beneficiaries"` for ≥ $250M paragraphs, L2 at enactment.
- **scores:** lead 3 · uniqueness 2 · materiality 5 · cleanliness 4 · build_cost 4 → 28 → P1
- **validation:** CAR at first text posting / chamber passage / enactment for mapped incumbents; GEO/CXW-2025 is the pilot (text May 2025, enacted 2025-07-04) with the pre-registered caveat that the election move came first.
- **verified:** yes 2026-09-11 (1.75 MB enrolled XML; paragraphs read).
- **caveats:** headline money; purposes often agency-wide; multi-year availability → watch the P-1 spend-plan column, not the enactment; USLM XML parsing.

## P1 — `congress_committee_reports` — Appropriations committee reports via Congress.gov API (composite 28)

- **endpoint:** `api.congress.gov/v3/committee-report/119/hrpt/715/text` → `congress.gov/119/crpt/hrpt715/generated/CRPT-119hrpt715.htm`; discovery via GovInfo `POST /search {collection:CRPT "appropriations bill, 2027"}`; committee-hosted PDFs days earlier (`appropriations.senate.gov/imo/media/doc/fy26_ewd_bill_report.pdf` verified).
- **cadence:** 12 House + ≤12 Senate reports per cycle, Apr–Sep (FY2027 House: MilCon-VA 119-622 04-23 … E&W 667 05-22, LHHS 696 06-11, Defense 715 06-26).
- **mechanisms:** authorization, recompete_risk · **tickers:** GD, HII, LMT, KTOS, NPK, SIGA, EBS, GEO, CXW, OSIS
- **materiality_basis:** H.Rept 119-715: 'COLUMBIA CLASS SUBMARINE [AP-CY] 4,763,342 → 4,838,342 (+75,000)'; 'PRECISION STRIKE MISSILE 1,226,526 → 1,200,024 (−26,502, "Increment 2 rate tooling")'; 40mm 146,105 (0); Aerial Targets 179,931 (0); Javelin 417,031 (0). Committee deltas are small vs cap (+$75M = 0.7% HII); the sign and the reason text are the information.
- **signal_sketch / pipeline_fit / ladder_fit:** parse fixed-width rows (line | title | request | recommendation | change); value = tanh(change/request / 10%) scaled by the full line's materiality; `gov_budget_lines(jurisdiction='House Appropriations', …, prior_amount=request)`; `data_landed L2: "H.Rept <n>: <line> <±$X>K (<pct>) — <reason>"` for |change| ≥ 10%, L3 for directive paragraphs naming a single-incumbent program.
- **scores:** lead 4 · uniqueness 3 · materiality 3 · cleanliness 3 · build_cost 5 → 28 → P1
- **validation:** CAR around `issueDate` (and the earlier committee-site date) for |change| ≥ 10% lines, compared with the request-date CAR to measure incremental information; House mark vs enacted (JES) predictive test.
- **verified:** yes 2026-09-11 (119-162 and 119-715 metadata + text; CRPT search lists for FY2026/FY2027).
- **caveats:** `<pre>` fixed-width tables split across pages; Senate lags and skips; recommendation ≠ law; shared 5,000/hr api.data.gov key.

## P1 — `doe_nnsa_cj` — DOE/NNSA Congressional Justification (composite 26)

- **endpoint:** `energy.gov/cfo/articles/fy-2027-budget-justification` (JS document pages); FY2026 PDFs `energy.gov/sites/default/files/2025-06/doe-fy-2026-vol-1.pdf` (NNSA, 564 pp), `-vol-3.pdf` (NE), `-vol-6-em_0.pdf`.
- **mechanisms:** authorization, recompete_risk · **tickers:** BWXT, FLR, LEU, AMTM, CW
- **materiality_basis:** Naval Reactors $1,946.0M (FY24 = FY25) → **$2,346.0M FY26 (+$400M, +20.6%)** → $2,394M FY27 (Public Budget Database); Bettis $641.3M, Knolls $715.7M, NRF $811.1M (Fluor Marine Propulsion M&O). BWXT: +$400M = 2.1% of cap, ~14% of revenue. HALEU line (LEU $3.77B) not extracted — FY2027 Vol 3 link unresolved.
- **signal_sketch / pipeline_fit / ladder_fit:** program YoY → tanh(yoy/25%) × exposure (BWXT 1.0, FLR 0.3, LEU 1.0 HALEU); `gov_budget_lines(federal, DOE, NNSA, 'Naval Reactors', '019-05-0314', 2346000, 1946000, …, BWXT)`; `data_landed L2: "DOE CJ: Naval Reactors +20.6% → BWXT"`, L3 for HALEU/advanced-reactor awardees.
- **scores:** lead 4 · uniqueness 3 · materiality 3 · cleanliness 4 · build_cost 2 → 26 → P1
- **validation:** CAR for BWXT/FLR/LEU around volume posting and E&W report dates (FY2027 H.Rept 119-667, 2026-05-22); lead–lag NR enacted YoY vs BWXT Government Operations revenue surprise.
- **verified:** yes 2026-09-11 (FY2026 Vol 1 fetched; FY2027 volume PDFs not resolved).
- **caveats:** JS-rendered document pages; NR is stable and analyst-covered; EM JVs approximate to parent share.

## P1 — `omb_budget_db_appendix` — Public Budget Database + Appendix (composite 25)

- **endpoint:** `api.govinfo.gov/packages/BUDGET-2027-DB/zip` → `BUDGET-2027-DB-1.xlsx` (budget authority, 5,129 rows × FY1976–FY2031), `-2` outlays (5,761), `-3` receipts; Appendix `BUDGET-2027-APP` (38 agency granules, PDF only) and `whitehouse.gov/wp-content/uploads/2026/04/appendix_fy2027.pdf`.
- **access / cadence / history:** api.data.gov key (repo key works) · annual + Mid-Session Review · FY1976+.
- **mechanisms:** authorization · **tickers:** [] (account level)
- **materiality_basis:** SCN 007-15-1611 BA $27.5B FY24, $29.4B FY25, $24.6B FY26, **$60.2B FY27 request** (+ a second $5.6B row); bridge shows HII ~30% of FY24 obligations — an account YoY of +$35B is >100% of HII's cap, but the whole market reads the shipbuilding topline.
- **signal_sketch / pipeline_fit / ladder_fit:** account YoY distributed by trailing-3-yr recipient share; `gov_budget_lines(…, 'Shipbuilding and Conversion, Navy', '007-15-1611', 60176000, 24587000, …)`; `data_landed L2` for accounts ≥ $500M with |yoy| ≥ 25%.
- **scores:** lead 5 · uniqueness 2 · materiality 2 · cleanliness 2 · build_cost 5 → 25 → P1
- **validation:** lead–lag account BA YoY vs share-weighted recipient revenue surprise 4–8Q; release-date event study by account basket ex top-6 primes.
- **verified:** yes 2026-09-11 (zip + three XLSX parsed; APP granules listed).
- **caveats:** no program lines; request ≠ enacted in CR years; Appendix PDF-only; `BUDGET-2026-DB` does not exist on GovInfo (piecemeal FY2026 release) — expect odd-year gaps.

## P1 — `approps_joint_explanatory_statement` — JES / conference tables in the Congressional Record (composite 24)

- **endpoint:** GovInfo `POST /search {collection:CREC "joint explanatory statement" "H.R. 6938"}` → `govinfo.gov/content/pkg/CREC-2026-01-08/html/CREC-2026-01-08-pt1-PgH151.htm` (628 KB; E&W tables for P.L. 119-74); Rules Committee PDF at filing.
- **mechanisms:** authorization, recompete_risk · **tickers:** BWXT, GD, HII, SIGA, GEO, CXW, OSIS
- **lead / materiality:** days to enactment, 3–12 months to obligation; materiality = the underlying line; incremental information = final vs House/Senate marks.
- **signal_sketch / pipeline_fit / ladder_fit:** value = tanh((enacted − request)/request / 10%) plus a 'resolution' feature (enacted vs max(House, Senate)); `gov_budget_lines(jurisdiction='enacted', …)`; `data_landed L2` for |delta| ≥ 10% mapped lines.
- **scores:** lead 3 · uniqueness 3 · materiality 3 · cleanliness 3 · build_cost 3 → 24 → P1
- **validation:** CAR around JES posting for lines differing from BOTH marks by ≥ 10%, vs CAR at the House mark.
- **verified:** yes 2026-09-11 (granule HTML fetched, account tables seen).
- **caveats:** search-based discovery; tables split across CREC pages; none for months in CR years.

## P1 — `nasa_cj` — NASA Budget Estimates (composite 24)

- **endpoint:** `nasa.gov/wp-content/uploads/2026/04/fiscal-year-2027-full-budget-request.pdf` (384 pp); index `nasa.gov/fiscal-year-2027-budget-request/`.
- **mechanisms:** authorization, recompete_risk · **tickers:** LUNR, RKLB, RDW, FLY, VOYG, LHX, BA, NOC, LMT
- **materiality_basis:** 'Lunar Discovery and Exploration' (CLPS parent) $204.0M FY27 (outyears 218.8/234.2/234.6/234.6) — one CLPS task order ~$100M ≈ 2% of LUNR ($4.96B) or FLY ($5.08B); 'Commercial LEO Development' $299.7M FY27 → $599.8M FY29 (VOYG $2.22B, Starlab); HLS $1,518.5M (private primes); SLS $1,412.6M FY27 → $0 after.
- **signal_sketch / pipeline_fit / ladder_fit:** project YoY + outyear slope; cancellation → −(project $ × share / cap); `gov_budget_lines(NASA, ESDMD, 'Commercial LEO Development', …)`; `data_landed L3` for space small caps, L4 for new commercial programs (who is contracted?).
- **scores:** lead 4 · uniqueness 3 · materiality 2 · cleanliness 3 · build_cost 3 → 24 → P1
- **validation:** CAR around CJ posting for LUNR/FLY/RDW/VOYG vs a space-SPAC control basket; exploratory (small N).
- **verified:** yes 2026-09-11.
- **caveats:** line names restructure between years ('--' prior-year columns); big money goes to private primes; RKLB ($62B) is no longer small; chronically CR-funded.

## P1 — `va_cj` — VA Budget Submission (composite 22)

- **endpoint:** `va.gov/budget/products.asp` → `department.va.gov/wp-content/uploads/2026/04/{2027-BiB,Volume-1..5}.pdf` (Vol 3 Benefits, 369 pp).
- **mechanisms:** authorization, recompete_risk · **tickers:** MMS, ORCL, UNH
- **materiality_basis:** 'Contract Exam Pilot Program – VBA' printed 8,149,021 (FY25) / 6,866,840 (FY26) / 8,427,639 (FY27 request), **units as printed — not confirmed**; Maximus ($2.93B) is a major MDE vendor with QTC (private) and Optum.
- **scores:** lead 3 · uniqueness 3 · materiality 3 · cleanliness 2 · build_cost 2 → 22 → P1
- **pipeline / ladder / validation:** `gov_budget_lines(VA, VBA, 'Contract Exam Pilot Program', …, MMS)`; `data_landed L3` after confirming units; CAR for MMS around volume + MilCon-VA report (FY2027 H.Rept 119-622, 2026-04-23).
- **verified:** yes 2026-09-11 (Vol 1, Vol 3 fetched; exam lines read).
- **caveats:** five large PDFs; mandatory/discretionary mix; multi-award shares unknown; unit ambiguity.

## P2 — `continuing_resolutions` (19) · `cbo_cost_estimates` (19) · `usaspending_account_bridge` (19, infra) · `crs_gao_trackers` (15)

- **continuing_resolutions** — `api.congress.gov/v3/bill/119/hr/5371` → P.L. 119-37 (verified); OMB anomalies letters not fetched. Mechanism `recompete_risk`: a CR freezes new starts and rate increases, so every large requested ramp above (PrSM +150%, SCN +$35B, TSA CT 7x) is bearish-delayed while the CR runs and released by a named anomaly. Fit: a state variable gating the authorization signals, not a signal. lead 3 · uniq 3 · mat 1 · clean 1 · build 4.
- **cbo_cost_estimates** — RSS `cbo.gov/publications/all/rss.xml` (verified; HTML 403). Bill-level, vendor-blind; sector tilt only via `legislation_canonical`. lead 4 · uniq 3 · mat 1 · clean 1 · build 2.
- **usaspending_account_bridge** — `GET /api/v2/federal_accounts/017-1611/` (FY2026 obligations $37.3B, resources $59.7B) and `POST /api/v2/search/spending_by_category/recipient/` with `treasury_account_components:[{aid:'017',main:'1611'}]` (verified rows above). Infra for `incumbent_ticker` + share; proposed L4 tool `usaspending_account_recipients(account, fy)`. Gotchas: `tas_codes` filter returned empty; `federal_account_ids` appeared ignored; POSTs take 60–90 s. lead 1 · uniq 2 · mat 2 · clean 4 · build 5.
- **crs_gao_trackers** — `api.congress.gov/v3/crsreport` (verified: R49344 'Status of FY2027 LHHS Appropriations' 2026-09-08, R49342 DHS FY2027, R49046 E&W funding history); `crsreports.congress.gov` and `gao.gov` 403. Calendar/QA input only. lead 2 · uniq 2 · mat 1 · clean 1 · build 4.

---

## Ladder events and KB fit (summary)

Rows that should become research-ladder events (`data_landed`, spec §7):

| Source | Level | Event title template | Trigger |
|---|---|---|---|
| `dod_p1_r1_o1` | L2 | `FY27 P-1: CTG, 40mm, All Types $146.1M (−3%) → NPK` | mapped, \|yoy\| ≥ 25%, m ≥ 1% |
| `dod_p1_r1_o1` | L3 | `FY27 R-1: E-7 $1,097M → $0 — cancelled or moved?` | zeroed line ≥ $100M |
| `dod_jbooks` | L3 | `FY27 WPN J-book: Aerial Targets 41 BQM-177A $179.9M, contractor Kratos → KTOS` | contractor change or \|yoy\| ≥ 25% |
| `hhs_aspr_cj` | L3 | `FY27 ASPR CJ: Project BioShield −$125M (−14.7%) — SIGA/EBS` | any BioShield/SNS change |
| `dhs_cj` | L3 | `FY27 DHS CJ: TSA Checkpoint Support +$246M (7x), $225.9M CT — who holds the IDIQ?` | PPA \|yoy\| ≥ 25% |
| `congress_committee_reports` | L2 | `H.Rept 119-715: Columbia AP-CY +$75,000K (+1.6%) → GD/HII` | \|change\| ≥ 10% of request |
| `approps_supplemental_reconciliation` | L4 | `H.R. 1 enrolled: $45B ICE detention capacity FY25–29 — map beneficiaries` | paragraph ≥ $250M |

All authorization rows land in the proposed `gov_budget_lines` table with
`published_at` = document posting date (never the fiscal date) and
`incumbent_ticker` filled by the J-book contractor field or the account bridge.

## Validation designs (spec §9, per P0)

1. **Event study.** CAR(−5, +20 trading days) around the *posting date* of the
   exhibit/CJ/report for every mapped incumbent, vs matched controls (same
   sector, similar cap, no line exposure) from `security_prices`; bucket by
   materiality (<1%, 1–10%, >10% of cap) and exclude the six largest primes in
   a second pass. Dates for the last two cycles are known: PB FY2026 exhibits
   June 2025, House Defense report 2025-06-16; PB FY2027 2026-04-03, House
   Defense report 2026-06-26, LHHS 2026-06-11, DHS via CRPT search.
2. **Lead–lag.** Line YoY (request, then enacted) vs the incumbent's next-4Q
   revenue surprise from EDGAR XBRL `companyfacts`, by materiality bucket;
   the NR → BWXT, BioShield → SIGA and 40mm → NPK pairs are the cleanest.
3. **Recompete.** Incumbent CAR from a J-book contractor-field change (or a
   zeroed line) to the award date, split by whether the incumbent re-won.
4. **Incremental information.** For each line, CAR at the request date vs at
   the House mark vs at the JES — does anything after the request move price?
5. Benchmark: momentum 12-1, as in the July catalog.

## Caveats

- **Crowding is the default.** Every DoD line over ~$1B is read the day it
  posts by sell-side defense analysts and trade press; the catalog's scores
  assume the small-cap tail is where any edge lives, and that tail has few
  names (NPK, SIGA, EBS, KTOS, OSIS, GEO/CXW, LEU, LUNR/FLY/VOYG) and thin
  liquidity.
- **Request ≠ enacted ≠ obligated.** FY2026 ran on a CR with a lapse before
  P.L. 119-37 and a January minibus; FY2027 will likely start on a CR. Treat
  the request as a hypothesis and re-score at each later stage; multi-year
  reconciliation money is spent on the agency's schedule (watch the P-1
  'PL 119-21 Spend Plan' column).
- **Mapping quality bounds everything.** Only the J-book contractor field and
  a few sole-source programs give cleanliness 5; account-level sources
  (Public Budget Database, Appendix, O-1) cannot be mapped without the
  USAspending bridge, whose recipient names are messy (two HII spellings).
- **Host fragility.** DoD moved domains (`.war.gov`); Army/AF J-book hosts and
  `hhs.gov`, `cbo.gov`, CRS, GAO bot-block non-browser clients; energy.gov
  document pages are JS-rendered. A loader needs a browser-like client or
  mirrors, and every URL pattern is year-specific.
- **PDF parsing.** Except the DoD XLSX/XML and the Congress.gov HTML, every
  primary document is a PDF with layout-dependent tables; `build_cost` 2–3
  is honest, not pessimistic.
- **Unconfirmed figures.** VA contract-exam units; DOE FY2027 HALEU line; the
  NPK share of the 40mm line (AMTEC is the lead 40mm systems contractor, share
  not measured) — each is flagged in the manifest and must be checked before
  a study uses it.
