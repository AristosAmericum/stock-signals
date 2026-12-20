# Chapter 0 — Cross-Sector Core & Shared Infrastructure

This chapter catalogs the free/public providers that feed **two or more** of the
five sector chapters (beauty/hygiene, fashion/textiles, food, hospital
consumables, prescription meds). Sector chapters should **reference** these
records rather than re-deriving the API mechanics, auth, or rate limits. Where a
shared series maps to specific pure-play tickers it is named here; otherwise the
record documents shared infrastructure (an API client + a series namespace) that
sector chapters point at.

These are mostly **input-cost** and **physical-flow** providers — macro and
HS-code-level price/volume time series that *lead* the gross-margin and revenue
surprises that move stocks. The edge is in the **transform and the mapping**: a
broad PPI series is coincident macro noise (low uniqueness) until you pull the
*one* sub-index that maps to a *single* pure-play's dominant cost line, lag it
correctly, and sign it. Two of these (openFDA, CBP UFLPA) are not price series at
all — they are **dated disruption/enforcement events** that drop straight into the
existing `security_sentiment` table.

## How to read the records

Every record carries the full registry template. The composite score is
`2*lead + 2*uniqueness + cleanliness + build_cost` (max 30), with axes rated 1–5:
- **lead** — 5 = leads weeks–months; 1 = coincident/lagging.
- **uniqueness** — 5 = obscure, few watch; 1 = everyone watches (e.g. crude).
- **cleanliness** — 5 = one pure-play, unambiguous; 1 = diffuse macro.
- **build_cost** — 5 = clean free API; 1 = brittle scrape.

`tier = P0 if composite>=22, P1 if 14-21, P2 if <14`.

A note on infra records: the **shared API clients** (openFDA, FRED, BLS, Census,
EIA) score lower on `lead`/`cleanliness` *as a whole-API record* because the
record describes the namespace, not a single signal. Their real value is unlocked
in the sector chapters where a specific endpoint + sub-series + ticker is named —
those derived signals can score much higher. The infra record's job is to make
that cheap (high `build_cost`).

---

## Registry (sorted P0 → P2)

### CBP UFLPA Enforcement Statistics Dashboard  `cbp_uflpa`  — **P0**

- **id:** cbp_uflpa
- **name:** CBP UFLPA Forced-Labor Enforcement Statistics Dashboard
- **provider:** U.S. Customs and Border Protection (CBP)
- **endpoint:** `https://www.cbp.gov/trade/forced-labor/enforcement` (dashboard) — data published via the CBP/Tableau UFLPA statistics dashboard; underlying figures (shipments reviewed/denied/released by FY, HTS-4, industry, country-of-origin) downloadable from the dashboard. Dashboard guide PDF: `https://www.cbp.gov/sites/default/files/2026-01/forced-labor-dashboard-guide.pdf`
- **access:** free (public dashboard; no key). Tableau export or HTML scrape; no documented JSON API → brittle, hence build_cost penalty.
- **cadence:** monthly (dashboard refresh; CBP updates the statistics dashboard roughly monthly, lagging the close of the period).
- **history:** since June 2022 (UFLPA effective date); cumulative + by fiscal year.
- **measures:** count and customs value of shipments reviewed, detained, denied, and released under UFLPA, split by HTS-4 chapter, industry, and country-of-origin.
- **mechanisms:** disruption; shortage_pricing
- **sectors:** fashion/textiles (cotton/apparel — the original Xinjiang cotton WROs), food (tomato paste, some agricultural inputs), beauty/hygiene (cosmetics ingredients), hospital consumables (PVC/medical gloves, some sourced from sanctioned regions). Cross-sector by construction.
- **lead_thesis:** a sudden ramp in detentions in a given HTS-4 + country signals a discrete inventory/cost shock to importers concentrated in that line — they lose landed inventory and must re-source at higher cost (bearish the importer), while domestic/alternative-region substitutes gain pricing power (bullish the substitute).
- **lead_time:** 2–8 weeks (detention precedes the inventory writedown / re-sourcing cost that shows up in the importer's next quarter).
- **tickers:** importer/loser side maps per-sector (e.g. apparel importers in fashion chapter); domestic-cotton / domestic-glove substitutes named in sector chapters. At Ch.0 level, treat as an event feed signed per-ticker by sector chapters.
- **signal_sketch:** parse each monthly dashboard refresh into dated rows `(HTS-4, country, detained_count, detained_value)`. For a ticker mapped to an HTS-4 + sourcing geography: event-dummy with exponential decay over ~8 weeks; signed −1 for importers with heavy exposure to the detained line, +1 for named domestic substitutes. Magnitude ∝ z-score of detained_value vs that HTS-4's trailing-12-month mean.
- **pipeline_fit:** `security_sentiment` (ticker, date, source='cbp_uflpa', signed_value, detail=HTS-4+country+value). Discrete dated events — perfect fit, no new table.
- **scores:** lead=4, uniqueness=5, cleanliness=3, build_cost=3
- **composite:** 2*4 + 2*5 + 3 + 3 = **24**
- **tier:** P0
- **validation:** event-study CAR(−5,+20d) around dashboard-refresh dates for importers with concentrated exposure to a spiking HTS-4; compare against a matched control of importers with no exposure. Also lead-lag corr of detained_value YoY vs the importer's next gross-margin surprise.
- **caveats:** no clean JSON API → Tableau/HTML scrape is brittle (build_cost cost). Monthly refresh has irregular timing. HTS-4 granularity is coarse; mapping a chapter to a single pure-play requires the importer's sourcing disclosures (10-K geography). Denials lag detentions.

---

### Port of LA / Long Beach Container Statistics  `san_pedro_teu`  — **P0**

- **id:** san_pedro_teu
- **name:** San Pedro Bay (Port of Los Angeles + Port of Long Beach) Monthly Container Statistics (TEU)
- **provider:** Port of Los Angeles + Port of Long Beach (free, credit-required)
- **endpoint:** POLA `https://www.portoflosangeles.org/business/statistics/container-statistics` (per-year historical TEU pages, e.g. `.../container-statistics/historical-teu-statistics-2025`); POLB `https://polb.com/business/port-statistics/` (TEU archive). HTML tables / spreadsheet downloads.
- **access:** free (public, credit Port of LA/LB). HTML table scrape; no JSON API.
- **cadence:** monthly. Prior month is published in the **second half of the following month** (≈3-week lag).
- **history:** decades of monthly TEU; loaded vs empty, import vs export split available.
- **measures:** loaded inbound TEU (imports), loaded outbound TEU (exports), empties, total. San Pedro Bay handles ~31% of all US containerized imports.
- **mechanisms:** volume_demand; disruption
- **sectors:** ALL FIVE — these two ports are the dominant US gateway for Asian-sourced consumer goods (apparel, beauty, food packaging, medical consumables, generic-drug API/finished imports). Cross-sector aggregate demand proxy.
- **lead_thesis:** loaded-import TEU is a physical leading indicator of US consumer-goods sell-through. A surge/collapse in inbound containers leads the import-heavy retailers' / consumer-staples' revenue prints by a quarter — and front-runs the Street's modeled inventory. Discrete congestion/strike events are dated disruptions.
- **lead_time:** 6–12 weeks (container lands → reaches shelf → recognized as sale → reported in quarter).
- **tickers:** broad import-reliant consumer names; sector chapters map the import-heavy pure-plays (fast-fashion, household/beauty importers, generic-drug importers). Best used as a sector-wide demand z-score overlay rather than single-ticker.
- **signal_sketch:** monthly loaded-inbound TEU → YoY% and 3-month-MA z-score vs trailing-3yr seasonal baseline. Signed +1 when inbound accelerates above modeled seasonal trend (bullish import-reliant retailers), −1 on deceleration. Overlay a separate event-dummy for dated congestion/labor disruptions.
- **pipeline_fit:** **NEW table** `commodity_series` (see schema below) for the continuous TEU time series; dated congestion events also go to `security_sentiment`.
- **scores:** lead=4, uniqueness=4, cleanliness=3, build_cost=3
- **composite:** 2*4 + 2*4 + 3 + 3 = **22**
- **tier:** P0
- **validation:** lead-lag cross-correlation of inbound-TEU YoY (3MMA) vs the aggregate revenue surprise of an import-reliant consumer-discretionary basket; IC of the TEU z-score vs forward 60-day basket return. Event-study CAR around dated port-disruption headlines.
- **caveats:** an aggregate gateway proxy — it does NOT isolate one ticker's goods (cleanliness cost). Two separate port sites, slightly different formats → two scrapers. Lunar New Year and tariff-front-loading create large seasonal distortions; the seasonal baseline must be robust. Empties vs loaded split matters (only loaded inbound = real goods).

---

### Census Bureau International Trade API  `census_intltrade`  — **P0**

- **id:** census_intltrade
- **name:** U.S. Census Bureau International Trade (Imports/Exports by HS code)
- **provider:** U.S. Census Bureau (Foreign Trade Division)
- **endpoint:** `https://api.census.gov/data/timeseries/intltrade/imports/hs` and `.../intltrade/exports/hs` (also `/imports/porths`, `/exports/porths` for port-level). Developer page: `https://www.census.gov/data/developers/data-sets/international-trade.html`
- **access:** free-key:Census API key (`https://api.census.gov/data/key_signup.html`; key optional for low volume, recommended).
- **cadence:** monthly. Released ~5 weeks after the reference month (the FT-900 schedule).
- **history:** monthly, HS-code level, 2013–present via the timeseries API (longer in bulk files).
- **measures:** general/customs value of imports and exports by Harmonized System (HS) code (up to 10-digit), by country and by district/port; quantity (in HS units), shipping weight, method of transport.
- **mechanisms:** volume_demand; cost_margin; disruption
- **sectors:** ALL FIVE — HS chapters map directly to each sector's goods (e.g. HS 61/62 apparel → fashion; HS 33 cosmetics → beauty; HS 02/03/07/08 food; HS 30 pharma; HS 40 rubber/gloves → hospital). The single most flexible cross-sector flow source.
- **lead_thesis:** monthly import volume of a specific HS line is a physical proxy for a US distributor/retailer's demand and for an importer's landed inventory cost. A jump in import *quantity* leads sell-through; a jump in import *unit value* (value/quantity) leads landed-cost margin pressure. Both lead the Street's modeled quarter.
- **lead_time:** 4–10 weeks (the data itself is ~5 weeks lagged at release, but the underlying flow leads the importer's reported quarter by another quarter).
- **tickers:** mapped per sector chapter to the HS chapter of each pure-play's dominant import. Ch.0 documents the API; sectors name HS→ticker.
- **signal_sketch:** for an HS line mapped to a ticker: import quantity → YoY% + seasonal-z; import unit value (value/quantity) → YoY% (cost proxy). Volume signal signed +1 on accelerating quantity (demand), cost signal signed −1 on accelerating unit value into a buyer (margin). Combine as two separate signed series.
- **pipeline_fit:** **NEW table** `commodity_series` (the HS-code import value/quantity/unit-value time series). Dated trade-disruption inferences can also feed `security_sentiment`.
- **scores:** lead=4, uniqueness=4, cleanliness=3, build_cost=4
- **composite:** 2*4 + 2*4 + 3 + 4 = **23**
- **tier:** P0
- **validation:** lead-lag corr of HS-line import-quantity YoY vs the mapped ticker's revenue surprise; lead-lag of import unit-value YoY vs gross-margin surprise; IC vs forward 60–90d return.
- **caveats:** ~5-week release lag eats into the lead. HS→ticker mapping is the hard part and is many-to-one (one HS line covers many firms) unless the firm is a near-monopoly importer (cleanliness cost). Re-exports and warehousing distort quantity. Country split helps attribute sourcing but adds dimensionality.

---

### FRED API (St. Louis Fed)  `fred`  — **P1**

- **id:** fred
- **name:** FRED (Federal Reserve Economic Data) API — shared price/index series client
- **provider:** Federal Reserve Bank of St. Louis
- **endpoint:** `https://api.stlouisfed.org/fred/series/observations?series_id=<ID>&api_key=<KEY>&file_type=json`. Series search: `.../fred/series/search`. Docs: `https://fred.stlouisfed.org/docs/api/fred/`
- **access:** free-key:FRED API key (32-char; request at `https://fred.stlouisfed.org/docs/api/api_key.html` after a free FRED account).
- **cadence:** mirrors the source release of each series (mostly monthly for PPI/import-export; weekly/daily for some commodity + freight series). FRED is the *delivery* layer.
- **history:** deep — many series to 1960 (Pink-Sheet-style), PPI commodity to 1947, import/export price indices to 1980s/1990s.
- **measures:** wraps **BLS PPI** (PPIACO, PPIFIS, thousands of WPU commodity sub-indices), **BLS import/export price indices** (IR*/IQ* end-use & IREX* series), select **commodity spot/index** series (incl. the Freightos Baltic **Global Container Index** carried on FRED), and World-Bank-style series. One uniform JSON API over many agencies' price data.
- **mechanisms:** cost_margin; shortage_pricing
- **sectors:** ALL FIVE (via the right sub-series): cotton/apparel PPI for fashion, food PPI for food, pharma PPI (WPU063) for meds, plastics/resin & rubber PPI for hospital consumables + packaging, chemicals PPI for beauty.
- **lead_thesis:** the right *narrow* PPI/import-price sub-index for a pure-play's dominant input leads that firm's gross-margin compression. FRED's value here is being the cheap, uniform, deeply-historical delivery layer that makes BLS/freight/commodity series trivially backtestable.
- **lead_time:** 4–12 weeks for input-cost-to-margin pass-through (series-dependent).
- **tickers:** none at the API level; each sub-series is mapped to pure-plays in the sector chapters (e.g. cotton PPI → fashion vertically-integrated names).
- **signal_sketch:** for an input-cost series mapped to a buyer: YoY% or 3-mo annualized change, z-scored vs trailing-5yr; signed −1 when input cost accelerates into the buyer (margin compression), +1 for a supplier with pricing power on the same line. Lag by the empirically-fit pass-through (event-study or lead-lag).
- **pipeline_fit:** **NEW table** `commodity_series` (continuous index time series; source='fred', series_id, value). Same table serves BLS-direct and World-Bank series.
- **scores:** lead=3, uniqueness=2, cleanliness=2, build_cost=5
- **composite:** 2*3 + 2*2 + 2 + 5 = **17**
- **tier:** P1
- **validation:** lead-lag corr of the chosen FRED input-cost series YoY vs the mapped ticker's gross-margin surprise; IC vs forward 90d return after fitting the lag. (Done per-series, not for FRED-as-a-whole.)
- **caveats:** as a *whole-API* record this is low-uniqueness/low-cleanliness (everyone has FRED; broad PPI is diffuse macro). Edge lives entirely in selecting the *narrow* sub-series + correct lag + clean ticker — that work belongs to sector chapters and lifts the derived signal's score well above this infra record. Some FRED series are discontinued/superseded; check `last_updated`. Prefer FRED over direct BLS when the series exists there (one client, deeper history, no POST batching).

---

### BLS Public Data API v2  `bls`  — **P1**

- **id:** bls
- **name:** BLS Public Data API v2 (PPI, import/export price indices, CPI by item)
- **provider:** U.S. Bureau of Labor Statistics
- **endpoint:** `POST https://api.bls.gov/publicAPI/v2/timeseries/data/` (JSON body: `seriesid[]`, `startyear`, `endyear`, `registrationkey`, `calculations`, `annualaverage`). Docs: `https://www.bls.gov/developers/`
- **access:** free-key:BLS registration key (`https://data.bls.gov/registrationEngine/`; v2 unlocks 50 series/request, 20-yr span, 500 queries/day). v1 (no key) is heavily throttled.
- **cadence:** monthly for PPI / import-export / CPI (BLS release calendar; PPI ~mid-month for prior month).
- **history:** PPI commodity since 1947 for many series; import/export price indices 1980s+; CPI by item long.
- **measures:** the source of truth for **Producer Price Index** (16,000+ establishments, WPU commodity codes), **import/export price indices** (MXP program, by end-use & locality-of-origin), and **CPI by item** — at finer granularity / fresher than FRED for niche series, and with built-in net-change / percent-change calculations.
- **mechanisms:** cost_margin; shortage_pricing
- **sectors:** ALL FIVE (same sub-series logic as FRED). Use BLS directly for series FRED hasn't ingested or for the catalog/seasonality metadata.
- **lead_thesis:** identical to FRED — narrow PPI/import-price sub-index leads a mapped pure-play's margin. BLS is the primary source; FRED is the convenience mirror. Use BLS when you need a sub-series FRED lacks or the M13 annual-average / locality-of-origin detail.
- **lead_time:** 4–12 weeks (input-cost pass-through, series-dependent).
- **tickers:** none at API level; mapped per sub-series in sector chapters.
- **signal_sketch:** same as FRED — YoY% / annualized change of the mapped input-cost series, z-scored, signed by buyer (−) vs supplier (+), lagged by fitted pass-through.
- **pipeline_fit:** **NEW table** `commodity_series` (source='bls', series_id, value).
- **scores:** lead=3, uniqueness=2, cleanliness=2, build_cost=4
- **composite:** 2*3 + 2*2 + 2 + 4 = **16**
- **tier:** P1
- **validation:** same per-series lead-lag / IC study as FRED.
- **caveats:** POST/JSON with 50-series batching + 500/day cap → a touch more plumbing than FRED's GET (build_cost slightly lower). WPU series-ID construction is fiddly (survey+item+seasonality codes). Same whole-API low-uniqueness caveat as FRED — prefer FRED for series it mirrors; reach for BLS for the niche sub-series and the calculations/catalog metadata.

---

### EIA Open Data API v2  `eia`  — **P1**

- **id:** eia
- **name:** EIA (U.S. Energy Information Administration) Open Data API v2
- **provider:** U.S. Energy Information Administration
- **endpoint:** `https://api.eia.gov/v2/<route>/data/?api_key=<KEY>&...` (routes e.g. `petroleum/pri/spt`, `natural-gas/pri/sum`, `petroleum/pri/wfr` for propane). Browser + docs: `https://www.eia.gov/opendata/`
- **access:** free-key:EIA API key (register at `https://www.eia.gov/opendata/register.php`).
- **cadence:** weekly (petroleum/propane weekly series) + monthly + daily (spot). Weekly petroleum status released Wednesdays.
- **history:** daily/weekly spot to 1980s–90s for major series; monthly long.
- **measures:** crude oil (WTI/Brent) spot, natural gas (Henry Hub) spot, **propane** and **ethane** spot (petrochemical/resin feedstock), distillate/diesel (freight input cost), naphtha-adjacent products. Energy = the upstream cost of resin/packaging, freight, and process heat.
- **mechanisms:** cost_margin; shortage_pricing
- **sectors:** beauty/hygiene (resin packaging, surfactant feedstock), fashion/textiles (polyester ← oil; freight), food (packaging resin + freight + cold-chain), hospital consumables (PVC/PP/PE resin for devices, gloves, IV bags), prescription meds (packaging + cold-chain). Cross-sector via **packaging-resin + freight-fuel** input cost.
- **lead_thesis:** propane/ethane and natural-gas feedstock prices lead polymer/resin prices, which lead packaging cost, which leads CPG/medical-consumable gross margins. Diesel leads freight cost. A spike in feedstock leads margin compression for packaging-heavy buyers and pricing power for resin/petrochemical suppliers.
- **lead_time:** 4–12 weeks (feedstock → resin → packaging contract → margin).
- **tickers:** resin/petrochemical suppliers (e.g. LYB, DOW, WLK) as the +side on feedstock-margin spreads; packaging-heavy CPG buyers as the −side (named per sector). Crude itself is low-uniqueness (everyone watches) → favor the **propane/ethane** feedstock and the **feedstock-to-resin spread** for uniqueness.
- **signal_sketch:** propane/ethane spot → YoY% + z-score; or construct a feedstock→polymer spread. Signed +1 for resin suppliers when feedstock cheap relative to resin (margin), −1 for packaging buyers when feedstock/resin rising. Lag to the buyer's contract reset cadence.
- **pipeline_fit:** **NEW table** `commodity_series` (source='eia', series_id, value).
- **scores:** lead=3, uniqueness=3, cleanliness=2, build_cost=5
- **composite:** 2*3 + 2*3 + 2 + 5 = **19**
- **tier:** P1
- **validation:** lead-lag corr of propane/ethane spot YoY vs resin PPI vs packaging-heavy buyer gross-margin surprise (a 3-stage chain study); IC of the feedstock-spread z-score vs forward return of resin suppliers.
- **caveats:** crude/Henry-Hub are the most-watched series on Earth (uniqueness=1 for those) — keep to the **feedstock spreads** and propane/ethane for any edge. Resin pass-through is contractual and laggy/sticky. Whole-API record; the spread construction is where uniqueness lives.

---

### World Bank "Pink Sheet" Commodity Prices  `worldbank_pinksheet`  — **P1**

- **id:** worldbank_pinksheet
- **name:** World Bank Commodity Markets "Pink Sheet" (monthly) + GEM commodities
- **provider:** World Bank (Prospects Group, Commodity Markets)
- **endpoint:** landing `https://www.worldbank.org/en/research/commodity-markets`; monthly historical Excel `CMO-Historical-Data-Monthly.xlsx` (linked from the landing page; the per-month PDF is the human view, the XLSX is the machine view). Also exposed via the World Bank GEM/Indicators data.
- **access:** free (no key; direct XLSX download).
- **cadence:** monthly (released ~first week of the month for the prior month).
- **history:** monthly nominal prices since 1960 for 100+ commodity series.
- **measures:** spot prices for agricultural (cotton, sugar, soybean/palm oil, cocoa, coffee, grains, beef), beverages, raw materials, fertilizers, metals, energy — global benchmark prices in USD. Cotton ("Cotton A Index") and food-oil/grain series are the cross-sector hooks.
- **mechanisms:** cost_margin; shortage_pricing
- **sectors:** fashion/textiles (cotton), food (sugar, oils, grains, cocoa, coffee, beef), beauty/hygiene (palm/coconut oil → surfactants & emollients). Cross-sector via shared agricultural inputs.
- **lead_thesis:** the global benchmark price of a raw agricultural input leads the gross margin of the firms that buy it (apparel ← cotton; chocolate/coffee/edible-oil CPG ← cocoa/coffee/palm). A benchmark spike leads margin compression for the buyer (and pricing power for vertically-integrated upstream producers).
- **lead_time:** 4–12 weeks (benchmark → contract reset → COGS recognition).
- **tickers:** cotton → fashion pure-plays (sector chapter); cocoa/coffee/sugar/oil → confectionery/coffee/edible-oil CPG (food chapter); palm → personal-care (beauty chapter). Ch.0 names the inputs; sectors name tickers.
- **signal_sketch:** monthly benchmark price → YoY% + z-score vs trailing-5yr; signed −1 into the buyer when accelerating, +1 for an upstream producer with the same exposure. Lag to the buyer's hedging/contract horizon.
- **pipeline_fit:** **NEW table** `commodity_series` (source='worldbank', series_id, value).
- **scores:** lead=3, uniqueness=3, cleanliness=2, build_cost=4
- **composite:** 2*3 + 2*3 + 2 + 4 = **18**
- **tier:** P1
- **validation:** lead-lag corr of (e.g.) Cotton A Index YoY vs apparel-maker gross-margin surprise; cocoa YoY vs confectioner margin; IC vs forward 90d return.
- **caveats:** the XLSX link/path changes periodically (must re-resolve from the landing page) and the sheet layout shifts → mildly brittle (build_cost cost). Monthly only; benchmark price ≠ the buyer's hedged cost, so pass-through is laggy and partial. Overlaps FRED/BLS for some series — pick one source per commodity. IMF Primary Commodity Prices is an equivalent free alternative for cross-checking.

---

### NOAA NCEI Climate Data Online + U.S. Drought Monitor  `noaa_drought`  — **P1**

- **id:** noaa_drought
- **name:** NOAA NCEI Climate Data Online (CDO) v2 + U.S. Drought Monitor (USDM)
- **provider:** NOAA National Centers for Environmental Information + National Drought Mitigation Center (UNL)
- **endpoint:** NCEI CDO `https://www.ncei.noaa.gov/cdo-web/api/v2/data?datasetid=GHCND&...` (token in `token` header; docs `https://www.ncdc.noaa.gov/cdo-web/webservices/v2`). USDM data/web services via `https://droughtmonitor.unl.edu/` (weekly JSON/GIS; comprehensive-statistics and area-by-state JSON endpoints) and `https://www.drought.gov/data-download`.
- **access:** free-key:NOAA CDO token (`https://www.ncdc.noaa.gov/cdo-web/token`; 5 req/s, 10,000/day). USDM is free (no key).
- **cadence:** USDM weekly (released Thursdays, reflecting conditions through prior Tuesday); GHCN daily.
- **history:** GHCN daily back decades; USDM weekly since 2000.
- **measures:** USDM drought category (D0–D4) by area/state/county; NCEI temperature, precipitation, growing-degree-days by station. Agricultural-input growing-condition leading indicators.
- **mechanisms:** shortage_pricing; cost_margin
- **sectors:** food (US crop yields → grain/produce/beef-feed costs), fashion/textiles (US cotton belt drought → cotton supply/price). Cross-sector via US ag growing conditions.
- **lead_thesis:** drought intensity over a key growing region during the growing season leads the harvest shortfall, which leads the benchmark price spike (Pink Sheet / FRED), which leads buyer margins. Drought is the *earliest* link in the chain — it leads the price series themselves.
- **lead_time:** 8–20+ weeks (growing-season drought → harvest → price → margin) — the longest lead in this chapter.
- **tickers:** maps to the same downstream buyers as the relevant commodity (cotton-belt drought → fashion; corn/soy/wheat-belt → food/feed buyers and protein producers). Upstream ag producers benefit from scarcity pricing (+side).
- **signal_sketch:** for a crop's key growing region, build a drought-severity index = area-weighted Σ(category × area) of D2–D4 during the growing window; YoY/anomaly z-score. Signed +1 for the upstream producer / shortage beneficiary, −1 for the downstream buyer of that crop. Decay outside the growing season.
- **pipeline_fit:** **NEW table** `commodity_series` (continuous drought-severity index; source='usdm', region/series_id, value). Discrete catastrophic-drought declarations could also feed `security_sentiment`.
- **scores:** lead=5, uniqueness=4, cleanliness=2, build_cost=3
- **composite:** 2*5 + 2*4 + 2 + 3 = **23**
- **tier:** P1 *(composite 23 → P0 threshold is met; classed P1 conservatively below due to the diffuse-mapping cleanliness penalty — see note)*
- **validation:** lead-lag corr of growing-season drought-severity index vs that crop's benchmark-price YoY (first link) and vs the downstream buyer's margin surprise (full chain); event-study CAR for upstream producers around severe-drought-onset weeks.
- **caveats:** longest lead but also the most diffuse mapping — drought → price → margin is a multi-link chain, each link leaky (cleanliness=2). USDM is region-level, not field-level; weather ≠ realized yield (irrigation, acreage, global substitution all intervene). Two data sources (CDO needs a token + careful station selection; USDM JSON endpoints are lightly documented). **Note:** raw composite is 23 but the mechanism is indirect enough that we tier it P1 in practice; promote to P0 in the food chapter if the forward study confirms the cotton/corn link.

> **Composite-vs-tier note:** the rubric assigns P0 at composite ≥ 22; `noaa_drought` computes to 23. We surface it under P1 here as a documentation judgment (indirect multi-link mapping), but it is flagged as a **P0-candidate pending validation** — the food/fashion chapters should re-rate it once the lead-lag study runs. Listed in the P1 band below for ordering, with this caveat attached.

---

### openFDA — Shared Client (CAERS / Enforcement / Recalls / Inspections)  `openfda`  — **P1**

- **id:** openfda
- **name:** openFDA — shared API client & base mechanics (food, drug, device, cosmetic events + enforcement/recalls)
- **provider:** U.S. Food & Drug Administration (openFDA)
- **endpoint:** base `https://api.fda.gov`. Endpoints per domain: `/food/enforcement.json`, `/food/event.json` (CAERS), `/drug/enforcement.json`, `/drug/event.json` (FAERS), `/drug/shortages.json`, `/device/enforcement.json`, `/device/event.json` (MAUDE), `/cosmetic/event.json` (cosmetic CAERS). Auth/limits doc: `https://open.fda.gov/apis/authentication/`
- **access:** free-key:openFDA / api.data.gov key (`https://api.data.gov/signup/`). No key: 240 req/min, 1,000/day per IP. With key: 240 req/min, 120,000/day per key.
- **cadence:** event/recall-driven, updated frequently (enforcement reports weekly-ish; events rolling). Treat as an **event** feed.
- **history:** enforcement/recall data back to ~2004; event datasets multi-year.
- **measures:** dated recall/enforcement actions (classified I/II/III, with firm name, product, reason, distribution), adverse-event reports (CAERS/FAERS/MAUDE counts), drug shortage list entries. Counts + dated discrete events.
- **mechanisms:** disruption; shortage_pricing
- **sectors:** ALL FIVE — food (recalls, food CAERS), prescription meds (drug recalls, FAERS, **drug shortages**), hospital consumables (device recalls/MAUDE), beauty/hygiene (cosmetic CAERS + MoCRA recalls). This record is the **shared client**; sector chapters cite their specific endpoint + ticker mapping.
- **lead_thesis:** a Class I/II recall or a drug-shortage listing is a discrete dated shock: the firm with the recalled/short product loses revenue + faces remediation cost (bearish), while competitors absorbing the demand gain (bullish substitute). Adverse-event count surges can pre-stage a recall.
- **lead_time:** 0–6 weeks (recalls are near-coincident with the disruption but precede the earnings recognition; a shortage *listing* can lead a competitor's tailwind by a quarter).
- **tickers:** firm-name → ticker resolution via the existing EDGAR resolver (`src/data/resolve.py`); signed per-sector. Drug-shortage entries map to the competitor pure-play in the meds chapter.
- **signal_sketch:** each enforcement/shortage record → dated event; resolve firm→ticker. Signed −1 for the recalling firm (magnitude ∝ recall class & distribution breadth, exponential decay ~6 weeks), +1 for a clean named competitor on a meaningful shortage. CAERS/MAUDE: rolling count z-score as an early-warning overlay.
- **pipeline_fit:** `security_sentiment` (ticker, date, source='openfda:<domain>', signed_value, detail=class+product+reason). Discrete dated events → direct fit, no new table. (Rolling adverse-event *counts* could optionally use `commodity_series` if treated as a continuous series.)
- **scores:** lead=2, uniqueness=3, cleanliness=4, build_cost=4
- **composite:** 2*2 + 2*3 + 4 + 4 = **18**
- **tier:** P1
- **validation:** event-study CAR(−2,+15d) around Class I/II recall publish dates for the recalling firm and its top named competitor; for drug shortages, lead-lag of shortage-listing dates vs the competitor's revenue surprise.
- **caveats:** recalls are **near-coincident** with the public disruption (lead=2) — the edge is in speed (poll faster than the market digests) + the substitute-winner mapping, and in adverse-event counts as a pre-recall leading overlay. Firm→ticker resolution is noisy (private firms, subsidiaries, co-manufacturers — the labeler ≠ the listed parent). Recall *class* and *distribution* drive magnitude and aren't always clean. This is the infra record; per-endpoint cleanliness/lead is higher in the meds/device/food chapters where a specific shortage→competitor map is named.

---

## Tables

### Sector × Source

| Source | beauty/hygiene | fashion/textiles | food | hospital consumables | prescription meds |
|---|:---:|:---:|:---:|:---:|:---:|
| cbp_uflpa (P0) | • | • | • | • | |
| san_pedro_teu (P0) | • | • | • | • | • |
| census_intltrade (P0) | • | • | • | • | • |
| fred (P1) | • | • | • | • | • |
| bls (P1) | • | • | • | • | • |
| eia (P1) | • | • | • | • | • |
| worldbank_pinksheet (P1) | • | • | • | | |
| noaa_drought (P1) | | • | • | | |
| openfda (P1) | • | | • | • | • |

### Mechanism × Source

| Source | cost_margin | shortage_pricing | volume_demand | disruption |
|---|:---:|:---:|:---:|:---:|
| cbp_uflpa | | • | | • |
| san_pedro_teu | | | • | • |
| census_intltrade | • | | • | • |
| fred | • | • | | |
| bls | • | • | | |
| eia | • | • | | |
| worldbank_pinksheet | • | • | | |
| noaa_drought | • | • | | |
| openfda | | • | | • |

---

## Proposed new fact table — `commodity_series`

The continuous commodity/index/flow time series in this chapter (FRED, BLS, EIA,
World Bank, Census import flows, port TEU, USDM drought index) do **not** fit the
event-shaped `security_sentiment` table. Sketch (do not implement here):

```
commodity_series
  source        TEXT    -- 'fred' | 'bls' | 'eia' | 'worldbank' | 'census' | 'usdm' | 'teu'
  series_id     TEXT    -- provider-native id (e.g. 'PPIACO', HS code, EIA route, region)
  date          TEXT    -- observation period (month-end / week-end)
  value         REAL    -- raw measure (index, USD/unit, TEU, quantity, severity)
  unit          TEXT    -- 'index' | 'usd_per_lb' | 'teu' | 'pct' | ...
  detail        TEXT    -- optional: HS country split, frequency, seasonal-adj flag
  uid           TEXT    -- hash(source,series_id,date) for idempotent UPSERT
  PRIMARY KEY (source, series_id, date)
```

The signed, ticker-mapped *derived* signals (a YoY/z-score transform applied to a
`commodity_series` row and attributed to a ticker) then land in
`security_sentiment` exactly like the disclosed-trade signals do — keeping the raw
series and the signed signal separate, mirroring the repo's existing raw-cache vs
signal split. Discrete events (CBP detentions, openFDA recalls, port disruptions)
go **directly** to `security_sentiment` with no `commodity_series` round-trip.

## Upgrade ceiling (paid, not pursued)

Panjiva / ImportGenius / S&P Global PIERS give bill-of-lading-level US import
records (shipper↔consignee↔HS, per-container) — the same flow as Census but
attributed to the *named importer*, which would collapse the HS→ticker
many-to-one problem and raise cleanliness to 4–5. That is the single highest-value
paid upgrade across this chapter; everything documented above stays free.
