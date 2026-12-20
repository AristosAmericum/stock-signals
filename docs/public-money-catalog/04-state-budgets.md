# Chapter 04 — State budgets + procurement

Free/public sources for the **state** money channel — budget line → RFP →
notice of intent to award (NOIA) → protest → contract start → payment — mapped
to listed recipients. Mapping chain, materiality formula and fiscal calendars
live in [`00-cross-cutting.md`](./00-cross-cutting.md); this chapter cites them
and adds only the state-specific endpoints. Manifest:
[`manifests/04-state-budgets.sources.yaml`](./manifests/04-state-budgets.sources.yaml)
(15 records, verified 2026-09-11).

**Why states are different from federal.** There is no FPDS/USAspending for
states: no common award feed, no UEI, no period-of-performance field. Fifty
portals, most of them ASP.NET or Angular apps without an API. What states DO
publish, and federal does not, is the single most material public-money event a
listed company can have: a **Medicaid managed-care re-procurement**, where one
NOIA PDF reallocates $2–20B/yr of premium among five or six named parents. That
record is the chapter's only P0 and the reason to build anything here at all.
Everything else is either infrastructure for it (the incumbent table, the
contract registers, the budget lines) or a smaller vertical that reuses the same
machinery (state IT, lottery, corrections, DOT lettings).

## Listed-recipient universe (who a state document can name)

| Sub-market | Listed recipients (market cap, KB 2026-07) | Non-listed rivals that decide outcomes |
|---|---|---|
| Medicaid MCOs | CNC $30B · MOH $10B · ELV $84B · UNH $364B · CVS/Aetna $125B · HUM $43B | CareSource, BCBS plans (HCSC, BCBSTX), AmeriHealth Caritas, Sentara, Kaiser, provider-owned plans. **No listed small-cap MCO** takes part (AGL/ALHC/CLOV are Medicare-side). |
| State IT / BPO (MES, eligibility, UI, child support) | MMS $2.9B · **CNDT $0.2B** · TYL $11.8B · ACN $79B · GIB $13B | Gainwell, Deloitte, Optum (UNH, immaterial), Sagitec |
| Lottery operators | **BRSL $2.1B** (ex-IGT) | Scientific Games (private), Intralot (Athens), Pollard (TSX) |
| Corrections | CXW $2.9B · GEO $3.9B | Wellpath/YesCare/Centurion/NaphCare (correctional health, all private) |
| Road contractors (state DOT lettings) | GVA · STRL · PRIM · ROAD; aggregates VMC/MLM via ch. 05 | hundreds of private pavers |
| K-12 assessment | PSON (ADR, diluted) | Cambium, ETS, NWEA/HMH, Renaissance (private/non-profit) |
| PBM | CVS · CI · UNH (immaterial) | Gainwell, MedImpact |

Materiality (per 00) is expected cash / market cap. Only the MCO, CNDT, MMS
and BRSL cells clear 10% on a single event; the rest need aggregation.

**Mechanism legend (spec §4):** `authorization` · `pipeline` · `award` ·
`outlay` · `recompete_risk` (two-sided: bearish incumbent, bullish challenger).

---

# Registry (sorted P0 → P2)

## P0 — `medicaid_mco_reprocurement` — State Medicaid managed-care re-procurements

- **id:** `medicaid_mco_reprocurement`
- **name:** State Medicaid MCO re-procurements: RFP → proposals → NOIA → protest → notice of award → go-live
- **provider:** state Medicaid agencies (FL AHCA, TX HHSC, GA DCH/DOAS, KS KDHE, IL HFS, IN FSSA/IDOA, VA DMAS, NV DHCFP, MS DOM, MI MDHHS, TN TennCare …); free aggregator: HMA Weekly Roundup "RFP Calendar"
- **endpoint:** agency procurement pages (FL `ahca.myflorida.com/.../smmc-and-prepaid-dental-procurement-updates.html`; TX `hhs.texas.gov/business/contracting-hhs/procurement-opportunities` + the HHSC forecast PDF's NOIA table; GA `dch.georgia.gov/announcement/2024-12-02/...`; KS `admin.ks.gov/.../kancare-award`; IL `hfs.illinois.gov/info/procurement.html`; IN `in.gov/idoa/procurement/current-business-opportunities/`; TN `tn.gov/tenncare/.../upcoming-procurements.html`); weekly free calendar `healthmanagement.com/insights/weekly-roundup-v2/`; the 50-state HMAIS calendar is paid (crowd view only)
- **access:** free
- **cadence:** event; 4–8 state re-procurements/yr, each with 4–6 dated stages over 12–30 months
- **history:** agencies keep the current cycle; trade press + HMA archive back to ~2013
- **measures:** RFP date, proposals-due, NOIA date + named awardees by region, non-awarded incumbents, covered lives, term, est. value (sometimes), protest filings/decisions, notice of award, go-live
- **mechanisms:** recompete_risk, pipeline, award
- **levels:** state
- **lead_thesis:** A state Medicaid contract is the largest revenue line a listed MCO can win or lose in one document. The RFP names incumbents at risk 9–18 months before the NOIA; the NOIA names winners/losers 6–14 months before revenue moves; protests, courts and cancellations re-open the outcome for years. Two-sided: bearish the non-awarded incumbent, bullish the new entrant / retained incumbent.
- **lead_time:** RFP → NOIA 6–13 months; NOIA → go-live 6–14 months
- **tickers:** CNC, MOH, ELV, UNH, CVS, HUM
- **mapping:** named in document → awardee legal entity → parent via `medicaid_mco_incumbent_table` (KFF plan/parent enrollment) → ticker
- **materiality_basis:** three ≥10%-of-cap examples, see table below
- **signal_sketch:** one row per (state, stage, parent): +1 named awardee / −1 non-awarded incumbent / −0.5 incumbent named in a released RFP / +0.5 incumbent whose challenger's protest is denied; magnitude = est. annual premium at stake / parent cap (clip [−1,1], floor 0.1); decay 20 trading days from NOIA, 60 from RFP; cancellations flip the prior NOIA row
- **pipeline_fit:** NEW `gov_pipeline(level='state', jurisdiction, agency, notice_id, stage ∈ {rfi, rfp, proposals_due, noia, protest, noa, start, cancelled}, title, est_value, est_award_date, incumbent_ticker, published_at, url)` — one row per incumbent/awardee; signed rows also → `security_sentiment(source='medicaid_mco_reprocurement')`
- **ladder_fit:** `data_landed L3: "{state} Medicaid managed care {stage}: {awardees} in, {non-awarded incumbents} out; ~{lives} lives, est ${value}; go-live {date}"` — L3 because parent mapping + materiality need KB reads; protest decisions / cancellations at L4 (court and DOAS documents)
- **scores:** lead 5 · uniqueness 3 · materiality 5 · cleanliness 5 · build_cost 2
- **composite:** 10 + 6 + 10 + 5 + 2 = **33** → **P0**
- **verified:** yes 2026-09-11 — AHCA page (ITN 2023-04-11, NOIA 2024-04-12); dch.georgia.gov NOIA page 2024-12-02; admin.ks.gov KanCare award + Aetna/CareSource protest PDFs; HHSC forecast NOIA table (HHS0011152, 3/7/2024, awardees by service area); IN IDOA listing of RFP 27-88343; HMA roundup 2026-09-02 calendar rows

**The 2024–2026 record** (NOIA-date moves measured from `security_prices`; SPY same window):

| State / program | RFP → NOIA → status | Winners / losers (parent) | Size | Measured move at NOIA |
|---|---|---|---|---|
| VA Cardinal Care | NOIA **2024-02-29**; go-live 2024-07 | in: CVS, ELV, UNH, HUM, Sentara · out: **MOH** (140k lives) | ~$0.9B/yr for MOH (~4% of cap) | MOH −2.0% d1, −2.5% (−1,+5) vs SPY +0.4 / +1.7 |
| TX STAR & CHIP (HHS0011152) | NOIA **2024-03-07**; protests rejected 2024-06-06; **enjoined 2024-10-04**; appeal abated for the 89th Legislature, which passed nothing (Jul 2025 recap); trial set Nov 2025; not implemented as of 2026-09 | in: MOH (7 SAs), BCBSTX, CVS, UNH · reduced: ELV/Wellpoint, **CNC/Superior**; provider plans (Cook, Driscoll, Texas Children's) out | $116B program | MOH +0.8% d1, +4.6% (−1,+5) vs SPY +1.0; CNC −1.9% (3/8), −5.3% (−1,+5) vs SPY −1.0 |
| MI CHCP | awards 2024-04-08/09; go-live 2024-10-01 | 9 plans incl. MOH, CNC/Meridian, UNH, CVS; minor CNC/MOH region losses | — | contaminated by FL 4/12 |
| **FL SMMC** (ITN 010-22/23) | ITN 2023-04-11 → NOIA **2024-04-12** (Fri) → go-live 2025-02-01 | in: **CNC**, ELV, HUM (every region) · out: UNH, CVS, **MOH** (113k lives; later a specialty add-on) | Florida ≥10% of CNC's $101B Medicaid premium → ≥$10B/yr ≈ **≥26% of CNC cap** ($39B) retained | Mon 4/15: **MOH −4.2%**, CNC +2.8%, ELV +0.5, HUM +0.7 vs SPY −1.2; (−1,+5): CNC +6.9, ELV +7.0, HUM +4.1, MOH −3.9 vs SPY −2.2 (UNH +11.9 = earnings 4/16, exclude) |
| KS KanCare | NOIA **2024-05-14**; Aetna protest + suit; start 2025-01-01 | in: CNC/Sunflower, UNH, ELV/Healthy Blue · out: CVS/Aetna | 458k lives | CVS −0.8% d1 (immaterial to CVS) |
| MS | NOIA 2022-08-10 → UNH/ELV protests → contracts signed **2024-08-12** | in: CNC, MOH (new), TrueCare · out: UNH | $3.8B / 4 yrs | 2-year protest lag; no move at signing |
| **GA Families** | NOIA **2024-12-02**; protests by Peach State (5th by 10/1000 pts) and Amerigroup; incumbents extended to 2027-06-30; NOA still pending | in: **MOH** (new), HUM (new), UNH (new), CareSource · out: **CNC/Peach State** (730k lives), **ELV/Amerigroup** (486k) | MOH: ~$2B/yr new premium (company) = **12% of MOH cap** that day ($16.8B), 20% today | MOH +1.3% d1, +3.3% next day, +2.9% (−1,+5) vs SPY +0.4; CNC +0.1 d1, −2.5 (−1,+5); ELV +0.8 d1, −2.8 (−1,+5) — window contaminated by the Dec-2024 UNH/PBM sell-off |
| RI | $15.5B/5-yr award **cancelled 2025-02-04** (second cancellation); contracts extended to 2026-06-30 | Neighborhood, UNH extended | — | — |
| NV | NOIA mid-March 2025; contracts 2026-01-01 → 2030 | UNH, CNC, ELV, MOH, CareSource (new) | small | <1% moves |
| AZ ALTCS | awards 2025 after a year of disputes | UNH, CNC, Banner, Mercy Care | — | — |
| **IL HealthChoice** (26-478HFS…) | RFP 2025-09-15 → due 2025-11-13 → NOIA **2026-06-08** → term from 2026-07-01 (current contracts end 2026-12-31) | in: CNC/Meridian, MOH, CVS, HCSC, CountyCare, **HUM (new)**; "tens of billions" per awardee | — | 6/8: **CNC +4.3%, MOH +4.0%**, HUM +1.7, CVS +1.2 vs SPY +0.2; (−1,+5): MOH +5.8, HUM +8.6, CNC +1.7 vs SPY +2.3 |
| **IN** (RFP 27-88343) | RFP **2026-08-27** → due 2026-11-06 → award target 2027-07 → go-live 2029-01-01 | incumbents at risk: ELV/Anthem, CNC/MHS, CareSource, MDwise, UNH, HUM (PathWays) | **$68B**, 1.5M lives | after the price DB's end (2026-07-09) — first live test |

Molina's own aggregate for its 2024 wins (TX + GA + WI) is **">$9B incremental
annual premium"** against a $17–23B market cap — 40–55%. Losses are smaller
than wins in cap terms (VA ~4%, FL ~3% for MOH) yet still move the stock; the
asymmetry is itself a testable hypothesis.

**Calendar ahead** (free HMA roundup 2026-09-02 + agency pages): IL foster-care
RFP summer 2026 (33k); MO proposals due 2026 (1.0M lives); IN proposals due
2026-11-06; OR RFP fall 2027 (1.2M); GA NOA / go-live late 2026–2027; TX
STAR&CHIP litigation; NC RFP 2028 (2.2M, delayed ~2 yrs); CA RFP 2029; IN
go-live 2029-01-01. TennCare's page lists only a 2027 FEA procurement (no MCO
RFP).

- **validation:** event study on the ~25 NOIA events 2022–2026 above plus the
  2022–23 cycle (IA, NE, OK, NM, MS, CA): CAR(−1,+5) and CAR(−5,+20) for losers
  vs winners vs matched controls (listed MCOs with no exposure in that state;
  health-insurer basket), from `security_prices`, split by est. annual premium /
  cap (<2%, 2–10%, >10%). Recompete leg (spec §9): incumbent CAR from RFP
  release to NOIA, split re-won vs lost. Pre-registered pass: mean loser
  CAR(−1,+5) < −2% AND winner > +2% in the >10% bucket, net of the momentum 12-1
  bar. Drop events within 3 days of earnings, CMS rate notices or sector shocks
  (2024-12 UNH/PBM; 2024-04-16 UNH earnings). N is small; the IN 2026-27 cycle
  is the first out-of-sample test.
- **caveats:** no free machine-readable 50-state calendar (HMAIS is paid; the
  free roundup is HTML prose + a small table); 50 agency layouts, PDFs and ZIPs;
  NOIA ≠ revenue (MS 2 yrs of protests, TX 2.5+ yrs enjoined, RI cancelled
  twice, GA 21 months and counting); est. values are usually total-term and
  must be annualized; parents disclose state premium only for ≥10% states
  (CNC: FL, NY), so materiality is often an enrollment-share estimate.

## P1 — `tx_hhsc_procurement_forecast` — Texas HHSC procurement forecast + NOIA table

- **endpoint:** `https://apps.hhs.texas.gov/procurement-calendar/procurement-forecast.pdf` (hub `hhs.texas.gov/business/contracting-hhs/procurement-opportunities`, blocks bare curl — use a browser UA); solicitations on ESBD; awards at `contracts.hhs.texas.gov`
- **access / cadence / history:** free · ~monthly ("Last Updated 9/10/2026"; scope $5M+ since 2025-10-10) · current deck only (Wayback for history)
- **measures:** per planned solicitation: agency, requisition + description, method, number, **estimated posting month**; NOIA table (solicitation, date, awardees by service area); delayed procurements; grants ≥ $20M
- **mechanisms / levels:** pipeline, recompete_risk · state
- **lead_thesis:** names the next 3–9 months of $5M+ HHS solicitations before ESBD, including incumbent-held mega-contracts: **TMMIS claims administration** (RFP HHS0017390, est. Jan 2027; Accenture/TMHP after Conduent's 2023 award was terminated for convenience), **Eligibility Support Services** (Maximus since 2011), NOSS network ops (RFO HHS0017740, Mar 2027), DSHS PBM (RFP HHS0017240, Nov 2026). Incumbent + posting month = dated recompete-risk event; the NOIA table is the award event.
- **lead_time:** 3–9 months to posting; 9–15 months posting → NOIA
- **tickers / mapping:** MMS, ACN, CNDT, MOH, CNC, ELV, UNH, CVS · program → incumbent table (contracts.hhs.texas.gov, LBB DB); NOIA rows named in document
- **materiality_basis:** ESS: Maximus's 2011 award was $315M/3 yrs; a 5-yr re-award ≈ $500M+ TCV vs MMS $2.9B → ~18% TCV. TMMIS: any re-award vs CNDT's $0.2B cap → >25%. NOIA table: STAR&CHIP named MOH for 7 service areas.
- **signal_sketch / pipeline_fit / ladder_fit:** diff decks; new row with known incumbent → −0.3 incumbent from posting−90d to NOIA; NOIA row → ±1 scaled · `gov_pipeline` stage `forecast`/`noia` · `data_landed L2: "TX HHSC forecast: {requisition} ({method} {number}) est. posting {month}; incumbent {vendor}"`; NOIA rows use the MCO L3 template
- **scores:** lead 5 · uniqueness 4 · materiality 3 · cleanliness 3 · build_cost 2 → **29 → P1** (one point short of P0; the exemplar for the multi-state IT record)
- **validation:** incumbent CAR from first forecast appearance to NOIA (2023–2026 decks via Wayback), re-won vs lost; N ≈ 10–15, a pilot
- **verified:** yes 2026-09-11 — PDF text extracted (rows quoted above)
- **caveats:** slides not tables; posting months slip; no $ on most rows; single state

## P1 — `state_medicaid_it_mes_rfps` — State IT modernization RFPs (MES/MMIS, eligibility, UI, child support, ERP)

- **endpoint:** CMS hub `medicaid.gov/medicaid/data-systems/it-procurement-opportunities` (table of every state's portal + filter instructions; no feed); exemplar `tx_hhsc_procurement_forecast`; vendor PRs (Maximus IR **RSS** `investor.maximus.com/news-events/press-releases/rss`, Conduent IR, Tyler); DOL UI-modernization page
- **access / cadence / history:** free · 15–30 material state IT awards/yr · portals 1–3 yrs, PRs 10+ yrs
- **mechanisms / levels:** pipeline, recompete_risk, award · state
- **lead_thesis:** MES/UI/child-support systems are 8–14-year sole-vendor relationships (Conduent–Virginia since 2001; VA DMAS re-award **2026-08-06** = 2-yr DDI + 6-yr base + six 1-yr options, value undisclosed). The RFP names the incumbent a year before award; the award is material for MMS ($2.9B) and CNDT ($0.2B), noise for ACN/GIB/TYL.
- **lead_time:** RFP → award 9–18 months; award → revenue 12–24 months
- **tickers / mapping:** MMS, CNDT, TYL, ACN, GIB · program → incumbent table; awards named in document
- **materiality_basis:** Maximus PA DHS enrollment-broker re-award 2024-08-28: $263M/5 yrs vs ~$5.4B cap → 4.9% TCV (~1%/yr); Conduent VA 2026: undisclosed but vs $0.2B cap almost certainly >25%; Tyler state ERP/courts $20–80M vs $11.8B → <1%
- **signal_sketch / pipeline_fit / ladder_fit:** award +1·TCV/(term·cap); RFP naming incumbent −0.3 to award; protest sustained reverses · `gov_pipeline` + `security_sentiment` · `data_landed L2` when TCV/cap ≥ 2%; L4 (EDGAR search) when value undisclosed
- **scores:** lead 4 · uniqueness 4 · materiality 3 · cleanliness 3 · build_cost 2 → **27 → P1**
- **validation:** CAR(−1,+5)/(−5,+20) for MMS and CNDT on state award PR dates 2019–2026 (N≈40) by TCV/cap; recompete leg for MES modules (TX TMMIS 2023, VA 2026)
- **verified:** yes 2026-09-11 (CMS hub structure; HHSC forecast rows; Conduent VA PR; Maximus PA PR)
- **caveats:** 50 portals, half login-gated; TCV often undisclosed; Gainwell/Deloitte/Sagitec private; terminations for convenience (TX–Conduent 2024) reverse awards

## P1 — `state_contract_registers` — State contract registers (vendor, value, start/END date)

- **endpoint:** TX LBB Contracts DB `lbb.texas.gov/Contract_Reporting.aspx` (form) + SODA `data.texas.gov/resource/svjm-sdfz.json` (TCEQ), `vipt-h4ye.json` (DIR coop); CA SCPRS `caleprocure.ca.gov/pages/SCPRSSearch/scprs-search.aspx`; NY Open Book contracts search + SODA `data.ny.gov/resource/ehig-g5x3.json` (authorities); OH `checkbook.ohio.gov`; FL FACTS `facts.fldfs.com/Search/ContractSearch.aspx`; WA `data.wa.gov/resource/6fx9-ncas.json` (Agency Contracts FY2025); TX Lottery contracts > $100k page
- **access / cadence / history:** free (SODA anonymous) · TX within 30 days of award; SODA daily–monthly · TX 2015+, NY 2012+, WA per FY; CA Open FI$Cal bulk download flagged stale since 2021
- **measures:** vendor, agency, contract no., description/NIGP, start, **end date**, TCV, amendments (TX flags >10%)
- **mechanisms / levels:** award, recompete_risk · state
- **lead_thesis:** the award is coincident, but **end dates are a free recompete calendar**: a listed vendor's state contracts expiring in 6–18 months are risk events before any RFP; extension rows are relief events.
- **lead_time:** award 0; end-date calendar 6–18 months
- **tickers / mapping:** MMS, CNDT, TYL, GIB, ACN, BRSL, CXW, GEO, MCOs · vendor_name → `resolve` (legal entities/DBAs, e.g. "Brightstar Global Solution Corporation (f/k/a IGT Global Solutions Corp.)") → parent per 00
- **materiality_basis:** rows are small; aggregate per vendor — Brightstar's Texas "Lottery Operations and Services" (~$1B/8 yrs historically ≈ 6% of BRSL cap per year, ~50% per term)
- **signal_sketch / pipeline_fit / ladder_fit:** monthly Σ(value ending ≤12 mo)/cap → −z until renewal (+ reversal); new awards +value/(term·cap) · extend `gov_contracts` with `source='state:<st>'`, `end_date` (or `gov_pipeline` stage `award`) · L2 only when amount/cap ≥ 2% or end date ≤12 mo in a top-3 state
- **scores:** lead 3 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 3 → **27 → P1**
- **validation:** recompete leg (spec §9): incumbent CAR end_date −90d → +30d for contracts ≥ 2% of cap, renewed vs re-bid vs lost (TX LBB + WA + NY, 2016–2025)
- **verified:** yes 2026-09-11 (SODA rows WA/TX/NY; TX Lottery Brightstar rows; LBB/SCPRS/Open Book/FACTS/Checkbook load but need form POST; Ohio `/Downloads` errors)
- **caveats:** five UIs + scattered SODA sets; LBB search has no API; values are TCV; MCO capitation contracts often carry $0/"estimated"

## P1 — `medicaid_capitation_rate_lines` — State Medicaid capitation rate updates

- **endpoint:** state actuarial rate certifications (per-agency PDFs) and budget rate lines (via `state_enacted_budgets`); CMS rate-development guide `medicaid.gov/.../2025-2026-medicaid-rate-guide-082025.pdf`
- **access / cadence / history:** free · annual per program year (Jan 1 / Jul 1; TX Sep 1) + mid-year amendments · 5–10 yrs of PDFs
- **measures:** PMPM by rate cell/region, YoY %, risk-adjustment and directed-payment components
- **mechanisms / levels:** authorization · state
- **lead_thesis:** rate adequacy is THE Medicaid margin driver of 2024–2026 (CNC/MOH MLR 93%+, guidance cuts); a certified rate change is known months before it shows in MLR and maps to named incumbents via the KFF table.
- **lead_time:** 2–6 months before the program year; 1–2 quarters before reported MLR
- **tickers / mapping:** CNC, MOH, ELV, UNH, CVS, HUM · program → incumbent table (share of lives)
- **materiality_basis:** FL 5% rate change ≈ $0.6B/yr for Centene (≥$10B FL premium) → ~2% of cap; TX STAR/CHIP ($19B/yr) 5% ≈ $1B/yr across ~10 plans
- **signal_sketch / pipeline_fit / ladder_fit:** rate YoY minus parent's disclosed cost trend → sign; magnitude (share × delta)/cap · `gov_budget_lines(program='medicaid_capitation')` + `security_sentiment` · `data_landed L3: "{state} certified {program} capitation +{x}% for {period}; incumbents {parents} ({share}% of lives)"`
- **scores:** lead 4 · uniqueness 4 · materiality 3 · cleanliness 4 · build_cost 1 → **27 → P1**
- **validation:** lead-lag state-weighted certified rate change vs next-2-quarter Medicaid MLR surprise per parent (2022–2026); posting-date CAR for the most exposed parent
- **verified:** no — rate certifications not sampled this pass (CMS guide URL from search only)
- **caveats:** PDF actuarial reports, inconsistent; often posted after the program year starts; directed payments and risk corridors blur the headline rate

## P1 — `state_enacted_budgets` — Enacted + governor's budgets (10-state sample)

- **endpoint:** **machine-readable:** NY `data.ny.gov/resource/ctxp-cw4g.json` (Enacted non-capital 2026-27), `a9yt-44f6.json` (Enacted capital 2026-27), `psp9-qzgk.json` (Executive 2026-27); IL `budget.illinois.gov` → "FY26 Final and FY27 Enacted Appropriations by Line Item.xlsx" (1.5 MB), "FY2027 Operating Budget Line Item Detail.xls". **PDF / JS app:** CA `ebudget.ca.gov` (+ actuals `open.fiscal.ca.gov`), TX LBB GAA, FL `transparencyflorida.gov` (JS), PA `pa.gov/agencies/budget`, OH `obm.ohio.gov`, GA `opb.georgia.gov`, NC `osbm.nc.gov`, MI `michigan.gov/budget`
- **access / cadence / history:** free · annual/biennial (calendars in 00: 46 states Jul 1; NY Apr 1; TX Sep 1 biennial; MI Oct 1) · NY SODA to FY2013-14; IL 2 FYs; PDF archives 10+ yrs
- **measures:** appropriation by agency/program/fund, prior-year amount, FTEs; capital by project
- **mechanisms / levels:** authorization · state
- **lead_thesis:** program-line growth precedes the procurement that spends it by 6–18 months (Medicaid rate/enrollment lines → MCO premium; corrections per-diem → CXW/GEO; IT capital lines → MES/UI RFPs). Budgets name programs, not vendors: works only through an incumbent table.
- **lead_time:** 6–18 months
- **tickers / mapping:** [] · program → incumbent table; sector → pure-plays for aggregate lines
- **materiality_basis:** Medicaid is 20–35% of a general fund; FL 5% capitation change ≈ $0.6B/yr for CNC (~2% of cap); TN's proposed +$13M for CoreCivic (Nov 2025) → 0.5% of CXW cap
- **signal_sketch / pipeline_fit / ladder_fit:** YoY of mapped line → z vs 5-yr line history → (line × incumbent share)/cap · NEW `gov_budget_lines(level, jurisdiction, fiscal_year, agency, program, line_id, amount, prior_amount, doc_url, published_at, incumbent_ticker)` · L2 when |YoY| ≥ 10% and a mapped incumbent has ≥5% state exposure
- **scores:** lead 5 · uniqueness 4 · materiality 2 · cleanliness 1 · build_cost 2 → **25 → P1**
- **validation:** lead-lag Medicaid appropriation YoY (FL/NY/TX/CA/GA) vs next-4-quarter Medicaid premium surprise of in-state incumbents (EDGAR companyfacts), by exposure bucket; enactment-date CAR secondary
- **verified:** yes 2026-09-11 (NY SODA rows for 2025-26 and 2026-27 datasets; IL FY27 xlsx HEAD 200; other eight states load as PDF or JS app)
- **caveats:** 2 of 10 sampled states are machine-readable; no common chart of accounts; supplementals and vetoes change lines post-enactment; Medicaid lines mix federal match

## P1 — `state_procurement_portals_rfp_feeds` — State procurement portals

- **endpoint:** CA Cal eProcure event search; TX ESBD `txsmartbuy.gov/esbd` (per-search CSV export, no RSS); NY Contract Reporter (free registration for ads); FL MFMP VBS `vendor.myfloridamarketplace.com/search/bids` (Angular, undocumented API); OH OhioBuys public browse; PA eMarketplace `Search.aspx`; IL BidBuy advanced search; WA WEBS `BidCalendar.aspx` (public list, docs need registration); GA GPR (POST-only search); IN IDOA business opportunities
- **access / cadence / history:** free, no documented API anywhere · daily · open + 30–180 days
- **measures:** solicitation no., title, agency, NIGP/UNSPSC, release, due date, method, sometimes est. value; addenda; awards
- **mechanisms / levels:** pipeline · state
- **lead_thesis:** the RFP is the first dated evidence that a budget line is becoming a contract; for categories with a known listed incumbent it starts the recompete clock. Unfiltered it is program-level noise.
- **lead_time:** RFP → award 3–15 months
- **tickers / mapping:** [] · keyword/NIGP filter (managed care, MMIS/MES, eligibility, lottery, correctional, assessment, PBM) → program → incumbent table
- **materiality_basis:** unfiltered <0.1% (median solicitation <$1M); filtered categories inherit their records' materiality
- **signal_sketch / pipeline_fit / ladder_fit:** filtered new solicitation with mapped incumbent → −0.3 at release, decaying to award · `gov_pipeline` stage `rfp` · L2 for filtered categories only
- **scores:** lead 4 · uniqueness 4 · materiality 2 · cleanliness 2 · build_cost 2 → **24 → P1**
- **validation:** pilot on MCO/MES/lottery categories: incumbent CAR(−5,+20) at posting vs controls; coverage = share of 2024–26 NOIA events whose RFP the filter caught
- **verified:** yes 2026-09-11, partial — rows on WA WEBS (public list dated 2026-09-11), IN IDOA (RFP 27-88343; FSSA EQR RFP due 2026-09-17), PA agency filter; CA/TX/NY/FL/OH/IL/GA load as JS apps or forms; FL API guesses returned the SPA shell
- **caveats:** ten unstable scrapers (viewstate forms, Angular/JSF); no est. values on most rows; NY + WA documents behind vendor registration (never register); high noise without filters

## P1 — `state_lottery_operator_contracts` — Lottery central-system operator contracts

- **endpoint:** TX Lottery contracts > $100k page (lists "Brightstar Global Solution Corporation (f/k/a IGT Global Solutions Corp.) – Lottery Operations and Services"); Brightstar news releases (2025-11 two-year TX extension to 2028-08-31; 2026-07 seven-year WA extension); BRSL 20-F FY2025 (top FMCs TX, CA, GA, NY, FL; revenue-weighted remaining term 5.1 yrs); RFPs via state portals
- **access / cadence / history:** free · 2–5 US operator RFPs/extensions per year; 7–10-yr contracts · PRs 2010+
- **mechanisms / levels:** recompete_risk, pipeline, award · state
- **lead_thesis:** one listed pure-play (BRSL) against two non-listed rivals; each top-5 state is 5–10% of revenue; an RFP is a binary dated recompete event, an extension a dated relief. TX extended only two years → full re-procurement due ~2027.
- **lead_time:** RFP → award 6–12 months; extensions 12–24 months pre-expiry
- **tickers / mapping:** BRSL (LNW exited lottery 2022; POLL is TSX; Intralot Athens) · named in document
- **materiality_basis:** TX last full award ~$1B/8 yrs (~$125M/yr) ≈ 6% of the $2.1B cap per year, ~50% per term
- **signal_sketch / pipeline_fit / ladder_fit:** RFP in a top-5 state −0.5 → award; extension/award +(annual/cap × remaining term) capped 1; loss −1 · `gov_pipeline` + `security_sentiment` · `data_landed L2: "{state} lottery {stage}: {vendor}; term {yrs}; est ${value}"`
- **scores:** lead 4 · uniqueness 4 · materiality 3 · cleanliness 5 · build_cost 2 → **29 → P1**
- **validation:** CAR(−1,+5)/(−5,+20) for IGT/BRSL on US state extension/award PRs 2015–2026 (N≈20) vs a gaming basket; recompete leg from TX RFP release (~2027)
- **verified:** yes 2026-09-11 (TX register rows; Brightstar PR page; 20-F facts via search)
- **caveats:** values rarely disclosed (percent-of-sales); one ticker; Italy Lotto news competes; short price history under BRSL (renamed 2025-06)

## P1 — `corrections_state_contracts` — State corrections + correctional health

- **endpoint:** CXW 10-K FY2025 (EDGAR) and IR; GEO IR; state DOC procurement via portals; TN budget hearings (Nov)
- **measures / cadence:** facility awards/renewals, per-diem changes, beds, state revenue by customer · per-diem annual at budget time; 1–3 facility contracts/yr
- **mechanisms / levels:** authorization, award, recompete_risk · state
- **lead_thesis:** state beds are 37% of CoreCivic revenue ($811.9M in 2025; Tennessee 9%); a DOC budget request (TN +$13M, Nov 2025) or a facility award is dated public money to a $2.9B/$3.9B cap. Correctional-health vendors are all private.
- **tickers / mapping:** CXW, GEO · named in document; program → incumbent (which operator runs which facility)
- **materiality_basis:** TN ≈ $190M/yr ≈ 6.6% of CXW cap per year; +$13M → 0.5%; a 2,000-bed state contract (~$60M/yr) ≈ 2%; ICE/USMS (federal, ch. 02) are 54% of revenue and dominate the stock
- **signal_sketch / pipeline_fit / ladder_fit:** per-diem/appropriation YoY for mapped facilities ±; award +annual/cap; non-renewal − · `gov_budget_lines` + `gov_pipeline` · `data_landed L2: "{state} DOC {stage}: {facility} {beds} beds; {operator}; ${annual}"`
- **scores:** lead 3 · uniqueness 4 · materiality 2 · cleanliness 4 · build_cost 2 → **24 → P1**
- **validation:** CAR(−1,+5) on state award/renewal PRs 2018–2026 (N≈30) vs each other / REIT-services basket; lead-lag state corrections-line YoY vs next-year 10-K state revenue
- **verified:** no — state DOC pages not fetched; CXW 10-K figures verified on EDGAR
- **caveats:** federal detention news swamps state signals; values often only in the 10-K after the fact; political bans are a separate mechanism

## P1 — `state_dot_lettings` — DOT letting schedules, bid tabs, STIPs (endpoints only; ch. 05 owns the aggregate signal)

- **endpoint:** FDOT `bidletting.fdot.gov` (HTML letting results, e.g. `…DisplayPreliminaryReport?id=CT250430&lettingDate=4/30/2025`); TxDOT letting schedule + bid-tabs dashboard (Tableau/ArcGIS); Caltrans bid results (PDF); Bid Express (login, not used)
- **measures / cadence:** per contract: letting date, project no., county, every bidder + bid amount, engineer's estimate; STIP programmed $ · monthly lettings; STIP annual
- **mechanisms / levels:** pipeline, award · state
- **lead_thesis:** schedules give the award calendar 1–3 months ahead; bid tabs name the apparent low bidder the same day, weeks before contractor PRs/backlog. Listed contractors are a minority of bidders.
- **tickers / mapping:** GVA, STRL, PRIM, ROAD (aggregates VMC/MLM via ch. 05) · vendor_name → `resolve`, with a subsidiary map (e.g. "Anderson Columbia" is private, not ROAD)
- **materiality_basis:** FDOT 2025-04-30: contracts $2–15M; a listed contractor's monthly wins ≈ 0.1–1% of cap → quarterly aggregation
- **signal_sketch / pipeline_fit / ladder_fit:** monthly Σ apparent-low-bid wins per mapped contractor / cap → z vs 12 mo, positive-only · `gov_pipeline` stage `letting` + `gov_contracts(source='state_dot:<st>')` · L2 only when one award ≥ 2% of cap
- **scores:** lead 3 · uniqueness 3 · materiality 2 · cleanliness 3 · build_cost 3 → **22 → P1**
- **validation:** lead-lag quarterly mapped wins vs next-quarter backlog/revenue surprise (ROAD/GVA/STRL); CAR around ≥2%-of-cap wins
- **verified:** yes 2026-09-11 (FDOT rows: T1913 Superior Asphalt $2,288,094 low; T2A21 Vecellio & Grogan $14,490,318 low; TxDOT/Caltrans pages load)
- **caveats:** 50 formats; TxDOT tabs are dashboards; low bid ≠ award; most bidders private

## P1 — `socrata_state_checkbooks` — SODA vendor-level payments (CT, DE, WA; partial TX/NY)

- **endpoint:** CT `data.ct.gov/resource/ajdm-rvz7.json` (+ `avfh-2eg7` archive); DE `data.delaware.gov/resource/7bip-nb4g.json`; WA `data.wa.gov/resource/6fx9-ncas.json`; discovery `api.us.socrata.com/api/catalog/v1?q=checkbook vendor payments&only=datasets`
- **measures / cadence / history:** payment date, vendor, agency, fund, account, amount, invoice/PO · CT daily, DE monthly, WA per FY · CT FY2019+, DE FY2013+
- **mechanisms / levels:** outlay · state
- **lead_thesis:** confirms money is flowing and at what run-rate vs planned annual value; trailing. Chapter 06 owns the confirmation logic; this record supplies the state endpoints.
- **tickers / mapping:** [] · vendor_name → `resolve`, aggregate by parent
- **materiality_basis:** CT+DE+WA ≈ $80B/yr spend; a listed vendor's monthly receipts <0.1% of cap (e.g. STERIS invoice rows in CT)
- **signal_sketch / pipeline_fit / ladder_fit:** trailing-3-mo payments YoY → z; capped by annual/cap · NEW `gov_outlays(level, jurisdiction, agency, vendor_name, ticker, period, amount, source)` · none
- **scores:** lead 1 · uniqueness 4 · materiality 2 · cleanliness 4 · build_cost 5 → **23 → P1**
- **validation:** quarterly state payments to a parent vs reported segment revenue (does the checkbook lead the print?), then acceleration z vs next-quarter surprise
- **verified:** yes 2026-09-11 (rows fetched CT, DE, WA)
- **caveats:** the big six states are NOT on SODA (own portals: Open FI$Cal stale, TX Comptroller search, Ohio Checkbook UI, FACTS, Open Book, PennWATCH); legal-entity names; 30–90-day lag; WA re-publishes under new ids each FY

## P1 — `medicaid_mco_incumbent_table` — KFF plan → parent → enrollment (infra)

- **endpoint:** `kff.org/other/state-indicator/medicaid-enrollment-by-mco/` (plan, parent firm, Medicaid-only / dual / total, July 2024); tracker collection + parent-firm financials indicator
- **measures / cadence:** per state: plan, parent, enrollment · annual (July 1 data, published next spring); plan-level 2019+
- **mechanisms / levels:** pipeline (infra) · state
- **lead_thesis:** converts every state Medicaid document into tickers and shares of lives. FL 2024: Sunshine/CNC 1,197,452 · Simply/ELV 550,076 · HUM 547,549 · UNH 271,904 · Aetna/CVS 139,257 · MOH 113,466. GA: Peach State/CNC 729,962 · Amerigroup/ELV 485,998 · CareSource 378,135.
- **tickers / mapping:** CNC, MOH, ELV, UNH, CVS, HUM · the table IS the mapping (non-listed parents → NULL)
- **materiality_basis:** share of lives × program $ → parent premium at stake (FL: CNC ~40% of SMMC lives; GA: CNC ~46%)
- **pipeline_fit / ladder_fit:** NEW dim `medicaid_plans(state, plan_name, parent, ticker, enrollment, as_of)` feeding `gov_pipeline.incumbent_ticker` · none (kb_tools read for L3 prompts)
- **scores:** lead 1 · uniqueness 2 · materiality 3 · cleanliness 5 · build_cost 3 → **20 → P1** (infra; scored as such)
- **validation:** coverage: share of 2024–26 NOIA awardees resolvable to a parent (target >95%)
- **verified:** yes 2026-09-11 (FL/GA rows read)
- **caveats:** annual refresh lags awards 6–18 months; plan names ≠ NOIA legal entities; HTML table, no API

## P2 — `nasbo_fiscal_surveys` — NASBO Fiscal Survey of States + State Expenditure Report

- **endpoint:** `nasbo.org/reports-data/fiscal-survey-of-states` (Spring 2026 PDF); `…/state-expenditure-report` (2025 SER + per-chapter table PDFs: Medicaid, corrections, transportation, capital)
- **measures / cadence:** per state general-fund spend/revenue, rainy-day, category totals and growth · twice a year (Jun/Dec) + annual SER · 1979+
- **mechanisms / levels:** authorization · state (aggregate)
- **lead_thesis:** macro prior for every state record (are states expanding or cutting Medicaid/corrections?); names no lines, no vendors.
- **tickers / mapping:** [] · sector → pure-plays only
- **materiality_basis:** 1pp change in national Medicaid growth <1% of any parent's premium
- **signal_sketch / pipeline_fit / ladder_fit:** category YoY minus 3-yr mean → z, sector overlay · aggregate rows in `gov_budget_lines(jurisdiction='US-states')` · none (L1 context at most)
- **scores:** lead 4 · uniqueness 3 · materiality 1 · cleanliness 1 · build_cost 2 → **19 → P2**
- **validation:** NASBO Medicaid enacted growth vs Big-5 next-FY Medicaid premium growth (expect weak positive)
- **verified:** no — PDFs located, tables PDF-only, no rows extracted
- **caveats:** self-reported; enacted ≠ spent; semiannual

## P2 — `k12_assessment_contracts` — State assessment vendor contracts

- **endpoint:** TX STAAR via LBB DB (Cambium $262M + Pearson $126M, 2021–24); CA State Board items (ETS contract 2022-07-01 → 2027-12-31); FL FAST (Cambium); RFPs via portals
- **lead_thesis / tickers:** large dated contracts but vendors are private/non-profit; PSON (ADR) is the only listed name and US state assessment is a low-single-digit share of its revenue
- **materiality_basis:** Pearson TX $126M/4 yrs ≈ 0.3% of cap per year
- **mechanisms / mapping / pipeline_fit / ladder_fit:** recompete_risk, award · named in document (mostly NULL) · `gov_pipeline` · none
- **scores:** lead 4 · uniqueness 3 · materiality 1 · cleanliness 2 · build_cost 1 → **19 → P2**
- **validation / verified / caveats:** not worth a study without a listed pure-play · no (2021 trade press only) · board-minute PDFs

## P2 — `state_pbm_contracts` — Medicaid single-PBM and state-employee PBM contracts

- **endpoint:** OH SPBM `spbm.medicaid.ohio.gov` (Gainwell; ODM JMOC presentation 2025-06-26); TX DSHS PBM RFP HHS0017240 (est. Nov 2026, HHSC forecast); KY single PBM (MedImpact); employee-plan PBMs via board agendas (CalPERS/OptumRx, TX ERS/Express Scripts)
- **lead_thesis / tickers:** Medicaid single-PBM awards go to private vendors; employee-plan awards to CVS/CI/UNH at <0.3% of cap — the mechanism exists, the material listed recipient does not
- **mechanisms / mapping / pipeline_fit / ladder_fit:** recompete_risk, award · named in document · `gov_pipeline` (incumbent mostly NULL) · none
- **scores:** lead 4 · uniqueness 3 · materiality 1 · cleanliness 2 · build_cost 1 → **19 → P2**
- **validation / verified / caveats:** none proposed · no (only the TX forecast row seen) · federal PBM reform news dominates CVS/CI/UNH

---

## Caveats (chapter-wide)

- **Verification vs rows.** "Verified yes" means real rows were seen (SODA JSON,
  FDOT bid tabs, agency NOIA tables, KFF plan rows, HHSC PDF text). Portals
  marked "pages only" render client-side or need form POSTs; none exposes a
  documented API or RSS; TX ESBD offers CSV export per search; NY Contract
  Reporter and WA WEBS gate documents behind free vendor registration, which
  this catalog does not use.
- **Machine-readability is rare.** Of 10 sampled budgets, NY (SODA) and IL
  (xlsx) are structured; CA/FL are JS apps; TX/PA/OH/GA/NC/MI are PDF. CA Open
  FI$Cal's bulk download carries a notice that data after May 2021 is missing.
  Ohio Checkbook's download route errors. NASBO tables are PDF.
- **Event windows are dirty.** The Dec-2024 GA NOIA sits inside the UNH/PBM
  sell-off; the Apr-2024 FL NOIA is followed by UNH earnings; TX 2024-03-07
  coincides with other Centene news. The validation design must drop or
  control for these; N is small (~25 NOIAs), so treat the first study as a
  pilot and the IN 2026–27 cycle as the out-of-sample test.
- **NOIA is not revenue.** Protests, courts and cancellations delayed or
  reversed TX (2.5+ yrs), MS (2 yrs), GA (21 months, pending), RI (cancelled
  twice). The pipeline table must carry `protest` and `cancelled` stages and
  the signal must reverse.
- **Materiality is estimated.** Parents disclose state premium only for ≥10%
  states (Centene: FL, NY). Other exposures are enrollment share × program $;
  company statements ($2B GA, ">$9B" TX+GA+WI for Molina) are used where given.
- **Price history.** `security_prices` ends 2026-07-09; the IN RFP
  (2026-08-27) and any later stage cannot be measured until the KB is refreshed.
- **Not covered here:** federal Medicaid/CMS rules that change the pie
  (chapter 01/03); municipal capital and city checkbooks (05); outlay
  confirmation logic (06).
