# Chapter 2 — Clothing & Textiles / Fashion

Free/public data-source catalog for an autonomous trading agent. Goal: find
**supply-chain condition changes that LEAD apparel/footwear stock-price moves**,
scraped from free/public sources. This chapter covers raw-fiber input costs
(cotton, wool, leather, oil-linked polyester), apparel import flow, forced-labor
disruption, and offshore factory shocks.

## Sector logic — why supply-chain signals can lead here

Apparel/footwear is an **import-heavy, input-cost-sensitive, thin-margin**
sector. Three structural facts make upstream data leading:

1. **Long order-to-shelf lag.** Brands place orders 3–9 months ahead of the
   selling season. A raw-cotton spike or a Bangladesh factory shutdown today
   shows up in gross margin / availability 1–2 quarters later, AFTER the equity
   has already been priced on the old cost base. The lag is the edge.
2. **Input cost is a big, disclosed margin driver.** Cotton, polyester (oil-
   linked), and freight are the bulk of COGS for cut-and-sew apparel. Brands
   explicitly call out "product cost inflation/deflation" on earnings calls, so
   an input-cost series has a documented transmission path to gross-margin
   surprise.
3. **Import flow is a near-real-time read on inventory/sourcing.** US Census HS
   61 (knit) / HS 62 (woven) imports by country lead the reported inventory and
   sell-through quarter — a sourcing pivot (China→Vietnam/Bangladesh) or an
   inventory build is visible in customs data weeks before the 10-Q.

### Universe — pure-play vs diversified

| Ticker | Name | Segment | Purity | Cotton/fiber exposure | Notes |
|---|---|---|---|---|---|
| NKE | Nike | Footwear+apparel | Pure-play (global brand) | Med (synthetics-heavy footwear) | Import-heavy (Vietnam #1 source) |
| LULU | Lululemon | Athleisure apparel | **Clean pure-play** | High (nylon/poly + cotton blends) | Premium, margin-sensitive |
| VFC | VF Corp | Apparel/footwear portfolio | Diversified (multi-brand) | Med-high | Vans/North Face/Timberland |
| RL | Ralph Lauren | Premium apparel | **Clean pure-play** | **High (cotton core)** | Classic cotton apparel |
| PVH | PVH Corp | Apparel (Calvin Klein, Tommy) | Pure-play apparel | High (cotton-heavy) | Wholesale + DTC |
| GAP | Gap Inc | Mass apparel | **Clean pure-play** | **Very high (cotton basics)** | Old Navy denim/tees = cotton beta |
| TJX | TJX Companies | Off-price retail | Diversified retailer (not maker) | Indirect | Buys excess inventory — inverse to gluts |
| ROST | Ross Stores | Off-price retail | Diversified retailer | Indirect | Same off-price logic as TJX |
| DECK | Deckers | Footwear (UGG/HOKA) | **Clean pure-play** | Med (UGG = sheepskin/wool!) | Wool/leather exposure |
| ONON | On Holding | Performance footwear | **Clean pure-play** | Low (synthetics) | Oil-linked, less cotton |
| CROX | Crocs | Footwear (resin clogs) | **Clean pure-play** | **None cotton; PET/resin (oil-linked)** | Polymer cost = key input |
| BURL | Burlington | Off-price retail | Diversified retailer | Indirect | Off-price logic |
| URBN | Urban Outfitters | Apparel retail (Anthro/Free People) | Pure-play apparel | High | Fashion-forward, cotton blends |
| ANF | Abercrombie & Fitch | Apparel retail | **Clean pure-play** | High (cotton basics + denim) | Denim/tee cotton beta |
| GES | Guess | Apparel (denim) | Pure-play | **Very high (denim = cotton)** | Denim-centric |
| COLM | Columbia Sportswear | Outdoor apparel | **Clean pure-play** | Med (synthetics + cotton) | Outerwear |
| SKX | Skechers | Footwear | **Clean pure-play** | Med (leather/synthetics) | Mass footwear, import-heavy |
| RL/TPR/CPRI | (accessories adj.) | Leather goods | — | Leather/hides exposure | TPR/CPRI = handbags (leather) |

**Cleanest cotton-cost plays:** GAP, GES, ANF, RL (denim/cotton-basics brands).
**Cleanest oil-linked-polymer plays:** CROX (PET resin), ONON (synthetics).
**Leather/hide plays:** DECK (sheepskin), SKX (leather uppers), TPR/CPRI
(handbags). **Inverse / glut-benefit plays:** TJX, ROST, BURL (off-price buy
excess inventory — an apparel inventory glut HELPS them while it hurts brands).

> Off-price retailers (TJX/ROST/BURL) are the natural **inverse leg**: a signal
> that's bearish for full-price brands (inventory glut, demand softness) is
> mildly *bullish* for off-price. Several sources below carry a +/- split.

---

## Cross-chapter dependencies (cite, don't re-document)

These mechanics are owned by **Chapter 0 (shared providers)**. This chapter only
specifies the exact series/endpoint it needs.

- **EIA (oil/PET feedstock)** → polyester & nylon & CROX resin are oil-linked.
  Need WTI/Brent spot + paraxylene/PET proxy. *Cite Ch.0 EIA.*
- **US Census International Trade API** → apparel imports HS 61 / HS 62 by
  country. This is the single most important leading series for the sector.
  *Cite Ch.0 Census; this chapter specifies the HS codes + the by-country
  sourcing split below.*
- **BLS** → apparel PPI (WPU 0381*), import price index (apparel MUM), CPI
  apparel (demand). *Cite Ch.0 BLS; series IDs listed below.*
- **NOAA / US Drought Monitor** → cotton-belt drought (TX/GA/MS) crop-condition
  precursor. *Cite Ch.0 NOAA/USDM; this chapter specifies cotton-belt FIPS.*
- **Port TEU / container freight (SCFI/Drewry, port authority TEU)** → apparel
  is import-heavy; freight cost is a direct COGS line + a flow precursor.
  *Cite Ch.0 freight/TEU.*
- **FRED** → convenience mirrors of cotton PPI (WPU01540101 raw cotton), hides
  (WPU041 — leather input), apparel PPI/CPI. *Cite Ch.0 FRED; series below.*

---

## Sources (sorted P0 → P2)

### P0 — `usda_mmn_ice_cotton` — Daily ICE Cotton No. 2 Settlement (via USDA MMN)

- **id:** `usda_mmn_ice_cotton`
- **name:** Daily ICE Cotton No. 2 Futures Settlement Prices
- **provider:** USDA Agricultural Marketing Service — My Market News (MARS API),
  republishing ICE settlement
- **endpoint:** `https://marsapi.ams.usda.gov/services/v1.2/reports/3432`
  (report 3432 = "Daily ICE Cotton Futures Settlement Prices"). Browse:
  `https://mymarketnews.ams.usda.gov/viewReport/3432`
- **access:** FREE. MARS API key via free e-Auth registration (My Profile → API
  Key) at `https://mymarketnews.ams.usda.gov/`. JSON responses. No-key access
  exists for limited use; key lifts rate limits.
- **cadence:** Daily (trading days), end-of-day settlement. (The raw ICE feed
  itself is 10-min delayed/paid; USDA republishes the settlement free.)
- **history:** Multi-year via MMN archive; ICE cotton futures back to the 2000s
  via CFTC/other mirrors. FRED raw-cotton PPI (WPU01540101) extends history.
- **measures:** Cotton No. 2 futures settlement price (cents/lb) per contract
  month; nearby + deferred.
- **mechanisms:** `cost_margin` (primary), `shortage_pricing` (secondary —
  scarcity-driven spikes).
- **sectors:** cotton-intensive apparel; inverse for off-price.
- **lead_thesis:** Cotton is the single largest natural-fiber COGS input for
  basics/denim. A sustained futures move precedes the cost showing up in brand
  gross margin by 1–2 quarters (order-to-shelf lag). Rising cotton → bearish
  full-price cotton brands; falling cotton → margin tailwind.
- **lead_time:** 1–2 quarters (3–6 months).
- **tickers:** GAP, GES, ANF, RL, PVH, URBN, LULU (−); TJX, ROST, BURL (mild +).
- **signal_sketch:** Compute trailing 63-trading-day (≈quarter) % change of the
  front-month settlement, `chg = (p_t / p_{t-63}) - 1`. Map to
  `signed = -tanh(chg / 0.15)` for cotton-intensive brands (rising cost →
  negative); flip sign (`+tanh`) for off-price tickers. Per-ticker scale by an
  exposure weight (GAP/GES 1.0, LULU 0.5, ONON/CROX 0.1). Emit one row/ticker/day.
- **pipeline_fit:** NEW fact table `commodity_prices` (`commodity, date, source,
  price, unit, contract_month`) for the raw series; the signed per-ticker output
  fans into `security_sentiment` (ticker, date, source=`cotton_futures`,
  signed_value, detail=JSON{chg, price}).
- **scores:** lead=4; uniqueness=3; cleanliness=3; build_cost=4
- **composite:** 2*4 + 2*3 + 3 + 4 = **21**
- **tier:** P1 by the raw formula (21), promoted to **P0** for sector-criticality
  note — see caveat; treated as the anchor cost series. *(Recorded composite 21,
  manifest tier P1; flagged here as the must-build anchor.)*
- **validation:** Lead-lag correlation: cotton-futures YoY (lag 1–2 quarters) vs
  GAP/GES/ANF gross-margin surprise (actual − consensus). Expect negative corr
  at lag. Event study: CARs around large (>2σ) weekly cotton moves for the
  cotton-intensive basket.
- **caveats:** Cotton is one of several COGS inputs (freight, labor, synthetics
  also matter), so attribution is noisy; brands hedge cotton 3–12 months out,
  blunting/delaying transmission. Pure-play purity is medium (no brand is 100%
  cotton). The raw ICE intraday feed is paid; USDA republishes settlement free,
  which is sufficient for a daily signal.

---

### P0 — `census_apparel_imports` — US Apparel Imports HS 61/62 by Country

- **id:** `census_apparel_imports`
- **name:** US Monthly Apparel Imports (HS Ch. 61 knit + Ch. 62 woven) by
  country of origin
- **provider:** US Census Bureau International Trade API **(Chapter 0 provider —
  cite Ch.0 Census for mechanics/key)**
- **endpoint:** `https://api.census.gov/data/timeseries/intltrade/imports/hs`
  with `?get=I_COMMODITY,GEN_VAL_MO,CTY_CODE,CTY_NAME&I_COMMODITY=61,62&time=YYYY-MM`
  (filter HS-2 chapters 61 & 62; aggregate by `CTY_CODE`). Free Census API key.
- **access:** FREE (Census API key, free registration — *see Ch.0*).
- **cadence:** Monthly, ~5 weeks after month-end (e.g. April data early June).
- **history:** Monthly 2010–present via this timeseries endpoint; longer via
  USA Trade Online.
- **measures:** Import value (and quantity/weight) of knit (61) and woven (62)
  apparel, split by source country (Vietnam, Bangladesh, China, India,
  Indonesia, Cambodia).
- **mechanisms:** `volume_demand` (primary — physical inflow leads reported
  inventory/sell-through), `disruption` (secondary — a sourcing-country collapse
  shows up as a flow shock).
- **sectors:** all apparel brands + off-price.
- **lead_thesis:** Customs import value/volume is a near-real-time read on what
  brands are bringing in. A sustained import build (vs seasonal norm) precedes an
  inventory glut and markdown pressure (bearish brands, bullish off-price); a
  sourcing pivot away from a country flags disruption / cost change before the
  10-Q narrative. Leads the reported inventory quarter by ~1 quarter.
- **lead_time:** 1 quarter (importer-level), and the data itself is ~5 wks fresh.
- **tickers:** Aggregate flow → GAP, ANF, URBN, PVH, RL, GES (− on glut, + on
  controlled drawdown); TJX, ROST, BURL (+ on glut). Country-disruption →
  Vietnam-heavy NKE/DECK; Bangladesh/China-heavy mass brands.
- **signal_sketch:** Build YoY growth of seasonally-adjusted total HS61+62 import
  value: `g = total_imp_mo / total_imp_{mo-12} - 1`. **Inventory-glut signal:**
  `signed_glut = -tanh((g - g_demand_proxy)/0.2)` where g_demand_proxy is retail
  apparel sales YoY (Census MARTS, Ch.0) — i.e. imports rising faster than sales
  = glut = bearish brands. **Sourcing-shift signal:** per-country share deltas;
  a sharp drop in a country's share that brand X depends on → negative disruption
  event for X. Emit monthly per-ticker rows.
- **pipeline_fit:** NEW fact table `trade_flows` (`hs_code, country, date,
  value, quantity, weight, source`); derived signed series → `security_sentiment`
  (source=`apparel_imports`). Country-disruption events → `security_sentiment`
  signed events.
- **scores:** lead=4; uniqueness=4; cleanliness=2; build_cost=4
- **composite:** 2*4 + 2*4 + 2 + 4 = **22**
- **tier:** **P0**
- **validation:** Lead-lag: HS61+62 import YoY (minus retail-sales YoY) at lag 1
  quarter vs subsequent brand inventory-days surprise and gross-margin surprise.
  Event study: CARs after >2σ monthly import surges for the brand basket vs the
  off-price basket (expect opposite signs).
- **caveats:** Customs data is at the **country/HS level, not the importer
  level** (no company attribution without paid bill-of-lading data — see upgrade
  ceiling), so brand mapping is by sourcing-mix assumption (noisy). Seasonality
  is strong (must deseasonalize). Tariff/front-loading distortions (e.g.
  pre-tariff import pull-forward) can create false glut signals.
  *Upgrade ceiling: Panjiva / ImportGenius bill-of-lading gives importer-level
  (per-brand) shipment data — paid.*

---

### P0 — `cbp_uflpa_wro` — CBP Forced-Labor WRO / UFLPA Detentions (Xinjiang cotton)

- **id:** `cbp_uflpa_wro`
- **name:** CBP Withhold Release Orders, Findings & UFLPA detention statistics
- **provider:** US Customs and Border Protection (CBP)
- **endpoint:** WRO/Findings dashboard + downloadable data:
  `https://www.cbp.gov/newsroom/stats/trade/withhold-release-orders-findings-dashboard`;
  UFLPA enforcement statistics dashboard (Tableau, with downloadable detail incl.
  HTS-4, value, country-of-origin, exam result as of the Jan 2026 update);
  WRO/Findings list: `https://www.cbp.gov/trade/forced-labor/withhold-release-orders-and-findings`
- **access:** FREE, public (web/dashboard + CSV/Excel export; no key). Tableau
  scrape or CSV download; new WROs/Findings also in the Federal Register.
- **cadence:** WROs/Findings published ad-hoc (event-driven, discrete dates);
  UFLPA dashboard stats refreshed periodically (statement-level; deeper detail
  added Jan 28 2026).
- **history:** WRO list goes back years; UFLPA enforcement stats since the act's
  June 2022 effective date.
- **measures:** Issued WROs/Findings (entity, commodity, date); UFLPA shipments
  examined / detained / denied / released, by HTS-4 + country + value.
- **mechanisms:** `disruption` (primary — discrete dated forced-labor shock signed
  by who's exposed), `cost_margin` (secondary — re-sourcing/compliance cost).
- **sectors:** cotton-apparel brands with China/Xinjiang-cotton supply exposure.
- **lead_thesis:** A new WRO/Finding or a spike in apparel-HTS detentions is a
  discrete, dated supply shock: goods get held at the border, brands exposed to
  Xinjiang cotton face inventory loss + scramble cost + headline risk. Markets
  often underreact to the enforcement-stat trend (vs the headline WRO). Apparel
  + cotton are named priority enforcement sectors.
- **lead_time:** Days→weeks for the equity reaction; the *trend* in detentions
  leads margin/availability impact by a quarter.
- **tickers:** Brands with disclosed China/cotton sourcing exposure (mass-cotton
  brands GAP/PVH/RL; less so synthetics-heavy ONON/CROX). Signed − for exposed.
- **signal_sketch:** Two streams. (1) **Event:** on a new WRO/Finding touching
  cotton/apparel, emit `security_sentiment` rows for exposed tickers with
  `signed = -1 * severity` (severity by commodity match + entity size), decaying
  over ~20 trading days. (2) **Trend:** monthly apparel-HTS (61/62) detained-
  value / total-examined ratio → `signed = -tanh((ratio - baseline)/baseline)`
  for the cotton-brand basket.
- **pipeline_fit:** Events → `security_sentiment` (source=`cbp_uflpa`, signed,
  detail=JSON{entity, commodity, hts}). Trend series → NEW fact table
  `customs_enforcement` (`date, hts4, country, examined_value, detained_value,
  denied_value, source`).
- **scores:** lead=4; uniqueness=5; cleanliness=3; build_cost=3
- **composite:** 2*4 + 2*5 + 3 + 3 = **24**
- **tier:** **P0**
- **validation:** Event study: CARs around new cotton/apparel WROs/Findings for
  the exposed basket (expect negative; off-price neutral). Lead-lag: detained-
  value ratio (lag 1 quarter) vs exposed-brand gross-margin / inventory-writedown
  surprise.
- **caveats:** Per-brand Xinjiang-cotton exposure is opaque (must infer from
  disclosures/sourcing reports) → attribution risk. Dashboard is Tableau (needs
  scrape engineering; CSV export available but format may shift). Many WROs hit
  small foreign entities with no listed US-brand link — must filter for
  apparel/cotton + material exposure to avoid noise.

---

### P1 — `usda_cotton_wool_outlook` — USDA Cotton & Wool Outlook (S&D balance)

- **id:** `usda_cotton_wool_outlook`
- **name:** USDA ERS Cotton and Wool Outlook (+ tables) and WASDE cotton balance
- **provider:** USDA Economic Research Service (ERS) + World Agricultural Outlook
  Board (WASDE) via ESMIS
- **endpoint:** Report + tables: `https://www.ers.usda.gov/publications/` (pubid
  series, e.g. 113947) and ESMIS:
  `https://esmis.nal.usda.gov/publication/cotton-and-wool-outlook` (PDF + XLS
  tables; the `.xls` "Cotton and Wool Outlook Tables" is the machine-readable
  drop). Cross-check WASDE cotton S&D.
- **access:** FREE, public (no key). PDF + Excel; ESMIS also offers a release-
  files API/feed per publication node.
- **cadence:** Monthly (around WASDE, mid-month).
- **history:** Tables back decades (Cotton & Wool Yearbook); outlook monthly.
- **measures:** US + world cotton production, supply, mill use, exports, **ending
  stocks**, stocks-to-use ratio, price forecast; plus US textile/apparel product
  trade tables and wool.
- **mechanisms:** `shortage_pricing` (primary — stocks-to-use is the scarcity
  gauge that drives cotton price), `cost_margin` (secondary).
- **sectors:** cotton-intensive apparel; off-price inverse.
- **lead_thesis:** Stocks-to-use and ending-stock revisions are the fundamental
  driver of where cotton futures (and thus brand COGS) go next. A tightening
  S&D balance flags future cost inflation BEFORE it's fully in futures; a
  building glut flags relief. This is the slower, fundamental cousin of the
  futures signal — it leads the futures move itself.
- **lead_time:** 1–3 quarters (fundamental, slow-moving).
- **tickers:** Same as cotton-futures basket: GAP, GES, ANF, RL, PVH (−); TJX,
  ROST, BURL (+).
- **signal_sketch:** Track MoM revision in US/world **stocks-to-use** ratio.
  Tightening (falling stocks-to-use) → future cost pressure → `signed =
  -tanh(Δ_stocks_to_use / scale)` for cotton brands (sign: lower stocks = higher
  future cost = bearish brand). Combine ending-stock revision direction. Monthly
  per-ticker emission.
- **pipeline_fit:** NEW fact table `commodity_balance` (`commodity, date,
  metric{production, stocks, use, exports, stocks_to_use, price_fcst}, value,
  source`); derived signed → `security_sentiment` (source=`cotton_sd`).
- **scores:** lead=4; uniqueness=4; cleanliness=3; build_cost=2
- **composite:** 2*4 + 2*4 + 3 + 2 = **21**
- **tier:** **P1**
- **validation:** Lead-lag: monthly stocks-to-use change vs ICE cotton futures
  (1–2 month lag, expect negative) and vs brand gross-margin surprise (2–3
  quarter lag). Confirms the fundamental→futures→margin chain.
- **caveats:** Primary format is PDF; the XLS tables are parseable but layout
  shifts release-to-release (brittle parsing) → moderate build cost. The signal
  overlaps heavily with the cotton-futures signal (collinear) — use one as
  confirmation of the other, not as independent weight. World-level S&D may not
  map cleanly to US-sold-brand costs.

---

### P1 — `bls_apparel_ppi_import` — BLS Apparel PPI & Import Price Index

- **id:** `bls_apparel_ppi_import`
- **name:** BLS Producer Price Index (apparel mfg) + Import Price Index (apparel)
- **provider:** US Bureau of Labor Statistics **(Chapter 0 provider — cite Ch.0
  BLS for API mechanics/key)**
- **endpoint:** BLS Public Data API v2 `https://api.bls.gov/publicAPI/v2/timeseries/data/`.
  Series this chapter needs: PPI apparel manufacturing (PCU315*/WPU0381*),
  Import Price Index — apparel & household goods (MUM end-use apparel), CPI
  apparel (CUUR0000SAA) as a demand proxy. Free BLS registration key.
- **access:** FREE (BLS API key, free registration — *see Ch.0*).
- **cadence:** Monthly (~mid-month for prior month).
- **history:** PPI/IPI series back decades.
- **measures:** Domestic apparel producer prices; import price index for imported
  apparel (the price brands actually pay at the border); CPI apparel (retail
  pricing power / demand).
- **mechanisms:** `cost_margin` (primary — import price = landed COGS proxy),
  `volume_demand` (CPI apparel as demand-side read).
- **sectors:** all apparel brands.
- **lead_thesis:** The apparel **import price index** is the most direct landed-
  cost-of-goods proxy available free; rising import prices precede gross-margin
  compression. The PPI/CPI apparel spread (cost vs retail price) is a pricing-
  power gauge — narrowing spread = margin squeeze ahead.
- **lead_time:** 1–2 quarters.
- **tickers:** Whole apparel basket (−) on rising import price / narrowing spread.
- **signal_sketch:** `cost_yoy` = apparel import-price-index YoY; `price_yoy` =
  CPI apparel YoY; `margin_proxy = price_yoy - cost_yoy`. `signed =
  tanh(margin_proxy / 0.05)` for the basket (positive when retail outpaces cost =
  margin tailwind). Monthly per-ticker.
- **pipeline_fit:** NEW fact table `price_indices` (`series_id, date, value,
  source`); derived signed → `security_sentiment` (source=`bls_apparel`).
- **scores:** lead=3; uniqueness=3; cleanliness=2; build_cost=4
- **composite:** 2*3 + 2*3 + 2 + 4 = **18**
- **tier:** **P1**
- **validation:** Lead-lag: apparel import-price YoY (lag 1–2 quarters) vs basket
  gross-margin surprise. IC of the margin_proxy signal vs forward 1-quarter
  returns of the apparel basket.
- **caveats:** Index is sector-wide (not pure-play) → low cleanliness; signal is
  broad-market, low uniqueness (widely watched macro). Best as a confirming
  overlay on the cotton/import-flow signals, not standalone alpha.

---

### P1 — `gdelt_factory_disruption` — GDELT Offshore Garment-Factory Disruption Watch

- **id:** `gdelt_factory_disruption`
- **name:** GDELT 2.0 DOC API — garment/apparel offshore disruption events
  (strikes, factory fires, shutdowns, floods, port closures)
- **provider:** The GDELT Project
- **endpoint:** `https://api.gdeltproject.org/api/v2/doc/doc?query=...&mode=ArtList&format=json`
  (query: garment/textile/apparel + strike/fire/shutdown/flood/curfew, restricted
  to source countries Bangladesh/Vietnam/India/Cambodia/China). Tone/volume via
  `mode=timelinevol`/`timelinetone`.
- **access:** **FREE, no API key.** JSON; up to 250 articles/query, ~last few
  months on DOC API (deeper via raw GDELT GKG files).
- **cadence:** Updated every 15 minutes (effectively real-time).
- **history:** DOC API ~3 months rolling; full GDELT event/GKG back to 2015+ via
  bulk files.
- **measures:** Article counts + tone for disruption-themed news in sourcing
  countries; can geocode (GEO API) to factory regions.
- **mechanisms:** `disruption` (primary — discrete dated offshore production
  shock signed by exposed brand's sourcing footprint).
- **sectors:** brands with concentrated sourcing in the affected country.
- **lead_thesis:** Bangladesh strikes (2023–24 wage protests shut 300–600+
  factories), Dhaka factory fires (Oct 2025), Vietnam port/typhoon events, and
  curfews/internet-shutdowns directly halt production and cancel orders weeks
  before the supply gap or cost hit reaches the income statement. News breaks
  hours-to-days ahead of any official trade data; the *equity* often hasn't
  re-priced the sourcing risk.
- **lead_time:** Days→weeks ahead of the equity move; 1+ quarter ahead of trade-
  data confirmation.
- **tickers:** Map by sourcing concentration: Bangladesh/India → mass apparel
  (GAP, PVH, GES); Vietnam → NKE, DECK, COLM, ONON; China → broad. Signed − for
  the exposed names on a disruption spike.
- **signal_sketch:** Daily query the disruption phrasebook per country; compute
  `z` of today's matching-article volume vs trailing-60-day mean/σ. On `z > 2`,
  emit `security_sentiment` events for that country's exposed-brand basket:
  `signed = -clip(z/4, 0, 1)`, decaying linearly over ~15 trading days. Weight by
  each brand's published sourcing share for that country.
- **pipeline_fit:** Signed dated events → `security_sentiment`
  (source=`gdelt_factory`, signed_value, detail=JSON{country, z, top_urls}).
- **scores:** lead=4; uniqueness=4; cleanliness=2; build_cost=4
- **composite:** 2*4 + 2*4 + 2 + 4 = **22**
- **tier:** **P1** *(borderline P0 — composite 22; tiered P1 due to attribution
  noise; build alongside the P0 set.)*
- **validation:** Event study: CARs for the exposed basket around the top decile
  of disruption-volume spikes per country. False-positive audit: hand-label a
  sample of spikes for genuine production impact vs noise. IC of decayed
  disruption signal vs forward 5/10-day returns.
- **caveats:** News volume is noisy (election/general unrest can spike without
  real production impact); attribution to a *specific* listed brand depends on
  self-reported sourcing mix (imperfect). Needs a curated query/phrasebook and
  ongoing tuning. GDELT geocoding is approximate. Dedup across syndicated
  coverage required.

---

### P1 — `cftc_cot_cotton` — CFTC Commitments of Traders — Cotton Positioning

- **id:** `cftc_cot_cotton`
- **name:** CFTC Disaggregated Commitments of Traders — Cotton No. 2 (managed-
  money positioning)
- **provider:** US Commodity Futures Trading Commission (Socrata public data)
- **endpoint:** `https://publicreporting.cftc.gov/resource/72hh-3qpy.json`
  (Disaggregated Futures-Only) filtered to the cotton contract
  (`?commodity_name=COTTON` / market code), Socrata SoQL.
- **access:** **FREE** (Socrata; app token optional/free for higher limits).
  JSON/CSV.
- **cadence:** Weekly (Friday 3:30pm ET, as of prior Tuesday).
- **history:** Disaggregated back to June 2006; legacy further.
- **measures:** Open interest by trader category (managed money, swap dealers,
  other reportables) long/short/spreading for cotton futures.
- **mechanisms:** `shortage_pricing` (positioning as a forward-price/sentiment
  precursor), secondary `cost_margin`.
- **sectors:** cotton-intensive apparel (as a cotton-price LEAD overlay).
- **lead_thesis:** Managed-money net positioning in cotton futures often leads
  spot/futures price turns (crowded longs precede reversals; large net-short
  flips precede rallies). As a *second-derivative* on the cotton-cost signal, it
  can flag a coming cost move before the price itself confirms.
- **lead_time:** Weeks (positioning → price), then the standard cost→margin lag.
- **tickers:** Cotton-brand basket as a refinement on the cotton-cost signal
  (low standalone conviction).
- **signal_sketch:** `mm_net = (mm_long - mm_short)/open_interest`; z-score over
  trailing 1yr. Extreme positive z (crowded long) → mean-reversion-bearish for
  cotton price → mild tailwind for brands later; treat as a *modifier* on the
  cotton-futures signal rather than a direct ticker signal. Weekly.
- **pipeline_fit:** NEW fact table `futures_positioning` (`commodity, date,
  category, long, short, spreading, oi, source`); used to modulate the cotton-
  futures `security_sentiment` weight (not a direct emitter).
- **scores:** lead=3; uniqueness=4; cleanliness=2; build_cost=4
- **composite:** 2*3 + 2*4 + 2 + 4 = **20**
- **tier:** **P1**
- **validation:** Lead-lag: managed-money net z (lag 1–4 weeks) vs ICE cotton
  futures returns. Only proceed to ticker mapping if the positioning→price link
  is significant in-sample.
- **caveats:** Two derivatives removed from the equity (positioning→cotton
  price→brand margin) → weak, noisy link to stocks; best as a confirmation
  modifier, not a standalone signal. COT timing lag (Tue data, Fri release).

---

### P2 — `usda_mmn_spot_cotton` — USDA Daily Spot Cotton Quotations (cash basis)

- **id:** `usda_mmn_spot_cotton`
- **name:** USDA AMS Daily Spot Cotton Quotations (DSQ) — US cash cotton
- **provider:** USDA AMS Cotton & Tobacco Program / My Market News (MARS API)
- **endpoint:** `https://marsapi.ams.usda.gov/services/v1.2/reports/{slug}`
  (Daily Spot Cotton Quotations; PDF mirror
  `https://www.ams.usda.gov/mnreports/cnddsq.pdf`). New DSQ format effective
  Aug 1 2025; confirm current report slug via the MMN report directory.
- **access:** FREE (MARS API; free key — same as `usda_mmn_ice_cotton`).
- **cadence:** Daily (business days).
- **history:** Long-running cash-quote series (decades in archive).
- **measures:** Spot quotations (cents/lb) for upland cotton qualities by region;
  FOB.
- **mechanisms:** `cost_margin`, `shortage_pricing` (cash basis vs futures =
  physical tightness gauge).
- **sectors:** cotton-intensive apparel.
- **lead_thesis:** Cash-spot quotes and the cash-vs-futures basis reflect
  *physical* cotton tightness, complementing the futures signal. Useful mainly as
  a basis/confirmation overlay; little independent equity lead beyond futures.
- **lead_time:** 1–2 quarters (same chain as futures), low marginal lead.
- **tickers:** Cotton-brand basket (as a confirmation overlay).
- **signal_sketch:** `basis = spot_cash - front_future`; widening positive basis
  = physical tightness → reinforce the bearish-brand cotton signal. Use as a
  multiplier on `usda_mmn_ice_cotton`, not a direct emitter.
- **pipeline_fit:** Append to `commodity_prices` (commodity=`cotton_spot`); used
  to modulate the cotton-futures signal weight.
- **scores:** lead=3; uniqueness=2; cleanliness=2; build_cost=4
- **composite:** 2*3 + 2*2 + 2 + 4 = **16**
- **tier:** **P1** *(formula = 16 → P1; listed in the P2 region as a low-priority
  overlay; recorded tier P1 in manifest.)*
- **validation:** Check cash-futures basis vs subsequent futures moves; only adds
  value if basis leads futures. Otherwise drop as redundant.
- **caveats:** Near-redundant with ICE futures (collinear); format changed Aug
  2025 (parsing churn). Low uniqueness, low independent lead → keep weight small.

---

### P2 — `usda_mmn_hides` — USDA Cattle Hide / By-Product Reports (leather input)

- **id:** `usda_mmn_hides`
- **name:** USDA AMS Major Packer Hide Report + Hide/Offal Value (leather cost)
- **provider:** USDA AMS Livestock, Poultry & Grain Market News (MARS API)
- **endpoint:** MARS API reports for `NW_LS448` (Major Packer Hide) and
  `NW_LS441`/`ams_2829` (Hide & Offal Value); PDF mirrors at
  `https://www.ams.usda.gov/mnreports/nw_ls448.txt` /
  `https://www.ams.usda.gov/mnreports/ams_2829.pdf`. Confirm MARS slugs in the
  report directory. **FRED mirror for the index: WPU041 (hides/skins PPI) — cite
  Ch.0 FRED.**
- **access:** FREE (MARS API free key; FRED for the smoothed index).
- **cadence:** Daily/weekly (hide reports); FRED WPU041 monthly.
- **history:** Hide reports years; FRED WPU041 decades.
- **measures:** US packer cured/fleshed hide prices ($/hide) by type/weight;
  by-product drop value.
- **mechanisms:** `cost_margin` (leather is a COGS input for leather footwear /
  handbags).
- **sectors:** leather footwear & accessories — DECK, SKX, TPR, CPRI (and UGG
  sheepskin for DECK).
- **lead_thesis:** Hide/leather prices precede leather-goods COGS; a sustained
  move flags footwear/handbag gross-margin direction 1–2 quarters out. Niche but
  clean for the leather-exposed sub-basket.
- **lead_time:** 1–2 quarters.
- **tickers:** DECK, SKX, TPR, CPRI (−) on rising hides; weak/none for synthetics
  brands.
- **signal_sketch:** YoY % change of the FRED WPU041 hides index (or smoothed
  packer-hide price); `signed = -tanh(yoy/0.2)` for the leather sub-basket,
  scaled by each name's leather-content weight. Monthly/weekly.
- **pipeline_fit:** Append to `commodity_prices` (commodity=`cattle_hides`);
  signed → `security_sentiment` (source=`leather_cost`).
- **scores:** lead=3; uniqueness=3; cleanliness=2; build_cost=3
- **composite:** 2*3 + 2*3 + 2 + 3 = **17**
- **tier:** **P1** *(formula = 17 → P1; placed in the P2 region as a niche sub-
  sector input; recorded tier P1 in manifest.)*
- **validation:** Lead-lag: hides YoY (lag 1–2 quarters) vs DECK/SKX gross-margin
  surprise. Footwear has many inputs (rubber, synthetics, freight), so expect a
  weak coefficient.
- **caveats:** Leather is a minor and shrinking input (synthetics substitution);
  many leather brands also buy finished leather abroad (US packer-hide price is
  an imperfect proxy). Niche basket (4 names, mixed exposure). Use FRED WPU041
  for the clean index rather than parsing daily packer txt files.

---

### P2 — `usda_nass_cotton_condition` — NASS Cotton Crop Condition / Progress

- **id:** `usda_nass_cotton_condition`
- **name:** USDA NASS Quick Stats — US cotton crop condition & progress
- **provider:** USDA National Agricultural Statistics Service (Quick Stats API)
- **endpoint:** `https://quickstats.nass.usda.gov/api/api_GET/?key=APIKEY&commodity_desc=COTTON&statisticcat_desc=CONDITION&...&format=JSON`
  (also `PROGRESS`). Crop Progress weekly during season.
- **access:** **FREE** (Quick Stats API key, free email request at
  `https://quickstats.nass.usda.gov/api`). JSON/CSV.
- **cadence:** Weekly (Apr–Nov growing season; Crop Progress on Mondays).
- **history:** Decades.
- **measures:** % cotton rated very-poor/poor/fair/good/excellent; planting/
  harvest progress, by state (TX, GA, MS = cotton belt).
- **mechanisms:** `shortage_pricing` (poor crop → tighter supply → higher cotton
  price → downstream cost), upstream precursor.
- **sectors:** cotton-intensive apparel (via the cotton-price chain).
- **lead_thesis:** Deteriorating US cotton condition (drought stress) precedes a
  smaller crop, lower stocks-to-use, and higher cotton futures — a leading-of-
  the-leading-indicator. Pair with NOAA/USDM cotton-belt drought (Ch.0). Equity
  impact is very indirect (3+ links removed).
- **lead_time:** Months to the cotton-price effect; 2–3+ quarters to equity.
- **tickers:** Cotton-brand basket (very weak, indirect; mainly a cotton-price
  forecaster).
- **signal_sketch:** `good_ex_pct` weekly; `delta = good_ex_pct - 5yr_seasonal_avg`.
  Sharply negative delta (crop stress) → future cotton-cost pressure → feed as a
  *forecast modifier* into the cotton-cost signal, not a direct ticker emitter.
- **pipeline_fit:** NEW fact table `crop_condition` (`commodity, state, date,
  good_excellent_pct, source`); modulates the cotton-cost signal.
- **scores:** lead=4; uniqueness=3; cleanliness=1; build_cost=3
- **composite:** 2*4 + 2*3 + 1 + 3 = **18**
- **tier:** **P1** *(formula = 18 → P1; placed in the P2 region as a deeply
  upstream/indirect input; recorded tier P1 in manifest.)*
- **validation:** Lead-lag: good/excellent delta vs ICE cotton futures (1–3
  month lag, expect negative) then the standard cost→margin chain. The equity IC
  is expected to be near-zero standalone — value is as a cotton-price forecaster.
- **caveats:** Cleanliness=1 (no direct pure-play link; 3 links from the equity:
  crop→price→cost→margin). Heavily overlaps NOAA/USDM drought (Ch.0) and the
  S&D outlook — use one cotton-supply precursor, not three. US is only part of
  world cotton supply.

---

## Matrix: sector sub-segment × source

Rows = brand sub-baskets; cells = primary effect direction the source implies.
(− = bearish on a "bad" reading, + = bullish, ~ = weak/indirect, inv = inverse
leg benefits.)

| Source \ Sub-basket | Cotton brands (GAP/GES/ANF/RL/PVH) | Athleisure/synthetic (LULU/ONON/CROX) | Footwear-import (NKE/DECK/SKX/COLM) | Leather/accessories (DECK/SKX/TPR/CPRI) | Off-price (TJX/ROST/BURL) |
|---|---|---|---|---|---|
| usda_mmn_ice_cotton | − strong | ~ | ~ | ~ | + (inv) |
| census_apparel_imports | − / + (glut/draw) | − / + | − / + | ~ | + (inv on glut) |
| cbp_uflpa_wro | − strong | ~ | ~ | ~ | ~ |
| usda_cotton_wool_outlook | − strong | ~ | ~ | ~ | + (inv) |
| bls_apparel_ppi_import | − | − | − | − | ~ |
| gdelt_factory_disruption | − (BD/IN) | − | − (VN) | − | ~ |
| cftc_cot_cotton | ~ (cost modifier) | ~ | ~ | ~ | ~ |
| usda_mmn_spot_cotton | ~ (confirm) | ~ | ~ | ~ | ~ |
| usda_mmn_hides | ~ | ~ | − (leather) | − strong | ~ |
| usda_nass_cotton_condition | ~ (cotton fcst) | ~ | ~ | ~ | ~ |

## Matrix: mechanism × source

| Source | cost_margin | shortage_pricing | volume_demand | disruption |
|---|:---:|:---:|:---:|:---:|
| usda_mmn_ice_cotton | ● | ○ | | |
| census_apparel_imports | | | ● | ○ |
| cbp_uflpa_wro | ○ | | | ● |
| usda_cotton_wool_outlook | ○ | ● | | |
| bls_apparel_ppi_import | ● | | ○ | |
| gdelt_factory_disruption | | | | ● |
| cftc_cot_cotton | ○ | ● | | |
| usda_mmn_spot_cotton | ● | ○ | | |
| usda_mmn_hides | ● | | | |
| usda_nass_cotton_condition | | ● | | ○ |

(● = primary mechanism, ○ = secondary)

## Build-order recommendation

1. **`census_apparel_imports` (P0, 22)** — the highest-value, broadest-coverage
   leading flow signal; reuses Ch.0 Census plumbing.
2. **`cbp_uflpa_wro` (P0, 24)** — unique, discrete disruption events; high
   uniqueness, clean event→`security_sentiment` fit.
3. **`usda_mmn_ice_cotton` (anchor cost, 21)** — the core input-cost series;
   single free MARS key unlocks several USDA cotton/hide reports at once.
4. **`gdelt_factory_disruption` (P1, 22)** — no-key, real-time offshore shock
   detector; pairs with the import/UFLPA layer.
5. Fundamental + macro overlays (`usda_cotton_wool_outlook`,
   `bls_apparel_ppi_import`) as confirmation; positioning/condition/hides/spot as
   low-weight modifiers.

## Notes on collinearity & weighting

The cotton-cost cluster (`ice_cotton`, `cotton_wool_outlook`, `cot_cotton`,
`spot_cotton`, `nass_condition`) is highly **collinear** — all proxy the same
underlying cotton-price→margin chain at different upstream depths. Treat
`ice_cotton` as the single emitter and the others as confirmation/forecast
modifiers to avoid double-counting one factor. The genuinely *independent* edges
are: import-flow (`census_apparel_imports`), forced-labor disruption
(`cbp_uflpa_wro`), offshore production shocks (`gdelt_factory_disruption`), and
the leather sub-basket (`usda_mmn_hides`). Diversify weight across mechanisms,
not across redundant cotton proxies.

## Upgrade ceilings (paid — single-line asides)

- **Bill-of-lading (Panjiva / ImportGenius):** importer-level (per-brand) US
  shipment manifests — turns `census_apparel_imports` from country-level into
  company-level attribution (the biggest cleanliness upgrade in this chapter).
- **Cotlook A Index / live ICE feed:** the global benchmark cotton price and
  real-time futures — marginal over the free USDA-republished settlement.
