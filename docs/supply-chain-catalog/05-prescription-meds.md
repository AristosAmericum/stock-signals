# Chapter 5 — Prescription Medication

Free/public supply-chain data sources whose **condition changes lead pharma
stock-price moves**. The pivot thesis: disclosed Congress trades show no edge;
instead, find structural supply/demand/regulatory shocks that move drug-maker
revenue **before** the market re-rates the stock, and that are observable in
free public data with a usable lead.

## Sector framing — branded vs generic SIGN discipline

The single most important convention in this chapter: **the same event is
bullish for one ticker and bearish for another.** Tag every record's sign per
ticker.

- **BRANDED / innovator** (PFE, MRK, LLY, ABBV, BMY, AMGN, GILD, JAZZ, ZTS):
  revenue is patent-protected monopoly rent. The threats are *generic/biosimilar
  entry* (Orange Book exclusivity expiry → ANDA approval → price erosion) and
  *pipeline failure* (ClinicalTrials.gov). Demand surprises (Part D) cut both ways.
- **GENERIC / CDMO makers** (TEVA, VTRS, AMRX, CTLT): margins are thin and
  commoditized. The *opportunities* are **drug shortages** (fewer remaining makers
  → pricing power) and **being the first-filer ANDA** on an expiring branded
  blockbuster. The *threats* are **FDA enforcement on their own plants** (recalls,
  warning letters, import alerts on foreign API/finished-dose sites) and **rising
  API input cost** (HS 2941/2933/2934 imports).
- A drug shortage is therefore **+ for the remaining suppliers of that molecule**
  and **− for the firm whose plant failure caused it** (often the same firm if it
  is the recalling party).

## Edge mechanisms (tagged on every source)

1. `cost_margin` — rising API/input cost → margin compression → **bearish** the maker.
2. `shortage_pricing` — drug shortage → pricing power for remaining makers → **bullish** them.
3. `volume_demand` — prescription/utilization flow leads reported sales vs the modeled quarter.
4. `disruption` — FDA action / plant issue / generic-or-biosimilar entry, **signed by winner/loser**.

## Shared providers (owned by Chapter 0 — referenced, not re-documented)

- **openFDA base** (Ch.0): rate limits, optional free API key (240 req/min, 120k/day
  with key vs 40/min, 1k/day without), `&api_key=` param, daily/weekly bulk JSON
  downloads, the `.openfda` enrichment block that maps `product_ndc`/`spl` →
  `brand_name`/`generic_name`/`manufacturer_name`. Three openFDA *endpoints* in this
  chapter (`drug/shortages`, `drug/drugsfda`, `drug/enforcement`) are documented in
  full below because the **fields and the edge thesis** are sector-specific; their
  shared mechanics defer to Ch.0.
- **Census international trade (HS)** (Ch.0): the maker→ticker import-cost signal uses
  **HS 2941** (antibiotics), **HS 2937** (hormones), **HS 2936** (vitamins/provitamins),
  **HS 2933/2934** (heterocyclic N/S compounds = bulk small-molecule APIs). Ch.0 owns
  the Census Trade API endpoint, key registration, and monthly cadence; this chapter
  only specifies *which HS lines and which exporters* (India, China) matter and the
  per-ticker sign.
- **CDC epidemic surveillance** (Ch.0 / Ch.4 overlap): ILINet / NREVSS / RSV-NET /
  wastewater feed *demand* for anti-infectives, antivirals, and vaccines (e.g. a flu
  surge → Tamiflu/oseltamivir demand → GILD/branded antiviral makers; RSV → vaccine
  makers). Noted here as a cross-chapter demand overlay; mechanics owned by Ch.0/Ch.4.

---

## Registry (sorted P0 → P2)

Composite = `2*lead + 2*uniqueness + cleanliness + build_cost` (max 30).
Tiers: **P0 ≥ 22**, **P1 14–21**, **P2 < 14**.

| # | id | source | composite | tier |
|---|----|--------|-----------|------|
| 1 | `fda_drug_shortages` | FDA / openFDA Drug Shortages | 26 | **P0** |
| 2 | `fda_orange_book` | FDA Orange Book (patent-cliff calendar) | 24 | **P0** |
| 3 | `fda_drugsfda_approvals` | openFDA Drugs@FDA (NDA/ANDA approvals) | 22 | **P0** |
| 4 | `fda_drug_enforcement` | openFDA Drug Enforcement (recalls) | 22 | **P0** |
| 5 | `fda_datadashboard_compliance` | FDA Data Dashboard (warning letters / 483 / import refusals) | 20 | P1 |
| 6 | `census_api_imports` | Census HS 2941/2933/2934 API imports (→Ch.0) | 17 | P1 |
| 7 | `clinicaltrials_gov` | ClinicalTrials.gov v2 (pipeline events) | 16 | P1 |
| 8 | `cms_partd_spending` | CMS Medicare Part D Spending by Drug | 12 | P2 |

---

### 1. `fda_drug_shortages` — FDA / openFDA Drug Shortages  **[P0, 26]**

- **id:** `fda_drug_shortages`
- **name:** FDA Drug Shortages (openFDA endpoint)
- **provider:** FDA / openFDA (shares Ch.0 openFDA base; endpoint documented here)
- **endpoint:** `https://api.fda.gov/drug/shortages.json` — e.g.
  `?search=status:"Current"&limit=100`; also the human DB at
  `https://www.accessdata.fda.gov/scripts/drugshortages/` and bulk JSON download.
- **access:** FREE, no key required (optional Ch.0 openFDA key lifts rate limit to
  240/min). JSON REST, `search`/`count`/`limit`/`skip` syntax.
- **cadence:** Endpoint **updates daily**. Manufacturers report shortage status to
  FDA (mandatory under FDASIA §506C). Watch `change_date` / `update_date` /
  `initial_posting_date` for new listings and `status` transitions to `Resolved`.
- **history:** 2012 → present.
- **measures:** Per-presentation shortage records: `generic_name`,
  `proprietary_name`, `company_name`, `status` (Current / Resolved / Discontinued),
  `shortage_reason`, `dosage_form`, `strength`, `presentation`, `package_ndc`,
  `therapeutic_category`, `availability`, `initial_posting_date`, `change_date`,
  `resolved_note`, plus `.openfda` block (→ `manufacturer_name`, `brand_name`,
  `application_number`).
- **mechanisms:** `shortage_pricing` (primary), `disruption` (secondary — a shortage
  reason of "manufacturing/quality" flags the failing plant).
- **sectors:** Generic injectables & sterile makers (primary), branded makers whose
  own product is short (secondary).
- **lead_thesis:** A shortage of molecule X means fewer suppliers can sell it.
  Remaining suppliers gain **pricing power and volume share** weeks-to-quarters
  before that flows into reported revenue. The shortage *listing* itself often
  predates the sell-side recognizing the pricing tailwind. Conversely, the firm
  whose plant failure caused the shortage faces lost sales + remediation cost.
- **lead_time:** Weeks to 1–2 quarters (pricing/share gains realize over the
  shortage window, which averages months; resolution is also a tradeable signal).
- **tickers:** TEVA, VTRS, AMRX, HIK-peers, PFE (Hospira injectables), AMGN — **+**
  for remaining makers of the short molecule; **−** for the maker named as the
  shortage cause when `shortage_reason` ≈ manufacturing/quality and `company_name`
  matches the ticker. CTLT (CDMO) ± as a contract filler of short products.
- **signal_sketch:** For each `status="Current"` record, resolve `.openfda`
  `manufacturer_name`/`application_number` → ticker (EDGAR resolver, Ch.0). Count
  *active* shortages per ticker weighted by `therapeutic_category` value (Part-D
  spend as weight, source #8). Signed series:
  `s_t = tanh( Σ active_shortages_where_ticker_is_remaining_supplier
              − active_shortages_where_ticker_is_named_cause )`, clipped to [-1,1].
  New-listing and resolution events emit a discrete signed pulse (+0.5 new
  shortage where ticker remains a supplier; −0.5 if ticker is the cause).
- **pipeline_fit:** Dual. (a) Discrete signed listing/resolution events →
  existing `security_sentiment(ticker, date, source='fda_shortage', signed_value,
  detail=json{generic_name,reason,role})`. (b) Continuous active-shortage roster →
  **NEW fact table** `drug_shortages(generic_name, package_ndc, ticker, status,
  shortage_reason, therapeutic_category, initial_posting_date, change_date,
  resolved_date, role ENUM('remaining_supplier','named_cause'))`.
- **scores:** lead **5**, uniqueness **5**, cleanliness **4**, build_cost **3**.
- **composite:** `2*5 + 2*5 + 4 + 3 = 26` → **P0**.
- **validation:** Event study of cumulative abnormal return (CAR) for the
  remaining-supplier ticker(s) in a [-5, +60] day window around each new shortage
  listing; expect positive drift if the pricing thesis holds. Separately,
  lead-lag correlation of *active shortage count per ticker* vs subsequent quarterly
  revenue surprise (beat vs consensus). IC of the signed series vs forward 60-day return.
- **caveats:** Molecule→ticker mapping is many-to-many (multiple ANDA holders per
  generic); needs the EDGAR resolver + an ANDA-holder map (cross-link source #3).
  `shortage_reason` is often vague ("demand increase", "other"), weakening the
  named-cause sign. Pricing-power magnitude depends on how many *other* makers
  remain — must count competitors, not just confirm a shortage exists.

---

### 2. `fda_orange_book` — FDA Orange Book patent / exclusivity calendar  **[P0, 24]**

- **id:** `fda_orange_book`
- **name:** Approved Drug Products with Therapeutic Equivalence Evaluations (Orange Book)
- **provider:** FDA (CDER) — standalone bulk file (not openFDA)
- **endpoint:** Data files page
  `https://www.fda.gov/drugs/drug-approvals-and-databases/orange-book-data-files`
  → `EOBZIP.zip` containing `products.txt`, `patent.txt`, `exclusivity.txt` (pipe
  `~`-delimited). Download instructions:
  `https://www.accessdata.fda.gov/drugsatfda_docs/ob/OrangeBookDataFileDownloadInstructions.pdf`.
- **access:** FREE, no key, direct ZIP download.
- **cadence:** Data file refreshed **monthly** (concurrent with the monthly
  cumulative supplement). Patent/exclusivity *expiry dates* are forward-dated, so the
  signal is a calendar known months-to-years ahead.
- **history:** Current snapshot; NBER mirror covers 1985–2016 for backtesting the
  patent-cliff → entry → price-erosion relationship.
- **measures:** `patent.txt`: `Appl_No`, `Patent_No`, `Patent_Expire_Date`,
  `Drug_Substance_Flag`, `Drug_Product_Flag`. `exclusivity.txt`: `Appl_No`,
  `Exclusivity_Code`, `Exclusivity_Date`. `products.txt`: `Ingredient`,
  `Trade_Name`, `Applicant`, `Appl_Type` (N=NDA branded / A=ANDA generic),
  `Approval_Date`, `RLD`/`RS` (reference-listed-drug flags).
- **mechanisms:** `disruption` (generic/biosimilar entry, signed branded-− / first-filer-+).
- **sectors:** Branded innovators (loser) and the generic challengers (winner).
- **lead_thesis:** The *last* patent/exclusivity expiry for a blockbuster's
  reference NDA is the date generic ANDAs can launch at risk → price erosion of
  60–90% within a year. This date is **published years in advance** in
  `patent.txt`/`exclusivity.txt`. Building a per-ticker **patent-cliff calendar**
  (revenue-at-risk × time-to-expiry) front-runs the consensus model's eventual
  haircut and flags the generic maker poised to capture the new market.
- **lead_time:** Months to years (calendar event); the tradeable window is the
  6–18 months as the market re-rates the at-risk franchise.
- **tickers:** **−** branded incumbent whose RLD loses exclusivity (PFE, MRK, BMY
  [Eliquis 2026–28], ABBV [Humira already; Rinvoq later], MRK [Keytruda biosimilar
  ref-product exclusivity Sep 2026, LOE ~2028], AMGN, GILD, JAZZ). **+** the ANDA
  applicant / first-filer with 180-day exclusivity (TEVA, VTRS, AMRX). LLY/ZTS
  relatively insulated near-term (note: not a near-cliff name).
- **signal_sketch:** Join `products.txt` (NDA, Applicant→ticker) ⟕ `patent.txt` +
  `exclusivity.txt` on `Appl_No`. For each branded ticker compute
  `cliff_t = Σ_drugs revenue_share_d * decay(days_to_last_expiry_d)` where
  `decay = exp(-days/365)` so imminence dominates. Signed branded series
  `s_branded = -tanh(cliff_t / scale)`. For the matched first-filer ANDA holder,
  emit a **+** pulse sized by the branded drug's Part-D spend (source #8) at the
  expiry date. (Revenue share requires an external revenue source or RH
  fundamentals as a rough size proxy.)
- **pipeline_fit:** **NEW fact table** `patent_cliffs(appl_no, ingredient,
  trade_name, branded_ticker, applicant, last_patent_expire, last_exclusivity_expire,
  effective_cliff_date, generic_first_filer_ticker NULLABLE)`. Discrete expiry-date
  pulses → `security_sentiment(source='orange_book')` as the date approaches.
- **scores:** lead **5**, uniqueness **4**, cleanliness **4**, build_cost **3**.
- **composite:** `2*5 + 2*4 + 4 + 3 = 24` → **P0**.
- **validation:** Event study of branded-ticker CAR over [-250, +250] days around
  the effective cliff date (expect negative drift pre/at expiry); symmetric study of
  first-filer ANDA holder CAR around its 180-day-exclusivity launch. Backtest the
  cliff calendar on the NBER 1985–2016 mirror vs realized revenue erosion.
- **caveats:** "Patent dance" / settlements routinely delay actual entry past the
  listed expiry (authorized-generic deals, at-risk launches); listed dates are an
  *upper-bound* trigger, not a certainty — the file does not encode litigation
  outcomes. Biologics (Keytruda, Stelara, Humira) follow BPCIA 12-yr reference
  exclusivity, **not** the Orange Book (which is small-molecule) — biosimilar timing
  needs the separate Purple Book (note: a gap; Purple Book is a downloadable Excel,
  candidate follow-on). Applicant→ticker mapping needs the EDGAR resolver + M&A
  history (Hospira→PFE, etc.).

---

### 3. `fda_drugsfda_approvals` — openFDA Drugs@FDA (NDA/ANDA approvals)  **[P0, 22]**

- **id:** `fda_drugsfda_approvals`
- **name:** Drugs@FDA (approval events via openFDA)
- **provider:** FDA / openFDA (shares Ch.0 openFDA base; endpoint documented here)
- **endpoint:** `https://api.fda.gov/drug/drugsfda.json` — e.g.
  `?search=submissions.submission_status_date:[20260101+TO+20261231]+AND+submissions.submission_status:"AP"&limit=100`.
- **access:** FREE, no key (optional Ch.0 openFDA key for rate limit).
- **cadence:** Endpoint updates roughly weekly/monthly; FDA posts approvals on a
  rolling basis. Filter `submissions.submission_status="AP"` (approved) by
  `submission_status_date`.
- **history:** Drugs@FDA back to ~1939 for some records; reliably rich post-2000.
- **measures:** `application_number` (NDA/ANDA/BLA), `sponsor_name`,
  `submissions[].submission_type`/`submission_status`/`submission_status_date`,
  `products[].brand_name`/`active_ingredients`/`dosage_form`/`marketing_status`,
  `openfda.manufacturer_name`/`generic_name`/`product_ndc`.
- **mechanisms:** `disruption` (ANDA approval = generic entry signed branded-−/
  generic-+; novel NDA approval = new revenue, signed sponsor-+).
- **sectors:** Generic makers (ANDA approvals) and branded innovators (own NDA
  approvals +, competitor ANDA approval against their drug −).
- **lead_thesis:** An **ANDA approval** is the regulatory green light for a generic
  to launch — it precedes the *commercial launch* and the price erosion by weeks.
  Catching the approval before launch front-runs the branded incumbent's revenue
  hit and the generic maker's new revenue. A **first-in-class NDA approval** is a
  positive sponsor revenue event the day it posts (often after a known PDUFA date —
  itself a forward calendar, cross-link ClinicalTrials/PDUFA).
- **lead_time:** Days to weeks (approval → launch lag); the NDA approval is more
  point-in-time (≈ same-day re-rate, so lower lead than shortages/Orange Book).
- **tickers:** ANDA approval: **−** the branded RLD holder (match `active_ingredients`
  → branded ticker), **+** the ANDA `sponsor_name` ticker (TEVA, VTRS, AMRX). NDA
  approval: **+** sponsor ticker (LLY, MRK, PFE, ABBV, BMY, AMGN, GILD, JAZZ, ZTS).
- **signal_sketch:** Poll daily for `submission_status="AP"` since last run. Map
  `sponsor_name`/`openfda.manufacturer_name` → ticker. For ANDA (`application_number`
  starts "ANDA"): emit **+0.4** to sponsor ticker and **−0.3** to the matched RLD
  branded ticker (matched via `active_ingredients` ↔ Orange Book RLD, source #2),
  scaled by branded drug Part-D spend (source #8). For original NDA/BLA: **+0.5** to
  sponsor ticker, decayed if it was a widely-expected PDUFA date. Series via tanh of
  rolling 90-day net pulses per ticker.
- **pipeline_fit:** Discrete signed approval events →
  `security_sentiment(source='drugsfda_approval', signed_value,
  detail=json{appl_no, type, ingredient, role})`. Optional **NEW fact table**
  `drug_approvals(appl_no, type, sponsor_ticker, ingredient, approval_date,
  rld_branded_ticker NULLABLE)` to power the ANDA-vs-RLD join.
- **scores:** lead **3**, uniqueness **4**, cleanliness **4**, build_cost **4**.
- **composite:** `2*3 + 2*4 + 4 + 4 = 22` → **P0**.
- **validation:** Event study CAR for both legs (branded − / generic +) in
  [-5, +30] days around ANDA approval; separate NDA-approval CAR for sponsor to
  measure how much is pre-priced by the PDUFA date. IC of net approval pulse vs
  forward 30-day return.
- **caveats:** Approval ≠ launch (the generic may not launch immediately due to
  settlements; cross-link Orange Book). The single most useful join — ANDA
  `active_ingredients` → branded RLD ticker — depends on Orange Book RLD flags
  being current. NDA approvals are often well-telegraphed (PDUFA dates public), so
  the same-day surprise is small; the lead score reflects this.

---

### 4. `fda_drug_enforcement` — openFDA Drug Enforcement (recalls)  **[P0, 22]**

- **id:** `fda_drug_enforcement`
- **name:** Drug Enforcement Reports / Recalls (openFDA)
- **provider:** FDA / openFDA (shares Ch.0 openFDA base; endpoint documented here)
- **endpoint:** `https://api.fda.gov/drug/enforcement.json` — e.g.
  `?search=classification:"Class+I"+AND+report_date:[20260101+TO+20261231]&limit=100`.
- **access:** FREE, no key (optional Ch.0 openFDA key for rate limit).
- **cadence:** Endpoint **updates weekly**; FDA Enforcement Report is published
  every Wednesday.
- **history:** 2004 → present.
- **measures:** `classification` (Class I/II/III by hazard), `recalling_firm`,
  `reason_for_recall`, `product_description`, `product_quantity`, `status`
  (Ongoing/Completed/Terminated), `voluntary_mandated`, `recall_initiation_date`,
  `report_date`, `distribution_pattern`, `code_info`, `openfda` block.
- **mechanisms:** `disruption` (plant/quality failure, signed maker-−),
  secondarily `shortage_pricing` (a large Class I recall can *cause* a shortage →
  + for competitors of the recalled molecule).
- **sectors:** Any maker; especially generic injectables/sterile and CDMOs whose
  quality lapses trigger recalls.
- **lead_thesis:** A **Class I recall** (reasonable probability of serious harm)
  signals a quality/manufacturing failure that means lost sales, remediation cost,
  and potential follow-on warning letters/consent decrees — a **bearish** maker
  event that often *precedes* the stock's reaction by days (Enforcement Report is
  low-salience) and precedes the quarter's revenue/cost hit. The mirror trade:
  competitors of the recalled molecule gain share.
- **lead_time:** Days to a quarter (immediate event; cost/share effects compound).
- **tickers:** **−** `recalling_firm` → ticker (TEVA, VTRS, AMRX, PFE, CTLT, BMY,
  any maker). **+** competitors making the same `product_description`/molecule if
  the recall is large enough to threaten supply (cross-link shortages, source #1).
- **signal_sketch:** Poll weekly. Map `recalling_firm`/`openfda.manufacturer_name`
  → ticker. Weight by classification (Class I = 1.0, II = 0.4, III = 0.1) ×
  log(`product_quantity`). Signed maker pulse `−w`, decayed over 60 days. If a
  Class I recall maps to a molecule on the shortage list, emit small **+** pulses to
  competitor tickers. Series = tanh of rolling net per ticker.
- **pipeline_fit:** Discrete signed events →
  `security_sentiment(source='fda_recall', signed_value,
  detail=json{classification, reason, ndc, role})`. Reuses the shortages
  fact-table join for the competitor-uplift leg.
- **scores:** lead **3**, uniqueness **4**, cleanliness **4**, build_cost **4**.
- **composite:** `2*3 + 2*4 + 4 + 4 = 22` → **P0**.
- **validation:** Event study of `recalling_firm` CAR in [-2, +20] days around
  Class I report_date (expect negative). Test whether recall severity (class ×
  quantity) predicts magnitude. Check competitor-uplift leg conditional on a
  matched shortage listing.
- **caveats:** Most recalls are Class II/III with negligible price impact — the
  signal is concentrated in Class I + large quantity; over-counting minor recalls
  adds noise (the classification weighting is essential). `recalling_firm` is often
  a distributor/repackager, not the marketing-authorization holder — the
  `.openfda.manufacturer_name`/`application_number` is the truer ticker link.
  Recalls are *reactive* (a step behind warning letters/483s, source #5, which flag
  the plant earlier).

---

### 5. `fda_datadashboard_compliance` — FDA Data Dashboard (warning letters / Form 483 / import refusals)  **[P1, 20]**

- **id:** `fda_datadashboard_compliance`
- **name:** FDA Data Dashboard — Compliance Actions, Inspection Citations, Import Refusals
- **provider:** FDA Office of Inspections & Investigations (OII) — separate from openFDA
- **endpoint:** Base `https://api-datadashboard.fda.gov/v1/` with POST endpoints
  `/compliance_actions` (warning letters, seizures, injunctions),
  `/inspections_citations` (Form 483 citations), `/import_refusals`. Docs:
  `https://datadashboard.fda.gov/oii/api/index.htm`. (POST + JSON body;
  `Authorization-User` + `Authorization-Key` headers required.)
- **access:** FREE but **requires a free Authorization-Key** — request via the OII
  Unified Logon (email/password account at datadashboard.fda.gov → key emailed).
- **cadence:** Compliance Actions **updated weekly** (final actions only);
  inspections/citations updated periodically. Import refusals by fiscal year.
- **history:** Inspections back ~2009; warning letters multi-year; import refusals
  by FY.
- **measures:** Compliance: `ActionType` (Warning Letter / Seizure / Injunction),
  `LegalName` (firm), `FEINumber`, `ActionTakenDate`, `State`/`CountryName`,
  `ProductType`. Citations: `CFRNumber`, `ShortDescription`, `FEINumber`,
  `InspectionEndDate`. Import refusals: `FirmLegalName`, `ProductCode`,
  `RefusalCharges`, `CountryName`, `RefusalDate`.
- **mechanisms:** `disruption` (regulatory action against a maker's plant, signed
  maker-−; foreign-API-plant import alert = supply risk for the buyer of that API).
- **sectors:** Generic & CDMO makers with foreign (India/China) API and
  finished-dose plants; branded with affected sites.
- **lead_thesis:** A **warning letter / Form 483 / import alert on a specific plant**
  is the *earliest* public signal of a manufacturing problem — it **precedes**
  recalls (source #4), consent decrees, and the eventual revenue/cost hit by months.
  An **import alert (detention without physical examination)** on a foreign API or
  finished-dose plant can choke a maker's supply chain. Mapping the FEI plant to its
  owner ticker front-runs both the disruption and any consequent shortage.
- **lead_time:** Months (warning letter → remediation/recall/revenue impact).
- **tickers:** **−** firm tied to the cited FEI/plant (TEVA, VTRS, AMRX, CTLT, PFE,
  foreign-subsidiary plants). **+** competitors if the action threatens a molecule's
  supply (cross-link shortages).
- **signal_sketch:** Weekly pull of new warning letters + import refusals. Map
  `FEINumber`/`LegalName` → ticker (needs an FEI→owner crosswalk; FEI is the firm
  establishment id). Weight Warning Letter > 483 citation; for import refusals,
  weight by the firm's reliance on that plant. Signed maker pulse `−w` decayed over
  120 days; series via tanh of rolling net.
- **pipeline_fit:** Discrete signed events →
  `security_sentiment(source='fda_compliance', signed_value,
  detail=json{action_type, fei, country, charge})`. Optional **NEW fact table**
  `fda_plant_actions(fei, owner_ticker, action_type, action_date, country, detail)`
  to track per-plant action history and the foreign-API exposure map.
- **scores:** lead **4**, uniqueness **4**, cleanliness **2**, build_cost **2**.
- **composite:** `2*4 + 2*4 + 2 + 2 = 20` → **P1** (just below P0; the FEI→ticker
  crosswalk drags cleanliness/build_cost).
- **validation:** Event study of firm CAR in [-5, +120] days around warning-letter
  ActionTakenDate (expect negative drift, esp. for repeat offenders / data-integrity
  citations). Test whether a warning letter predicts a subsequent recall or shortage
  for that firm (precedence check vs sources #4/#1).
- **caveats:** **FEI→ticker mapping is the hard part** — establishments are keyed by
  FEI number, not corporate parent; foreign plants list local legal names. Requires a
  manually-curated/maintained plant-ownership crosswalk for the universe (the chief
  build cost). POST-only API with a registered key (mild friction). Many warning
  letters hit private/foreign firms with no US-listed ticker (filtered out, but they
  still inform competitor-uplift). Upgrade ceiling: paid services (483signal,
  Redica) pre-normalize FEI→parent and add Form 483 full text — one line, not pursued.

---

### 6. `census_api_imports` — Census HS 2941/2933/2934 API import cost  **[P1, 17]**  *(→ Ch.0 provider)*

- **id:** `census_api_imports`
- **name:** US Census International Trade — bulk pharmaceutical/API imports (HS chapter 29)
- **provider:** **US Census Bureau (owned by Ch.0)** — this chapter specifies the
  HS lines + sign only.
- **endpoint:** Ch.0 Census Trade API (e.g. `https://api.census.gov/data/timeseries/intltrade/imports/hs`)
  filtered to **HS 2941** (antibiotics), **HS 2937** (hormones), **HS 2936**
  (provitamins/vitamins), **HS 2933 / 2934** (heterocyclic N/S = bulk small-molecule
  APIs), by partner country (India `CTY_CODE` for India, China). See Ch.0 for the
  full endpoint, free key registration, and parameter mechanics.
- **access:** FREE (free Census API key — see Ch.0).
- **cadence:** Monthly, ~6-week lag (see Ch.0).
- **history:** HS-level monthly imports back to ~2013 (see Ch.0).
- **measures:** `GEN_VAL_MO` (customs value) and `GEN_QY1_MO` (quantity) by HS line ×
  partner country → an implied **unit API price** (value/quantity).
- **mechanisms:** `cost_margin` (rising API import unit-cost → margin compression →
  bearish the US generic maker that buys that API).
- **sectors:** US generic makers dependent on imported Indian/Chinese API.
- **lead_thesis:** ~80% of US generic API is imported (India/China). A sustained rise
  in the **unit import price** of a bulk API class precedes generic makers' COGS
  inflation and gross-margin compression by 1–2 quarters (inventory + contract lag).
- **lead_time:** 1–2 quarters.
- **tickers:** **−** TEVA, VTRS, AMRX (generic makers buying imported API), partial −
  CTLT. Weak/no sign for branded innovators (proprietary or domestic synthesis).
- **signal_sketch:** Build a monthly **API price index** = unit value of HS 2933+2934
  (+ 2941 for antibiotic makers), YoY % change, 3-month smoothed. Signed maker series
  `s = -tanh(yoy_unit_price_change / scale)` applied to the generic basket. (Maker-
  specific weighting is coarse — HS classes don't map to a single firm's API basket;
  apply uniformly to the generic basket, optionally tilt by each firm's known
  reliance on imported API.)
- **pipeline_fit:** Continuous series → **NEW fact table**
  `api_import_cost(hs_code, partner_country, month, unit_value, yoy_change)`; signed
  maker overlay → `security_sentiment(source='api_import_cost')` monthly, or carried
  as a continuous feature. (Reuses Ch.0's Census ingestion; this is a sector view of it.)
- **scores:** lead **4**, uniqueness **3**, cleanliness **2**, build_cost **2**.
- **composite:** `2*4 + 2*3 + 2 + 2 = 17` → **P1**.
- **validation:** Lead-lag correlation of the API price index vs generic makers'
  reported gross margin (lag the index 1–2 quarters); IC of the signed overlay vs
  forward generic-basket return. Compare HS-class price moves to firm-cited COGS
  commentary in transcripts.
- **caveats:** HS chapter-29 classes are **far coarser than a firm's actual API
  basket** — attribution to a specific ticker is weak (the central limitation; this
  is a sector-tilt overlay, not a clean per-name signal). Customs value includes
  freight/mix shifts that muddy "price". Strongly overlaps Ch.0's commodity work —
  defer ingestion mechanics there; this entry exists to assert the *sign and the
  exact HS lines* for the pharma universe.

---

### 7. `clinicaltrials_gov` — ClinicalTrials.gov v2 (pipeline events)  **[P1, 16]**

- **id:** `clinicaltrials_gov`
- **name:** ClinicalTrials.gov REST API v2 (clinical-trial registry)
- **provider:** NIH / NLM
- **endpoint:** `https://clinicaltrials.gov/api/v2/studies` — e.g.
  `?query.spons=Eli+Lilly&filter.overallStatus=COMPLETED&fields=protocolSection&pageSize=100&format=json`.
  Docs: `https://clinicaltrials.gov/data-api/api`.
- **access:** FREE, **no key, no signup**, REST/JSON; ~50 req/min, token pagination.
- **cadence:** Continuous (sponsors update records); poll for `lastUpdatePostDate`
  changes and `overallStatus`/`whyStopped` transitions.
- **history:** Registry back to 2000; reliably complete post-2008 (FDAAA mandate).
- **measures:** Per NCT study: `sponsor`, `phase`, `overallStatus`
  (RECRUITING/ACTIVE/COMPLETED/TERMINATED/SUSPENDED/WITHDRAWN), `whyStopped`,
  `conditions`, `interventions`, `primaryCompletionDate`, `studyFirstPostDate`,
  `lastUpdatePostDate`, `resultsFirstPostDate`.
- **mechanisms:** `disruption` (pipeline success/failure event, signed sponsor-±).
- **sectors:** Branded innovators with pipeline-driven valuations (LLY, MRK, ABBV,
  BMY, AMGN, GILD, JAZZ; PFE).
- **lead_thesis:** A **Phase 3 trial status change** — primary-completion-date passing,
  status → COMPLETED (read-out imminent) or → TERMINATED/SUSPENDED with a
  `whyStopped` reason (efficacy/safety failure) — is a pipeline signal that can
  **precede** the company's press release / readout by days, and the date is a
  *forward calendar*. A late-stage failure is materially bearish; success bullish.
- **lead_time:** Days to weeks (status posts can lead the PR); primary-completion-
  date is a months-ahead calendar.
- **tickers:** **+/−** sponsor ticker (map `sponsor` → ticker), signed by status:
  TERMINATED/SUSPENDED for safety/efficacy = **−**; COMPLETED Phase 3 / positive
  read-out = **+**. Scale by phase (Phase 3 > 2 > 1) and condition importance.
- **signal_sketch:** Poll sponsors in the universe; detect `overallStatus` and
  `whyStopped` transitions on Phase 2/3 interventional studies since last run. Pulse
  `±w` where `w = phase_weight * (1.0 if safety/efficacy stop else 0.4)`. Decay over
  10 days (event is sharp). Series via tanh of rolling per-ticker.
- **pipeline_fit:** Discrete signed events →
  `security_sentiment(source='clinicaltrials', signed_value,
  detail=json{nct_id, phase, status, why_stopped})`. Optional **NEW fact table**
  `trial_events(nct_id, sponsor_ticker, phase, status, why_stopped, event_date)`.
- **scores:** lead **3**, uniqueness **3**, cleanliness **3**, build_cost **3**.
- **composite:** `2*3 + 2*3 + 3 + 3 = 16` → **P1**.
- **validation:** Event study of sponsor CAR in [-3, +10] days around Phase 3
  TERMINATED/COMPLETED transitions; test whether the registry status change leads the
  press-release date. IC of signed pulse vs forward 10-day return. Beware that big
  readouts are heavily anticipated (low surprise).
- **caveats:** Status updates can **lag** the company's own disclosure (sponsors
  sometimes update the registry *after* the PR) — precedence is study-by-study, not
  guaranteed; the lead is real mainly for less-watched mid-cap programs. `whyStopped`
  is free text (parse for "futility"/"safety"/"business" — a business stop is not a
  scientific failure). Big-name binary readouts are already priced; edge skews to
  under-covered programs. Sponsor field is the legal entity (subsidiary names,
  partnerships) → fuzzy ticker mapping.

---

### 8. `cms_partd_spending` — CMS Medicare Part D Spending by Drug  **[P2, 12]**

- **id:** `cms_partd_spending`
- **name:** Medicare Part D Spending by Drug (annual + quarterly)
- **provider:** CMS (Centers for Medicare & Medicaid Services)
- **endpoint:** Annual dataset
  `https://data.cms.gov/summary-statistics-on-use-and-payments/medicare-medicaid-spending-by-drug/medicare-part-d-spending-by-drug`
  (+ a quarterly preliminary dataset); CSV download + the data.cms.gov Socrata-style
  data API.
- **access:** FREE, no key, CSV/API.
- **cadence:** **Annual** (the analytic dataset; ~1-year claims lag), with a
  **quarterly** preliminary release that runs ahead of the annual.
- **history:** 2014 → present (annual series).
- **measures:** Per brand×generic×manufacturer: `Tot_Spndng`, `Tot_Dsg_Unts`,
  `Tot_Clms`, `Tot_Benes`, `Avg_Spnd_Per_Dsg_Unt`, year-over-year change, and the
  manufacturer name(s).
- **mechanisms:** `volume_demand` (Medicare utilization as a demand/exposure proxy),
  secondarily `cost_margin` (per-unit spend trend = pricing).
- **sectors:** All makers, weighted to drugs with large Medicare exposure (oncology,
  diabetes, immunology, anticoagulants).
- **lead_thesis:** Part D claim *volume and dosage-unit* trends are a demand proxy
  that can corroborate or contradict the sell-side's modeled quarter for a maker's
  key drug — and the manufacturer mapping makes it a clean exposure weight for the
  *other* signals (shortage/recall/cliff weighting).
- **lead_time:** **Weak / lagging** — the annual cadence and ~1-year claims lag make
  this a *coincident-to-lagging* fundamental, not a leading signal. Primary value is
  as a **weighting/exposure layer**, not a standalone trigger.
- **tickers:** All universe; maps `Mftr_Name` → ticker. Sign is ambiguous as a
  trigger (rising spend can be price or volume); used mainly to **size** other
  signals by each ticker's Medicare revenue exposure to the affected molecule.
- **signal_sketch:** Build a per-ticker **exposure map**: `exposure[ticker][molecule]
  = Tot_Spndng / Σ`. Use as the weight in sources #1–#4 (shortage/cliff/approval/
  recall magnitude ∝ the drug's Part-D spend). As a weak standalone: YoY
  `Tot_Dsg_Unts` growth surprise vs trend → small signed nudge. No strong per-name
  series on its own.
- **pipeline_fit:** **NEW fact table** `partd_spending(year, brand_name,
  generic_name, manufacturer, ticker, tot_spending, tot_dosage_units,
  avg_spend_per_unit, yoy_change)` — primarily a **dimension/weighting** table
  feeding the other sources, not a `security_sentiment` event stream.
- **scores:** lead **1**, uniqueness **2**, cleanliness **4**, build_cost **3**.
- **composite:** `2*1 + 2*2 + 4 + 3 = 12` → **P2**.
- **validation:** Lead-lag correlation of Part-D dosage-unit YoY growth vs the
  maker's reported quarterly revenue surprise (expect coincident-to-lagging, near-zero
  lead). The real test is *incremental*: does Part-D-spend weighting improve the IC of
  the shortage/cliff signals vs equal-weighting?
- **caveats:** Medicare-only (no commercial/Medicaid/cash) → partial demand picture,
  skewed to older-patient drug classes. Annual cadence + ~1yr claims lag kills the
  lead — this is explicitly an **exposure-weighting layer**, included for that role,
  not as a trigger. Rising `Tot_Spndng` conflates price and volume (decompose via
  `Tot_Dsg_Unts`). Manufacturer field can list multiple/overall.

---

## Cross-reference tables

### Sector × Source (which sources signal each sub-sector)

| Source \ Sector | Branded innovator | Generic maker | CDMO (CTLT) | Animal health (ZTS) |
|---|---|---|---|---|
| `fda_drug_shortages` | own-drug short (−) | shortage pricing power (+) / named cause (−) | contract fill (±) | minor |
| `fda_orange_book` | LOE cliff (−) | first-filer entry (+) | — | minor |
| `fda_drugsfda_approvals` | own NDA (+) / rival ANDA (−) | ANDA win (+) | — | NDA/approval (+) |
| `fda_drug_enforcement` | recall (−) | recall (−) / rival recall (+) | recall (−) | recall (−) |
| `fda_datadashboard_compliance` | plant action (−) | plant/import-alert (−) | plant action (−) | plant action (−) |
| `census_api_imports` | weak | API cost (−) | partial (−) | weak |
| `clinicaltrials_gov` | pipeline ± | minor | — | pipeline ± |
| `cms_partd_spending` | exposure weight | exposure weight | — | (Medicare n/a) |

### Mechanism × Source

| Mechanism | Sources |
|---|---|
| `cost_margin` (input cost → bearish maker) | `census_api_imports`, (`cms_partd_spending` price leg) |
| `shortage_pricing` (shortage → pricing power) | `fda_drug_shortages` (primary), `fda_drug_enforcement` (recall→shortage→competitor +) |
| `volume_demand` (utilization leads sales) | `cms_partd_spending`, (CDC overlay → Ch.0/Ch.4) |
| `disruption` (FDA action / entry, signed) | `fda_orange_book`, `fda_drugsfda_approvals`, `fda_drug_enforcement`, `fda_datadashboard_compliance`, `clinicaltrials_gov` |

## Cross-chapter dependencies

- **Ch.0 openFDA base** — rate limits, optional free key, `.openfda` enrichment used
  by sources #1, #3, #4.
- **Ch.0 Census trade (HS)** — source #6 is a sector view of Ch.0's Census ingestion
  (HS 2941/2937/2936/2933/2934, India/China).
- **Ch.0 / Ch.4 CDC surveillance** — demand overlay for anti-infectives/antivirals/
  vaccines (flu/RSV/COVID → branded antiviral & vaccine makers); mechanics owned there.
- **EDGAR name→ticker resolver** (`src/data/resolve.py`, existing) — every source needs
  manufacturer/sponsor/firm name → ticker; the FEI→owner (source #5) and Applicant→
  ticker-with-M&A (source #2) crosswalks are net-new curation work.

## Build-order recommendation

P0 first, in order of cleanliness: `fda_drug_shortages` and `fda_drugsfda_approvals`
(clean openFDA JSON, no key) → `fda_drug_enforcement` (same) → `fda_orange_book`
(monthly ZIP, needs Applicant→ticker + revenue-share). Then P1 `clinicaltrials_gov`
(no key) and `census_api_imports` (rides Ch.0). Defer `fda_datadashboard_compliance`
until the FEI→ticker plant crosswalk is worth building, and `cms_partd_spending` as
the exposure-weighting layer once ≥2 P0 signals exist to weight.
