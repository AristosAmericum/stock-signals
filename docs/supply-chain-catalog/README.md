# Supply-Chain Data-Source Catalog

A catalog of **free/public** data sources for an autonomous stock-trading agent.
The pivot: the agent's original US-Congress disclosed-trade signal showed **no
edge** (see `src/research`, T2 study). This catalog hunts for **supply-chain
condition changes that LEAD stock-price moves** — input-cost shifts, physical
flow changes, scarcity/disruption events — scraped from free/public sources and
mapped to US-listed large/mid-cap **pure-play** tickers.

Each source is documented per a fixed registry template, scored on four axes, and
tiered P0/P1/P2 so the build can prioritize. Catalog is **docs only** — no loader
code is implemented here; `pipeline_fit` and the proposed new fact table are
sketches for the implementation phase.

## Chapters

| # | Chapter | File |
|---|---|---|
| 00 | **Cross-Sector Core & Shared Infrastructure** | [`00-cross-sector.md`](./00-cross-sector.md) |
| 01 | Beauty / Hygiene | `01-beauty-hygiene.md` |
| 02 | Fashion / Textiles | `02-fashion-textiles.md` |
| 03 | Food | `03-food.md` |
| 04 | Hospital Consumables | `04-hospital-consumables.md` |
| 05 | Prescription Meds | `05-prescription-meds.md` |

(Chapters 01–05 are produced by sibling research units; 00 is this unit.)

Per-source machine-readable records live under
[`manifests/`](./manifests/) — one YAML file per chapter
(`00-cross-sector.sources.yaml`, etc.).

## Edge mechanisms

Every source is tagged with the mechanism(s) by which it leads price:

1. **cost_margin** — rising input price precedes margin compression → bearish the BUYER.
2. **shortage_pricing** — scarcity/disruption → bullish the SUPPLIER / substitute.
3. **volume_demand** — physical flow leads sell-through vs the Street's modeled quarter.
4. **disruption** — discrete dated shocks, signed by who wins/loses.

## Scoring rubric

Rate four axes **1–5**:

| Axis | 5 | 1 |
|---|---|---|
| **lead** | leads weeks–months | coincident / lagging |
| **uniqueness** | obscure, few watch | everyone watches (e.g. crude) |
| **cleanliness** | one pure-play, unambiguous | diffuse macro |
| **build_cost** | clean free API | brittle scrape |

```
composite = 2*lead + 2*uniqueness + cleanliness + build_cost     (max 30)
tier = P0 if composite >= 22
       P1 if 14 <= composite <= 21
       P2 if composite < 14
```

Every source shows its four raw axis numbers. Note: a *whole-API* infra record
(FRED/BLS/Census/EIA/openFDA) scores lower than the *derived per-series signals*
sector chapters build on top of it — the infra record's job is to make those
signals cheap to build (high `build_cost`), not to be a signal itself.

## Manifest field schema

Each YAML record carries these keys:

| key | meaning |
|---|---|
| `id` | short stable identifier |
| `name` | human-readable name |
| `provider` | issuing agency/org |
| `endpoint` | URL(s) of the API / download |
| `access` | `free` or `free-key:<registration name>` |
| `cadence` | daily / weekly / monthly / event + release schedule |
| `history` | depth of available history |
| `measures` | raw quantity the source provides |
| `mechanisms` | list of edge mechanisms (above) |
| `sectors` | list of sectors served |
| `lead_thesis` | what condition-change it leads |
| `lead_time` | e.g. "4–8 weeks" |
| `tickers` | mapped US-listed pure-plays (may be empty for infra/event feeds) |
| `signal_sketch` | raw → signed per-ticker series in [-1,1]: the transform (YoY%, z-score, event-dummy-with-decay) + sign convention |
| `pipeline_fit` | which fact table it lands in (`security_sentiment` for events; new `commodity_series` for continuous series) |
| `scores` | `{lead, uniqueness, cleanliness, build_cost}` (1–5 each) |
| `composite` | `2*lead + 2*uniqueness + cleanliness + build_cost` |
| `tier` | P0 / P1 / P2 |
| `validation` | one forward-study sketch to test it actually leads price |
| `caveats` | known limitations / brittleness |

## Pipeline fit

- **Dated signed events** (recalls, detentions, port disruptions) fit the
  existing `security_sentiment` table: `(ticker, date, source, signed_value, detail)`.
- **Continuous commodity / import-flow / shortage time series** need a **new**
  fact table, sketched in Chapter 0 as **`commodity_series`**
  `(source, series_id, date, value, unit, detail, uid)`. The raw series lives
  there; the signed, ticker-mapped *derived* signal still lands in
  `security_sentiment` — mirroring the repo's existing raw-cache vs signal split.

## Shared providers (Chapter 0) — REFERENCE, do not rebuild

Sector chapters (01–05) must **cite these by `id`** rather than re-documenting the
API mechanics, auth, or rate limits. Sector chapters add only their specific
endpoint/sub-series + ticker mapping on top.

| id | what it provides | sectors |
|---|---|---|
| `cbp_uflpa` | forced-labor detentions by HTS-4 + country (disruption events) | fashion, food, beauty, hospital |
| `san_pedro_teu` | Port of LA/LB monthly inbound container TEU (demand proxy) | all five |
| `census_intltrade` | monthly imports/exports by HS code (flow + unit-value) | all five |
| `fred` | shared price/index client — PPI, import/export price indices, commodity + freight series | all five |
| `bls` | source-of-truth PPI, import/export price indices, CPI by item | all five |
| `eia` | energy/feedstock spot (propane/ethane/nat-gas/diesel → resin, packaging, freight) | all five |
| `worldbank_pinksheet` | monthly global agricultural commodity benchmarks (cotton, cocoa, coffee, sugar, oils) | fashion, food, beauty |
| `noaa_drought` | USDM weekly drought severity + NCEI weather (ag growing conditions) | food, fashion |
| `openfda` | shared FDA client — recalls/enforcement, CAERS/FAERS/MAUDE, drug shortages | beauty, food, hospital, meds |

**Upgrade ceiling (paid, not pursued):** Panjiva / ImportGenius / S&P Global PIERS
bill-of-lading data attributes US imports to the named importer, collapsing the
HS→ticker many-to-one problem — the highest-value paid upgrade across the catalog.
