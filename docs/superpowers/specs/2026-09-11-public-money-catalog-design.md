# Public-money data-source catalog — design

Date: 2026-09-11. Status: approved in brainstorming (user); catalog build next.
Branch: `public-money-catalog` (docs only; `main` stays the mini's deploy branch).

## 1. Question

Can mining public government budgets — city, state, federal — tell us which
listed companies are about to receive a lot of cash, early enough to trade?

The repo already holds the DOWNSTREAM end of that pipeline: Quiver `gov` =
federal contract awards (`gov_contracts`, 10.9k rows, scorer weight 0.5),
`lobbying`, a Congress-hearings calendar (`gov_calendar`, weight 0) and
USAspending award search as a research-ladder tool. The July catalog ranked
"gov contracts standalone" #6 ("cheapest quick win") and it was never studied.
This catalog looks UPSTREAM of the award:

```
budget request -> appropriation / bond approval -> procurement pipeline
(forecast, sources-sought, RFP) -> award / obligation -> outlay (payment)
```

Every stage is public. The award is what the market already sees; the edge, if
any, is reading an earlier stage and mapping it to a ticker before the award.

Two facts shape everything:

- **Budgets name programs, not vendors.** Mapping money to a company needs an
  incumbent table (prior awards by agency/program -> recipient -> ticker) or a
  sole-source / dominant-share situation.
- **Cash only moves a stock when it is material.** $50M is noise for Lockheed
  and a regime change for a $400M-cap contractor. The KB already lists 10,400
  Robinhood-tradable names (4,189 under $2B market cap), so small caps are in
  scope without a new universe loader.

## 2. Decisions (user, 2026-09-11)

- Scope: **all three levels**, as a data catalog like `docs/supply-chain-catalog/`.
- Universe: **any listed company; let the data decide** — materiality is a
  rubric axis, not a filter.
- Integration: **both** — structured KB tables for a backtestable scorer AND
  `data_landed` events for the research ladder where program->company mapping
  is fuzzy. Every source records both fits.
- Structure: **by money channel** (approach A), not by buyer agency or seller
  sector.
- Deliverable is **docs only**: no loader code, no scorer, no config change.
  The build phase gets its own spec after the ranking.

## 3. Chapters

One research unit per chapter. `docs/public-money-catalog/<NN>-<slug>.md` plus
`manifests/<NN>-<slug>.sources.yaml`.

| # | Chapter | What it must cover |
|---|---|---|
| 00 | Cross-cutting: mapping, materiality, calendars | Vendor->ticker mapping chain (USAspending recipient UEI/DUNS -> parent recipient -> SEC `company_tickers.json` name/CIK; SAM.gov entity registrations; state vendor-name fuzzy match -> `src/data/resolve.py`); subsidiary->parent handling; materiality = expected cash / market cap from `securities.market_cap`; fiscal calendars (federal FY starts Oct 1; 46 states Jul 1; NY Apr 1; TX Sep 1; AL/MI Oct 1) and the appropriations calendar (President's budget ~Feb, House/Senate marks, CR deadlines); IDIQ ceiling-vs-obligated math (remaining ceiling = latent cash); rate limits and keys (api.data.gov free key covers SAM.gov; USAspending is anonymous POST). Also the shared new-table sketches (§7). |
| 01 | Federal budget + appropriations | President's budget appendix; agency budget justifications — DoD P-1 (procurement), R-1 (RDT&E), O-1 (O&M) exhibits and the per-program J-books; VA, DHS, NASA, DOE, HHS justifications; appropriations bills and committee report tables on Congress.gov (program-level dollar tables in report text); continuing resolutions and anomalies; CBO cost estimates; supplemental appropriations (disaster, defense). Program -> known prime mapping via chapter 00. |
| 02 | Federal procurement pipeline | Agency acquisition / procurement forecasts (DHS APFS, GSA Forecast of Contracting Opportunities, HHS, DoD component forecasts, VA, NASA) — estimated value, anticipated award date, incumbent; SAM.gov Contract Opportunities API (sources sought -> presolicitation -> solicitation -> award notice, with NAICS/PSC/set-aside); FPDS / USAspending awards (incumbent map, period-of-performance end dates = recompete calendar, IDIQ ceilings, option years); GAO bid-protest docket; DoD daily contract announcements ($7.5M+); FedBizOpps archive for history. |
| 03 | Federal grants, loans, subsidies | Grants.gov, USAspending assistance listings (grants/loans/direct payments to companies), DOE Loan Programs Office (conditional commitments -> close), CHIPS Act awards (Commerce), IRA credits/direct pay (Treasury/IRS), NIH RePORTER + SBIR/STTR (small caps), BARDA/ASPR contracts, FEMA disaster declarations -> obligations, HUD, USDA rural, Ex-Im Bank, DOT discretionary grant programs (RAISE, INFRA). |
| 04 | State budgets + procurement | NASBO fiscal surveys; enacted budgets and governor's budgets per state (PDF, mostly); state procurement portals and RFP feeds (CA Cal eProcure, TX SmartBuy/ESBD, NY OGS, FL MyFloridaMarketPlace, OH, PA, IL BidBuy, WA WEBS); state contract registers (TX LBB contracts DB, CA SCPRS, NY Open Book, OH Checkbook, FL FACTS); **Medicaid managed-care re-procurements** (state RFP -> award -> protest; listed MCOs: CNC, MOH, ELV, UNH, CVS, HUM — dated, billions, material to CNC/MOH); state DOT STIPs and lettings; ed assessment/testing contracts; IT modernization (Tyler, Maximus, Conduent, Gainwell-private, CGI, Accenture); corrections/health services (CoreCivic, GEO, Wellpath-private); lottery/gaming (IGT, Light & Wonder, Pollard). |
| 05 | Municipal capital + bonds | MSRB EMMA (new issues, official statements — use of proceeds, named contractors), capital improvement plans (top ~30 cities/counties), bond referendums (Ballotpedia; school districts, transit, water), FHWA apportionments -> state/local lettings (aggregates VMC/MLM, contractors GVA/STRL/PRIM/ROAD), water/wastewater (XYL, AWK, MWA, WMS, BMI), transit rolling stock (WAB, NFI), school construction/HVAC (JCI, TT, CARR), city open checkbooks (NYC Checkbook, Chicago, LA, Socrata "open budget/expenditures" datasets with SODA APIs), state revolving funds (SRF) intended-use plans. |
| 06 | Payments + outlays (confirmation) | Treasury Daily/Monthly Treasury Statement (agency outlays), USAspending outlay fields and monthly account data (FABS/File C), state open checkbooks (vendor-level payments), CMS provider payment data (Medicare/Medicaid utilization -> dialysis DVA, hospice, MCOs), DoD contract announcements as realized-award confirmation; used to VALIDATE upstream signals (did the money actually flow) and for acceleration signals (payments running ahead of plan). |

## 4. Mechanisms (edge tags)

Every source is tagged with the mechanism(s) by which it leads price:

1. `authorization` — money approved for a program BEFORE any award: budget
   line growth YoY, appropriation enacted, bond measure passed. Bullish the
   incumbent / dominant supplier; lead = months.
2. `pipeline` — a forward procurement calendar item with estimated value and an
   incumbent or short bidder list (forecast, sources sought, RFP). Lead =
   weeks–months.
3. `award` — award / obligation event (federal already in KB; new for states
   and munis). Lead = days (announcement drift) to zero.
4. `outlay` — actual payments accelerating or decelerating vs plan. Trailing;
   confirmation and revenue-surprise use.
5. `recompete_risk` — incumbency at risk: period of performance ending, RFP
   reissued, protest sustained, budget line cut. TWO-SIDED: bearish incumbent,
   bullish named challenger.

## 5. Rubric

Rate five axes 1–5:

| Axis | 5 | 1 |
|---|---|---|
| `lead` | leads award by months | coincident with / after the award |
| `uniqueness` | obscure, few watch | headline (e.g. DoD topline, F-35) |
| `materiality` | typical event ≥ 10% of recipient market cap | < 0.1% |
| `cleanliness` | names the vendor, or one dominant listed incumbent | program only, many private vendors |
| `build_cost` | clean free API / bulk download | brittle PDF or Tableau scrape |

```
composite = 2*lead + 2*uniqueness + 2*materiality + cleanliness + build_cost   (max 40)
tier = P0 if composite >= 30
       P1 if 20 <= composite <= 29
       P2 if composite < 20
```

Every source shows its five raw axis numbers and the `materiality_basis`
(the example event and the recipient's market cap that justified the score).
An infra record (e.g. "USAspending API") scores as infrastructure; the
derived signal records built on it are what get ranked.

## 6. Manifest field schema

Same keys as `docs/supply-chain-catalog/README.md` plus the additions marked NEW:

| key | meaning |
|---|---|
| `id`, `name`, `provider`, `endpoint`, `access`, `cadence`, `history`, `measures` | as before |
| `mechanisms` | subset of §4 |
| `levels` | NEW: `[federal]`, `[state]`, `[municipal]` or several |
| `lead_thesis`, `lead_time` | what it leads and by how much |
| `tickers` | example listed recipients (or `[]` with a note on why mapping is hard) |
| `mapping` | NEW: how a row becomes a ticker (`vendor_name -> resolve`, `program -> incumbent table`, `sector -> pure-plays`, `named in document`) |
| `materiality_basis` | NEW: example event $ / recipient market cap $ -> ratio |
| `signal_sketch` | how the raw data becomes a signed, dated per-ticker value |
| `pipeline_fit` | which KB table (§7) and what a row looks like |
| `ladder_fit` | NEW: `none`, or `data_landed L<2-5>: <event title template>` — when the source should also emit an event for the research ladder |
| `scores` | `{lead, uniqueness, materiality, cleanliness, build_cost}` |
| `composite`, `tier` | per §5 |
| `validation` | the event-study / lead-lag test that would confirm the edge |
| `verified` | NEW: `yes <date>` when the agent fetched the endpoint and saw real rows; `no: <reason>` otherwise. Unverified sources cannot be P0. |
| `caveats` | rate limits, formats, gaps |

## 7. KB / ladder fit (sketch only — not implemented)

Existing: `gov_contracts(ticker, date, amount, agency, source)` keeps holding
awards; `security_sentiment(ticker, date, source, signed_value, detail)` takes
any signed dated event. Proposed new tables for the build phase:

```sql
gov_budget_lines (level, jurisdiction, fiscal_year, agency, program, line_id,
                  amount, prior_amount, doc_url, published_at, incumbent_ticker)
gov_pipeline     (level, jurisdiction, agency, notice_id, stage, title, naics,
                  est_value, est_award_date, incumbent_ticker, published_at, url)
gov_outlays      (level, jurisdiction, agency, vendor_name, ticker, period,
                  amount, source)
```

Ladder: a loader emits `data_landed` events (existing mechanism, level 2 by
default) for rows the mapping cannot resolve or whose materiality is extreme;
the catalog's `ladder_fit` says which and at what level. The ladder's L4 tools
already include `usaspending_awards`; chapter 02 should say which new tool
(SAM.gov search, forecast lookup) would make L4 useful here.

## 8. Build process

- Seven research agents in parallel (Agent tool, general-purpose, web
  access), one per chapter, plus one synthesis agent after all seven return.
- **Manifest first, prose second.** The July agents died mid-chapter; a
  finished YAML with an unfinished chapter is still usable, the reverse is not.
- **Verify before scoring.** Each source's endpoint is fetched (`curl`, or the
  documented API call with a free key where the agent can register nothing —
  then mark `verified: no: needs key`). Record `verified`. A source that cannot
  be verified is capped at P1.
- Chapter size cap ~400 lines; 8–15 sources per chapter; prefer depth on the
  P0 candidates over breadth.
- Chapters cross-reference 00 for mapping and calendars rather than repeating them.
- Synthesis agent: merges the seven manifests, produces `README.md` (rubric,
  chapter index, mechanism × level matrix, seller-sector × source matrix),
  `RANKING.md` (top-15 across chapters with the raw axes) and
  `FIRST-STUDY.md` (recommended first mini-study: hypothesis, data path, event
  definition, control group, pre-registered pass criterion, build cost —
  modelled on the T4 spec sections 4–7). Prior candidates it must weigh:
  state Medicaid MCO re-procurements; DoD J-book line growth -> mid-cap
  primes; agency acquisition forecasts with named incumbents; SAM.gov
  sources-sought velocity for small-cap incumbents.

## 9. Validation designs the catalog must sketch (per P0 source)

- Event study: CAR(−5, +20 trading days) around the document's publication
  date for mapped recipients vs matched controls (same sector, similar cap,
  no exposure), using `security_prices`. Publication date, not fiscal date.
- Lead–lag: budget-line YoY change vs the incumbent's next-4-quarter revenue
  surprise (EDGAR XBRL `companyfacts`), by materiality bucket.
- Recompete: incumbent CAR from period-of-performance end −90d to +30d,
  split by whether the incumbent re-won.
- All against the momentum 12-1 benchmark the July catalog set as the bar.

## 10. Out of scope

- Loader code, scorer, config weights, ladder tools — build phase, own spec.
- Non-US governments; classified/black budgets; earmark politics.
- Paid data (GovWin/Deltek, Bloomberg Government, GovSpend) — reference only
  as "what the crowd sees", never a dependency.

## 11. Known constraints

- State and municipal budgets are PDFs with no common schema; `build_cost`
  will be low and that is the point of scoring it.
- USAspending recipient names are messy (parent/child, DBA); mapping quality
  bounds `cleanliness` everywhere and is why chapter 00 exists.
- Defense-prime budget reactions are crowded; the catalog should say so and
  push toward sub-$10B recipients, but not filter them out.
- Agents can hit session limits (July experience): manifest-first ordering and
  the chapter size cap are the mitigation.
