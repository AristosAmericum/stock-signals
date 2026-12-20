# Chapter 1 — Beauty / Hygiene Products

Free/public **supply-chain condition** sources that LEAD price moves for US-listed
beauty and personal-care names. The pivot from Congress data (no edge) is toward
input-cost margin pressure, discrete regulatory/import disruptions, and import-flow
volume that leads the modeled quarter.

## Pure-play universe (anchor tickers)

Mapped to how diluted each name is — we weight signals toward the clean pure-plays.

| Ticker | Name | Purity | Notes for signal mapping |
|---|---|---|---|
| **EL** | Estée Lauder | **clean pure-play** (prestige skincare/makeup/fragrance) | Best margin-surprise read on fragrance + skincare inputs; heavy import exposure (Asia, Europe). |
| **ELF** | e.l.f. Beauty | **clean pure-play** (mass color cosmetics) | ~near-100% sourced/imported from China → most exposed to import alerts / HS3304 import-cost + tariffs. |
| **COTY** | Coty | **clean pure-play** (mass + prestige fragrance/cosmetics) | Fragrance-heavy → best read on fragrance/essential-oil + ethanol inputs. |
| **IPAR** | Inter Parfums | **clean pure-play** (fragrance only) | Purest fragrance read; ethanol + essential-oil + PET/glass packaging. |
| **CL** | Colgate-Palmolive | mostly pure (oral/personal/home care; ~20% Hill's pet) | Palm-oil surfactants (soap/toothpaste), TiO2; some pet-food dilution. |
| **PG** | Procter & Gamble | **diversified** (beauty + grooming + fabric + baby + health) | Big but diffuse; surfactants (palm), fluff pulp (Pampers/Always), resin. Use as macro confirm, not clean. |
| **KMB** | Kimberly-Clark | mostly pure tissue/personal-care (Huggies, Kleenex, Kotex) | **Best fluff/wood-pulp read** — pulp is the dominant COGS line. |
| **EPC** | Edgewell | clean-ish (Schick razors, Wet Ones, sun/skin care) | Resin + steel + palm; small-cap, thin liquidity. |
| **HELE** | Helen of Troy | **diversified** (Beauty+Wellness segment is one of two; OXO/Hydro Flask housewares) | Half housewares → noisy; treat beauty signals as partial. |

**Thesis.** Beauty/hygiene COGS is dominated by a handful of public commodities —
**palm oil & surfactants, wood/fluff pulp, fragrance/essential oils, ethanol,
titanium dioxide, packaging resin/PET**. These move on monthly cadence and lead
reported gross-margin surprises by 1–2 quarters (companies hedge/contract forward,
so the pass-through is delayed and *predictable*). Layered on top: discrete dated
disruptions from **FDA cosmetics regulation** (recalls, import alerts, import
refusals) that are signed by winner/loser, and **US import-flow** (HS3303–3307 /
3401, owned by Chapter 0) that leads modeled sell-through for the import-dependent
names (ELF, EL).

**Mechanism legend:** `cost_margin` (rising input → bearish the buyer) ·
`shortage_pricing` (scarcity → bullish supplier/substitute) · `volume_demand`
(physical flow leads sell-through) · `disruption` (discrete dated shocks, signed).

**Chapter 0 dependencies (referenced, not re-documented):** FRED (`fred.stlouisfed.org`,
free-key) for all PPI/commodity series below; US Census International Trade API
(`api.census.gov/data/timeseries/intltrade/imports/hs`, free-key) for HS-code import
flow; World Bank "Pink Sheet" as a palm-oil cross-check; openFDA base
(`api.fda.gov`, no-key, 1000/call). This chapter cites the *specific* series each
beauty signal needs.

---

# Registry (sorted P0 → P2)

## P0 — `fragrance_perfume_ppi` — Synthetic Flavor & Perfume Materials PPI

- **id:** `fragrance_perfume_ppi`
- **name:** PPI — Synthetic Organic Chemicals for Use as Flavor and Perfume Materials
- **provider:** US BLS via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/WPU061403997` · API: `https://api.stlouisfed.org/fred/series/observations?series_id=WPU061403997`
- **access:** free-key: FRED API key (instant, fred.stlouisfed.org/docs/api/api_key.html)
- **cadence:** monthly (BLS PPI release ~mid-month, ref prior month)
- **history:** index base Dec 2007=100; series back to ~2007
- **measures:** producer price index for synthetic aroma chemicals (the core fragrance input)
- **mechanisms:** cost_margin
- **sectors:** beauty (fragrance), personal-care
- **lead_thesis:** Fragrance is the single biggest variable input for IPAR/COTY and a
  material one for EL. Aroma-chemical PPI moves before contracted prices flow into
  COGS; YoY spikes precede fragrance-house gross-margin compression by ~1–2 quarters.
- **lead_time:** 1–2 quarters
- **tickers:** IPAR, COTY, EL
- **signal_sketch:** raw monthly index → 12-month YoY% → z-score over trailing 5y →
  **negate** (rising cost = bearish buyer). Emit per-ticker, scaled by fragrance COGS
  weight (IPAR 1.0, COTY 0.7, EL 0.4). Clip to [-1,1].
- **pipeline_fit:** NEW fact table `input_cost_series` (continuous; see schema note below).
- **scores:** lead 4 · uniqueness 5 · cleanliness 4 · build_cost 5
- **composite:** 2*4 + 2*5 + 4 + 5 = **27** → **P0**
- **validation:** lead-lag corr of WPU061403997 YoY (lag 0–3 q) vs IPAR/COTY reported
  gross-margin surprise (actual − consensus); event window: large positive YoY moves
  vs forward 60-day return of the fragrance basket.
- **caveats:** captures *synthetic* aroma chemicals only (naturals tracked separately
  by `essential_oils_ppi`); narrow obscure series → minimal market attention (high
  uniqueness) but also thinner liquidity in the signal.

## P0 — `fluff_wood_pulp_ppi` — Wood / Fluff Pulp PPI (KMB read)

- **id:** `fluff_wood_pulp_ppi`
- **name:** PPI — Pulp, Paper & Allied Products: Wood Pulp
- **provider:** US BLS via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/WPU0911` (commodity) · `WPU091105` (sub) · `https://api.stlouisfed.org/fred/series/observations?series_id=WPU0911`
- **access:** free-key: FRED API key
- **cadence:** monthly (BLS PPI release)
- **history:** WPU0911 back to 1926; WPU091105 from 2006
- **measures:** producer price index for wood pulp (proxy for fluff pulp, the dominant tissue/diaper input)
- **mechanisms:** cost_margin
- **sectors:** hygiene (tissue, diapers, fem-care)
- **lead_thesis:** Pulp is the #1 COGS line for KMB and a large one for PG (Pampers,
  Always, Charmin via P&G is sold but fluff still relevant for grooming/baby). Pulp PPI
  YoY leads KMB gross-margin direction by ~1–2 quarters; management explicitly guides
  on pulp cost.
- **lead_time:** 1–2 quarters
- **tickers:** KMB, PG
- **signal_sketch:** monthly index → YoY% → z-score (trailing 5y) → **negate** → scale by
  pulp COGS weight (KMB 1.0, PG 0.4). Clip [-1,1].
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 4 · uniqueness 4 · cleanliness 5 · build_cost 5
- **composite:** 8 + 8 + 5 + 5 = **26** → **P0**
- **validation:** lead-lag corr pulp-YoY vs KMB gross-margin surprise; IC of negated
  z-score vs KMB forward 90-day return.
- **caveats:** wood pulp ≠ fluff pulp exactly (fluff is a premium southern-softwood
  grade); WPU0911 is a good directional proxy but level diverges. Cross-check vs
  Chapter 0 World Bank pulp if available.

## P0 — `fda_cosmetic_recall_enforcement` — openFDA Cosmetic / Enforcement Events

- **id:** `fda_cosmetic_recall_enforcement`
- **name:** openFDA Cosmetic adverse-event + enforcement (recall) reports
- **provider:** openFDA (Chapter 0 base provider `api.fda.gov`)
- **endpoint:** `https://api.fda.gov/cosmetic/event.json` (CAERS adverse events) · enforcement/recalls via `https://api.fda.gov/food/enforcement.json?search=product_type:Cosmetics` (cosmetics ride the food RES feed) · docs `https://open.fda.gov/apis/cosmetic/`
- **access:** free (no key; optional key raises rate limit; 1000/call max)
- **cadence:** event-driven; openFDA refresh ~weekly
- **history:** cosmetic event data ~2004–present (some records back to 2001); enforcement/RES 2004–present
- **measures:** counts + product/brand of adverse-event reports and recall classifications, by date
- **mechanisms:** disruption
- **sectors:** beauty, personal-care
- **lead_thesis:** A cosmetic recall or adverse-event cluster on a named brand is a
  discrete dated shock — bearish the owning ticker (sell-through hit, remediation cost,
  reputational), occasionally bullish a clean competitor. Surfaces in the public feed
  before/around the news cycle.
- **lead_time:** days–weeks (event)
- **tickers:** EL, ELF, COTY, CL, PG (brand→ticker map needed); a recall is signed −1 for owner
- **signal_sketch:** for each dated event, resolve product/brand → owning ticker (curated
  brand map; EDGAR resolver as fallback). Recall/Class-I = −1.0, Class-II = −0.6,
  adverse-event cluster (count z-score > 2 over trailing window) = −0.4. Decay over ~30
  trading days. Clean rival of a recalled product optionally +0.2.
- **pipeline_fit:** EXISTING `security_sentiment` (ticker, date, source=`openfda_cosmetic`, signed_value, detail=event JSON).
- **scores:** lead 4 · uniqueness 5 · cleanliness 4 · build_cost 4
- **composite:** 8 + 10 + 4 + 4 = **26** → **P0**
- **validation:** event-study CAR around recall dates for the owning ticker (−5..+20d);
  check that signed_value precedes the price drift, not lags it.
- **caveats:** brand→ticker mapping is the hard part (private labels, multi-owner brands);
  adverse-event reports are noisy and consumer-submitted (use counts/z-score, not raw);
  cosmetics recalls are still mostly voluntary pre-MoCRA-GMP, so volume is modest.

## P0 — `palm_oil_global_price` — Palm Oil price (surfactant feedstock)

- **id:** `palm_oil_global_price`
- **name:** Global price of Palm Oil
- **provider:** IMF via FRED (Chapter 0 provider; World Bank Pink Sheet cross-check)
- **endpoint:** `https://fred.stlouisfed.org/series/PPOILUSDM` · API `https://api.stlouisfed.org/fred/series/observations?series_id=PPOILUSDM`
- **access:** free-key: FRED API key
- **cadence:** monthly (IMF Primary Commodity Prices)
- **history:** USD/metric ton, monthly, multi-decade
- **measures:** global benchmark palm-oil price (feedstock for surfactants, fatty acids, glycerin, soap)
- **mechanisms:** cost_margin
- **sectors:** hygiene (soap/cleansers), personal-care
- **lead_thesis:** Palm oil and its derivatives (lauryl sulfates, fatty alcohols,
  glycerin) are the surfactant backbone of soaps, body wash, shampoo, toothpaste. Palm
  price YoY leads CL/PG personal-care input cost; a commodity-market price (vs a PPI) so
  it leads even the PPI.
- **lead_time:** 1–3 quarters (commodity leads PPI leads COGS)
- **tickers:** CL, PG, EPC
- **signal_sketch:** monthly USD/ton → YoY% → z-score (5y) → **negate** → scale (CL 0.7,
  PG 0.5, EPC 0.4). Pair with `surfactant_soap_ppi` for confirmation. Clip [-1,1].
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 5 · uniqueness 3 · cleanliness 3 · build_cost 5
- **composite:** 10 + 6 + 3 + 5 = **24** → **P0**
- **validation:** lead-lag palm-YoY (lag 1–3q) vs CL/PG gross-margin surprise; IC vs
  CL forward 90-day return.
- **caveats:** palm is a watched ag commodity (lower uniqueness); pass-through is diluted
  across many SKUs and hedged; multiple end-uses (food) add noise — pair with the
  soap/surfactant PPI for the cosmetics-specific cut.

## P0 — `cosmetics_import_price_naics` — Import Price Index, Soap/Cosmetics Mfg

- **id:** `cosmetics_import_price_naics`
- **name:** Import Price Index (NAICS 3256): Soap, Cleaning Compound & Toilet Preparation Mfg
- **provider:** US BLS International Price Program via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/IZ3256` (import) · `IY3256` (export) · API `https://api.stlouisfed.org/fred/series/observations?series_id=IZ3256`
- **access:** free-key: FRED API key
- **cadence:** monthly (BLS Import/Export Price Indexes release)
- **history:** index base Dec 2021=100; NAICS MPI series from ~2005
- **measures:** price index of imported finished cosmetics/soap/toiletries
- **mechanisms:** cost_margin, disruption
- **sectors:** beauty, hygiene
- **lead_thesis:** ELF imports nearly all finished product (China); EL imports heavily.
  Rising import prices (incl. tariff/FX pass-through) compress the import-dependent
  names' landed-cost margin before it shows in reported COGS — a *finished-goods* import
  cost, more direct than raw-commodity PPIs.
- **lead_time:** 1–2 quarters
- **tickers:** ELF, EL, COTY
- **signal_sketch:** monthly index → YoY% → z-score → **negate** → scale by import
  dependence (ELF 1.0, EL 0.6, COTY 0.4). Clip [-1,1].
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 4 · uniqueness 4 · cleanliness 3 · build_cost 5
- **composite:** 8 + 8 + 3 + 5 = **24** → **P0**
- **validation:** lead-lag IZ3256 YoY vs ELF gross-margin surprise; event-study around
  tariff-announcement months (sharp index jumps) vs ELF forward return.
- **caveats:** NAICS 3256 bundles soap + cleaning + cosmetics (some dilution); captures
  imported finished goods, not the domestic producer's own raw inputs.

## P0 — `cosmetics_imports_hs3304` — US Census imports, HS 3303–3307 / 3401

- **id:** `cosmetics_imports_hs3304`
- **name:** US imports of perfume/cosmetics (HS 3303–3307) & soap (HS 3401)
- **provider:** US Census Bureau International Trade API (Chapter 0 provider)
- **endpoint:** `https://api.census.gov/data/timeseries/intltrade/imports/hs?get=I_COMMODITY,GEN_VAL_MO,GEN_QY1_MO&I_COMMODITY=3304&time=2026-01` (vary HS 3303/3305/3306/3307/3401)
- **access:** free-key: Census API key (instant, api.census.gov/data/key_signup.html)
- **cadence:** monthly (Census FT900 release, ~5 weeks after month-end)
- **history:** monthly 2010–present (HS detail)
- **measures:** customs value + quantity of imported cosmetics/soap by HS chapter
- **mechanisms:** volume_demand, disruption
- **sectors:** beauty, hygiene
- **lead_thesis:** Physical import flow of finished cosmetics leads US sell-through and
  the modeled quarter for import-dependent names — a rising import quantity foreshadows
  inventory build / demand; a collapse foreshadows a soft quarter. Also catches discrete
  supply disruptions (port, tariff, China shutdown).
- **lead_time:** 1 quarter (flow leads reported revenue)
- **tickers:** ELF, EL (importers); supplier-substitution read for domestic PG/CL
- **signal_sketch:** monthly import quantity (HS3304 for makeup/skincare, 3303 perfume) →
  YoY% → z-score → **positive** for importer demand (rising flow = bullish ELF
  near-term) but flip to disruption-sign on a >2σ *collapse*. Scale ELF 1.0, EL 0.6.
- **pipeline_fit:** NEW `import_flow` fact table (ticker-agnostic by HS; mapped to tickers
  on read) — see schema note.
- **scores:** lead 4 · uniqueness 4 · cleanliness 3 · build_cost 4
- **composite:** 8 + 8 + 3 + 4 = **23** → **P0**
- **validation:** lead-lag HS3304 import-qty YoY vs ELF reported net-sales surprise;
  IC of import-flow z vs ELF forward 90-day return.
- **caveats:** HS chapter doesn't split by company; import value mixes price+volume (use
  quantity series for true volume); Census revises; tariff front-loading distorts.

## P0 — `fda_cosmetic_import_alerts` — FDA Cosmetics Import Alerts (DWPE)

- **id:** `fda_cosmetic_import_alerts`
- **name:** FDA Import Alerts, Industry 53 (Cosmetics) — Detention Without Physical Exam
- **provider:** FDA (accessdata.fda.gov; Chapter 0 has no openFDA endpoint for this)
- **endpoint:** `https://www.accessdata.fda.gov/cms_ia/industry_53.html` (scrape) · examples IA 53-06 / 53-17 / 53-21
- **access:** free (no key; HTML scrape — no API)
- **cadence:** event (alerts published/updated irregularly; pages dated)
- **history:** current red/green-list state; revision dates on each alert
- **measures:** which firms/countries/products are flagged for detention (DWPE) on cosmetics
- **mechanisms:** disruption
- **sectors:** beauty, hygiene
- **lead_thesis:** A new import alert on a cosmetic firm/country chokes that supply lane —
  bearish a US name sourcing there, occasionally bullish a domestically-sourced rival.
  Discrete, dated, signable.
- **lead_time:** weeks (lane chokes before quarterly impact)
- **tickers:** ELF (China-sourced) primary; map flagged firm→ticker when a known supplier
- **signal_sketch:** diff the red-list over time; new firm/country addition relevant to a
  ticker's sourcing → −0.5 with ~30-day decay; broad China-cosmetics alert → small −0.2
  to ELF. EDGAR/curated supplier map to resolve firm→US buyer.
- **pipeline_fit:** EXISTING `security_sentiment` (source=`fda_import_alert`).
- **scores:** lead 4 · uniqueness 5 · cleanliness 3 · build_cost 2
- **composite:** 8 + 10 + 3 + 2 = **23** → **P0**
- **validation:** event-study CAR around alert revision dates for mapped tickers; sanity
  vs whether the alert names a known supplier of the ticker.
- **caveats:** brittle HTML scrape (no API); firm→public-buyer mapping is sparse and
  manual; most alerts hit private importers, not the public names directly — signal is
  occasional but high-uniqueness when it fires.

## P1 — `surfactant_soap_ppi` — Soap & Detergent Mfg PPI

- **id:** `surfactant_soap_ppi`
- **name:** PPI — Soap & Other Detergent Manufacturing
- **provider:** US BLS via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/PCU3256113256111` (commercial soaps) · `PCU32561132561146` (household detergents) · API via `api.stlouisfed.org/fred`
- **access:** free-key: FRED API key
- **cadence:** monthly
- **history:** various base years (Jun 1983=100 etc.); multi-decade
- **measures:** producer price index for soap/detergent output (downstream of palm/surfactant)
- **mechanisms:** cost_margin
- **sectors:** hygiene, personal-care
- **lead_thesis:** Mid-stream confirmation of palm/surfactant cost pass-through into the
  soap/cleanser category that feeds CL/PG/EPC. Use as a confirm filter on `palm_oil_global_price`.
- **lead_time:** ~1 quarter
- **tickers:** CL, PG, EPC
- **signal_sketch:** monthly index → YoY% → z-score → **negate** → scale (CL 0.6, PG 0.4,
  EPC 0.3). Confluence boost when sign agrees with palm signal.
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 3 · uniqueness 3 · cleanliness 3 · build_cost 5
- **composite:** 6 + 6 + 3 + 5 = **20** → **P1**
- **validation:** lead-lag PPI YoY vs CL gross-margin surprise; confirm it lags palm
  commodity by ~1 q (chain ordering check).
- **caveats:** more coincident than the upstream commodity (lower lead); industry output
  index, not a clean single-ticker read.

## P0 — `ethanol_alcohol_ppi` — Ethyl Alcohol Mfg PPI (fragrance solvent)

- **id:** `ethanol_alcohol_ppi`
- **name:** PPI — Ethyl Alcohol Manufacturing
- **provider:** US BLS via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/PCU325193325193` · `PCU3251933251930` · API via `api.stlouisfed.org/fred`
- **access:** free-key: FRED API key
- **cadence:** monthly
- **history:** multi-decade; recent base year
- **measures:** producer price index for ethyl alcohol (the carrier solvent in perfume/EDP)
- **mechanisms:** cost_margin
- **sectors:** beauty (fragrance)
- **lead_thesis:** Perfume/EDP is mostly denatured ethanol by volume — a real input for
  IPAR/COTY. Ethanol PPI YoY leads fragrance COGS, complementary to aroma-chemical cost.
- **lead_time:** ~1 quarter
- **tickers:** IPAR, COTY, EL
- **signal_sketch:** monthly index → YoY% → z-score → **negate** → scale (IPAR 0.6, COTY
  0.5, EL 0.3). Clip [-1,1].
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 3 · uniqueness 4 · cleanliness 3 · build_cost 5
- **composite:** 6 + 8 + 3 + 5 = **22** → **P0**
- **validation:** lead-lag ethanol-YoY vs IPAR gross-margin surprise; IC vs fragrance
  basket forward return.
- **caveats:** ethanol price is driven mostly by fuel/corn, not cosmetics demand (exo
  noise); only a fraction of fragrance COGS.

## P0 — `essential_oils_ppi` — Essential Oils / Other Chemical Preparations PPI

- **id:** `essential_oils_ppi`
- **name:** PPI — All Other Chemical Preparations, incl. Essential Oils
- **provider:** US BLS via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/WPU06790999` · API via `api.stlouisfed.org/fred`
- **access:** free-key: FRED API key
- **cadence:** monthly
- **history:** index base Jun 1985=100; multi-decade
- **measures:** producer price index covering essential oils (natural fragrance/cosmetic input)
- **mechanisms:** cost_margin, shortage_pricing
- **sectors:** beauty (natural fragrance, skincare actives)
- **lead_thesis:** Naturals complement synthetic aroma chemicals; a spike (e.g., crop
  failure in a botanical) signals scarcity → bearish naturals-heavy formulators (EL,
  IPAR prestige), and can be a shortage-pricing tell. Captures the natural side
  `fragrance_perfume_ppi` misses.
- **lead_time:** 1–2 quarters
- **tickers:** EL, IPAR, COTY
- **signal_sketch:** monthly index → YoY% → z-score → **negate** for buyers; flag the >2σ
  spikes as shortage_pricing events. Scale (EL 0.5, IPAR 0.6, COTY 0.4).
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 3 · uniqueness 4 · cleanliness 3 · build_cost 5
- **composite:** 6 + 8 + 3 + 5 = **22** → **P0**
- **validation:** lead-lag YoY vs prestige-skincare/fragrance gross-margin surprise; check
  spike months vs forward returns.
- **caveats:** broad "all other chemical preparations" bucket — essential oils are only
  part of it (diluted); coarse proxy.

## P2 — `titanium_dioxide_ppi` — Titanium Pigments PPI

- **id:** `titanium_dioxide_ppi`
- **name:** PPI — Chemicals & Allied Products: Titanium Pigments
- **provider:** US BLS via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/WPU06220209` · API via `api.stlouisfed.org/fred`
- **access:** free-key: FRED API key
- **cadence:** monthly
- **history:** index base 1982=100; multi-decade
- **measures:** producer price index for TiO2 pigment (whitener/opacifier in cosmetics, toothpaste, sunscreen)
- **mechanisms:** cost_margin
- **sectors:** beauty (color cosmetics, sunscreen), hygiene (toothpaste)
- **lead_thesis:** TiO2 is the whitener in foundation/powder/toothpaste/sunscreen — a real
  but small input. YoY moves nudge CL (toothpaste), ELF/EL (cosmetics) margins.
- **lead_time:** ~1 quarter
- **tickers:** CL, ELF, EL
- **signal_sketch:** monthly index → YoY% → z-score → **negate** → small scale (CL 0.3,
  ELF 0.3, EL 0.2). Clip [-1,1].
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 3 · uniqueness 3 · cleanliness 2 · build_cost 5
- **composite:** 6 + 6 + 2 + 5 = **19** → **P1**
- **validation:** lead-lag YoY vs CL/ELF gross-margin surprise (expect weak — small COGS share).
- **caveats:** TiO2 is dominated by paint/coatings demand, not cosmetics — mostly exo
  noise; tiny share of beauty COGS → low signal weight.

## P2 — `packaging_resin_pet_ppi` — Plastics Resin / PET PPI (packaging)

- **id:** `packaging_resin_pet_ppi`
- **name:** PPI — Plastics Material & Resin Manufacturing
- **provider:** US BLS via FRED (Chapter 0 provider)
- **endpoint:** `https://fred.stlouisfed.org/series/PCU325211325211` · packaging `PCU3261993261994` · API via `api.stlouisfed.org/fred`
- **access:** free-key: FRED API key
- **cadence:** monthly
- **history:** PCU325211325211 from 1976; multi-decade
- **measures:** producer price index for plastic resin / plastic packaging (oil-linked)
- **mechanisms:** cost_margin
- **sectors:** beauty, hygiene (bottles, caps, tubes, pumps)
- **lead_thesis:** Packaging resin (oil-linked) is a small but universal cost across all
  beauty/hygiene names — a broad macro nudge, not a clean per-ticker signal.
- **lead_time:** ~1 quarter
- **tickers:** PG, CL, KMB, ELF, EL, COTY, IPAR (diffuse)
- **signal_sketch:** monthly index → YoY% → z-score → **negate** → small uniform scale
  (~0.2) across the sector basket. Clip [-1,1].
- **pipeline_fit:** NEW `input_cost_series`.
- **scores:** lead 3 · uniqueness 2 · cleanliness 1 · build_cost 5
- **composite:** 6 + 4 + 1 + 5 = **16** → **P1**
- **validation:** lead-lag resin-YoY vs sector basket gross-margin surprise (expect weak/diffuse).
- **caveats:** affects the whole economy (lowest uniqueness, fully diffuse cleanliness);
  packaging is a small COGS share; oil-linked so co-moves with everything → confirm-only.

## P2 — `retail_social_proxy` — Free retail/social demand proxy

- **id:** `retail_social_proxy`
- **name:** Free demand proxy (Google Trends / Reddit beauty subs)
- **provider:** Google Trends (no official key) / Reddit API (free-key)
- **endpoint:** Google Trends (unofficial `pytrends`) · Reddit `https://oauth.reddit.com` (free app)
- **access:** free / free-key: Reddit app credentials (instant); Google Trends unofficial
- **cadence:** daily/weekly
- **history:** Trends back to 2004 (relative); Reddit live + limited archive
- **measures:** search/mention volume for beauty brands as a demand/sentiment proxy
- **mechanisms:** volume_demand
- **sectors:** beauty (consumer-facing brands)
- **lead_thesis:** For viral, consumer-driven names (ELF, e.l.f./Rhode, prestige hero
  products) search/social interest can lead reported sell-through. Weak, noisy, but free.
- **lead_time:** weeks (soft)
- **tickers:** ELF, EL (hero brands)
- **signal_sketch:** weekly brand search index → YoY% / z-score → **positive** small
  weight (ELF 0.3). Treat as a tie-breaker, not standalone.
- **pipeline_fit:** EXISTING `security_sentiment` (source=`retail_proxy`).
- **scores:** lead 3 · uniqueness 2 · cleanliness 2 · build_cost 3
- **composite:** 6 + 4 + 2 + 3 = **15** → **P1**
- **validation:** IC of brand-search z vs ELF forward 30-day return; lead-lag vs reported
  net-sales surprise.
- **caveats:** Google Trends has no official API (ToS-grey, brittle); relative not
  absolute; brand≠ticker (one ticker, many brands); heavy noise.

> **Upgrade ceiling (single aside):** paid alt-data — credit/debit-card panels (Bloomberg
> Second Measure, Earnest), Nielsen/IRI/Circana retail scanner, and Customs bill-of-lading
> feeds (ImportGenius/Panjiva) — give the *cleanest* volume_demand and per-company import
> lead, but all are paid and out of scope here.

---

## Fact-table schema notes (sketch only — not implemented)

Most beauty signals are **continuous monthly series**, which don't fit the dated-event
`security_sentiment` table. Proposed NEW tables:

**`input_cost_series`** (continuous commodity/PPI inputs)
```
source        TEXT   -- e.g. 'fred:WPU061403997'
series_id     TEXT   -- FRED/HS code
date          DATE   -- monthly observation
raw_value     REAL   -- index level or USD/ton
yoy_pct       REAL   -- derived 12m change
zscore        REAL   -- trailing 5y z
uid           TEXT   -- hash(source|series_id|date)  (idempotent UPSERT)
```
A separate read-time map (`series_id → [(ticker, signed_weight)]`, in `config.yaml`)
projects each series onto per-ticker signed values in [-1,1]; keeps the fact table
ticker-agnostic and the cost-weights tunable.

**`import_flow`** (HS-code import volume — Census)
```
hs_code       TEXT   -- '3304', '3303', '3401', ...
date          DATE   -- monthly
gen_val_mo    REAL   -- customs value
gen_qy_mo     REAL   -- quantity (preferred for true volume)
yoy_pct       REAL
zscore        REAL
uid           TEXT   -- hash(hs_code|date)
```
HS→ticker mapping (importer dependence weights) also lives in `config.yaml`.

Dated/event sources (`fda_cosmetic_recall_enforcement`, `fda_cosmetic_import_alerts`,
`retail_social_proxy`) map directly onto the existing **`security_sentiment`**
(ticker, date, source, signed_value, detail).

---

## Sector × Source matrix

Cells mark the primary tickers a source informs (B=beauty/cosmetics, H=hygiene).

| Source | EL | ELF | COTY | IPAR | CL | PG | KMB | EPC | HELE |
|---|---|---|---|---|---|---|---|---|---|
| fragrance_perfume_ppi | B | | B | B | | | | | |
| fluff_wood_pulp_ppi | | | | | | H | H | | |
| fda_cosmetic_recall_enforcement | B | B | B | | B | B | | | B |
| palm_oil_global_price | | | | | H | H | | H | |
| cosmetics_import_price_naics | B | B | B | | | | | | |
| cosmetics_imports_hs3304 | B | B | | | | | | | |
| fda_cosmetic_import_alerts | | B | | | | | | | |
| surfactant_soap_ppi | | | | | H | H | | H | |
| ethanol_alcohol_ppi | B | | B | B | | | | | |
| essential_oils_ppi | B | | B | B | | | | | |
| titanium_dioxide_ppi | B | B | | | H | | | | |
| packaging_resin_pet_ppi | B | B | B | B | H | H | H | H | B |
| retail_social_proxy | B | B | | | | | | | |

## Mechanism × Source matrix

| Source | cost_margin | shortage_pricing | volume_demand | disruption |
|---|---|---|---|---|
| fragrance_perfume_ppi | X | | | |
| fluff_wood_pulp_ppi | X | | | |
| fda_cosmetic_recall_enforcement | | | | X |
| palm_oil_global_price | X | | | |
| cosmetics_import_price_naics | X | | | X |
| cosmetics_imports_hs3304 | | | X | X |
| fda_cosmetic_import_alerts | | | | X |
| surfactant_soap_ppi | X | | | |
| ethanol_alcohol_ppi | X | | | |
| essential_oils_ppi | X | X | | |
| titanium_dioxide_ppi | X | | | |
| packaging_resin_pet_ppi | X | | | |
| retail_social_proxy | | | X | |
