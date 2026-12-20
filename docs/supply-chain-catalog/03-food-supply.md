# Chapter 3 — Food Supply Chains

**Catalog of FREE / PUBLIC data sources whose supply-chain condition changes LEAD
US-listed food-company stock moves.** Part of the supply-chain catalog feeding the
reference-dataset subsystem (`src/dataset/`). The trading agent's existing Congress
signal showed no edge; this chapter hunts for *physical* leading indicators —
crop supply/demand balances, frozen inventories, disease shocks, recall events,
and farm-gate input prices — that move *before* a food company prints its quarter.

## Why food works as a lead-lag sector

Food companies report on a quarterly lag, but the *physical* state of their supply
chain is observed continuously and publicly by USDA. A few structural facts:

- **USDA publishes the balance sheet of the entire US food system** monthly (WASDE)
  and the *prices producers actually receive / pay* (NASS, AMS Market News). These
  are the literal inputs to a packaged-food gross margin, observed ~1–2 quarters
  before that margin shows up in a 10-Q.
- **Inventory is a demand tell.** The monthly Cold Storage report counts frozen
  chicken, pork, beef, fries, butter and cheese in warehouses on the last day of
  the month — a near-real-time read on sell-through vs. the analyst-modeled quarter.
- **Disease is a discrete, dated, winner/loser shock.** HPAI (avian flu) detections
  destroy laying flocks → egg shortage → wholesale egg price spike → *bullish the
  surviving egg pure-play (CALM)* but *bearish egg-buyers*. APHIS dates every
  detection.
- **Recalls are dated reputational/cost shocks** signed to a single firm (FSIS for
  meat/poultry/egg, openFDA for everything else).

### Pure-play vs. diversified universe

The signal is only clean when the ticker is a **pure-play** on the input. Tag each:

| Ticker | Company | Pure-play on | Diversification note |
|---|---|---|---|
| **CALM** | Cal-Maine Foods | **Shell eggs (only)** | ~Cleanest pure-play in the whole catalog; revenue ≈ egg dozens × wholesale egg price |
| **ADM** | Archer-Daniels-Midland | Oilseed crush / corn processing | Diversified across ag-merchandising; crush margin is the core |
| **BG** | Bunge Global | Oilseed crush / merchandising | Like ADM; crush margin core |
| **INGR** | Ingredion | Corn wet-milling (sweeteners/starch) | Corn is the dominant input |
| **LW** | Lamb Weston | Frozen potatoes (fries) | Potato cost + foodservice volume; not in WASDE (potatoes are a NASS crop) |
| **TSN** | Tyson Foods | Chicken / beef / pork protein | Diversified protein; both an input-buyer (grain/feed) and a price-taker (meat) |
| **HRL** | Hormel | Branded protein (Spam, turkey, Jennie-O) | Turkey HPAI-exposed; pork/grain cost-exposed |
| **SAFM*/peers** | Sanderson Farms* | Broiler chicken | *Acquired (Wayne-Sanderson, private); use **TSN/PPC** as listed poultry proxies |
| **PPC** | Pilgrim's Pride | Broiler chicken | Listed poultry pure-play (added) |
| **KHC, GIS, K, CAG, CPB, SJM, MDLZ, KDP, POST, FLO, MKC, SAFM** | Packaged food | Grain/oil/sugar/cocoa/coffee/dairy **buyers** | Diversified branded portfolios → input cost is a *partial* margin driver; treat as **cost_margin** baskets, not clean single-input plays |
| **TSN/HRL/CAG (pork), TSN (beef)** | Protein | Meat price (AMS) | Both buyer (feed) and seller (meat); sign carefully |

**Cleanest single-input plays:** CALM (eggs), INGR (corn), ADM/BG (oilseed crush),
LW (potatoes). **Cost-push baskets:** the branded packaged-food names.

---

## Edge-mechanism legend

1. **cost_margin** — rising input cost → bearish the *buyer* (margin squeeze).
2. **shortage_pricing** — scarcity → bullish the *supplier/substitute*.
3. **volume_demand** — physical flow (inventory/exports) leads modeled sell-through.
4. **disruption** — discrete dated shock, signed by winner/loser.

## Composite scoring

`composite = 2·lead + 2·uniqueness + cleanliness + build_cost` (max 30). Each axis
1–5 (5 = best: leads farthest / most obscure / cleanest single pure-play / cheapest
clean free API). **Tiers: P0 ≥ 22, P1 14–21, P2 < 14.**

| # | Source | lead | uniq | clean | build | **composite** | tier |
|---|---|---|---|---|---|---|---|
| 1 | USDA WASDE | 5 | 4 | 4 | 4 | **26** | P0 |
| 2 | USDA Cold Storage | 5 | 4 | 4 | 4 | **26** | P0 |
| 3 | USDA-APHIS HPAI detections | 5 | 5 | 3 | 3 | **24** | P0 |
| 4 | USDA Crop Progress & Condition | 4 | 4 | 4 | 4 | **24** | P0 |
| 5 | USDA AMS Market News (MARS API) | 4 | 4 | 3 | 3 | **22** | P0 |
| 6 | USDA NASS QuickStats (production/prices/stocks) | 4 | 3 | 4 | 4 | **22** | P0 |
| 7 | World Bank fertilizer prices (Ch.0) | 3 | 2 | 4 | 5 | **19** | P1 |
| 8 | World Bank grains & softs prices (Ch.0) | 3 | 2 | 4 | 5 | **19** | P1 |
| 9 | USDA FSIS recalls API | 3 | 4 | 4 | 4 | **18** | P1 |
| 10 | USDA ERS Feed Grains / Bioenergy (ethanol) | 3 | 3 | 3 | 3 | **18** | P1 |
| 11 | openFDA food enforcement (Ch.0 base) | 3 | 3 | 4 | 4 | **17** | P1 |
| 12 | Census trade — food HS codes (Ch.0) | 2 | 3 | 3 | 4 | **16** | P1 |
| 13 | NOAA / US Drought Monitor (Ch.0) | 2 | 2 | 3 | 4 | **13** | P2 |

---

# P0 sources

## 1. USDA WASDE — World Agricultural Supply & Demand Estimates  `[P0 · 26]`

- **id:** `usda_wasde`
- **name:** World Agricultural Supply and Demand Estimates (WASDE)
- **provider:** USDA Office of the Chief Economist / World Agricultural Outlook Board (WAOB)
- **endpoint:**
  - Landing + historical CSV: `https://www.usda.gov/oce/commodity-markets/wasde/wasde-report`
  - Consolidated historical CSV (2010–present), refreshed the day after each release: `https://www.usda.gov/historical-wasde-report-data-3` (yearly/monthly CSVs)
  - (Community parser: `github.com/fdfoneill/wasdeparser` — reference only, do not depend on)
- **access:** **FREE, no key.** Direct CSV download (HTTP GET). No API key, no rate limit of consequence (static files).
- **cadence:** **Monthly**, mid-month. 2026 release dates: Jan 12, Feb 10, Mar 10, Apr 9, May 12, Jun 11, Jul 10, Aug 12, Sep 11, Oct 9, Nov 10, Dec 10. Released ~12:00 ET; **consolidated CSV posts the next day** (so an event-study key on report date, ingest on date+1).
- **history:** Consolidated machine-readable CSV back to **April 2010**; underlying report series far longer.
- **measures:** US + world balance sheets — production, supply, domestic use, exports, **ending stocks**, **stocks-to-use ratio**, and **season-average farm price** for: wheat, rice, corn & coarse grains, soybeans & products (meal, oil), cotton; plus **US sugar, meat, poultry, eggs, milk** supply/use.
- **mechanisms:** `cost_margin`, `shortage_pricing`, `volume_demand`.
- **sectors:** grain processing (ADM, BG, INGR), packaged food (cost-push baskets), protein (TSN, HRL — feed cost), eggs/poultry (CALM, PPC).
- **lead_thesis:** The WASDE *is* the supply-chain balance sheet for the inputs to every food company's COGS. A surprise cut to corn/soybean **ending stocks** (tighter balance) forecasts higher farm prices → higher input cost months before it hits a packaged-food gross margin. Inversely, a record-crop / stocks build is bearish input cost = bullish margin for the buyer. The **stocks-to-use ratio** is the single cleanest scarcity gauge. The report's own *surprise vs. the pre-release trade estimate* is the tradeable event.
- **lead_time:** 1–3 quarters (input cost flows to reported margin with a procurement + inventory lag).
- **tickers:** ADM, BG, INGR (corn/soy direct); GIS, K, KHC, CAG, CPB, SJM, POST, FLO, KDP, MKC (cost-push baskets); TSN, HRL (feed cost → protein margin, *bullish a feed-cost drop*); CALM, PPC (feed cost + supply balance).
- **signal_sketch:** Continuous → **NEW fact table `commodity_balance`** (see below). Per release, for each commodity compute `stocks_to_use_yoy = (S2U_t − S2U_{t−12mo}) / S2U_{t−12mo}` and a **surprise** `Δending_stocks = WASDE_estimate − consensus` (consensus not free → fall back to MoM revision `ΔS_t = S_t − S_{t−1mo}`). Map commodity → ticker via a static cost-exposure table. Signed series for a *buyer* ticker: `signed = −tanh(k · stocks_to_use_yoy)` (tighter stocks ⇒ higher cost ⇒ negative for buyer); for a *supplier/price-taker* (CALM eggs, protein price-takers) flip the sign. Emit on report date, decay over ~60 trading days.
- **pipeline_fit:** Continuous balance-sheet series → **NEW table `commodity_balance`**:
  `commodity_balance(commodity TEXT, report_date DATE, marketing_year TEXT, production REAL, total_supply REAL, total_use REAL, ending_stocks REAL, stocks_to_use REAL, season_avg_price REAL, source TEXT)`.
  A derived signed view writes per-ticker rows into `security_sentiment(ticker,date,source='wasde',signed_value,detail)` after the commodity→ticker mapping + transform.
- **scores:** lead 5 · uniqueness 4 · cleanliness 4 · build_cost 4 → **composite 26**.
- **tier:** **P0**.
- **validation:** Event study — CAR(−1,+5) on ADM/BG/INGR around the 12 monthly release dates, regressed on the *ending-stocks MoM revision* (a clean release-time shock); and lead-lag corr of corn/soy `season_avg_price` YoY vs. forward gross-margin surprise for the cost-push basket (expect negative IC for buyers, ~6-month lead).
- **caveats:** Consolidated CSV lags release by one day (don't time intraday). The clean signal is the *surprise*, not the level — without a free consensus you proxy with MoM revisions, which understates news. Branded buyers hedge inputs, muting/delaying the cost pass-through.

## 2. USDA NASS Cold Storage Report  `[P0 · 26]`

- **id:** `usda_cold_storage`
- **name:** Cold Storage (monthly, ISSN 1948-903X)
- **provider:** USDA NASS (National Agricultural Statistics Service)
- **endpoint:**
  - Data via **QuickStats API** (commodity stocks held in cold storage): `https://quickstats.nass.usda.gov/api/api_GET/?key={KEY}&source_desc=SURVEY&group_desc=...&statisticcat_desc=STOCKS&format=json`
  - Report PDFs (release files): `https://esmis.nal.usda.gov/...` and charts at `https://www.nass.usda.gov/Charts_and_Maps/Livestock_Cold_Storage/`
- **access:** **FREE.** QuickStats needs a **free emailed API key** (`https://quickstats.nass.usda.gov/api`, instant). Charts/PDF need no key.
- **cadence:** **Monthly**, ~22nd–25th (inventory as of the last calendar day of the prior month; e.g. Jan 2026 report released Jan 23, 2026).
- **history:** Decades via QuickStats (livestock cold-storage series run back to the 1900s in NASS).
- **measures:** End-of-month inventory (million lbs) of **frozen chicken (whole/parts), turkey, boneless beef, pork (incl. pork bellies), butter, American & other cheese, frozen fruits/vegetables/berries**.
- **mechanisms:** `volume_demand` (primary), `shortage_pricing` (secondary).
- **sectors:** protein (TSN, HRL, PPC), frozen potatoes (LW — *partial; potatoes are in the "frozen vegetables" line*), dairy (cheese/butter → branded buyers), packaged food (frozen-veg buyers).
- **lead_thesis:** Frozen inventory is a near-real-time demand thermometer. **Building** chicken/pork/beef stocks = product not selling through = bearish protein producers' pricing power and a tell that the modeled quarter is soft; **drawing-down** stocks = strong demand / tight supply = bullish. It leads the producer's reported volume/price by 1–2 months because the warehouse count happens *now* and the 10-Q is months away.
- **lead_time:** 1–2 months (warehouse snapshot vs. reported quarter); turkey-belly seasonal builds lead Thanksgiving demand for HRL.
- **tickers:** TSN, HRL, PPC (frozen poultry/pork/beef); LW (frozen-vegetable line as a soft proxy); SJM/GIS/CAG (frozen-veg/branded buyers — weaker).
- **signal_sketch:** Continuous → **`commodity_balance` (or a sibling `cold_storage_inventory`)**. For each commodity: `inv_yoy = (inv_t − inv_{t−12mo}) / inv_{t−12mo}` and a **seasonally-adjusted MoM** `Δinv = inv_t − expected(inv_t | month)` (expected = trailing-5yr same-month mean). Signed for a *producer* ticker: `signed = −tanh(k · inv_yoy)` (rising stocks ⇒ weak demand ⇒ bearish producer). Emit on release date, decay ~30 trading days (refreshed monthly).
- **pipeline_fit:** Continuous inventory → **NEW table** (reuse `commodity_balance` with `statisticcat='STOCKS_COLD_STORAGE'`, or sibling `cold_storage_inventory(commodity, report_date, inventory_mlbs, inv_yoy, inv_mom_sa)`); derived signed rows → `security_sentiment(source='cold_storage')`.
- **scores:** lead 5 · uniqueness 4 · cleanliness 4 · build_cost 4 → **composite 26**.
- **tier:** **P0**.
- **validation:** Lead-lag corr of frozen-chicken `inv_yoy` vs. TSN forward 1-quarter gross margin / volume surprise (expect negative). Event study CAR(−1,+5) on TSN/HRL/PPC around the ~12 release dates keyed on the seasonally-adjusted MoM surprise.
- **caveats:** Strong seasonality — *must* deseasonalize (turkey builds every autumn). Aggregate national stocks don't attribute to a single firm; treat as a sector-tilt signal. LW potato exposure is buried in the broad "frozen vegetables" line (noisy).

## 3. USDA-APHIS HPAI (Highly Pathogenic Avian Influenza) Detections  `[P0 · 24]`

- **id:** `usda_aphis_hpai`
- **name:** HPAI Detections in Commercial & Backyard Flocks (+ Livestock/Dairy H5N1)
- **provider:** USDA APHIS (Animal and Plant Health Inspection Service)
- **endpoint:**
  - Commercial/backyard flock detections (table + downloadable data): `https://www.aphis.usda.gov/livestock-poultry-disease/avian/avian-influenza/hpai-detections/commercial-backyard-flocks`
  - H5N1 resources / dairy-cattle detections: `https://www.aphis.usda.gov/livestock-poultry-disease/avian/avian-influenza/hpai-detections`
  - (Mirror snapshot, Feb-2022→May-2025, CSV: `datalumos.org` project 229761 — reference for backtest history)
- **access:** **FREE, no key.** Public web table; APHIS posts a downloadable dataset (CSV/XLSX). Scrape/download the detections table.
- **cadence:** **Event-driven, updated continuously** (multiple times/week during outbreaks); dated to confirmation.
- **history:** Current outbreak **Feb 2022 → present** (the major HPAI wave); prior wave 2014–15.
- **measures:** Per detection: confirmation date, state, county, flock type (commercial table-egg layer / broiler / turkey / backyard), and **birds affected (flock size depopulated)**.
- **mechanisms:** `disruption` (primary, signed by winner/loser), `shortage_pricing` (secondary).
- **sectors:** eggs (CALM), poultry (TSN, PPC, HRL turkey), and egg-*buyers* (packaged-food/baking names — secondary cost-push).
- **lead_thesis:** A large layer-flock detection removes millions of laying hens **overnight** → national flock shrinks → wholesale egg price spikes within days → **directly bullish the surviving egg pure-play CALM** (price × volume; CALM's FY2025 net income +339% to $1.2B was *entirely* HPAI-driven egg-price spikes). For broiler/turkey detections it disrupts TSN/PPC/HRL supply. The detection is public *the day it's confirmed*, weeks-to-months before the price spike shows in the quarter. **Sign carefully:** the same shock is *bullish the surviving producer* (shortage pricing) but *bearish the egg-buyer* (cost push). The single best example in this whole catalog of a dated, signed, winner/loser disruption.
- **lead_time:** Days (price reaction) to 1–2 quarters (full earnings impact). Egg-price mean-reversion when flock rebuilds gives a *second, opposite* signal (CALM hit a 52-wk low late-2025 as supply normalized — Q3-FY26 revenue −53% YoY).
- **tickers:** **CALM** (cleanest — bullish on large layer detections), **PPC / TSN** (broiler supply disruption), **HRL** (turkey, Jennie-O). Egg-buyer cost-push: GIS, FLO, POST (secondary, weaker).
- **signal_sketch:** Signed dated events → **`security_sentiment` directly.** For each detection compute a magnitude `m = log10(birds_affected)` scaled to [0,1]; classify by flock type. For **CALM**, layer-flock detection ⇒ `signed_value = +clip(k·m, 0, 1)` (shortage ⇒ bullish supplier), with a *decay/reversal* term once cumulative depopulation YoY turns negative (rebuild). For **TSN/PPC** (broiler) / **HRL** (turkey), `signed_value = −clip(k·m,0,1)` (own-supply disruption). Aggregate detections within a rolling 30-day window before signing. Emit `(ticker, date=confirmation_date, source='aphis_hpai', signed_value, detail=state/type/birds)`.
- **pipeline_fit:** **Existing `security_sentiment`** (dated signed events) — *plus* an optional **`disease_detections`** raw fact table `(disease, confirm_date, state, county, flock_type, birds_affected, source)` to retain the audit trail / enable the rolling-window aggregation.
- **scores:** lead 5 · uniqueness 5 · cleanliness 3 · build_cost 3 → **composite 24**.
- **tier:** **P0**.
- **validation:** Event study — CAR(0,+10) on CALM around large layer-flock detections (>1M birds), expect significantly positive; corr of trailing-90d cumulative layer depopulation vs. CALM forward-quarter EPS surprise. Build is the limiter (scoring 3): the page is a scrape, not a clean API, and the layer-vs-broiler classification + sign logic carries model risk.
- **caveats:** **No clean JSON API** — HTML table scrape (cleanliness/build hit). Sign logic is the whole game and is asymmetric (bullish producer / bearish buyer); a coding error flips the trade. Price spike is anticipated by the market fast — the *durable* edge is the rebuild/normalization timing and the buyer-side cost-push, both harder. Antitrust/price-gouging headlines (CALM faced federal scrutiny late-2025) add idiosyncratic risk.

## 4. USDA NASS Crop Progress & Condition  `[P0 · 24]`

- **id:** `usda_crop_progress`
- **name:** Crop Progress (weekly condition ratings)
- **provider:** USDA NASS
- **endpoint:** QuickStats API, condition category: `https://quickstats.nass.usda.gov/api/api_GET/?key={KEY}&commodity_desc=CORN&statisticcat_desc=CONDITION&unit_desc=PCT GOOD&format=json` (and `PCT EXCELLENT`, plus `PROGRESS` for planting/harvest pace). Charts: `https://www.nass.usda.gov/Charts_and_Maps/Crop_Progress_&_Condition/`
- **access:** **FREE** (same free emailed QuickStats key as #6).
- **cadence:** **Weekly**, released 4:00 PM ET the **first business day each week, Apr 1 – Nov 30** (growing season only).
- **history:** Decades of weekly condition/progress via QuickStats.
- **measures:** % of crop rated very-poor / poor / fair / good / excellent (national + by state), and planting/harvest progress %, for corn, soybeans, wheat, etc.
- **mechanisms:** `shortage_pricing`, `cost_margin` (the *forward* read that feeds WASDE).
- **sectors:** grain processing (ADM, BG, INGR), cost-push baskets, feed-cost protein.
- **lead_thesis:** Weekly **good+excellent %** is the highest-frequency leading read on the eventual crop size — it leads the monthly WASDE and the season-average farm price. A deteriorating condition trend through July/August (drought stress) foreshadows a smaller corn/soy crop → tighter balance → higher input cost (bearish buyers, bullish a domestic price-taker). Highest *frequency* of any source here (weekly), so it leads even the WASDE.
- **lead_time:** Weeks-to-months ahead of WASDE balance changes; 1–3 quarters to reported margin.
- **tickers:** ADM, BG, INGR (corn/soy); cost-push baskets (GIS/K/KHC/etc.); TSN/HRL (feed).
- **signal_sketch:** Continuous → **`commodity_balance` (or `crop_condition`).** Compute `cond_g_ex = pct_good + pct_excellent`; signal = `Δ vs trailing-5yr same-week mean` and the *week-over-week slope* during Jul–Aug. For a buyer ticker: deteriorating condition ⇒ bullish prices ⇒ `signed = −tanh(k·cond_anomaly)` (negative for buyer). Emit weekly during season, decay to next print.
- **pipeline_fit:** Continuous weekly series → **NEW table `crop_condition(commodity, week_ending, state, pct_good_excellent, progress_pct, cond_anomaly)`**; derived signed rows → `security_sentiment(source='crop_progress')`.
- **scores:** lead 4 · uniqueness 4 · cleanliness 4 · build_cost 4 → **composite 24**.
- **tier:** **P0**.
- **validation:** Lead-lag corr of Aug good+excellent anomaly vs. eventual final corn yield (sanity) and vs. corn season-avg-price YoY (the price channel); IC of the condition anomaly vs. forward return of the cost-push basket.
- **caveats:** Seasonal (no data Dec–Mar). Condition % is subjective/state-reported and noisy week to week — use the multi-week trend, not a single print. Markets watch the Monday-afternoon release closely, so intraday edge is thin; the structural-season edge is what matters.

## 5. USDA AMS Market News — MARS API  `[P0 · 22]`

- **id:** `usda_ams_mars`
- **name:** AMS Market News (Livestock/Poultry/Grain, Dairy, Egg) — MARS API
- **provider:** USDA AMS (Agricultural Marketing Service)
- **endpoint:** `https://marsapi.ams.usda.gov/services/v1.2/reports/{slug}` (and `/v1.1/`). Report catalog + docs: `https://mymarketnews.ams.usda.gov/mymarketnews-api`. Key egg report: the **AMS weekly/daily shell-egg price** series; livestock: boxed beef cutout, hog/pork carcass; dairy: cheese/butter (CME-mirrored) and DMN.
- **access:** **FREE.** Basic browsing works keyless; for reliable programmatic pulls create a **free USDA eAuth / MyMarketNews account → "Show API key"** → use the key as HTTP **Basic-Auth username** (blank password). JSON responses.
- **cadence:** **Daily / weekly** per report (e.g. shell-egg price daily; boxed-beef cutout daily; dairy weekly). Near-real-time market prices.
- **history:** Long historical series per report (years); mandatory-price-reporting data goes back to the early 2000s for major reports.
- **measures:** Spot/wholesale **prices** by commodity & market: shell-egg prices ($/dozen by region/size), boxed-beef cutout ($/cwt), hog/pork carcass cutout, broiler/chicken parts, cheese/butter/milk, plus volumes.
- **mechanisms:** `shortage_pricing`, `cost_margin`, `volume_demand`.
- **sectors:** eggs (CALM), protein (TSN, HRL, PPC), dairy (branded buyers).
- **lead_thesis:** This is the **price** half of the supply/demand picture, observed *daily*. CALM is explicitly "directly exposed to the USDA wholesale egg benchmark" — so the AMS shell-egg price series is a near-real-time *revenue* proxy for CALM, leading the reported quarter by weeks. Boxed-beef / pork cutout do the same for TSN's protein margins (and the cutout-minus-feed spread is the meat-packer margin in real time).
- **lead_time:** Days-to-weeks (price) → 1 quarter (reported revenue/margin).
- **tickers:** **CALM** (shell-egg price ⇒ direct revenue proxy), TSN/PPC (boxed-beef + chicken-parts cutout vs. feed cost = packer margin), HRL (pork cutout, turkey).
- **signal_sketch:** Continuous → **`commodity_price` fact table** (a thin sibling of Ch.0 commodity tables, but for USDA-specific cash prices not on World Bank). For CALM: `egg_px_yoy = price_t / price_{t−1yr} − 1`, `signed = tanh(k·egg_px_zscore)` (higher egg price ⇒ bullish CALM). For packers: signal = z-score of `(cutout − feed_proxy)` margin spread, signed positive for the producer. Emit on each new print; decay ~10 trading days (high-frequency refresh).
- **pipeline_fit:** Continuous price series → **NEW table `commodity_price(commodity, report_slug, price_date, region, price, unit, source='ams')`**; derived signed rows → `security_sentiment(source='ams')`.
- **scores:** lead 4 · uniqueness 4 · cleanliness 3 · build_cost 3 → **composite 22**.
- **tier:** **P0**.
- **validation:** Lead-lag corr of AMS shell-egg price YoY vs. CALM revenue/EPS surprise (expect very high — CALM ≈ eggs × price); event study of boxed-beef-spread shocks vs. TSN forward return.
- **caveats:** Report **slugs/IDs are idiosyncratic** — must map the exact report id per series (cleanliness/build hit, scored 3). The eggs↔CALM link is so well known that the market prices the AMS series quickly; edge is in the *systematic, leading-the-quarter* read, not in beating the egg-futures crowd intraday. Some reports were disrupted/changed over the years (slug churn).

## 6. USDA NASS QuickStats — Crop Production / Prices Received / Grain Stocks  `[P0 · 22]`

- **id:** `usda_nass_quickstats`
- **name:** NASS QuickStats (crop production, prices received, quarterly grain stocks)
- **provider:** USDA NASS
- **endpoint:** `https://quickstats.nass.usda.gov/api/api_GET/?key={KEY}&{WHAT/WHERE/WHEN}&format=json` (max 50k rows/call; `get_counts` to pre-size). Params doc: `https://quickstats.nass.usda.gov/api/#param_define`. Catalog: `https://catalog.data.gov/dataset/quick-stats-agricultural-database-api`.
- **access:** **FREE.** **Free emailed API key** (request at `https://quickstats.nass.usda.gov/api`, instant). This single key also unlocks Cold Storage (#2) and Crop Progress (#4).
- **cadence:** Mixed: **Crop Production** monthly + annual; **Grain Stocks** **quarterly** (Jan/Mar/Jun/Sep — the big "Grain Stocks" report); **Prices Received** monthly; potatoes, hogs/pigs, cattle inventory on their own schedules.
- **history:** **Very deep** — many series to ~1866 (production), prices/stocks decades+.
- **measures:** Crop production & yield (incl. **potatoes** → LW), **prices received by farmers** (the upstream of farm-gate input cost), **quarterly grain stocks** (on-farm + off-farm — a hard inventory count that drives big grain-price moves), Hogs & Pigs / Cattle inventory.
- **mechanisms:** `cost_margin`, `shortage_pricing`, `volume_demand`.
- **sectors:** grain processing (ADM/BG/INGR), frozen potatoes (LW — *the only potato source here*), protein (hog/cattle inventory → TSN/HRL feed-pipeline), cost-push baskets.
- **lead_thesis:** Two distinct edges. (a) **Quarterly Grain Stocks** is a *hard count* (not a model) of corn/soy/wheat in storage — surprises here move grain prices violently and lead the input-cost channel. (b) **Prices Received** is literally the farm-gate price of the input, monthly, ahead of the processor's COGS. (c) **Potato production / price** is the *only* free read on LW's core input (potatoes aren't in WASDE). (d) **Hogs & Pigs / Cattle inventory** forecasts protein supply 2+ quarters out (the breeding-to-slaughter pipeline).
- **lead_time:** 1–3 quarters; Hogs & Pigs leads protein supply ~2–3 quarters (biological pipeline).
- **tickers:** ADM, BG, INGR (grain stocks/prices); **LW** (potato production/price — unique here); TSN, HRL (Hogs & Pigs, Cattle inventory); cost-push baskets.
- **signal_sketch:** Continuous → **`commodity_balance` / `commodity_price`.** Grain Stocks surprise = `stocks_t vs trailing-trend` z-score → signed for buyer = `−tanh(k·z)`. Potato price YoY → `signed_LW = −tanh(k·potato_px_yoy)` (cost-push bearish LW). Hogs & Pigs breeding-herd YoY → forward protein-supply signal for TSN/HRL.
- **pipeline_fit:** Continuous → reuse **NEW `commodity_balance` + `commodity_price`** (with `source='nass'`); derived signed rows → `security_sentiment(source='nass')`.
- **scores:** lead 4 · uniqueness 3 · cleanliness 4 · build_cost 4 → **composite 22**.
- **tier:** **P0**.
- **validation:** Event study around the 4 quarterly Grain Stocks releases (CAR on ADM/BG keyed to the stocks surprise); lead-lag corr of potato price YoY vs. LW gross-margin surprise (expect negative, the cleanest cost_margin test in the chapter); Hogs & Pigs herd YoY vs. TSN forward 2-qtr volume.
- **caveats:** Big, heterogeneous catalog — must pin exact `commodity_desc/statisticcat_desc/unit_desc` per series (build cost). 50k-row cap → page with `get_counts`. Prices-received series have reporting lags. Potato data is the standout-unique slice but lower frequency.

---

# P1 sources

## 7. World Bank fertilizer prices  `[P1 · 19]`  — *Chapter 0 provider*

- **id:** `wb_fertilizer` — **See Chapter 0 (World Bank "Pink Sheet" commodities) for mechanics/keys.**
- **provider:** World Bank Commodity Markets (Pink Sheet). **Ch.0 owns the fetcher.**
- **endpoint (Ch.0):** World Bank Pink Sheet monthly Excel/CSV. **Series this sector needs:** **Urea, DAP, Phosphate rock, Potassium chloride (MOP)** price indices.
- **access:** FREE, no key (per Ch.0).
- **cadence:** Monthly (Pink Sheet release, early month).
- **history:** 1960s→present.
- **measures:** $/mt fertilizer price indices.
- **mechanisms:** `cost_margin` (deep-upstream).
- **sectors:** all crop-input-dependent food (the cost flows fertilizer → crop → processor).
- **lead_thesis:** Fertilizer is the farthest-upstream input — its price leads crop production cost → next-season planting & farm price → eventual food-input cost. A multi-quarter slow-burn lead, but very early. (Lead is *long* but signal is *diffuse*, hence low uniqueness.)
- **lead_time:** 2–4 quarters (slow, diffuse).
- **tickers:** ADM, BG, INGR (grain), cost-push baskets — all indirect.
- **signal_sketch:** Continuous (Ch.0 commodity table). `fert_yoy` → weak negative tilt on grain buyers: `signed = −tanh(k·fert_yoy)·0.3` (down-weighted for diffuseness).
- **pipeline_fit:** Ch.0 commodity-price table → derived `security_sentiment(source='wb_fertilizer')`.
- **scores:** lead 3 · uniqueness 2 · cleanliness 4 · build_cost 5 → **composite 19**.
- **tier:** **P1**.
- **validation:** Lead-lag corr of fertilizer YoY (lag 6–12mo) vs. corn farm price; expect modest positive.
- **caveats:** Very diffuse / many confounders; treat as a slow macro tilt, not a stock-specific signal. Owned by Ch.0 — don't re-implement.

## 8. World Bank grains & softs prices (corn/wheat/soy/sugar/coffee/cocoa)  `[P1 · 19]`  — *Chapter 0 provider*

- **id:** `wb_grains_softs` — **See Chapter 0 (World Bank commodities) for mechanics.**
- **provider:** World Bank Commodity Markets (Pink Sheet). **Ch.0 owns the fetcher.** (USDA/WASDE #1 is the *leading* read; World Bank is the realized monthly *price* benchmark.)
- **endpoint (Ch.0):** Pink Sheet monthly. **Series this sector needs:** Maize (corn), Wheat (US HRW/SRW), Soybeans + soybean oil/meal, **Sugar (US/world)**, **Coffee (Arabica/Robusta)**, **Cocoa**, Palm oil, Rice.
- **access:** FREE, no key (per Ch.0).
- **cadence:** Monthly.
- **history:** 1960s→present.
- **measures:** $/mt or $/kg monthly commodity prices.
- **mechanisms:** `cost_margin` (buyers), `shortage_pricing` (where a name is long the commodity).
- **sectors:** grain processing, packaged food (sugar→KHC/GIS/MDLZ; cocoa/coffee→MDLZ/KDP/SJM; corn→INGR/ADM).
- **lead_thesis:** Realized commodity price YoY is the *cost* line for branded buyers; **cocoa** (MDLZ chocolate), **coffee** (KDP, SJM Folgers), **sugar** (most CPG) and **corn** (INGR) are the cleanest single-input cost links among the softs. Price leads the reported gross-margin compression by 1–2 quarters (hedge-adjusted).
- **lead_time:** 1–2 quarters.
- **tickers:** INGR (corn), MDLZ (cocoa), KDP/SJM (coffee), KHC/GIS/CAG/CPB/MDLZ (sugar).
- **signal_sketch:** Continuous (Ch.0). Per (commodity→ticker): `signed = −tanh(k·commodity_px_yoy)` for the buyer; hedge-lag the price by ~1 quarter.
- **pipeline_fit:** Ch.0 commodity-price table → derived `security_sentiment(source='wb_softs')`.
- **scores:** lead 3 · uniqueness 2 · cleanliness 4 · build_cost 5 → **composite 19**.
- **tier:** **P1** (P0 candidate for the *cocoa→MDLZ* / *coffee→KDP* single-input pairs specifically, but generic basket keeps uniqueness low).
- **validation:** Lead-lag corr of cocoa YoY vs. MDLZ gross-margin surprise; coffee YoY vs. KDP; corn YoY vs. INGR. Expect negative IC, ~1–2 quarter lead.
- **caveats:** Heavy input hedging by CPGs delays/smooths pass-through. WASDE (#1) is the *forward* version of the same info — overlaps; weight to avoid double-counting. Owned by Ch.0.

## 9. USDA FSIS Recalls & Public Health Alerts API  `[P1 · 18]`

- **id:** `usda_fsis_recalls`
- **name:** FSIS Recall & Public Health Alert API
- **provider:** USDA FSIS (Food Safety and Inspection Service)
- **endpoint:** `https://www.fsis.usda.gov/science-data/developer-resources/recall-api` (JSON, attribute-query). Also RSS: `https://www.fsis.usda.gov/news-events/news-feeds-subscriptions` / `recalls.gov/rrusda.aspx`.
- **access:** **FREE, no key.** JSON API, attribute-based querying.
- **cadence:** **Event-driven** (as recalls are posted); dated.
- **history:** Recall summaries by year; API covers recent + annual archives.
- **measures:** Per recall: date, recalling firm/establishment, product, **recall class (I/II/III)**, reason, quantity, states.
- **mechanisms:** `disruption` (dated, signed to the firm).
- **sectors:** **meat / poultry / egg products only** (FSIS jurisdiction) — TSN, HRL, PPC, and any branded meat (CAG, GIS frozen meals w/ meat).
- **lead_thesis:** A Class I (could-cause-death) meat/poultry recall is a discrete, dated, firm-specific cost + reputational shock — bearish the named producer on the day it posts, ahead of the recall cost / lost-sales hitting the quarter. Maps the establishment to a listed parent.
- **lead_time:** Days (price) → 1 quarter (cost/volume impact).
- **tickers:** TSN, HRL, PPC, CAG (and any meat/poultry firm mapped from the establishment).
- **signal_sketch:** Signed dated events → **`security_sentiment` directly.** `signed_value = −class_weight` (Class I = −1.0, II = −0.5, III = −0.2) × scale, on `recall_date`, attributed to the mapped ticker. Requires a firm/establishment→ticker map. Emit `(ticker, recall_date, source='fsis_recall', signed_value, detail)`.
- **pipeline_fit:** **Existing `security_sentiment`.**
- **scores:** lead 3 · uniqueness 4 · cleanliness 4 · build_cost 4 → **composite 18**.
- **tier:** **P1**.
- **validation:** Event study CAR(0,+5) on the recalling parent around Class I meat recalls (expect negative); test whether magnitude (recall quantity / class) scales the drift.
- **caveats:** Most recalls are small/private establishments → low map-to-listed-parent hit rate; signal fires rarely for the universe. Market reacts same-day → edge is in the *drift/volume* read, not the headline.

## 10. USDA ERS Feed Grains Database / U.S. Bioenergy Statistics (ethanol corn use)  `[P1 · 18]`

- **id:** `usda_ers_feedgrains`
- **name:** ERS Feed Grains Yearbook + U.S. Bioenergy Statistics (corn-for-ethanol)
- **provider:** USDA ERS (Economic Research Service)
- **endpoint:**
  - Feed Grains: `https://www.ers.usda.gov/data-products/feed-grains-database` (as of Jan-2026: **"Feed Grains Yearbook Tables—All Years" Excel + machine-readable CSV**; the old custom-query app/CSV was retired May-2025).
  - Bioenergy: `https://www.ers.usda.gov/data-products/us-bioenergy-statistics`
- **access:** **FREE, no key** (downloadable Excel/CSV tables).
- **cadence:** Monthly/periodic table refresh (yearbook-style).
- **history:** Long (multi-decade feed-grain series).
- **measures:** Corn supply/use incl. **food-seed-industrial use → corn-for-ethanol** (~45% of total corn use), feed use, prices.
- **mechanisms:** `volume_demand` (ethanol competes with feed for corn), `cost_margin`.
- **sectors:** corn processing (INGR, ADM), feed-cost protein (TSN, HRL).
- **lead_thesis:** Corn demand splits between feed, ethanol, and processing; a surge in ethanol corn-use tightens the corn balance → higher corn cost for INGR/feed-buyers. Ethanol demand (cross-ref EIA fuel-ethanol production, Ch.0) is a leading read on the competing-demand side of the corn balance.
- **lead_time:** 1–3 quarters.
- **tickers:** INGR, ADM (corn cost), TSN/HRL (feed cost).
- **signal_sketch:** Continuous → **`commodity_balance`.** `ethanol_corn_share` and its YoY → tilt corn-buyer signal more negative when ethanol demand rises into a tight balance.
- **pipeline_fit:** Continuous → **`commodity_balance`**; derived `security_sentiment(source='ers_feedgrains')`. Combine with EIA fuel-ethanol (Ch.0) for the demand half.
- **scores:** lead 3 · uniqueness 3 · cleanliness 3 · build_cost 3 → **composite 18**.
- **tier:** **P1**.
- **validation:** Lead-lag corr of ethanol corn-use YoY vs. corn price YoY (the competing-demand channel) and vs. INGR margin surprise.
- **caveats:** Data product was reorganized in 2025–26 (custom-query retired) — depend on the stable yearbook CSV, not the old endpoint. Largely overlaps WASDE's corn use lines; secondary/confirming signal.

## 11. openFDA food enforcement (recalls)  `[P1 · 17]`  — *Chapter 0 base provider*

- **id:** `openfda_food_enforcement` — **See Chapter 0 for openFDA base mechanics/rate limits.**
- **provider:** FDA (openFDA). **Ch.0 owns the openFDA base client.**
- **endpoint:** `https://api.fda.gov/food/enforcement.json` (attribute search; `classification`, `recalling_firm`, `recall_initiation_date`, `product_description`, `status`).
- **access:** FREE (no key for low volume; free key for higher limits — per Ch.0).
- **cadence:** Updated **weekly**; events dated to `recall_initiation_date`.
- **history:** 2004→present (RES; field set richer post-Jun-2012).
- **measures:** Food (non-meat/poultry/egg) recalls: **classification (I/II/III)**, recalling firm, product, reason, distribution.
- **mechanisms:** `disruption` (dated, firm-signed).
- **sectors:** packaged food, beverage, ingredients — the FDA-jurisdiction side that FSIS (#9) doesn't cover (GIS, K, KHC, CAG, CPB, MDLZ, KDP, SJM, POST, FLO, MKC, INGR, ADM, LW frozen).
- **lead_thesis:** Same disruption logic as FSIS but for the *FDA-regulated* food universe (cereal, snacks, beverages, ingredients) — a dated Class I recall signed to a listed CPG, bearish on post date, ahead of cost/lost-sales in the quarter.
- **lead_time:** Days → 1 quarter.
- **tickers:** GIS, K, KHC, CAG, CPB, MDLZ, KDP, SJM, POST, FLO, MKC, INGR, ADM, LW (firm→ticker map).
- **signal_sketch:** Signed dated events → **`security_sentiment`** (shared with Ch.0's openFDA work). `signed_value = −class_weight` on `recall_initiation_date`, attributed via recalling-firm→ticker map.
- **pipeline_fit:** **Existing `security_sentiment`**, via Ch.0's openFDA client.
- **scores:** lead 3 · uniqueness 3 · cleanliness 4 · build_cost 4 → **composite 17**.
- **tier:** **P1**.
- **validation:** Event study CAR(0,+5) on the recalling CPG around Class I food recalls; test brand-criticality weighting.
- **caveats:** Recalling firm is often a contract manufacturer / private label, not the listed brand owner → mapping is lossy. Owned by Ch.0 base — coordinate the firm→ticker map. Most recalls are immaterial to a large diversified CPG.

## 12. Census trade — food HS codes (imports/exports)  `[P1 · 16]`  — *Chapter 0 provider*

- **id:** `census_food_trade` — **See Chapter 0 (Census trade API) for mechanics/key.**
- **provider:** US Census Bureau International Trade. **Ch.0 owns the fetcher.**
- **endpoint (Ch.0):** Census trade API. **HS chapters this sector needs:** **02 (meat), 04 (dairy/eggs), 09 (coffee/tea/spices→MKC), 10 (cereals), 12 (oilseeds), 15 (fats/oils), 17 (sugar), 18 (cocoa→MDLZ), 20 (preserved veg/fruit).**
- **access:** FREE, free key (per Ch.0).
- **cadence:** Monthly (trade data ~5–6wk lag).
- **history:** Decades.
- **measures:** Import/export value & quantity by HS code & country.
- **mechanisms:** `volume_demand`, `shortage_pricing` (import-dependence).
- **sectors:** import-dependent inputs — cocoa (MDLZ), coffee (KDP/SJM/MKC spices), sugar.
- **lead_thesis:** For 100%-imported inputs (cocoa, coffee, some sugar), import *volume/value* flow is a physical read on supply availability and landed cost ahead of the quarter; a sharp drop in cocoa imports signals scarcity → cost-push MDLZ.
- **lead_time:** 1–2 quarters (plus the ~6wk reporting lag).
- **tickers:** MDLZ (cocoa ch.18), KDP/SJM/MKC (coffee/spices ch.09), sugar buyers.
- **signal_sketch:** Continuous → **import-flow fact table** (Ch.0-shared). `import_qty_yoy` per HS→ticker; cost/scarcity tilt.
- **pipeline_fit:** Ch.0 trade-flow table → derived `security_sentiment(source='census_food')`.
- **scores:** lead 2 · uniqueness 3 · cleanliness 3 · build_cost 4 → **composite 16**.
- **tier:** **P1**.
- **validation:** Lead-lag corr of cocoa import value YoY vs. MDLZ COGS/margin; check the price (Ch.0 WB cocoa) already captures most of it.
- **caveats:** ~6-week reporting lag erodes the lead; price (WB softs #8) usually carries the same info sooner. Owned by Ch.0. Aggregate national flow ≠ a single firm's sourcing.

---

# P2 sources

## 13. NOAA / US Drought Monitor  `[P2 · 13]`  — *Chapter 0 provider*

- **id:** `noaa_drought` — **See Chapter 0 (NOAA) for mechanics.**
- **provider:** NOAA / USDM (US Drought Monitor). **Ch.0 owns the fetcher.**
- **endpoint (Ch.0):** USDM / NOAA drought API by region. **What this sector needs:** drought severity over the Corn Belt / Plains / California Central Valley (potatoes/specialty).
- **access:** FREE, no key (per Ch.0).
- **cadence:** Weekly (USDM Thursday release).
- **history:** 2000→present (USDM).
- **measures:** Drought category (D0–D4) by county/region.
- **mechanisms:** `shortage_pricing` (deep-upstream weather → crop stress).
- **sectors:** all crop inputs (very diffuse).
- **lead_thesis:** Corn-Belt drought severity is an *early-early* read on crop stress → it feeds Crop Progress condition (#4) → WASDE (#1). Earliest but most diffuse/noisy in the chain; mostly subsumed by Crop Progress.
- **lead_time:** Weeks ahead of Crop Progress; very noisy.
- **tickers:** ADM/BG/INGR + cost-push baskets (all indirect).
- **signal_sketch:** Continuous → drought-index series (Ch.0). Corn-Belt D2+ area % → weak bullish-grain-price tilt; mostly a *confirming* input to #4.
- **pipeline_fit:** Ch.0 weather table → optional derived `security_sentiment(source='noaa_drought')`, low weight.
- **scores:** lead 2 · uniqueness 2 · cleanliness 3 · build_cost 4 → **composite 13**.
- **tier:** **P2**.
- **validation:** Corr of Corn-Belt drought area vs. subsequent Crop Progress good+excellent decline (sanity, not a direct trade).
- **caveats:** Almost entirely subsumed by Crop Progress (#4), which is closer to the crop outcome. Keep only as an early-warning overlay, never a standalone signal. Owned by Ch.0.

---

## Cross-reference tables

### Sector × Source (✓ = primary, ○ = secondary/indirect)

| Source \ Sector | Eggs (CALM) | Poultry/Turkey (TSN,PPC,HRL) | Protein beef/pork (TSN,HRL,CAG) | Grain proc (ADM,BG,INGR) | Frozen potato (LW) | Dairy | Packaged-food baskets (GIS,K,KHC,CAG,CPB,SJM,MDLZ,KDP,POST,FLO,MKC) |
|---|---|---|---|---|---|---|---|
| 1 WASDE | ○ | ○ | ○ | ✓ | | ○ | ○ |
| 2 Cold Storage | | ✓ | ✓ | | ○ | ○ | ○ |
| 3 APHIS HPAI | ✓ | ✓ | | | | | ○ |
| 4 Crop Progress | | ○ | ○ | ✓ | | | ○ |
| 5 AMS Market News | ✓ | ✓ | ✓ | | | ✓ | |
| 6 NASS QuickStats | ○ | ○ | ✓ | ✓ | ✓ | ○ | ○ |
| 7 WB fertilizer | | | | ○ | ○ | | ○ |
| 8 WB grains/softs | | ○ | ○ | ✓ | | | ✓ |
| 9 FSIS recalls | | ✓ | ✓ | | | | ○ |
| 10 ERS feed/ethanol | | ○ | ○ | ✓ | | | |
| 11 openFDA food | | | | ○ | ○ | | ✓ |
| 12 Census food trade | | | | ○ | | | ✓ |
| 13 NOAA drought | | | | ○ | ○ | | ○ |

### Mechanism × Source

| Source | cost_margin | shortage_pricing | volume_demand | disruption |
|---|---|---|---|---|
| 1 WASDE | ✓ | ✓ | ✓ | |
| 2 Cold Storage | | ○ | ✓ | |
| 3 APHIS HPAI | ○ (buyer) | ✓ | | ✓ |
| 4 Crop Progress | ✓ | ✓ | | |
| 5 AMS Market News | ✓ | ✓ | ○ | |
| 6 NASS QuickStats | ✓ | ✓ | ✓ | |
| 7 WB fertilizer | ✓ | | | |
| 8 WB grains/softs | ✓ | ○ | | |
| 9 FSIS recalls | | | | ✓ |
| 10 ERS feed/ethanol | ✓ | | ✓ | |
| 11 openFDA food | | | | ✓ |
| 12 Census food trade | ○ | ✓ | ✓ | |
| 13 NOAA drought | | ✓ | | |

---

## Implementation notes (for the eventual loader builder — not built here)

- **New fact tables proposed** (sketch only; pipeline-fit per source above):
  - `commodity_balance(commodity, report_date, marketing_year, production, total_supply, total_use, ending_stocks, stocks_to_use, season_avg_price, source)` — WASDE / NASS / ERS / Cold Storage.
  - `commodity_price(commodity, report_slug, price_date, region, price, unit, source)` — AMS cash prices not on World Bank.
  - `crop_condition(commodity, week_ending, state, pct_good_excellent, progress_pct, cond_anomaly)` — Crop Progress.
  - `disease_detections(disease, confirm_date, state, county, flock_type, birds_affected, source)` — APHIS HPAI audit trail.
  - Signed dated events (HPAI, FSIS, openFDA) write directly to existing **`security_sentiment(ticker, date, source, signed_value, detail)`**.
- **One free key** (NASS QuickStats, instant email) unlocks #2, #4, #6. AMS MARS needs a free MyMarketNews account for a Basic-Auth key. Everything else is keyless. World Bank / openFDA base / Census / NOAA are **Chapter 0**'s — reuse their clients.
- **Sign discipline is the highest-risk part:** the same physical shock is *bullish a supplier* and *bearish a buyer* (HPAI→CALM up / egg-buyers down; grain-tightness→price-taker up / processor down). Every commodity→ticker mapping must carry an explicit buyer/seller flag.
- **Upgrade ceiling (paid, one line):** Gro Intelligence / commodity terminals (Bloomberg, S&P Global Platts, Urner Barry egg/meat prices) give cleaner real-time cash prices + consensus WASDE estimates — but the free USDA/World Bank stack above covers ~all of the *leading* public information.
