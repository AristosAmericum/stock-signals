# Public-Money Data-Source Catalog

A catalog of **free/public** sources for reading government money — city, state, federal — *before* it
reaches a listed company. The repo already holds the downstream end (Quiver `gov_contracts` awards,
USAspending as a ladder tool). This catalog looks upstream of the award: budget request → appropriation /
bond approval → procurement pipeline → award / obligation → outlay. Every stage is public; the award is what
the market already sees; the question is whether an earlier stage can be mapped to a ticker early enough
to trade. Spec: `docs/superpowers/specs/2026-09-11-public-money-catalog-design.md`.

Two facts shape every record. **Budgets name programs, not vendors** — mapping needs an incumbent table or a
sole-source situation, so chapter 00's mapping chain bounds `cleanliness` everywhere. **Cash only moves a
stock when it is material** — $50M is noise for Lockheed and a regime change for a $400M contractor, so
`materiality` (expected cash / market cap) is a rubric axis, not a filter, and the edge candidates cluster in
sub-$5B names. Seven research units fetched every endpoint on 2026-09-11; 99 records (14 P0 / 68 P1 / 17 P2)
carry the raw numbers they saw. Docs only: no loader, scorer or config change is implemented here.
Synthesis outputs: [`RANKING.md`](./RANKING.md) (P0 + top P1 with raw axes) and
[`FIRST-STUDY.md`](./FIRST-STUDY.md) (the recommended first mini-study).

## Chapters

| # | Chapter | Records | P0 | Headline |
|---|---|---|---|---|
| 00 | [Cross-cutting: mapping, materiality, calendars](./00-cross-cutting.md) · [manifest](./manifests/00-cross-cutting.sources.yaml) | 14 | 0 (infra) | resolver fails on subsidiaries; USAspending parent hop is the free fix; caps stale/38% NULL |
| 01 | [Federal budget + appropriations](./01-federal-budget.md) · [manifest](./manifests/01-federal-budget.sources.yaml) | 15 | 4 | J-books name the contractor; edge only in sub-$300M lines → sub-$5B incumbents (NPK, KTOS, SIGA, OSIS) |
| 02 | [Federal procurement pipeline](./02-federal-pipeline.md) · [manifest](./manifests/02-federal-pipeline.sources.yaml) | 13 | 4 | recompete calendar + agency forecasts date small-cap incumbency risk (WYY 0.78×, DLHC 1.35× cap) |
| 03 | [Federal grants, loans, subsidies](./03-federal-grants.md) · [manifest](./manifests/03-federal-grants.sources.yaml) | 13 | 4 | first agency-named stage is a multiple of cap for sub-$2B recipients; sign is two-sided |
| 04 | [State budgets + procurement](./04-state-budgets.md) · [manifest](./manifests/04-state-budgets.sources.yaml) | 15 | 1 | Medicaid MCO NOIAs: measured CNC +6.9% / MOH −4.2% (FL 2024-04); everything else is infra for it |
| 05 | [Municipal capital + bonds](./05-municipal-bonds.md) · [manifest](./manifests/05-municipal-bonds.sources.yaml) | 15 | 1 | Legistar board items name vendor + $ before the vote (TPC 72% of cap); the rest is sector overlay |
| 06 | [Payments + outlays (confirmation)](./06-outlays.md) · [manifest](./manifests/06-outlays.sources.yaml) | 14 | 0 (by design) | File C outlays nowcast civilian vendors 1–2.5 months before earnings; DoD is a hole |

## The money pipeline

```
 authorization              pipeline                          award / obligation           outlay
 ─────────────              ────────                          ──────────────────           ──────
 President's budget   →  agency forecast (incumbent, band) →  SAM award notice          →  File C / MTS / DTS
 J-book line, CJ PPA  →  sources sought → RFP → protest    →  USAspending / FPDS row    →  state checkbook
 committee mark / JES →  grant NOFO → selection / CC / PMT →  FABS row, DOE agreement   →  draws, milestones
 state enacted budget →  state RFP → NOIA → protest        →  contract register row     →  plan enrollment
 bond referendum, CIP →  Legistar agenda item (vendor, $)   →  board vote, letting       →  city checkbook
 lead: 6–30 months        weeks–months                        days–0 (drift only)          trailing (confirms)
```

## Mechanisms (spec §4)

1. `authorization` — money approved for a program before any award (line growth, enacted bill, bond passed). Bullish the incumbent; lead months.
2. `pipeline` — a dated forward calendar item with value and an incumbent or short bidder list (forecast, sources sought, RFP, grant selection). Lead weeks–months.
3. `award` — award/obligation event. Federal already in the KB; new for states and munis. Lead days to zero.
4. `outlay` — payments vs plan. Trailing; confirmation and revenue-surprise use.
5. `recompete_risk` — incumbency at risk (PoP end, RFP reissued, protest sustained, line cut, cancellation). **Two-sided.**

## Rubric (spec §5)

Five axes 1–5: `lead` (months ahead of award … coincident), `uniqueness` (obscure … headline), `materiality`
(typical event ≥ 10% of recipient cap … < 0.1%; chapter 00 buckets: 5 ≥ 10%, 4 = 3–10%, 3 = 1–3%, 2 = 0.1–1%,
1 < 0.1% or cap NULL), `cleanliness` (names the vendor … program only), `build_cost` (clean free API … brittle PDF).

```
composite = 2*lead + 2*uniqueness + 2*materiality + cleanliness + build_cost   (max 40)
tier      = P0 if composite >= 30 ; P1 if 20..29 ; P2 if < 20
```

**P0 requires `verified: yes <date>`** — the unit fetched the endpoint and saw real rows. An unverified source
is capped at P1 whatever its composite (three 27s sit there today: `acq_gateway_forecast`,
`dod_component_forecasts`, `medicaid_capitation_rate_lines`). Infra records (chapter 00) score as
infrastructure; the derived signals built on them are what get ranked. Chapter 06 scores `lead` as 2 when the
series front-runs the recipient's earnings by ≥ 1 month, else 1 — a within-chapter convention (see known issues).
All 99 records were re-checked by script: composite arithmetic, tier and the P0-verified rule hold everywhere.

## Manifest schema (spec §6)

Same keys as `docs/supply-chain-catalog/README.md` plus the NEW fields:

| key | meaning |
|---|---|
| `id`, `name`, `provider`, `endpoint`, `access`, `cadence`, `history`, `measures` | as before (`access` = `free` or `free-key:<registration>`) |
| `mechanisms` | subset of the five above |
| `levels` **NEW** | `[federal]`, `[state]`, `[municipal]` or several |
| `lead_thesis`, `lead_time` | what it leads and by how much |
| `tickers` | example listed recipients, or `[]` with a note on why mapping is hard |
| `mapping` **NEW** | how a row becomes a ticker: `vendor_name -> resolve` · `program -> incumbent table` · `sector -> pure-plays` · `named in document` |
| `materiality_basis` **NEW** | the example event $ / recipient cap $ → ratio that justified the score |
| `signal_sketch` | raw rows → signed, dated per-ticker value in [-1, 1] |
| `pipeline_fit` | which KB table (below) and what a row looks like |
| `ladder_fit` **NEW** | `none`, or `data_landed L<2-5>: <event title template>` |
| `scores`, `composite`, `tier` | per the rubric |
| `validation` | the event-study / lead-lag / recompete test that would confirm the edge (spec §9) |
| `verified` **NEW** | `yes <date>` when real rows were seen; `no: <reason>` / `partial <date>` otherwise |
| `caveats` | rate limits, formats, gaps |

## Mechanism × level matrix

Cells list the strongest ids (composite in parentheses) and the count of records tagged that (level, mechanism)
pair; ids marked `*` are chapter-00 infrastructure. Built by script over the seven manifests.

| level \ mechanism | authorization | pipeline | award | recompete_risk | outlay |
|---|---|---|---|---|---|
| **federal** (65 records) | n=24 · dod_jbooks(32) hhs_aspr_cj(31) dod_p1_r1_o1(30) dhs_cj(30) approps_supplemental_reconciliation(28) congress_committee_reports(28) grants_gov(28) doe_nnsa_cj(26) omb_budget_db_appendix(25) *fhwa_notices *grants_gov_search2 | n=24 · exim_pipeline(35) doe_grant_selections(34) usaspending_recompete_calendar(33) dhs_apfs(33) nasa_acq_forecast(32) doe_lpo_edf(32) chips_awards(31) doe_osbp_forecast(30) sam_opportunities_bulk(29) idiq_ceiling_headroom(29) *sam_opportunities_bulk/api | n=21 · exim_pipeline(35) doe_grant_selections(34) doe_lpo_edf(32) chips_awards(31) barda_aspr_nextgen(29) idiq_task_orders(27) gao_bid_protests(25) nih_reporter_sbir(25) usaspending_fabs(24) dod_contract_announcements(22) *usaspending_api/bulk | n=30 · usaspending_recompete_calendar(33) dhs_apfs(33) dod_jbooks(32) nasa_acq_forecast(32) doe_lpo_edf(32) hhs_aspr_cj(31) chips_awards(31) dhs_cj(30) doe_osbp_forecast(30) gao_bid_protests(25) continuing_resolutions(19) | n=21 · usaspending_award_outlays_api(26) cms_ma_enrollment_monthly(26) cms_hospice_hha_provider_payments(25) usaspending_file_c_account_download(24) cms_medicaid_enrollment_monthly(23) dts_daily_withdrawals(21) mts_table5_outlays(21) *cms_data_api |
| **state** (35) | n=13 · medicaid_capitation_rate_lines(27, unverified) state_enacted_budgets(25) corrections_state_contracts(24, unverified) epa_wifia_loans(24) ntia_bead(23) fhwa_apportion_to_lettings(20) epa_srf_public_portal(20) nasbo_fiscal_surveys(19) *fiscal_calendars | n=13 · medicaid_mco_reprocurement(33) tx_hhsc_procurement_forecast(29) state_lottery_operator_contracts(29) state_medicaid_it_mes_rfps(27) state_procurement_portals_rfp_feeds(24) state_dot_lettings(22) medicaid_mco_incumbent_table(20, infra) *socrata_soda | n=12 · medicaid_mco_reprocurement(33) state_lottery_operator_contracts(29) state_medicaid_it_mes_rfps(27) state_contract_registers(27) txdot_bid_tabs(27) corrections_state_contracts(24) state_dot_lettings(22) k12_assessment_contracts(19) state_pbm_contracts(19) | n=12 · medicaid_mco_reprocurement(33) tx_hhsc_procurement_forecast(29) state_lottery_operator_contracts(29) state_medicaid_it_mes_rfps(27) state_contract_registers(27) ca_open_fiscal_vendor_txns(26) state_mco_plan_enrollment(25) ny_open_book_checkbook(24) corrections_state_contracts(24) | n=10 · txdot_bid_tabs(27) ca_open_fiscal_vendor_txns(26) state_mco_plan_enrollment(25) ny_open_book_checkbook(24) socrata_state_checkbooks(23) cms_medicaid_enrollment_monthly(23) state_checkbooks_tx_oh_fl(22) *socrata_soda |
| **municipal** (23) | n=13 · tx_bond_elections(27) city_cip_open_data(25) epa_wifia_loans(24) school_construction_hvac(23) ballotpedia_local_measures(22) fta_bus_grants_fr(21) msrb_emma_use_of_proceeds(21, legal block) epa_srf_public_portal(20) stadium_convention_deals(19) *msrb_emma | n=11 · legistar_board_awards(32) city_cip_open_data(25) epa_wifia_loans(24) ntd_fleet_inventory(22, infra) fta_bus_grants_fr(21) msrb_emma_use_of_proceeds(21) epa_srf_public_portal(20) dot_discretionary(20) | n=7 · legistar_board_awards(32) txdot_bid_tabs(27) city_checkbooks(23) fema_openfema(23) municipal_it_broadband_public_safety(20) usda_rd_hud(18) *socrata_soda | n=3 · legistar_board_awards(32) municipal_it_broadband_public_safety(20) *fiscal_calendars | n=4 · txdot_bid_tabs(27) city_checkbooks(23) fema_openfema(23) *socrata_soda |

Read across: the federal row is dense at every stage; the state row is one P0 (MCO NOIAs) plus its
infrastructure; the municipal row has one vendor-naming feed (Legistar) and otherwise authorization-stage sector
overlays. Only `fema_openfema` and `dot_discretionary` (plus chapter 00's calendar and mapping records) span all three levels.

## Seller sector × source matrix

| Seller sector (example tickers) | Upstream — authorization / pipeline | Award / recompete | Confirmation (outlay) | Materiality reality |
|---|---|---|---|---|
| Defense primes (LMT RTX NOC GD HII LHX BA) | dod_p1_r1_o1, dod_jbooks, congress_committee_reports, approps_joint_explanatory_statement, omb_budget_db_appendix (+ usaspending_account_bridge) | dod_contract_announcements, usaspending_api, dhs_apfs | mts_table5_outlays, dts_daily_withdrawals (File C is a DoD hole) | crowded; 0.1–1% of cap per line; HII (~30% of SCN, ~70% of cap/yr) is the one prime where a line is material |
| Defense mid/small (KTOS NPK OLN MRCY AVAV VVX ATRO OPXS VTSI ORN BWXT LEU) | dod_jbooks (P-5a contractor field), dod_p1_r1_o1, doe_nnsa_cj, doe_osbp_forecast, dod_component_forecasts (unverified) | usaspending_recompete_calendar, sam_opportunities_bulk, gao_bid_protests, dod_contract_announcements | mts/dts sector only | 1–15% of cap (NPK 40mm ~15%, KTOS targets 1.8% cap / 15% revenue, ORN $86M = 13%); where chapters 01–02 say the edge lives |
| IT + services (LDOS SAIC CACI BAH MMS CNDT DLHC WYY TLS ICFI TYL ACN) | dhs_cj, va_cj, dhs_apfs, acq_gateway_forecast, tx_hhsc_procurement_forecast, state_medicaid_it_mes_rfps | usaspending_recompete_calendar, idiq_task_orders, idiq_ceiling_headroom, sam_opportunities_bulk, gao_bid_protests, state_contract_registers | usaspending_award_outlays_api (works for civilian), ca_open_fiscal_vendor_txns, ny_open_book_checkbook | sub-$1B govcons existential (WYY 0.78×, DLHC 1.35×, CNDT any $50M/yr = 23%); primes ≤ 0.01 |
| Health services + MCOs (CNC MOH ELV UNH CVS HUM DVA CHE ALHC) | medicaid_capitation_rate_lines, state_enacted_budgets, medicaid_mco_incumbent_table | **medicaid_mco_reprocurement**, tx_hhsc_procurement_forecast, state_contract_registers | state_mco_plan_enrollment, cms_ma_enrollment_monthly, cms_medicaid_enrollment_monthly, cms_data_api, cms_hospice_hha_provider_payments, cms_dialysis_medicare_patients | one state contract = 10–100% of MOH cap (GA $2B/yr = 12–20%; FL ≥ 26% of CNC); the most material dated class in the catalog |
| Biotech + BARDA (SIGA EBS DVAX VXRT GOVX NVAX TNXP OMER) | hhs_aspr_cj, congress_committee_reports (LHHS), approps_joint_explanatory_statement | barda_aspr_nextgen, nih_reporter_sbir | usaspending_fabs (RRPV/consortium awards invisible) | 1–4× cap (VXRT 3.4×; SIGA TPOXX ≥ 30% of cap/yr); sign two-sided (VXRT −24% next day) |
| Construction + aggregates + water (GVA STRL PRIM ROAD VMC MLM KNF TPC ORN CWCO XYL MWA BMI NWPX) | fhwa_apportion_to_lettings, tx_bond_elections, ballotpedia_local_measures, city_cip_open_data, epa_wifia_loans, epa_srf_public_portal, school_construction_hvac, msrb_emma_use_of_proceeds (blocked) | **legistar_board_awards**, txdot_bid_tabs, state_dot_lettings, sam_opportunities_bulk (USACE), dot_discretionary | city_checkbooks, ca_open_fiscal_vendor_txns | sector overlay everywhere except sub-$5B design-build (TPC 72%/46%/40%, CWCO 42%, ORN 14%) |
| Energy + minerals (PPTA NB LAC SLI CENX ABAT PLUG EOSE ASPN WOLF ALMU LEU FSLR) | grants_gov (calendar), doe_nnsa_cj | **exim_pipeline, doe_grant_selections, doe_lpo_edf, chips_awards**, doe_osbp_forecast, ira_48c_45x_electivepay (P2, no data) | usaspending_fabs | multiples of cap (PPTA 5.9×, LAC 2.4×, ABAT 2.0×, CENX 41%); 2023-24 regime; two-sided (cancellations, raises) |
| Ed-tech + lottery + corrections (+ broadband / muni IT) (BRSL GEO CXW PSON OSIS MSI TYL AXON CLFD SHEN) | dhs_cj, approps_supplemental_reconciliation, corrections_state_contracts, ntia_bead, state_enacted_budgets | state_lottery_operator_contracts, k12_assessment_contracts (P2), state_pbm_contracts (P2), municipal_it_broadband_public_safety, state_contract_registers | state_checkbooks_tx_oh_fl, ca_open_fiscal_vendor_txns | BRSL ~6% of cap/yr per state; GEO/CXW dominated by federal detention (P.L. 119-21 $45B > combined cap); PSON/MSI/TYL immaterial by construction |

## Blocked hosts and legal blockers (as of 2026-09-11)

| Host / source | Symptom | Workaround used |
|---|---|---|
| `api.sam.gov` (opportunities v2, entity v3) | empty HTTP 404 for DEMO_KEY, no key and `X-Api-Key`; keys are minted inside a SAM.gov account — the spec's "api.data.gov key covers SAM.gov" is **unconfirmed** | nightly `ContractOpportunitiesFullCSV.csv` (250 MB, keyless, verified); USAspending parent hop instead of the Entity API |
| `emma.msrb.org` (MSRB EMMA) | **legal**: Terms of Use prohibit automated access and database creation; calendar JS-rendered; bulk = paid subscription | referendums + CIPs upstream, Legistar downstream; manual L4 lookup only |
| `ballotpedia.org` | ToS restricts bulk automated extraction; API is paid | low-rate HTML with attribution; Texas via `tx_bond_elections` (SODA) |
| `gao.gov` (bid protests, appropriations law) | Akamai 403 to curl and WebFetch (browser UA alone insufficient) | public reader proxy for verification; real browser for a loader |
| `cbo.gov`, `crsreports.congress.gov`, `hhs.gov`, `usda.gov`, `state.gov` | 403 / "forbidden" to non-browser clients | CBO RSS + PDFs; `api.congress.gov/v3/crsreport`; `aspr.gov` PDFs; USAspending |
| `transportation.gov`, `transit.dot.gov`, `railroads.dot.gov`, `highways.dot.gov` | Akamai 403 | Federal Register API, USAspending, `datahub.transportation.gov`, legacy `fhwa.dot.gov` paths (browser UA needed there too) |
| `comptroller.defense.gov` → `comptroller.war.gov`; `war.gov` article HTML | legacy host 403; DoD renamed to Department of War; article pages 403 | `comptroller.war.gov` serves XLSX/PDF/XML; RSS (`defense.gov` URL still serves) + reader proxy |
| `asafm.army.mil`, `saffm.hq.af.mil`, `osbp.army.mil`, `navair.navy.mil/LRAF`, `airforcesmallbiz.af.mil` | interstitial / unreachable / DNS / 403 | Navy `secnav.navy.mil` PDFs; DoD component forecasts via SAM.gov special notices |
| `efts.sec.gov` (EDGAR full-text search) | 403 from this box with two user-agents — also used by the repo's L4 `ext_tools` | `data.sec.gov` submissions + companyfacts (work with a descriptive UA) |
| `api.www.sbir.gov`, `catalog.data.gov` (EXIM CSV) | 403 "maintenance" / 404 | NIH RePORTER; Federal Register API for EXIM notices |
| `acquisitiongateway.gov` backend, VA `vendorportal.ecms.va.gov` | SPA backend host unresolvable; report viewer login-gated | unverified — P1 cap; retest from the mini with a browser |
| NY Contract Reporter, WA WEBS documents; NY Open Book export | free vendor registration (not created); ColdFusion POST rejected (411) | public bid lists only; interactive export |
| TX Comptroller QlikView, Ohio Checkbook, FL DFS forms, `sdwis.epa.gov` SRF (APEX), CA/FL budget JS apps, `energy.gov` document pages | dashboards / session-bound / JS-rendered | CA Open FI$Cal blob files; NY/IL structured budgets; per-year PDF URL discovery |

## Known issues

1. **Duplicate ids across chapters.** `sam_opportunities_bulk` and `sam_opportunities_api` appear in both 00 and 02 with different endpoint strings and scores (00: 26/24; 02: 29/26). Treat 00's as the infra record and 02's as the derived signal; consumers must key on `(chapter, id)`. The chapter files are not edited here.
2. **Near-duplicates under different ids** (infra vs derived, intentional): `grants_gov_search2` (00) / `grants_gov` (03); `dod_contract_announcements` (02) / `dod_contract_announcements_confirmation` (06); `fhwa_notices` (00) / `fhwa_apportion_to_lettings` (05); `msrb_emma` (00) / `msrb_emma_use_of_proceeds` (05); `state_dot_lettings` (04) / `txdot_bid_tabs` (05). Dedupe on endpoint before building.
3. **Stale caps.** `securities.market_cap` is a 2026-06-19 snapshot with 3,982/10,400 NULL; chapters label the same numbers "2026-06-19", "2026-07" and "Aug-2026". No cap history exists — backtests rebuild cap from EDGAR `dei:EntityCommonStockSharesOutstanding` × `security_prices`. `resolve()` returns no CIK today (the file has `cik_str`).
4. **KB universe holes.** GLDD (top USACE recipient) and SUM (delisted) are absent from `securities`; NFI/Gillig/Proterra and all rail-car builders are untradeable here; GNSS `rh_tradable` NULL; WOLF prices flat at 1.54 before 2025-09 (re-listing artefact).
5. **Price history.** `security_prices` ends 2026-07-09 on the laptop (the mini is current): the IN MCO RFP (2026-08-27) and WYY's PoP end (2026-09-13) cannot be measured until refreshed.
6. **Chapter sizes.** Chapter 02 is 449 lines and chapter 03 is 422, over the spec's ~400-line soft cap; left as written (splitting would break cross-references).
7. **Chapter 06 lead convention** deviates from spec §5 (lead scored vs earnings, not award); its composites rank confirmation quality and are comparable only within the chapter.
8. **Borderline and unconfirmed.** `sam_opportunities_bulk` (02) is one point short of P0 (an incumbent table lifts cleanliness to 4 → 30). Flagged-unconfirmed figures: VA contract-exam units, DOE FY2027 HALEU line, NPK share of the 40mm line, Medicaid rate certifications and state DOC pages (not sampled).
9. **Small N behind big composites.** Chapter 04 says "~25 NOIAs 2022–2026" but its table dates 12 (2024–26) plus 6 named 2022–23 events — honest N is 18–25 dates on 6 tickers. Chapter 03 counts ~25 events ≥ 10% of cap per channel since 2021. `dhs_apfs` covers ~7% of federal contract dollars.

## How the catalog feeds the two integration paths

**KB tables (spec §7, refined in chapter 00 §6).** Loaders write staging parquet only; `merge.py` is the sole
writer (CLAUDE.md). New fact tables: `gov_budget_lines` (01 federal lines; 04 state lines; 05 CIP lines, bond
measures, FHWA apportionments), `gov_pipeline` (02 SAM stages / forecasts / `recompete_due` / protests; 03
grant and loan stages; 04 state RFPs and MCO stages; 05 Legistar items, lettings, WIFIA/SRF), `gov_outlays`
(06 File C, DTS/MTS, state and city checkbooks), plus `vendor_map` (00: alias → UEI → parent → CIK → ticker with
`method` + `confidence`) and a static `fiscal_calendar` seed. Awards land in the existing `gov_contracts` with
new `source` values (`usaspending`, `sam_award_notice`, `usaspending_fabs`, `dod_announcement`, `state:<st>`).
The signed, dated per-ticker signal still lands in `security_sentiment` (raw-table vs signal split, as in the
supply-chain catalog). Every `pipeline_fit` string in the manifests names the table and the row.

**`data_landed` events (chapter 00 §6).** Today the only emitter is `src/conductor/jobs.py::make_recorder`:
a loader in `SIGNAL_LOADERS` that stages `rows > 0` records one level-2 `Event(source='data_landed:<loader>',
title='<loader>: N rows staged (date)')`, deduplicated per loader per day, with no tickers (so it sorts last
within level 2). Every `ladder_fit` entry uses exactly two forms: that L2 row-count form (exists) and a per-row
`level=3|4, tickers=[T], title='<agency> <stage> $X → T (r %)'` form (build-phase work), reserved for rows with
materiality ≥ 5% or an unresolved vendor with est_value ≥ $50M. Chapter 02 specifies the L4 tools that would make
the ladder useful here (`sam_opportunities` — needs a SAM.gov key; `agency_forecasts`, `usaspending_recompetes`,
`idv_headroom` read `gov_pipeline`); chapter 01 adds `usaspending_account_recipients`; chapter 05 keeps EMMA as a
manual `emma_os_lookup`. Research spend stays under `research.budget`; the per-row floors above are what keep the
$1/day from being spent on Leidos.
