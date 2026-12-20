# Chapter 4 — Hospital Consumable Supplies

Free/public data sources whose **supply-chain condition changes LEAD price moves**
for US-listed makers and distributors of hospital consumables (gloves, syringes,
IV sets, gowns/drapes, sponges, instruments, blood-lines, dialysis sets,
diagnostics consumables) and the wholesalers who move them.

This chapter is part of the supply-chain catalog feeding the reference-dataset
subsystem (`src/dataset/`). It is **research/docs only** — no loader code. Shared
providers (FRED, BLS, Census trade, EIA, World Bank Pink Sheet commodities,
**openFDA base/auth**, port TEU) are owned by **Chapter 0**; this chapter cites
the specific endpoint each source needs and documents *fully* only the sector-
owned sources (FDA device-shortage list, openFDA *device* endpoints, CDC
surveillance, CMS utilization, FDA inspections).

---

## Universe (anchor tickers)

| Ticker | Company | Type | Consumable exposure |
|---|---|---|---|
| **BAX** | Baxter International | pure-play | IV solutions/sets, infusion, dialysis (renal), parenteral nutrition — heavy resin/PP & rubber-stopper input |
| **BDX** | Becton Dickinson | pure-play | syringes, needles, IV catheters, blood collection, specimen — the single biggest disposables franchise |
| **STE** | Steris | pure-play | sterilization consumables, surgical instruments, single-use & sterility-assurance products |
| **ICUI** | ICU Medical | pure-play | IV therapy / infusion consumables & solutions (absorbed Smiths Medical + Hospira infusion) |
| **TFX** | Teleflex | pure-play | single-use surgical/vascular access, anesthesia, urology, interventional consumables |
| **MMSI** | Merit Medical | pure-play | single-use interventional / cardiology / radiology devices |
| **OMI** | Owens & Minor | distributor (pure-play med-surg) | med-surg distribution + own brand (Halyard) gloves/gowns/face masks |
| **HSIC** | Henry Schein | distributor | dental + medical consumables distribution |
| **PDCO** | Patterson Cos. | distributor | dental + animal-health consumables distribution |
| **COR** | Cencora (AmerisourceBergen) | distributor (drug-weighted) | mostly pharma distribution; med-surg secondary — diversified |
| **CAH** | Cardinal Health | distributor + maker | Medical segment makes own gloves/gowns/surgical kits + distributes; **dual-exposed** |
| **MCK** | McKesson | distributor (drug-weighted) | mostly pharma; Medical-Surgical Solutions segment is the consumable read — diversified |

**Pure-play consumable MAKERS:** BAX, BDX, STE, ICUI, TFX, MMSI (and CAH-Medical
as a maker). **Distributors** (sell-through read, thinner margins, demand-volume
sensitive): OMI, HSIC, PDCO, CAH, COR, MCK. Treat COR/MCK as drug-weighted
diversified — a hospital-consumable signal moves them less than OMI/CAH/HSIC.

**Edge-mechanism legend** (tag per source):
1. **cost_margin** — rising input cost → bearish for the buyer/maker of that input.
2. **shortage_pricing** — scarcity → bullish for the supplier/substitute that fills it.
3. **volume_demand** — physical flow / disease surveillance leads sell-through vs the consensus-modeled quarter.
4. **disruption** — discrete dated shock, signed by winner/loser (recall, 483, import alert, plant outage).

---

## Source registry (sorted P0 → P2)

Composite = `2*lead + 2*uniqueness + cleanliness + build_cost` (max 30).
Tier: **P0 ≥ 22 · P1 14–21 · P2 < 14**.

### Summary table

| # | Source | Mechanism(s) | Tier | Composite | lead/uniq/clean/build |
|---|---|---|---|---|---|
| 1 | FDA Medical Device Shortages List (506J) | disruption, shortage_pricing | **P0** | 24 | 5/5/3/4 |
| 2 | openFDA device/enforcement (recalls) | disruption | **P0** | 23 | 4/4/4/5 |
| 3 | CDC NHSN Weekly Hospital Respiratory Data (admissions) | volume_demand | **P0** | 22 | 5/4/3/4 |
| 4 | CDC FluView / ILINet (Delphi Epidata) | volume_demand | **P1** | 21 | 5/3/4/4 |
| 5 | FDA Inspection Classification DB / Data Dashboard (483s, warning letters, import alerts) | disruption | **P1** | 21 | 4/5/2/3 |
| 6 | openFDA device/event (MAUDE adverse events) | disruption | **P1** | 18 | 3/4/2/4 |
| 7 | CDC RSV-NET / RESP-NET hospitalization rates | volume_demand | **P1** | 18 | 4/2/4/4 |
| 8 | Medical-supply imports (HS 9018/4015/6307/3926) — Census [Ch.0] | volume_demand, disruption | **P1** | 17 | 4/4/2/3 |
| 9 | Input-cost commodities (NR/NBR/PP-resin/pulp/steel) — FRED/WB/EIA [Ch.0] | cost_margin | **P1** | 16 | 3/3/4/3 |
| 10 | CMS Medicare Inpatient/Outpatient utilization (procedure volumes) | volume_demand | **P2** | 13 | 2/3/4/3 |
| 11 | openFDA device/registrationlisting (foreign-plant map) — *enrichment* | disruption (join key) | **P2** | 11 | 1/3/3/4 |
| 12 | openFDA device/classification (product-code → device map) — *enrichment* | disruption (join key) | **P2** | 9 | 1/2/3/4 |

---

## 1. FDA Medical Device Shortages List (Section 506J) — **P0**

- **id:** `fda_device_shortage_506j`
- **name:** FDA Medical Device Shortages List
- **provider:** US FDA, Center for Devices and Radiological Health (CDRH). *Sector-owned (documented fully here).*
- **endpoint:** `https://www.fda.gov/medical-devices/medical-device-supply-chain-and-shortages/medical-device-shortages-list` (HTML table; columns: device type, **product code**, shortage reason, date added, expected duration). Companion: *Discontinued devices* list on the same hub. **No JSON API** — scrape the HTML table (small, ~5–15 rows). Product codes resolve to device generic-name via openFDA `device/classification` (source #12).
- **access:** FREE, public, no key. Statutory (FD&C Act §506J requires FDA to publish & keep current).
- **cadence:** Updated **irregularly/as-needed** (additions, removals, duration changes). Real-world cadence ~monthly bursts; March 2026 and June 2026 updates observed. Poll daily; diff the table.
- **history:** Permanent statutory list created post-COVID (§506J added 2020). Page shows current state only; **build your own history by snapshotting the diff each poll** (the list is short, so a daily snapshot fact-table is cheap).
- **measures:** Which device categories are officially in shortage (by product code), the stated reason (demand increase, manufacturing/quality problem, raw-material/component shortage, discontinuance), date added, expected resolution window.
- **mechanisms:** **disruption** (a listing is a dated, FDA-validated shock), **shortage_pricing** (scarcity → pricing power / share gain for the un-affected maker or substitute).
- **sectors:** hospital consumables (syringes, blood-lines, oxygenators, biopsy needles, surgical sponges/patties, dialysis sets historically).
- **lead_thesis:** A §506J listing is the FDA's *official* confirmation that supply cannot meet demand — it both (a) signals a discrete revenue/recall risk for the named-category maker and (b) hands pricing power / volume to competitors making the substitute. The list is read by procurement weeks before it shows up in a quarter; equity desks under-track it because it is unstructured HTML. The reason field disambiguates winner/loser: a *quality/manufacturing* reason is firm-specific bearish; a *demand-increase* reason is sector-bullish for capacity holders.
- **lead_time:** Listing → next earnings: **2–10 weeks** typically; the durable share-shift can run a quarter or two.
- **tickers:** BDX, BAX, ICUI, TFX, MMSI, STE, CAH (makers of listed categories); substitute-maker peers get the bullish leg.
- **signal_sketch:** For each device category on the list, map product code → maker tickers (via a maintained product-code→ticker crosswalk, seeded from openFDA classification + 510(k) holder). On the **add** date emit signed events into the new `supply_shortage` fact table: `signed_value = -clip(severity,0,1)` for the maker named with a *quality/manufacturing/discontinuance* reason (firm-specific bad), and `+0.3..+0.6` for clean substitute peers (share gain). For a *demand-increase* reason with no single culprit, emit a mild `+0.2..+0.4` across capacity-holding makers (volume tailwind) and a small `-0.2` to distributors squeezed on allocation. On the **removal** date emit a decaying reversal (`+0.3` to the previously-named maker). Severity from reason category + expected-duration bucket.
- **pipeline_fit:** NEW fact table **`supply_shortage`** (continuous/dated list state) → `(snapshot_date, product_code, device_name, reason, date_added, expected_duration, status[active/removed], source)`; the **derived signed per-ticker events** then post to existing `security_sentiment (ticker, date, source='fda_shortage_506j', signed_value, detail)`.
- **scores:** lead **5**, uniqueness **5**, cleanliness **3**, build_cost **4**.
- **composite:** **24** → **P0**.
- **validation:** Event-study CAR(−5,+20) around each *date_added* for the named-category maker vs the med-device peer index; separately CAR for substitute peers. Lead-lag: does an active listing predict a positive revenue surprise for un-affected capacity holders the following quarter? Split by reason (quality vs demand) — expect quality listings to show negative own-CAR, demand listings positive peer-CAR.
- **caveats:** HTML-only, no API → fragile scrape; list is **short** (single-digit rows) so individual events are rare → low statistical power, treat as a high-conviction overlay not a standalone alpha. Product-code→ticker mapping is the hard, error-prone part (one code → many makers). Reason text is terse; winner/loser sign sometimes ambiguous.

---

## 2. openFDA device/enforcement (device recalls) — **P0**

- **id:** `openfda_device_enforcement`
- **name:** openFDA Device Enforcement / Recall reports
- **provider:** US FDA via openFDA (base/auth mechanics & key registration owned by **Ch.0 openFDA**). *Device endpoint documented fully here.*
- **endpoint:** `https://api.fda.gov/device/enforcement.json` (Recall Enterprise System). Query e.g. `?search=recalling_firm:"Becton+Dickinson"+AND+report_date:[20240101+TO+20261231]&limit=1000`. Companion human-curated `device/recall.json` exists (recall-event records) — enforcement is the cleaner machine feed. Map firm → ticker (Ch.0 EDGAR resolver from `src/data/resolve.py`).
- **access:** FREE. No key = 1,000 req/day, 240/min per IP; free key = 120,000/day (Ch.0 owns key registration at `https://open.fda.gov/apis/authentication/`).
- **cadence:** **Weekly** refresh. Fields: `recalling_firm`, `product_description`, `reason_for_recall`, `classification` (Class I/II/III), `recall_initiation_date`, `report_date`, `status`, `distribution_pattern`, `code_info`, `openfda{}`. 2004→present.
- **history:** 2004→present (post-June-2012 records carry `event_id`, `status`, `voluntary_mandated`, `recall_initiation_date`).
- **measures:** Dated device recalls by firm, severity class, reason, status (ongoing/completed), distribution scope.
- **mechanisms:** **disruption** (firm-specific dated shock, severity = class).
- **sectors:** all hospital consumables; especially infusion/IV (BAX, ICUI), syringes/catheters (BDX), interventional (TFX, MMSI), sterilization (STE).
- **lead_thesis:** A Class I (could cause death/serious injury) or large Class II recall of a high-volume consumable creates dated product-line revenue risk, remediation cost, and share loss to competitors — and the openFDA feed lands *weeks* before it's quantified in an earnings call. Most sell-side models don't ingest the structured recall feed; the `classification` × `distribution_pattern` (nationwide vs local) gives a clean severity gradient.
- **lead_time:** `recall_initiation_date`/`report_date` → earnings impact **2–12 weeks**; Class I nationwide recalls can move the stock same-week (so also a fast-reaction signal, not only lead).
- **tickers:** BDX, BAX, ICUI, STE, TFX, MMSI, CAH (own-brand). Competitor peers get a small positive leg.
- **signal_sketch:** Per recall event, `severity = {ClassI:1.0, ClassII:0.5, ClassIII:0.2} * scope` where `scope = {nationwide:1.0, multi-state:0.7, local:0.4}`. Emit to the recalling-firm ticker on `report_date`: `signed_value = -severity` (clip [-1,1], sum same-day events then clip). Emit `+0.25*severity` to the top-1 direct competitor maker of that product class (substitution). Decay over ~30 trading days. De-dup amended reports by `event_id`.
- **pipeline_fit:** Signed dated events → existing `security_sentiment (ticker, date, source='openfda_device_recall', signed_value, detail=reason+class)`. (No new table needed — naturally event-shaped.)
- **scores:** lead **4**, uniqueness **4**, cleanliness **4**, build_cost **5**.
- **composite:** **23** → **P0**.
- **validation:** Event-study CAR(−1,+10) by `classification`; expect monotonic negative CAR I>II>III for the recalling firm and a small positive competitor CAR. IC of severity-weighted recall score vs 20-day forward return.
- **caveats:** Firm-name→ticker mapping (subsidiaries, brand names, JVs) is the main noise source — lean on the `openfda` annotation + EDGAR resolver and keep a manual alias map for the 12 anchors. Recall ≠ stock-mover if the product line is immaterial (size unknown from feed) → weight by whether firm is in the anchor universe; many recalls are tiny.

---

## 3. CDC NHSN Weekly Hospital Respiratory Data (admissions) — **P0**

- **id:** `cdc_nhsn_hrd_weekly`
- **name:** CDC NHSN Weekly Hospital Respiratory Data (HRD) Metrics by Jurisdiction
- **provider:** US CDC, National Healthcare Safety Network (NHSN). *Sector-owned (documented fully here).*
- **endpoint:** Socrata on data.cdc.gov — final: dataset **`ua7e-t2fy`** → `https://data.cdc.gov/resource/ua7e-t2fy.json` (preliminary/most-recent-weeks: **`mpgq-jmmr`**). SoQL params (`$where`, `$select`, `$order`, `$limit`, `$offset`). App token optional (raises throttle), not required.
- **access:** FREE, public, no key (Socrata app token optional, free).
- **cadence:** **Weekly**. **Mandatory hospital reporting since 2024-11-01** (CMS requirement), so coverage is now near-census of US acute-care + critical-access hospitals (voluntary May–Nov 2024; weekly metrics back to Aug 2020 in the series).
- **history:** Aug 2020 → present (mandatory, high-coverage from Nov 2024).
- **measures:** Weekly **new hospital admissions** for COVID-19, influenza, RSV (overall + by age group); inpatient & ICU bed **capacity and occupancy**; reporting-coverage % per week, by jurisdiction (national + state).
- **mechanisms:** **volume_demand** (admissions & occupancy = the physical demand driver for IV fluids/sets, syringes, PPE, sponges, blood-lines, diagnostics consumables).
- **sectors:** all hospital consumables; strongest read for IV/infusion (BAX, ICUI), syringes/blood-collection (BDX), PPE/gowns/gloves distribution (OMI, CAH), and overall hospital-throughput names.
- **lead_thesis:** Hospital census and admissions are the *physical* consumable-burn rate. When admissions/occupancy run hot vs the seasonal norm, consumable sell-through accelerates ahead of the quarter the Street has modeled on prior-year seasonality. The NHSN feed is **near-real-time weekly** while maker revenue is reported with a 1–3 month lag — a clean lead. Inverse leg: an unusually mild season de-risks de-stocking and pressures volume.
- **lead_time:** Weekly admissions lead consumable-maker quarterly revenue surprise by **~4–13 weeks** (one fiscal quarter).
- **tickers:** BAX, ICUI, BDX, OMI, CAH (volume-sensitive); secondary STE, MCK/COR med-surg.
- **signal_sketch:** Build a national weekly **total respiratory admissions** series = COVID+flu+RSV admissions (or use bed-occupancy %). Compute a **seasonal anomaly z-score**: `z = (x_t − μ_seasonal_week) / σ_seasonal_week` from the multi-year history for that epi-week. `signed_value = tanh(z / 2)` → bullish (+) when admissions run above seasonal norm. Optionally use 4-week change in occupancy. Map the *same* national series to all volume-sensitive tickers (sector-wide demand factor) with per-ticker beta scaling.
- **pipeline_fit:** NEW fact table **`hospital_utilization`** → `(week_ending, jurisdiction, metric[admissions_covid/flu/rsv/total, icu_occupancy_pct, inpatient_occupancy_pct], value, coverage_pct, source)`; the **derived seasonal-anomaly signal** posts per-ticker to `security_sentiment (source='cdc_nhsn_hrd', signed_value, detail=z)`.
- **scores:** lead **5**, uniqueness **4**, cleanliness **3**, build_cost **4**.
- **composite:** **22** → **P0**.
- **validation:** Lead-lag correlation of the seasonal-anomaly series vs BAX/BDX/ICUI quarterly revenue **surprise** (actual − consensus) over the next reported quarter; IC of the anomaly z vs 1-quarter-forward returns. Confirm the mandatory-reporting break (Nov 2024) doesn't create a spurious level shift — z-score against post-2024 history once enough weeks exist.
- **caveats:** Recent weeks are **provisional** (reporting lag, backfill) — use the *final* `ua7e-t2fy` for history and treat `mpgq-jmmr` recent weeks as preliminary, lagging the signal ~2 weeks. It's a **sector-wide** demand factor, not firm-specific (low cross-sectional dispersion). Pre-Nov-2024 coverage is lower → normalize by `coverage_pct`. Admissions ≠ all consumable demand (elective procedures, outpatient not captured here — pair with CMS #10 and FluView #4).

---

## 4. CDC FluView / ILINet (via Delphi Epidata API) — **P1**

- **id:** `cdc_fluview_ilinet`
- **name:** CDC FluView — Outpatient ILI (ILINet), served by Delphi Epidata
- **provider:** US CDC (ILINet) surfaced through the free **Delphi Epidata API** (Carnegie Mellon). *Sector-owned surveillance (documented fully here).*
- **endpoint:** `https://api.delphi.cmu.edu/epidata/fluview/` with params `epiweeks=` (e.g. `202001-202620`) and `regions=` (`nat`, HHS regions, census divisions, states). Also `issues`/`lag` for vintage (point-in-time) data. Returns JSON. (CDC's own dashboard at `gis.cdc.gov/grasp/fluview/` is interactive-only; Delphi is the clean programmatic mirror.)
- **access:** FREE, public, **no key** ("Publicly Accessible US Government" data). Be polite on volume; a `2` result code = "too many results" → page by epiweek range.
- **cadence:** **Weekly (typically Fridays)** during/through flu season; revised as late reports arrive (use `issues`/`lag` for point-in-time fidelity).
- **history:** **1997w40 → present** (~27 yrs) — deep enough for robust seasonal baselines.
- **measures:** `ili` (unweighted % of outpatient visits for influenza-like illness), `wili` (weighted), `num_ili`, `num_patients`, `num_providers`, by region & epiweek.
- **mechanisms:** **volume_demand** (outpatient respiratory burden leads diagnostics/PPE/syringe demand and foreshadows the hospitalization wave that NHSN #3 confirms).
- **sectors:** hospital consumables broadly; especially diagnostics consumables, syringes (BDX — flu-vaccine + testing), PPE distribution (OMI, CAH).
- **lead_thesis:** Outpatient ILI **leads** hospitalizations by 1–3 weeks and consumable burn by a quarter. Long, clean weekly history makes a seasonal-anomaly z-score trivial and the `issues`/`lag` vintage support lets a backtest avoid look-ahead bias (point-in-time data) — rare and valuable.
- **lead_time:** ILI anomaly leads consumable-maker quarter by **~6–14 weeks** (leads NHSN admissions by ~1–3 wks).
- **tickers:** BDX, BAX, ICUI, OMI, CAH (sector demand factor).
- **signal_sketch:** National `wili` weekly → seasonal-anomaly z vs the 1997+ epi-week baseline; `signed_value = tanh(z/2)`. Use vintage (`lag=0`) data in backtests to match what was knowable in real time. Same national factor mapped to volume-sensitive tickers with beta scaling. Cross-check sign against NHSN admissions z (#3) — confirmation gate.
- **pipeline_fit:** Continuous series → reuse the NEW **`hospital_utilization`** (or a sibling `disease_surveillance`) fact table → `(week_ending, region, metric='wili', value, issue_date, source)`; derived z posts to `security_sentiment (source='cdc_fluview')`.
- **scores:** lead **5**, uniqueness **3**, cleanliness **4**, build_cost **4**.
- **composite:** **21** → **P1** (just under P0; promote if validation beats NHSN on lead).
- **validation:** Lead-lag corr of `wili` anomaly vs NHSN admissions (expect ILI leads ~1–3 wks) and vs maker revenue surprise; IC vs forward returns; run with point-in-time vintages to confirm the edge survives reporting revisions.
- **caveats:** ILI is a **proxy** (not lab-confirmed; sentinel ~4,000 providers). Off-season it's near-zero/noisy. Sector-wide, low dispersion. Reliance on a CMU-hosted mirror (the underlying data is CDC's; if Delphi changes terms, fall back to the CDC GIS portal export).

---

## 5. FDA Inspection Classification Database / FDA Data Dashboard (483s, warning letters, import alerts) — **P1**

- **id:** `fda_inspections_dashboard`
- **name:** FDA Compliance — Inspection Classifications, Warning Letters, Import Refusals/Alerts (Data Dashboard)
- **provider:** US FDA, Office of Inspections & Investigations. *Sector-owned (documented fully here).*
- **endpoint:** FDA Data Dashboard `https://datadashboard.fda.gov/oii/cd/inspections.htm` (Inspection Classifications), `.../cd/warningletters.htm`, `.../cd/importrefusals.htm`, firm view `https://datadashboard.fda.gov/oii/fd/fser.htm`. **Bulk export to `.xlsx`** (filtered or full) on each page; the dashboard is backed by an undocumented JSON API (`datadashboard.fda.gov/oii/api/...`) — prefer the official xlsx export for stability. Inspection search UI also at `https://www.accessdata.fda.gov/scripts/inspsearch/`. (Form 483s themselves require FOIA/third-party; the **classification** is the public, structured signal.)
- **access:** FREE, public, no key. Bulk xlsx download (full dataset, filter by product type = Devices).
- **cadence:** **Weekly** (inspections dashboard updated weekly with *final* classifications). Warning-letter postings ~weekly.
- **history:** Inspections FY2009→present; warning letters multi-year; import refusals by fiscal year.
- **measures:** Per inspection: firm name & **location (incl. foreign country)**, product type, inspection end date, **classification NAI / VAI / OAI**, FMD/posting flags. Warning letters: firm, issue date, issuing office, subject, response/closeout flags. Import refusals/alerts: firm, country, product, refusal reason, date.
- **mechanisms:** **disruption** (an **OAI** classification, warning letter, or **import alert** on a device plant is a dated supply/compliance shock; foreign import alert can halt a product line).
- **sectors:** hospital consumables made at FDA-registered (esp. *foreign*) device plants — gloves/PPE (import-heavy: OMI/CAH brands), syringes/needles (BDX), IV/infusion (BAX, ICUI), instruments (STE, TFX).
- **lead_thesis:** An **OAI** inspection or warning letter precedes remediation cost, possible recall, and (for foreign plants) an **import alert** that can detain product at the border — quietly choking a consumable line *weeks before* it surfaces. Almost no equity desk ingests the device-plant compliance feed. Import alerts on a competitor's overseas glove/PPE plant are the cleanest *shortage_pricing* tell for the un-alerted domestic/alternate supplier.
- **lead_time:** Inspection OAI / warning letter → financial impact **1–3 quarters** (long lead; remediation & recall risk build slowly) — a slower, structural signal vs #1/#2.
- **tickers:** BDX, BAX, ICUI, STE, TFX, OMI, CAH; competitor leg for import-alert beneficiaries.
- **signal_sketch:** Filter Devices. Emit dated events: **OAI** = `-0.6`, warning letter = `-0.7`, import alert/refusal on a firm's plant = `-0.5` (×`nationwide-line` scaling) to the firm ticker on the action date; **NAI** is neutral (no signal); a *competitor's* foreign import alert → `+0.3` to the un-alerted anchor maker of that product class. Decay ~60 trading days (slow). Aggregate multiple same-firm actions, clip [-1,1].
- **pipeline_fit:** Signed dated events → `security_sentiment (ticker, date, source='fda_inspection', signed_value, detail=classification+plant_country)`. (Optionally stage raw rows in a `regulatory_action` fact table for the foreign-plant map — overlaps source #11.)
- **scores:** lead **4**, uniqueness **5**, cleanliness **2**, build_cost **3**.
- **composite:** **21** → **P1**.
- **validation:** Event-study CAR(−5,+60) around OAI / warning-letter / import-alert dates for device firms; compare to NAI control set (should be flat). Test the competitor-beneficiary leg around foreign glove/PPE import alerts. IC of compliance score vs 1–2 quarter forward returns.
- **caveats:** **Materiality unknown from the feed** — many OAIs are minor and never bite; cleanliness is low (sign right, magnitude noisy). Firm/plant → ticker mapping for *foreign* subsidiaries is hard (use #11 registration map). Dashboard's JSON API is undocumented/unstable → rely on the xlsx export, which is coarser. Long, diffuse lead makes attribution to a single quarter messy.

---

## 6. openFDA device/event (MAUDE adverse events) — **P1**

- **id:** `openfda_device_event_maude`
- **name:** openFDA Device Adverse Event reports (MAUDE)
- **provider:** US FDA via openFDA (base/auth = **Ch.0**). *Device endpoint documented fully here.*
- **endpoint:** `https://api.fda.gov/device/event.json` (MAUDE). Query by manufacturer/brand/product code & `date_received`, e.g. `?search=device.manufacturer_d_name:"Baxter"+AND+date_received:[20250101+TO+20261231]&limit=1000`. Aggregate via `&count=date_received` for time-series counts. **Use `date_received`** (always populated; `date_of_event` often blank).
- **access:** FREE (Ch.0 key for higher throttle). Max `limit=1000`/call; paginate with `skip`/`search_after`.
- **cadence:** **Weekly** refresh; 1992→present.
- **history:** ~1992 → present (deep; counts spike during recall events).
- **measures:** Adverse-event reports (malfunction / injury / death) per device, manufacturer, brand, product code, event date.
- **mechanisms:** **disruption** (a *surge* in MAUDE reports for a firm's device often **precedes** a formal recall or warning letter — a leading proxy for #2/#5).
- **sectors:** infusion pumps/IV (BAX, ICUI), catheters/syringes (BDX), interventional (TFX, MMSI), sterilization (STE).
- **lead_thesis:** MAUDE volume is mandatory-reported and rises *before* FDA acts; a statistically anomalous spike in malfunction/injury reports for a specific device line is an early disruption tell that the recall/compliance feeds confirm later. Largely unmonitored by investors due to noise.
- **lead_time:** Report-count spike → recall/financial impact **2–16 weeks** (an early-warning overlay, not standalone).
- **tickers:** BAX, BDX, ICUI, TFX, MMSI, STE.
- **signal_sketch:** Monthly per-firm `count=date_received`; compute anomaly z vs the firm's trailing 24-month mean (normalize by total report volume — MAUDE rises secularly). `signed_value = -tanh(max(z,0)/2)` (only positive anomalies are bearish; weight by `event_type=death/injury > malfunction`). Treat as a **confirmation/early-warning gate** that amplifies #2/#5 signals rather than a primary.
- **pipeline_fit:** Derived signed events → `security_sentiment (source='openfda_maude', signed_value, detail=z+event_type)`.
- **scores:** lead **3**, uniqueness **4**, cleanliness **2**, build_cost **4**.
- **composite:** **18** → **P1**.
- **validation:** Does a MAUDE report-count z-spike for a firm-device predict a subsequent device/enforcement recall (#2) within N weeks (precision/recall of spike→recall)? Event-study CAR around the spike month. IC vs forward returns.
- **caveats:** **Very noisy** — secular reporting growth, duplicate/follow-up reports, reporting bias by firm size, "alleged" not adjudicated. Normalize hard or it's all level, no signal. Best as a *leading proxy* that boosts cleaner signals (#2/#5), not on its own.

---

## 7. CDC RSV-NET / RESP-NET hospitalization surveillance — **P1**

- **id:** `cdc_rsvnet_respnet`
- **name:** CDC RSV-NET / RESP-NET laboratory-confirmed hospitalization rates
- **provider:** US CDC (RESP-NET = RSV-NET + COVID-NET + FluSurv-NET). *Sector-owned (documented fully here).*
- **endpoint:** Socrata on data.cdc.gov — RSV-NET weekly rates dataset **`29hc-w46k`** → `https://data.cdc.gov/resource/29hc-w46k.json` (SoQL params). RESP-NET dashboard `https://www.cdc.gov/resp-net/dashboard/` (interactive); FluSurv-NET/COVID-NET have companion data.cdc.gov datasets.
- **access:** FREE, no key (Socrata app token optional).
- **cadence:** **Weekly** (rates by season/week/age/site); recent 3 weeks Nowcast-adjusted, prior weeks revised as data arrive.
- **history:** RSV-NET multi-season; rates per 100k by week, age group, season, state site.
- **measures:** Weekly **laboratory-confirmed** hospitalization **rates** (per 100k) for RSV (and flu/COVID via sibling networks), by age group & site. (~8–10% of US population catchment, 12 states for RSV.)
- **mechanisms:** **volume_demand** (lab-confirmed hospitalization burden — cleaner than ILI proxy; drives same consumable burn).
- **sectors:** hospital consumables (IV/infusion, diagnostics, PPE, pediatric supplies — RSV is pediatric-heavy).
- **lead_thesis:** Lab-confirmed hospitalization **rates** are a cleaner severity signal than outpatient ILI and than raw NHSN counts (rate normalizes coverage). RSV-NET specifically front-runs the pediatric consumable demand wave. Long enough history for seasonal baselines.
- **lead_time:** Rate anomaly leads consumable-maker quarter by **~6–13 weeks**.
- **tickers:** BAX, ICUI, BDX, OMI, CAH (sector demand factor; pediatric tilt).
- **signal_sketch:** National (catchment) weekly RSV rate → seasonal-anomaly z vs prior seasons for that epi-week; combine flu+COVID+RSV into one RESP-NET severity index; `signed_value = tanh(z/2)`. **Exclude the most-recent 3 Nowcast weeks** (or flag as provisional) to avoid revision whipsaw. Use as a confirming overlay alongside NHSN #3 + FluView #4.
- **pipeline_fit:** Continuous series → reuse `hospital_utilization`/`disease_surveillance` fact table → `(week_ending, network[rsv/flu/covid], age_group, rate, season, is_nowcast, source)`; derived z → `security_sentiment (source='cdc_respnet')`.
- **scores:** lead **4**, uniqueness **2**, cleanliness **4**, build_cost **4**.
- **composite:** **18** → **P1** (uniqueness low — overlaps NHSN #3 & FluView #4; keep one as primary demand signal + the others as confirmation).
- **validation:** Lead-lag corr RSV-NET rate vs NHSN admissions (#3) and vs pediatric-tilted maker revenue surprise; IC vs forward returns; confirm Nowcast-excluded series is stable.
- **caveats:** **Catchment is partial** (~8–10% of US, 12–14 states) → a *proxy* for national, not a count. Heavy overlap with NHSN #3 / FluView #4 (don't triple-count — combine into one demand factor). Nowcast revisions on recent weeks.

---

## 8. Medical-supply imports (HS 9018 / 4015 / 6307.90 / 3926.90) — Census trade [Ch.0] — **P1**

- **id:** `census_med_supply_imports`
- **name:** US medical-supply import volumes by HS code (Census USA Trade)
- **provider:** **US Census Bureau International Trade API — owned by Ch.0** (mechanics/auth/endpoint documented there). This chapter specifies the sector's HS codes & sign logic.
- **endpoint:** Ch.0 Census trade endpoint (`https://api.census.gov/data/timeseries/intltrade/imports/hs`), filtered to sector HS codes: **9018** (instruments & appliances used in medical/surgical), **4015** (articles of apparel/accessories of vulcanized rubber → **gloves**, 4015.12), **6307.90** (made-up textile articles → gowns/drapes/masks/nonwovens), **3926.90** (other plastics → disposable plastic medical articles), **9018.31** (syringes), **9018.39** (needles/catheters/cannulae). Group by country of origin.
- **access:** FREE; Census API key (free registration) per Ch.0.
- **cadence:** **Monthly** (Census trade release ~5 weeks after month-end). Long history.
- **history:** Multi-decade monthly by HS × country.
- **measures:** Import value & quantity of medical supplies by HS code and origin country (e.g. surge/collapse in glove imports from Malaysia/Thailand, syringe imports from China).
- **mechanisms:** **volume_demand** (import flow tracks distributor inventory build/draw & end demand) and **disruption** (a sudden origin-country import collapse = supply shock favoring domestic/alternate makers).
- **sectors:** distributors that import private-label PPE/gloves/gowns (**OMI, CAH**, HSIC, PDCO), and domestic makers exposed to import competition.
- **lead_thesis:** US is heavily import-dependent for gloves/PPE; monthly import volume & origin mix is an early read on (a) distributor inventory cycles (build-ahead → future destocking pressure on OMI/CAH) and (b) supply disruptions (a collapse in Malaysian glove imports → domestic pricing power / OMI Halyard mix shift). Tariff/trade-policy shocks show up here first.
- **lead_time:** Import data lags ~5 weeks but leads the *distributor* inventory/margin narrative by **1–2 quarters**.
- **tickers:** OMI, CAH (importers/distributors); BDX/BAX as import-competing makers.
- **signal_sketch:** Per key HS code, YoY % change in import volume + origin-concentration shift. A **sharp import surge** → `-0.3` to distributors (inventory glut / future destock, margin pressure) or `+` if demand-led (gate on NHSN #3); a **sharp origin collapse** (e.g. one country −X%) → `+0.3` to domestic/alternate makers (shortage_pricing). `signed_value = tanh(−Δz/2)` for the inventory-glut read, sign flipped when paired with rising demand. Map national HS series to OMI/CAH.
- **pipeline_fit:** Continuous series → NEW/shared **`import_flows`** fact table (Ch.0 may own) → `(month, hs_code, origin_country, value, quantity, source)`; derived signal → `security_sentiment (source='census_med_imports')`.
- **scores:** lead **4**, uniqueness **4**, cleanliness **2**, build_cost **3**.
- **composite:** **17** → **P1**.
- **validation:** Lead-lag corr of glove/PPE import volume vs OMI/CAH gross-margin & revenue surprise; event-study around tariff/origin-shock months; IC vs forward returns. Disentangle inventory-build (bearish) vs demand-led (bullish) by conditioning on NHSN #3.
- **caveats:** HS codes are **broad** (9018 = huge mixed bucket; not pure-play to one ticker); maps to *sector/distributor*, not a clean firm signal. Monthly lag. Sign ambiguity (build vs demand) needs the demand gate. Census revisions.

---

## 9. Input-cost commodities (natural rubber / NBR latex / PP resin / pulp / stainless steel) — FRED/World Bank/EIA [Ch.0] — **P1**

- **id:** `commodity_inputs_consumables`
- **name:** Hospital-consumable raw-material cost indices
- **provider:** **FRED + World Bank Pink Sheet + EIA + BLS PPI — all owned by Ch.0.** This chapter maps the specific series to the sector and gives the cost→margin sign logic.
- **endpoint:** Ch.0 providers. Series this sector needs: **World Bank Pink Sheet** natural rubber (TSR20) & rubber index; **EIA / FRED** crude oil & propylene (feedstock for NBR & PP resin); **BLS PPI / FRED** polypropylene resin, synthetic rubber (NBR), wood pulp & nonwovens, **stainless-steel / cold-rolled steel** PPI (instruments); FRED PPI for "surgical & medical instruments" (PCU339112339112) as a margin cross-check. (Glove/PPE = NR + NBR; syringes/IV = PP resin + crude; gowns/drapes = pulp/nonwovens; instruments = stainless steel.)
- **access:** FREE; FRED key (free) per Ch.0; World Bank/EIA per Ch.0.
- **cadence:** Monthly (Pink Sheet, PPI), daily/weekly (oil). Deep history.
- **measures:** Price indices of the physical inputs that dominate consumable COGS.
- **mechanisms:** **cost_margin** (rising input → gross-margin compression for the maker that buys it; falling input → tailwind).
- **sectors:** makers with high commodity COGS: BAX & ICUI (PP resin, crude — IV/solutions/sets), BDX (PP resin, steel — syringes/needles), STE/TFX (stainless steel — instruments), OMI/CAH own-brand gloves/gowns (NR/NBR, pulp).
- **lead_thesis:** Consumable makers buy commodity inputs but reprice products on contract lags; a sustained input-cost move leads gross-margin surprise by 1–2 quarters (hedges/inventory delay it). Cleanest for resin/rubber-heavy IV/glove franchises. Well-known mechanism but **under-applied at the per-name COGS level** — the edge is the *specific* basket per ticker.
- **lead_time:** Input move → margin impact **1–2 quarters** (contract/hedge lag).
- **tickers:** BAX, ICUI, BDX (resin/crude); STE, TFX (steel); OMI, CAH (NR/NBR, pulp).
- **signal_sketch:** Per ticker, build a **COGS-weighted input basket** (e.g. BAX ≈ PP-resin 40% + crude 20% + pulp 15% + steel 10%...). 3-month change in the basket z-score → `signed_value = -tanh(Δz/2)` (rising cost = bearish for the maker). Lag the signal 1 quarter to match repricing. Distributors are pass-through → small/zero weight.
- **pipeline_fit:** Continuous series → Ch.0-owned commodity fact table; derived per-ticker basket signal → `security_sentiment (source='commodity_cost')`.
- **scores:** lead **3**, uniqueness **3**, cleanliness **4**, build_cost **3**.
- **composite:** **16** → **P1**.
- **validation:** Lead-lag corr of the per-ticker input basket vs that firm's gross-margin surprise; IC vs forward returns; sensitivity to hedge/contract-lag assumption.
- **caveats:** Requires a **per-ticker COGS basket** estimate (from 10-K disclosures) — the basket weights are the modeling risk. Hedging & long-term supply contracts blunt/delay the pass-through (low magnitude, noisy timing). Macro-correlated (input costs co-move with the market) → control for beta.

---

## 10. CMS Medicare Inpatient/Outpatient utilization (procedure volumes) — **P2**

- **id:** `cms_medicare_utilization`
- **name:** CMS Medicare Inpatient/Outpatient Hospitals by Provider & Service
- **provider:** US CMS. *Sector-owned (documented fully here).*
- **endpoint:** `https://data.cms.gov/` data-API: `https://data.cms.gov/data-api/v1/dataset/{dataset-id}/data?size=&offset=` (JSON, paginated, **no key**). Datasets: "Medicare Inpatient Hospitals by Provider and Service" (by MS-DRG) and "Medicare Outpatient by Provider and Service" (by APC/HCPCS). Dataset IDs resolve via the catalog `https://data.cms.gov/data.json`.
- **access:** FREE, public, no key.
- **cadence:** **Annual** (updated ~once every 12 months; data lags by ~2 years).
- **history:** Multi-year annual files.
- **measures:** Inpatient discharges by MS-DRG and outpatient service volumes by HCPCS/APC, per hospital — i.e. **procedure-volume** trends (surgeries → instrument/single-use device demand; infusions → IV demand).
- **mechanisms:** **volume_demand** (procedure mix/volume drives single-use device & instrument consumption).
- **sectors:** interventional/surgical single-use makers (TFX, MMSI, BDX), sterilization (STE), IV/infusion (BAX, ICUI).
- **lead_thesis:** Procedure volumes are the structural demand base for surgical consumables; shifts in DRG/HCPCS volume mix foreshadow which device categories grow. *In principle* a clean demand read, but **annual cadence + ~2-yr lag kills the lead** — this is a structural/secular context layer, not a timing signal.
- **lead_time:** Effectively **lagging/contemporaneous** for trading (annual, 2-yr lag); only useful for slow secular tilts.
- **tickers:** TFX, MMSI, BDX, STE, BAX, ICUI.
- **signal_sketch:** YoY change in relevant DRG/HCPCS procedure volumes → slow `signed_value` tilt (±0.1–0.2) per maker mapped to its procedure exposure; treat as a **prior/weighting layer** on faster signals, not an event.
- **pipeline_fit:** Continuous (annual) series → `hospital_utilization` fact table (or a `procedure_volumes` sibling) → `(year, drg_or_hcpcs, provider/agg, volume, source)`; small derived tilt → `security_sentiment`.
- **scores:** lead **2**, uniqueness **3**, cleanliness **4**, build_cost **3**.
- **composite:** **13** → **P2**.
- **validation:** Long-horizon corr of procedure-volume growth vs maker multi-year revenue; not suitable for short-horizon event/IC studies (cadence too slow).
- **caveats:** **Annual + 2-yr lag = no trading lead** (the dominant flaw → P2). Medicare-only (misses commercial/under-65 mix). Big files. Keep as context, not signal.

---

## 11. openFDA device/registrationlisting (foreign-plant map) — *enrichment* — **P2**

- **id:** `openfda_device_registrationlisting`
- **name:** openFDA Device Registrations & Listings (establishment locations)
- **provider:** US FDA via openFDA (base/auth = **Ch.0**).
- **endpoint:** `https://api.fda.gov/device/registrationlisting.json` — establishment location + devices made there, owner/operator, country. Query by firm / product code.
- **access:** FREE (Ch.0 key for throttle). 2007→present, **monthly**.
- **measures:** Where each firm's devices are manufactured (incl. foreign country) and which product codes per plant.
- **mechanisms:** **disruption (join key)** — not a signal itself; it **maps firm/plant → ticker → product code → country**, the crosswalk that lets #1/#2/#5 (shortages, recalls, import alerts) be attributed to the right ticker and tell domestic-vs-foreign exposure.
- **sectors:** all consumables (enrichment/dimension).
- **lead_thesis:** No direct lead — it's the **dimension table** that makes the disruption signals attributable (e.g., an import alert on a Malaysian glove plant → which listed firm owns it).
- **lead_time:** n/a (reference).
- **tickers:** all anchors (as a join key).
- **signal_sketch:** No standalone signal. Use to build the `firm/plant → ticker → product_code → country` crosswalk consumed by #1/#2/#5/#8; optionally a slow structural flag for high foreign-plant-concentration names (geopolitical/tariff risk).
- **pipeline_fit:** Dimension/reference table **`device_establishment`** → `(firm, ticker, product_code, plant_country, establishment_id, source)`; joins into the security/sentiment layer, not a sentiment row itself.
- **scores:** lead **1**, uniqueness **3**, cleanliness **3**, build_cost **4**.
- **composite:** **11** → **P2** (kept as enabling enrichment).
- **validation:** Indirect — does adding the foreign-plant dimension improve the precision of #2/#5 event attribution and CAR significance?
- **caveats:** Reference data, not a signal. Establishment ↔ corporate-parent ↔ ticker mapping still needs manual aliasing.

---

## 12. openFDA device/classification (product-code → device map) — *enrichment* — **P2**

- **id:** `openfda_device_classification`
- **name:** openFDA Device Classification (product-code dictionary)
- **provider:** US FDA via openFDA (base/auth = **Ch.0**).
- **endpoint:** `https://api.fda.gov/device/classification.json` — query `?search=product_code:DXT`. Returns device generic name, product code, medical specialty/panel, device class.
- **access:** FREE (Ch.0 key for throttle). 1976→present, **monthly**.
- **measures:** Maps the cryptic 3-letter **product codes** used by the shortage list (#1) and recalls (#2) to human device names + medical specialty + class.
- **mechanisms:** **disruption (join key)** — pure reference; resolves product codes so #1/#2 are interpretable & mappable to product lines/tickers.
- **sectors:** all consumables (enrichment).
- **lead_thesis:** No lead — it's the lookup dictionary that turns "product code DXT" into "angiographic control syringe" → mappable to a maker.
- **lead_time:** n/a (reference).
- **tickers:** all anchors (join key).
- **signal_sketch:** No signal. Build `product_code → {device_name, specialty, class}` dictionary used to interpret/route #1 and #2.
- **pipeline_fit:** Dimension/reference table **`device_product_code`** → `(product_code, device_name, medical_specialty, device_class, source)`.
- **scores:** lead **1**, uniqueness **2**, cleanliness **3**, build_cost **4**.
- **composite:** **9** → **P2** (enabling reference).
- **validation:** Indirect — coverage/accuracy of product-code resolution for the shortage & recall feeds.
- **caveats:** Reference only; product code → *ticker* still needs the 510(k)/registration join (#11) + manual map.

---

## Cross-reference matrices

### Sector × Source (which tickers each source most informs)

Legend: ● strong · ○ secondary · — minimal.

| Source ↓ \ Ticker → | BAX | BDX | STE | ICUI | TFX | MMSI | OMI | CAH | HSIC | PDCO | COR | MCK |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 Device Shortages (506J) | ● | ● | ○ | ● | ● | ● | ○ | ● | — | — | — | — |
| 2 Device recalls (enforcement) | ● | ● | ● | ● | ● | ● | ○ | ● | — | — | — | — |
| 3 NHSN admissions | ● | ● | ○ | ● | ○ | ○ | ● | ● | — | — | ○ | ○ |
| 4 FluView / ILINet | ○ | ● | — | ○ | — | — | ● | ● | — | — | ○ | ○ |
| 5 FDA inspections/483/import alerts | ● | ● | ● | ● | ● | ○ | ● | ● | ○ | — | — | — |
| 6 MAUDE adverse events | ● | ● | ● | ● | ● | ● | — | ○ | — | — | — | — |
| 7 RSV-NET / RESP-NET | ● | ○ | — | ● | — | — | ● | ● | — | — | ○ | ○ |
| 8 Med-supply imports (HS) | ○ | ● | — | ○ | — | — | ● | ● | ○ | ○ | — | ○ |
| 9 Input-cost commodities | ● | ● | ● | ● | ● | ○ | ● | ● | ○ | ○ | — | — |
| 10 CMS utilization | ● | ● | ● | ● | ● | ● | ○ | ○ | — | — | — | — |
| 11 device/registrationlisting (join) | ● | ● | ● | ● | ● | ● | ● | ● | ○ | ○ | — | — |
| 12 device/classification (join) | ● | ● | ● | ● | ● | ● | ● | ● | ○ | ○ | — | — |

### Mechanism × Source

| Source ↓ \ Mechanism → | cost_margin | shortage_pricing | volume_demand | disruption |
|---|---|---|---|---|
| 1 Device Shortages (506J) | — | ● | ○ | ● |
| 2 Device recalls (enforcement) | — | ○ | — | ● |
| 3 NHSN admissions | — | — | ● | — |
| 4 FluView / ILINet | — | — | ● | — |
| 5 FDA inspections/483/import alerts | — | ○ | — | ● |
| 6 MAUDE adverse events | — | — | — | ● |
| 7 RSV-NET / RESP-NET | — | — | ● | — |
| 8 Med-supply imports (HS) | — | ○ | ● | ○ |
| 9 Input-cost commodities | ● | — | — | — |
| 10 CMS utilization | — | — | ● | — |
| 11 device/registrationlisting | — | — | — | ○ (join) |
| 12 device/classification | — | — | — | ○ (join) |

---

## New fact tables proposed (sketch — not implemented)

- **`supply_shortage`** — `(snapshot_date, product_code, device_name, reason, date_added, expected_duration, status, source)` — from #1 (snapshot diffs).
- **`hospital_utilization`** (a.k.a. `disease_surveillance`) — `(week_ending, jurisdiction, network, metric, value, coverage_pct, is_provisional, issue_date, source)` — shared by #3, #4, #7, #10.
- **`import_flows`** (likely Ch.0-owned) — `(month, hs_code, origin_country, value, quantity, source)` — #8.
- **`regulatory_action`** — `(action_date, firm, ticker, action_type[OAI/WL/import_alert/refusal], product_code, plant_country, detail, source)` — #5 raw staging.
- **`device_establishment`** — `(firm, ticker, product_code, plant_country, establishment_id, source)` — #11 (dimension).
- **`device_product_code`** — `(product_code, device_name, medical_specialty, device_class, source)` — #12 (dimension).

All **derived signed per-ticker series** route to the existing
`security_sentiment (ticker, date, source, signed_value, detail)` so the scoring
engine consumes them uniformly.

## Build-priority recommendation

1. **#2 device/enforcement** (cheapest P0, naturally event-shaped, reuses Ch.0 openFDA + EDGAR).
2. **#3 NHSN admissions** + **#4 FluView** (one clean weekly demand factor; FluView gives point-in-time backtest fidelity).
3. **#1 Device Shortages** (highest-conviction disruption; scrape + the product-code crosswalk, enabled by #11/#12).
4. **#5 inspections / #8 imports / #9 commodities** as the structural disruption/cost layer.
5. **#10 CMS** as slow context only; **#11/#12** as enrichment dimensions feeding #1/#2/#5.

> Upgrade ceiling (paid, one line): firm-level shipment/POS panels (e.g. Definitive Healthcare / Symphony / IQVIA med-device) would give per-hospital consumable sell-through directly, but none are free — out of scope.
