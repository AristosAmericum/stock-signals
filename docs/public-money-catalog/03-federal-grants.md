# Chapter 03 — Federal grants, loans, subsidies

Money that reaches a company **without a procurement**: grants and cooperative
agreements, direct and guaranteed loans, tax-credit allocations, consortium
awards. Unlike a contract, the cash is announced in **stages** — application or
letter of interest, selection or conditional commitment, agreement or close,
then milestone draws — and each stage is public. The award the market reads
is usually the *second* or *third* stage; the edge, if any, is that the first
stage already names the recipient and the ceiling, and for sub-$2B recipients
that ceiling is routinely a multiple of market cap.

Machine-readable records: [`manifests/03-federal-grants.sources.yaml`](./manifests/03-federal-grants.sources.yaml)
(13 sources, every §6 field, `verified` per endpoint as fetched 2026-09-11).
Mapping chain, subsidiary→parent handling, the materiality formula and fiscal
calendars live in `00-cross-cutting.md` and are not repeated here.

## What this chapter found

1. **Four P0 channels name the recipient months before the cash and clear the 10%-of-market-cap bar routinely**: EXIM (LOI →
   Federal Register notice → Board vote), DOE grant *selections* (OCED/MESC/ARDP), DOE loan *conditional commitments* (LPO,
   now "Energy Dominance Financing"), and CHIPS preliminary terms / letters of intent. Every one is also **two-sided**:
   2025-26 brought DOE cancellations of whole selection waves, an $83B EDF portfolio "rein-in", CHIPS renegotiations with
   equity strings, and BARDA stop-work orders. The feed that emits the bullish event emits the bearish one 6-18 months later.
2. **Materiality examples fetched this session** (cap = EDGAR shares outstanding × prior-day close from `security_prices`):
   - Vaxart (VXRT) — BARDA/RRPV Project NextGen award up to $453M, 2024-06-13, vs ~$134M cap → **3.4×**. Day-of close flat on
     27× volume, next day **−24%**.
   - Perpetua (PPTA) — EXIM letter of interest $1.8B, 2024-04-08, vs ~$0.31B cap → **~5.9×**, **+32%** day-of. The Federal
     Register final-commitment notice (2026-03-30) preceded the $2.9B Board approval (2026-05-21) by 52 days; +17% in the two
     days after the notice, −3% on approval day (87% of a $3.3B cap).
   - Lithium Americas (LAC) — DOE conditional commitment $2.26B, 2024-03-14, vs $0.93B cap → **2.4×**; Eos (EOSE) $398.6M vs
     $0.45B → 88%; Plug (PLUG) $1.66B vs $2.15B → 77%; Century Aluminum (CENX) $500M selection vs $1.23B → 41%; Standard
     Lithium (SLI) $225M vs $0.23B → 97% gross; American Battery Technology (ABAT) $150M vs $75M → 200% (and **−14%** day-of).
3. **The sign is not a given.** Micro-cap recipients sold off within 48 h in several cases (VXRT, ABAT): the award funds a
   dilutive raise, or the "up to" ceiling is 5-10× the funded tranche. The first study must be two-sided and control for
   equity raises inside the window.
4. **Grants.gov and USAspending are infrastructure, not signals.** Grants.gov never names a recipient and is mostly
   universities/non-profits (37 hits for "manufacturing" with for-profit eligibility vs thousands overall); USAspending FABS
   is the confirmation layer that turns a press release into an obligation 30 days late — but it is the only structured source
   for press-cycle-less programs, and its DOE loan rows carry "CONDITIONAL COMMITMENT" in the description before close.
5. **IRA credits (45X/48C/elective pay) are the biggest dollars and the worst data**: statutory non-disclosure until
   certification, tax-return data never published. The only trace is the issuer's own 10-Q. P2.

## Stage model used by every record

```
application / LOI  ->  selection / conditional commitment / PMT  ->  agreement / close / final award
   (company PR)          (agency PR: FIRST agency-named stage)         (USAspending FABS row, 30d lag)
                                                                      ->  draws / milestone disbursements (outlays)
                                                                      ->  restructure / cancel / stop-work (negative)
```

`gov_pipeline` (spec §7) takes one row per stage; `gov_contracts` keeps the
agreement; `gov_outlays` keeps draws. Ladder events fire at the first
agency-named stage when `amount / market_cap` clears the record's threshold.

**Mechanism legend:** `authorization` (program funded, no recipient) ·
`pipeline` (recipient named, cash not yet moved) · `award` (obligation) ·
`outlay` (draw) · `recompete_risk` (cancellation / withdrawal / stop-work).

---

# Registry (sorted P0 → P2)

## P0 — `exim_pipeline` — Export-Import Bank: LOI → Federal Register notice → Board vote (35)

- **endpoint:** Federal Register API, agency `export-import-bank`, term `"Application for Final Commitment"` — one notice per
  > $100M transaction, ~25-day comment window **before the Board vote**; obligor, guarantor and principal supplier are named
  in the SUPPLEMENTARY INFORMATION block. Post-vote authorizations CSV on data.gov (not fetchable from this box today). LOIs
  are disclosed only by the applicant (8-K / PR).
- **access · cadence · history:** free, anonymous · 10-25 notices/yr (20 since 2025-01-01) · FR 1994→, authorizations FY2007→.
- **mechanisms / levels:** pipeline, award / federal.
- **lead_thesis:** the notice is the last public step before the vote and the first place EXIM *itself* names the obligor.
  Under "Make More in America" the obligors are increasingly domestic listed small caps (critical minerals, space) for which
  the loan is a multiple of market cap; supplier-side notices (Boeing, GE Aerospace, Wabtec) are large-cap and immaterial.
- **lead_time:** notice → vote 25-60 d (Perpetua 52 d); LOI → approval 1-2 yr.
- **tickers:** PPTA, NB, FLY (Firefly notice 2026-07-27), WAB, BA.
- **mapping:** named in document → resolve; SPV obligors ("SPV/Astranis", "Legally Independent Delaware Entity") map through
  the guarantor line.
- **materiality_basis:** PPTA LOI $1.8B vs $0.31B (5.9×, +32%); PPTA notice → $2.9B approval vs $3.3B (87%; +17% after the
  notice, −3% on approval); NB LOI $800M (2023-03-06) vs $0.27B (3.0×, +7% on 6× volume).
- **signal_sketch:** stage rows per AP#; tanh(amount / cap) × stage weight (LOI 1.0, notice 0.8, approval 0.4), 60-day decay;
  suppliers at 0.2×.
- **pipeline_fit:** `gov_pipeline(agency='EXIM', stage ∈ {loi, application, fr_notice, approval, disbursement})`; approvals →
  `gov_contracts(source='exim')`.
- **ladder_fit:** `data_landed L4: "EXIM final-commitment notice <AP#>: obligor <name>, Board vote ~<deadline+30d>"` — L4
  because mapping an SPV obligor to a listed parent and recovering the $ from the earlier LOI needs the EDGAR-FTS and
  USAspending tools; listed-obligor LOI 8-Ks → L3.
- **scores:** lead 5 · uniqueness 4 · materiality 5 · cleanliness 4 · build_cost 3 → **35 → P0**
- **validation:** CAR(−5,+20) around (a) the LOI 8-K and (b) the FR notice for listed obligors vs matched controls (same
  industry, 0.5-2× cap, no federal financing); pass = mean CAR(0,+20) > 0 at both stages with (a) > (b); approval-day CAR
  expected ≈ 0. ~15-25 listed events since 2019 → pool with `doe_lpo_edf`.
- **verified:** yes 2026-09-11 — 20 notices parsed (Perpetua Resources Idaho 2026-03-30, Firefly Aerospace 2026-07-27, Mesabi
  Metallics, Grupo Mexico Transportes/Wabtec, six Boeing airline deals). data.gov CSV not fetched (404 / "Not Found" from the
  catalog API and dataset page).
- **caveats:** only > $100M transactions; the notice omits the amount; most notices are foreign airlines buying Boeing; LOIs
  are non-binding and selectively publicized; the data.gov slug changes each fiscal year.

## P0 — `doe_grant_selections` — DOE "selected for award negotiation" → cooperative agreement → outlay (34)

- **endpoint:** `energy.gov/cmei/oced/listings/oced-news` (+ IDP and battery grant program pages, HTML only); award stage via
  USAspending FABS (`award_type_codes 02-05`, awarding DOE, `recipient_type_names small_business | other_than_small_business`,
  CFDA 81.121/81.253/81.255).
- **access · cadence · history:** free · selection waves 1-3×/yr per program, agreement 3-12 mo later, FABS row ≤ 30 d after
  obligation · BIL/IRA 2022→.
- **mechanisms / levels:** pipeline, award, outlay, recompete_risk / federal.
- **lead_thesis:** selection is public 3-12 months before the agreement and 1-3 years before cash; the federal share is
  30-200% of cap for sub-$2B recipients. Two-sided since the 2025 OCED cancellations.
- **lead_time:** selection → agreement 3-12 mo → first outlay 6-18 mo.
- **tickers:** CENX, SLI, ABAT, LAC, ALB, X, NUE.
- **mapping:** named in document (often a JV/SPV — "SWA Lithium LLC" = SLI 55% / Equinor 45%) → resolve; FABS
  `recipient_parent_uei` → parent (ch. 00).
- **materiality_basis:** CENX $500M (2024-03-25) vs $1.23B = 41%, +12% over 3 d, under award 2025-01 (FABS row); SLI $225M
  (2024-09-20) vs $0.23B = 97% gross / ~53% pro-rata, +33% over 2 d; ABAT $150M (2024-09-23) vs $75M = 200%, −14% day-of, then
  the $144M contract 2024-12-18 on 70× volume, +26%.
- **signal_sketch:** tanh(federal_share / cap) × (selection 1.0, award 0.5, outlay 0.2); cancellation = −1×; 90-day decay; JVs
  pro-rated.
- **pipeline_fit:** `gov_pipeline(stage ∈ {selection, award, cancellation})`; `gov_contracts(source='usaspending_fabs',
  agency='DOE')`; `gov_outlays`.
- **ladder_fit:** `data_landed L3: "DOE <program> selected <recipient> (<ticker>) for up to $<X>M — <Y>% of market cap"` when
  Y ≥ 10%; cancellations L3 sign-flipped.
- **scores:** lead 4 · uniqueness 4 · materiality 5 · cleanliness 5 · build_cost 3 → **34 → P0**
- **validation:** CAR(−5,+20) around selection PRs for listed recipients 2022-26 (~40-60 events: IDP, MESC battery rounds 1-2,
  ARDP, hydrogen hubs) by share/cap bucket (<10%, 10-50%, >50%); FABS obligation date (expect ≈ 0); 2025 cancellation dates
  (expect < 0). Control for raises ≤ 30 d after.
- **verified:** yes 2026-09-11 — FABS rows X-energy $921.7M, Century $500M, South32 Hermosa $123M, Talon $114.8M, Mitra $100M;
  OCED news listing 200. The "selected-and-awarded-projects" redirect target is 404 — no consolidated table.
- **caveats:** no JSON/CSV of selections; DOE folded OCED/MESC into "CMEI" in 2025 and URLs moved; selections are "for
  negotiation" and either side can walk; JV pro-rating needed; FABS recipient names are project SPVs.

## P0 — `doe_lpo_edf` — DOE loans: conditional commitment → close → draws (32)

- **endpoint:** `energy.gov/edf/listings/edf-news` (stage announcements), `energy.gov/edf/<borrower>` per-project pages,
  `edf-projects` portfolio (H5P embed, no table); USAspending loans `07/08` awarding DOE (descriptions carry "CONDITIONAL
  COMMITMENT" / "LOAN <id>"; Loan Value + Subsidy Cost).
- **access · cadence · history:** free · 10-30 announcements/yr, CC → close 4-18 mo · 2009→.
- **mechanisms / levels:** pipeline, award, recompete_risk / federal.
- **lead_thesis:** the CC is the first public stage and a multiple of cap for small/mid borrowers; close and draws follow.
  Two-sided: EDF "reined in" $83B (2026-01-22: ~$9.5B eliminated, $53B restructured), borrowers withdraw (ASPN 2025-02), and
  DOE now takes warrants as a draw condition (LAC 5%, 2025-09-30).
- **lead_time:** CC → close 4-18 mo (Plug 8, Eos 15, LAC 7); close → draw 6-12 mo.
- **tickers:** PLUG, EOSE, LAC, ASPN, IONR; utilities NEE, AEP, SO, CEG (immaterial by size); RIVN, F.
- **mapping:** borrower SPV ("Plug Power Energy Loan Borrower, LLC", "Rivian New Horizon LLC") → parent from the release title
  → resolve; utilities via the ch. 00 subsidiary table.
- **materiality_basis:** LAC CC $2.26B (2024-03-14) vs $0.93B = 2.4× (+13% over 2 d), close 2024-10-28 +12.5%, equity-stake
  draw terms 2025-09-24..30 +95% then +35%; EOSE CC $398.6M vs $0.45B = 88% (+18% next day, −31% within a week), close $303.5M
  vs $0.63B = 48%; PLUG CC $1.66B vs $2.15B = 77% (+19% on 4× volume), close vs $2.47B = 67%; ASPN CC $670.6M vs $1.82B = 37%
  (+30% over 3 d), withdrawal 2025-02-13 −23%.
- **signal_sketch:** tanh(principal / cap) × (CC 1.0, close 0.4, draw 0.2); negative for
  cancel/withdraw/restructure-with-equity; 90-day decay.
- **pipeline_fit:** `gov_pipeline(agency='DOE-EDF', stage ∈ {conditional_commitment, close, draw, cancelled, withdrawn})`;
  closed loans → `gov_contracts(source='usaspending_loans')`.
- **ladder_fit:** `data_landed L3: "DOE EDF conditional commitment $<X>M to <borrower> (<ticker>) — <Y>% of market cap"` when
  Y ≥ 10%; cancellations L3 sign-flipped; utility-scale KB-only.
- **scores:** lead 4 · uniqueness 3 · materiality 5 · cleanliness 5 · build_cost 3 → **32 → P0**
- **validation:** CAR(−5,+20) around CC announcements for listed borrowers 2021-26 (~25; add 2009-16 ATVM/1705 for ~15 more)
  by principal/cap bucket; close window (≈ 0 to positive); cancel/withdraw window (< 0). Net out the ATM/offering that
  typically follows a CC within 30 days.
- **verified:** yes 2026-09-11 — EDF news: NextEra Duane Arnold $1.9B close 2026-09-08, AEP Texas $3.26B close 2026-07-08,
  SHINE Chrysalis $263M CC 2026-04-09, Georgia/Alabama Power $26.5B 2026-02-25; USAspending loans: BlueOval SK $27.6B, Georgia
  Power $22.4B, Rivian $9.98B, Consumers Energy $5.23B "CONDITIONAL COMMITMENT".
- **caveats:** no JSON/RSS (edf/rss 404); "up to" amounts shrink at close; 2025-26 EDF flow is utility/nuclear multi-$B to >
  $50B caps — the small-cap window was 2023-24 and may not recur; KB `security_prices` for WOLF before 2025-09 is a flat 1.54
  (Chapter-11 re-listing artefact) — exclude.

## P0 — `chips_awards` — CHIPS PMT / LOI → definitive agreement → milestones (31)

- **endpoint:** `nist.gov/chips/chips-program-office-awards` (4 pages of text blocks, no dates),
  `nist.gov/chips/chips-news-releases`, NIST RSS `news-events/news/rss.xml` (filter "CHIPS").
- **access · cadence · history:** free · 1-4/month 2024-26, PMT/LOI → final 3-12 mo · 2023-12→; 2026 CRDO R&D LOIs carry an
  equity-stake condition.
- **mechanisms / levels:** pipeline, award, recompete_risk / federal.
- **lead_thesis:** headline for Intel/TSMC/Micron, obscure for the tail (Aeluma, IntelliEPI, Multibeam, Coherent, MACOM) where
  funding is 5-50% of cap. Wolfspeed shows a PMT can be worth zero.
- **lead_time:** PMT/LOI → final 3-12 mo → first disbursement 6-24 mo.
- **tickers:** WOLF, ALMU, QBTS, GFS, COHR, MTSI, AMKR, SKYT, ENTG, MCHP, ADI, MU, INTC.
- **mapping:** named in document → resolve; many recipients foreign-listed or private (Edwards Vacuum → Atlas Copco, Sumika →
  Sumitomo Chemical, GlobalWafers, Absolics/SKC).
- **materiality_basis:** WOLF PMT $750M (2024-10-15) vs ~$1.45B = 52%, +9% day-of (intraday +23%), never finalized, Chapter 11
  2025-06; ALMU CRDO LOI $30M (2026-07-29) vs $443M = 7%; QBTS $100M finalized 2026-09-08 vs $9.1B = 1%; MTSI $70M ≈ 0.7%;
  AMKR $407M ≈ 2%.
- **signal_sketch:** tanh(funding / cap) × (PMT 1.0, final 0.5, disbursement 0.2); termination −1×; 90-day decay; > $20B caps
  ≈ 0.
- **pipeline_fit:** `gov_pipeline(agency='DOC-CHIPS', stage ∈ {pmt, loi, final, disbursement, terminated})`; finals →
  `gov_contracts(source='chips')`.
- **ladder_fit:** `data_landed L3: "CHIPS PMT/LOI up to $<X>M to <company> (<ticker>) — <Y>% of market cap"` when Y ≥ 5%;
  large caps KB-only.
- **scores:** lead 4 · uniqueness 3 · materiality 4 · cleanliness 5 · build_cost 4 → **31 → P0**
- **validation:** CAR(−5,+20) around PMT/LOI for listed recipients < $10B cap (2023-12→, ~20 events) vs semicap/compound-semi
  controls; finalization window (≈ 0); 2025 renegotiation headlines. Pool with `doe_grant_selections` under one "federal
  selection stage" hypothesis.
- **verified:** yes 2026-09-11 — awards page (Micron, Edwards $18M, Infinera $93M, GlobalFoundries $1.45B/$125M, Corning $32M
  final; Sumika, Coherent $79M, ADI $105M, IntelliEPI, MACOM $70M proposed); news (SandboxAQ $500M, 7 CRDO LOIs $874M
  2026-07-29 incl. GlobalFoundries $300M and Aeluma $30M; D-Wave $100M finalized 2026-09-08); RSS 200.
- **caveats:** no dates/JSON on the awards page; disbursement tranches not public; 2025-26 awards attach dilutive equity
  stakes (sign ambiguous); foreign-parent recipients unmappable to RH-tradable tickers.

## P1 — `barda_aspr_nextgen` — BARDA / ASPR awards incl. RRPV consortium (29)

- **endpoint · access · cadence:** `aspr.gov/news-updates/newsroom` (HTML, no RSS), `medicalcountermeasures.gov/barda`,
  USAspending contracts keyword "BARDA", company 8-Ks for RRPV awards · free · 20-60 awards/yr; stop-work letters reach an 8-K
  within 4 business days.
- **mechanisms / levels:** award, recompete_risk, outlay / federal.
- **lead_thesis · lead_time:** the award announcement *is* the first public stage (BAAs and RRPV RFPs never name winners); for
  micro-cap vaccine / antiviral names it is 1-4× cap, and 2025 stop-work orders and terminations for convenience (GeoVax
  2025-04-11, Vaxart pause 2025-02) were equally material in reverse · 0 d; tranches over 1-3 yr (Vaxart $65.7M of $453M
  up-front).
- **tickers · mapping:** VXRT, GOVX, NVAX, SIGA, EBS, OCGN, TNXP, INO · named in document → resolve; RRPV awards are **absent
  from USAspending** (Vaxart: zero prime and sub-award rows) — HHS release + 8-K are the only structured trace.
- **materiality_basis:** VXRT $453M vs $134M = 3.4× (tranche = 49%); flat day-of on 27× volume, −24% next day on 117× volume.
  GOVX $24.3M initial / up to $45M vs ~$10-20M cap > 100%, terminated 2025-04. Regeneron $326M vs > $80B = 0.4%.
- **signal_sketch · pipeline_fit:** tanh(ceiling / cap) at announcement with the **sign treated as a hypothesis**; stop-work =
  −tanh(remaining / cap); 60-day decay · `gov_contracts(source='barda')`; stop-work →
  `security_sentiment(source='barda_stopwork')`.
- **ladder_fit:** `data_landed L3: "BARDA/RRPV award up to $<X>M to <company> (<ticker>) — <Y>× market cap; initial tranche
  $<Z>M"` when Y ≥ 25%; termination 8-Ks L3 sign-flipped.
- **scores:** lead 3 · uniqueness 3 · materiality 5 · cleanliness 4 · build_cost 3 → **29 → P1** (P0 on materiality alone; the
  award is the first public stage, so lead caps it.)
- **validation:** two-sided CAR(0,+5) / CAR(0,+20) around awards for sub-$1B recipients 2020-26 (~30) vs matched biotech
  controls (H0: CAR = 0); separate negative-expectation study of stop-work 8-Ks.
- **verified:** yes 2026-09-11 — ASPR newsroom (2026-08 SMART Antiviral Prize $150M, 2026-09 STAND awards); USAspending BARDA
  rows (GHIC $270M OTA, PPD $126M, Emergent $118.6M, Booz Allen $24.9M 2026-02-17); Vaxart absent.
- **caveats:** no RSS/API; consortium awards invisible to USAspending; "up to" ceilings 5-10× the funded tranche; a hazard
  feed as much as a cash feed.

## P1 — `grants_gov` — Grants.gov Search2 API + nightly XML extract (28)

- **endpoint · access · cadence:** `POST api.grants.gov/v1/api/search2` (eligibilities `22` for-profit non-small, `23` small
  business; statuses forecasted|posted), nightly `GrantsDBExtract<YYYYMMDD>v2.zip` on S3, `fetchOpportunity` · free, no key ·
  daily; NOFO 3-12 mo before award.
- **mechanisms / levels:** authorization, pipeline / federal.
- **lead_thesis · lead_time:** the earliest dated public step — but it names **no recipient**, and the for-profit subset is
  small and NIH/FDA-dominated (37 hits for "manufacturing" with 22|23 vs thousands overall). Its value is the calendar that
  says *when* the P0 waves land · NOFO → selection 4-12 mo.
- **tickers · mapping:** [] · program → incumbent table (FABS prior rounds by CFDA); sector → pure-plays for new programs.
- **materiality_basis:** program-level only — DOE IDP NOFO 2023-03 ($6B) → Century $500M (41% of cap) 12 months later.
- **signal_sketch · pipeline_fit · ladder_fit:** calendar rows; per-ticker value only via the incumbent table (prior share ×
  est_total / cap, 180-day decay, cap 0.3) · `gov_pipeline(stage ∈ {forecast, posted, closed})` · `data_landed L2` only when
  est_total ≥ $250M and eligibility includes 22/23.
- **scores:** lead 5 · uniqueness 4 · materiality 2 · cleanliness 1 · build_cost 5 → **28 → P1**
- **validation:** NOFO-close → first-selection lag per agency (calibrates the P0 lead_time priors); incumbent-basket CAR
  around NOFO posting.
- **verified:** yes 2026-09-11 — hitCount 37 (NIH PAR-25-383, FDA FOR-FD-24-005); `GrantsDBExtract20260911v2.zip` HEAD 200.
- **caveats:** eligibility self-declared, often "99 unrestricted"; est_total often blank; ~100 MB XML nightly; DOE/DOC FOA
  portals mirror with a lag.

## P1 — `nih_reporter_sbir` — NIH RePORTER v2 + SBIR.gov awards (25)

- **endpoint · access · cadence:** `POST api.reporter.nih.gov/v2/projects/search` (org_names with trailing `*`, activity_codes
  R43/R44/U44); SBIR.gov `api.www.sbir.gov/public/api/awards` (documented no-key) · free · weekly; award_notice_date public
  within ~2 weeks.
- **mechanisms / levels:** award, outlay / federal.
- **lead_thesis · lead_time:** non-dilutive cash to listed micro-cap biotech / devices, rarely press-released, so RePORTER is
  the first public trace; 2-15% of a $20-100M cap, immaterial above ~$300M · 0-14 d.
- **tickers · mapping:** TNXP, OMER, GOVX, VXRT, OCGN, SIGA, CDXS · legal org name → resolve; UEI/DUNS in the organization
  block.
- **materiality_basis:** OMER U01 $4.46M (FY25) ≈ 0.6-0.8% of cap; TNXP U01 $0.61M ≈ 0.3%. Of 1,460 FY25-26 R43/R44/U44 awards
  the largest is $2.98M (private); none of 50 listed micro-caps searched had an award ≥ 5% of cap.
- **signal_sketch · pipeline_fit · ladder_fit:** trailing-90-day award $ / cap → tanh(10×), emit ≥ 2%; Phase II 1.0, Phase I
  0.3 · `gov_contracts(source='nih_reporter')` · `data_landed L2` when ≥ 5% of cap.
- **scores:** lead 2 · uniqueness 4 · materiality 2 · cleanliness 4 · build_cost 5 → **25 → P1**
- **validation:** CAR(0,+10) around award_notice_date for listed recipients with award/cap ≥ 2% (2018-26, est. 50-150 events)
  vs micro-cap biotech controls; pass = mean > 0, t > 2.
- **verified:** yes for RePORTER (1,460 SBIR results; OMEROS, TONIX, BIOSIGNAL rows); **no** for SBIR.gov — 403 "Forbidden" to
  curl and WebFetch with browser UA/Referer; docs say "APIs currently undergoing maintenance".
- **caveats:** exact legal names or wildcard; amounts are per FY (dedupe type-5 continuations); SBIR.gov 403 blocks the 10
  non-NIH agencies.

## P1 — `usaspending_fabs` — USAspending assistance (FABS) to for-profits, API + bulk (24, infra)

- **endpoint · access · cadence:** `POST /api/v2/search/spending_by_award/` (`award_type_codes` 02-05 grants / 06 direct
  payment / 07-08 loans / 09 insurance; `recipient_type_names ['small_business','other_than_small_business']`;
  `program_numbers` = CFDA); bulk `list_monthly_files {type:'assistance'}` → `FY2026_All_Assistance_Full_20260806.zip` (942
  MB) · free, anonymous · ≤ 30 d after obligation; monthly archives.
- **mechanisms / levels:** award, outlay / federal.
- **lead_thesis · lead_time:** the confirmation layer — every stage above becomes an obligation here ≤ 30 d later and an
  outlay after; the only structured source for press-cycle-less programs · 0 to −30 d.
- **tickers · mapping:** CENX, LAC, PLUG, RIVN, F · `recipient_uei` / `recipient_parent_uei` → SAM → `company_tickers.json`
  (ch. 00).
- **materiality_basis:** as infra — Century $500M row (41% of cap at selection); Rivian New Horizon $9.98B loan row; a typical
  for-profit grant row < $5M.
- **signal_sketch · pipeline_fit · ladder_fit:** match to `gov_pipeline` rows → `confirmed` / `outlay`; un-piped rows scored
  only ≥ 5% of cap · `gov_contracts(source='usaspending_fabs')`, `gov_outlays(source='usaspending_fileC')` · none routinely;
  `data_landed L2` for an un-announced row ≥ 25% of cap.
- **scores:** lead 2 · uniqueness 3 · materiality 3 · cleanliness 3 · build_cost 5 → **24 → P1**
- **validation:** the confirmation arm of the P0 studies (selection → obligation lag); standalone CAR around un-announced rows
  ≥ 10% of cap, expected ≈ 0.
- **verified:** yes 2026-09-11 — loan rows (BlueOval SK $27.6B, Georgia Power, PG&E, Starplus, Rivian, Consumers "CONDITIONAL
  COMMITMENT"), grant rows (X-energy, South32, Talon, Amtrak $15.6B, Century $500M), archive list + 942 MB file HEAD 200.
- **caveats:** `recipient_type_names 'business'` returns nothing; SPVs typed "other" slip the filter; Subsidy Cost ≠ cash;
  consortium sub-recipients absent.

## P1 — `fema_openfema` — declarations → mission assignments → PA obligations (23)

- **endpoint · access · cadence:** OpenFEMA v2 `DisasterDeclarationsSummaries`, `MissionAssignments`,
  `PublicAssistanceFundedProjectsDetails`, `PublicAssistanceGrantAwardActivities` (index `v1/OpenFemaDataSets`); contractor
  side via USAspending FEMA vendors · free, no key · same-day declarations, daily MAs, weekly-monthly PA.
- **mechanisms / levels:** authorization, award, outlay / federal, state, municipal.
- **lead_thesis · lead_time:** a major DR declaration precedes months of debris, inspection, engineering and power contracts —
  but cash goes to governments and mostly **private** contractors (AshBritt, CrowderGulf, Lima Charlie, Cotton, MLU); listed
  exposure is large-cap services where a $100-200M task order is < 3% of cap · declaration → MA days → PA 2-12 mo.
- **tickers · mapping:** FLR, TTEK, ACM, WLDN, BWMN, GD · sector → pure-plays via the USAspending FEMA-vendor incumbent table.
- **materiality_basis:** FY25-26 FEMA vendors: Fluor Federal $219.8M vs $7.5B = 2.9%; GDIT $117.4M ≈ 0.1%; Dewberry (private)
  $113.9M; WLDN/BWMN absent from the top 15 → typical event < 1% of a listed cap.
- **signal_sketch · pipeline_fit · ladder_fit:** severity × trailing-3-yr vendor share → expected $ / cap → tanh, 120-day
  decay · `gov_pipeline(agency='FEMA', stage='declaration')`, MA/PA → `gov_outlays` · `data_landed L2` only for incident types
  historically > $1B.
- **scores:** lead 3 · uniqueness 3 · materiality 2 · cleanliness 2 · build_cost 5 → **23 → P1**
- **validation:** CAR(−2,+20) around major PA+IA declarations 2012-26 (~40) for the vendor basket vs S&P industrials (expect ≈
  0); MA+PA obligations vs TTEK/WLDN next-2-quarter revenue surprise.
- **verified:** yes 2026-09-11 — DR-4943 KS 2026-09-01; MA EM-3651 IN COE-LRD $50,400 obligated 2026-08-19; PA details +
  grant-award rows; dataset index.
- **caveats:** v1 names retired (404) — use v2 + the index; field names differ per dataset; PA rows name governments; 2025-26
  state-led recovery shrinks PA.

## P1 — `ntia_bead` — BEAD final proposals → subgrantees → equipment demand (23)

- **endpoint · access · cadence:** NTIA progress dashboard, BroadbandUSA BEAD page, `ntia.gov/rss.xml`; per-state
  final-proposal CSVs (NTIA `fp_subgrantees.csv` schema); unofficial cross-state `SUBGRANTEE_20260827.parquet`
  (broadbandexpanded.com) · free · milestone- driven; all 56 final proposals approved 2026-08-25.
- **mechanisms / levels:** authorization, award, pipeline / federal, state.
- **lead_thesis · lead_time:** subgrantee lists name ISPs and $ 1-4 years before construction spend reaches fiber/electronics
  vendors; direct materiality to listed ISPs is low, the vendor read is a sector inference, and the 2025 "Benefit of the
  Bargain" round pushed share to LEO (Starlink, Kuiper — private) · orders 6-24 mo, revenue 12-48 mo.
- **tickers · mapping:** CHTR, CMCSA, LUMN, FYBR, SHEN, CABO, ATNI; vendors CLFD, CALX, ADTN, HLIT, GLW · subgrantee →
  resolve; technology mix → sector → pure-plays.
- **materiality_basis:** TX final 2026-06: Starlink $108.8M (private); GA: Charter $87.3M vs $17.5B = 0.5%; smallest listed
  ISPs (CABO $0.23B) 1-20% per state; CLFD $0.55B vs a multi-$B fiber build — material but unattributable.
- **signal_sketch · pipeline_fit · ladder_fit:** per-ISP BEAD $ / cap at approval, 365-day decay; vendor overlay = fiber-$
  share change, signed (LEO gain = negative) · `gov_pipeline(level='state', agency='NTIA-BEAD')`, overlay →
  `security_sentiment` · `data_landed L2` only for listed ISPs ≥ 5% of cap.
- **scores:** lead 3 · uniqueness 4 · materiality 2 · cleanliness 2 · build_cost 3 → **23 → P1**
- **validation:** CAR(−5,+20) around each state's provisional-award release (56 events) for the fiber-vendor basket vs
  telecom-equipment controls, signed by fiber-vs-LEO share; ISP-level only for 3-4 small caps.
- **verified:** yes 2026-09-11 — NTIA 2026-08-25 release, dashboard, BroadbandUSA page, RSS all 200; aggregator parquet HEAD
  200. TX/GA figures from trade press, not fetched from state sites.
- **caveats:** no federal machine-readable subgrantee list (56 state files, unevenly published); aggregator unofficial;
  reimbursement over 4 years.

## P1 — `dot_discretionary` — FTA Bus/Low-No, RAISE/BUILD, INFRA, Mega, CRISI (20)

- **endpoint · access · cadence:** Federal Register API (FTA selection notices with full-text XML tables — FY25 notice
  2026-00643, 166 rows); DOT/FTA/FRA HTML pages (403 to non-browser clients) · free · annual rounds.
- **mechanisms / levels:** authorization, pipeline / federal, state, municipal.
- **lead_thesis · lead_time:** selections precede rolling-stock / engineering procurement by 6-24 months and carry the
  propulsion type — but the vendor is never named, bus OEMs are foreign-listed or private, rail OEMs foreign (WAB the only US
  large cap), and the listed micro-cap (GP, $6.7M) is unattributable · 6-24 mo.
- **tickers · mapping:** WAB, BLBD, GP, VMC, MLM, GVA, STRL · sector → pure-plays by project type.
- **materiality_basis:** FY25 Low-No $1.63B / 103 projects; ~$800M of buses at ~70% New Flyer/Gillig leaves tens of $M for
  GP-class names (> 100% of cap) but unobservable per project; WAB < 0.5%.
- **signal_sketch · pipeline_fit · ladder_fit:** per-round $ by project type → basket overlay × assumed vendor share / cap,
  270-day decay · `gov_pipeline(agency='DOT-<FTA|FHWA|FRA>', stage='selection', incumbent_ticker=NULL)` · none.
- **scores:** lead 3 · uniqueness 3 · materiality 2 · cleanliness 1 · build_cost 3 → **20 → P1**
- **validation:** Low-No bus $ per round vs NFI/BLBD/GP next-4-quarter orders; FR-notice-date CAR for the OEM basket — prior:
  null.
- **verified:** partial 2026-09-11 — FR notice fetched and parsed ("University of Arkansas | purchase replacement and
  expansion buses | $13,175,000"); FY26 Bus notice 2026-03-17 found; transportation.gov, transit.dot.gov, railroads.dot.gov
  HTTP 403 to curl and WebFetch.
- **caveats:** Akamai bot-blocking needs a headless browser or the FR mirror (FTA only); RAISE/INFRA/CRISI are PDF fact
  sheets; sponsors buy via state cooperative contracts — a second procurement (chapters 04/05).

## P2 — `usda_rd_hud` — USDA RUS/RBS and HUD assistance (18)

- **endpoint · mechanisms · levels:** USAspending (RUS subtier: CFDA 10.758 New ERA, 10.752 ReConnect, 10.850 electric; HUD
  toptier 14.xxx); usda.gov ReConnect page 403 to curl · award · federal, municipal.
- **lead_thesis:** large ($9.7B New ERA, $4.4B ReConnect, > $30B HUD) but the recipients are co-ops, rural LECs, tribes and
  housing authorities — zero listed names in the FY25-26 top rows (Great River Energy $794M, Basin Electric $482M, East
  Kentucky Power $317M + $951M loan; Navajo HA $1.92B, NYCHA $724M); second-order vendor exposure (grid gear, fiber) is a
  sector inference.
- **tickers · mapping · signal_sketch · pipeline_fit · ladder_fit:** [] (second-order CLFD, CALX, POWL, HUBB) · sector →
  pure-plays only · aggregate demand overlay, cap 0.2 · rows kept in `gov_contracts` for the incumbent table · none.
- **scores:** lead 2 · uniqueness 3 · materiality 1 · cleanliness 1 · build_cost 5 → **18 → P2**
- **validation · verified · caveats:** quarterly RUS obligations vs POWL/HUBB co-op-segment revenue (weak prior) · yes
  2026-09-11 (USAspending rows above) · no listed recipients; New ERA was a one-time wave; kept so synthesis does not re-ask.

## P2 — `ira_48c_45x_electivepay` — 48C allocations, 45X/45V/45Q, elective pay (17)

- **endpoint · mechanisms · levels:** DOE 48C program page (rounds only); IRS certification notices (names
  post-certification); IRS elective-pay pages (no data); EDGAR full-text search of 8-K/10-K for "45X" / "48C" as the only
  per-company view · authorization, outlay · federal.
- **lead_thesis · lead_time:** the biggest dollars in the chapter (45X > $10B/yr; 48C $10B over R1 2024-03-29 $4B and R2
  2025-01-10 $6B) and no public per-company government record — allocation letters are private by statute until certification,
  credits sit on tax returns, transfer / elective-pay data is unpublished. The market and any loader learn from the same 10-Q
  · 0.
- **tickers · mapping · materiality_basis:** FSLR, ENPH, TSLA, FLNC, ALB, CENX · named in the issuer's filing · FSLR 45X ≈
  $1.0-1.2B/yr vs $27.7B = 4%/yr (issuer-reported); 48C R2 names disclosed so far: Tesla, Ozinga Cement (private), no $ per
  project.
- **signal_sketch · pipeline_fit · ladder_fit:** text-mined first disclosures → tanh(credit $ / cap), 90-day decay; OBBBA
  (P.L. 119-21, 2025-07-04) phase-down dates as negative events · `security_sentiment(source='ira_credit_disclosure')`,
  certified list → `gov_contracts(source='irs_48c')` post hoc · `data_landed L2` when ≥ 5% of cap.
- **scores:** lead 2 · uniqueness 3 · materiality 2 · cleanliness 1 · build_cost 2 → **17 → P2**
- **validation:** CAR(−1,+5) around first-disclosure 8-Ks (~20 issuers) — a confirmation study at best.
- **verified:** no — DOE 48C page fetched (rounds confirmed, "names published after certification") but no per-company dataset
  exists; efts.sec.gov returned 403 to two user-agents from this box today (the repo's L4 `ext_tools` uses the same host —
  check before relying on it in the ladder).
- **caveats:** statutory non-disclosure; OBBBA rewrote eligibility, phase-outs and FEOC rules, so pre-2025 behaviour may not
  carry; coincident by construction.

---

## Gaps and caveats (chapter-wide)

- **Sign risk is the study, not a footnote.** Three of the largest ratios here (VXRT 3.4×, ABAT 2.0×, EOSE 0.9×) printed a
  negative or round-tripped return within a week; PPTA (5.9×) and LAC (2.4×) held. The difference looks like *funded tranche
  vs ceiling* and *whether an equity raise followed* — both must be pre-registered covariates. Every P0 validation above is
  two-sided for that reason.
- **Small N.** Listed recipients with ≥ 10%-of-cap events number ~25 per channel since 2021. The first study should pool the
  four P0 channels under one hypothesis ("first agency-named stage of a federal non-procurement award ≥ 10% of cap → positive
  CAR(0,+20) net of raises") to reach ~80-100 events.
- **Regime change.** The 2023-24 small-cap flow (LPO, MESC, CHIPS PMTs) was one administration's programme; 2025-26 flow is
  utility/nuclear multi-$B (immaterial by size), critical-minerals EXIM/EDF deals (material, few), and cancellations.
  Backtests on 2023-24 will overstate the forward event rate.
- **Consortium blind spot.** RRPV/BARDA, OTA and prize-vehicle awards never appear as prime awards in USAspending; 8-K text is
  the only structured trace.
- **Unverified today:** SBIR.gov API (403), data.gov EXIM CSV (404 from this box), transportation.gov / transit.dot.gov /
  railroads.dot.gov / usda.gov (Akamai 403), efts.sec.gov (403). All are documented-free endpoints; the blocks look like bot
  filtering, not access policy — retest from the mini with a browser UA before the build phase.
- **KB gotchas seen:** `security_prices` for WOLF before 2025-09 is a flat 1.54 (re-listing artefact); `securities.market_cap`
  is a 2026-06 snapshot — historical caps must be rebuilt from EDGAR `EntityCommonStockSharesOutstanding` × price (chapter
  00's materiality note should say so).
- **HUD and USDA** are included only to close the spec's list; they produce no listed-recipient events and should not be
  built.

