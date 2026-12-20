# Round 2 — Supply-Chain Loader Build Plan (APPROVED, pending session reset)

Round 1 (the ranked catalog, chapters 00–05 + manifests) is done. User approved the
collapsed **12-loader** build set below. Round 2 (spawning build agents) was blocked by the
session limit (resets 6:20am). This file makes Round 2 turnkey: next local session, run it.

**Rules carried from the approved plan (`~/.claude/plans/cozy-percolating-bunny.md`):**
local-only — NO push, NO PR, NO remote. Worktree-isolated build agents. Coordinator (me)
integrates the 3 shared registries serially at the end. Hybrid verification per loader.

## Why 12 loaders, not 28 P0 rows
Many P0 "sources" share one provider/endpoint and collapse to a single parameterized loader
(config supplies the per-sector series/HS-code/endpoint list). One agent builds one loader.
We FLATTENED the original "chapter-agent spawns sub-agents" model into 12 atomic loader units
because the dedup already produced atomic, independently-mergeable units (distinct new files).

## Pre-build TODO (do FIRST, at Round-2 start)
1. **Repair manifests** so Round-2 inputs are clean:
   - `manifests/02-fashion-textiles.sources.yaml` — PARSE FAIL: unquoted `%` ~line 259; quote it.
   - `manifests/03-food-supply.sources.yaml` — MISSING (agent died on session limit); rebuild from `03-food-supply.md`.
   - `manifests/04-hospital-consumables.sources.yaml` — MISSING; rebuild from `04-hospital-consumables.md`.
2. Confirm the schema reconciliation below, then the build agents can stage against it.

## Schema reconciliation (coordinator adds to `src/storage/dataset_db.py` SCHEMA + TABLES)
Resolves the ch0 `commodity_series` vs ch1 `input_cost_series`/`import_flow` divergence.
- **`commodity_series`** (continuous numeric series): `series_id TEXT, source TEXT, date TEXT,
  value REAL, unit TEXT, PRIMARY KEY(series_id, date)`. series→ticker weight map lives in config.
- **`import_flow`** (HS-code trade volumes): `hs_code TEXT, country TEXT, date TEXT,
  value_usd REAL, qty REAL, source TEXT, PRIMARY KEY(hs_code, country, date)`.
- **`supply_shortage`** (drug/device shortage state): `ticker TEXT, product TEXT, date_added TEXT,
  date_resolved TEXT, status TEXT, source TEXT, uid TEXT UNIQUE` (natural key product+date_added+source).
- **`patent_cliff`** (Orange Book exclusivity calendar): `ticker TEXT, drug TEXT,
  exclusivity_expiry TEXT, source TEXT, uid TEXT UNIQUE`.
- **Signed dated events → reuse existing `security_sentiment`** (`ticker,date,source,signed_value,detail`).

## The 12 loaders (1 worktree agent each)

| # | loader id | provider / endpoint | access | target table | sector config (HS / series / endpoint) | from chapters |
|---|-----------|---------------------|--------|--------------|----------------------------------------|---------------|
| 1 | `fred_series` | FRED API | free-key:FRED | commodity_series | beauty PPIs (fragrance `WPU061403997`, fluff pulp `WPU0911`, palm oil `PPOILUSDM`, ethanol, essential oils) + Freightos | 0,1 |
| 2 | `census_imports` | Census Intl-Trade API | free-key:Census | import_flow | HS 3304 (beauty), 61/62 (apparel), 9018/4015 (medical), 2941 (API) | 0,1,2,4,5 |
| 3 | `cbp_uflpa` | CBP UFLPA / WRO detentions | free | security_sentiment | forced-labor events → affected importers | 0,2 |
| 4 | `openfda_enforcement` | openFDA `/{domain}/enforcement.json` | free | security_sentiment | domain per sector: cosmetic, device, drug | 1,4,5 |
| 5 | `fda_drug_shortages` | FDA Drug Shortages DB / openFDA | free | supply_shortage | drug→maker ticker map | 5 |
| 6 | `fda_orange_book` | FDA Orange Book data files | free | patent_cliff | drug→branded incumbent ticker | 5 |
| 7 | `fda_device_shortages` | FDA 506J device shortage list | free | supply_shortage | device→maker ticker map | 4 |
| 8 | `usda_wasde` | USDA WASDE (Cornell/USDA) | free | commodity_series | grain/oilseed/livestock estimates | 3 |
| 9 | `usda_cold_storage` | USDA NASS Cold Storage | free | commodity_series | meat/poultry inventory | 3 |
| 10 | `usda_aphis_hpai` | USDA APHIS HPAI detections | free | security_sentiment | avian-flu events → CALM/TSN (signed: bullish egg price) | 3 |
| 11 | `port_teu` | Port of LA / Long Beach TEU | free | commodity_series | inbound container volume | 0 |
| 12 | `cdc_nhsn_respiratory` | CDC NHSN weekly respiratory | free | commodity_series | admissions → consumable/pharma demand | 4 |

(Demoted/dropped — brittle: FDA import-alert page scrape, Google Trends ToS-grey.
Folded into families: usda_crop_progress / usda_nass_quickstats / usda_ams_mars → extend
`usda_*` loaders via config; drugsfda approvals + drug enforcement → covered by `openfda_enforcement`.)

## Per-loader worker template (Round 2, worktree-isolated)
> Build ONE data-gathering loader for the stockMarket reference dataset. Follow the EXISTING
> loader pattern in `src/dataset/cosponsors.py`: a network-free transform function split from
> fetch; `load(cfg, *, limit=None, shard=None) -> LoaderResult`; write ONLY staging parquet via
> `base.write_staging(p["staging"], "<source>", "<TARGET_TABLE>", df)` (filename = target table).
> Use `base.cached_fetch`, `throttle_from_cfg`, `get_json`, `valid_ticker_mask`, `paths`.
> Loader: `<id>` → provider/endpoint/target-table/sector-config from the table above.
> Create ONLY new files: `src/dataset/<id>.py` and `tests/test_supply_<id>.py` (fixture-based
> network-free transform test, like tests/test_dataset.py). Do NOT edit dataset_db.py,
> build.py, or config.yaml — instead append a manifest fragment
> `docs/supply-chain-catalog/build-manifests/<id>.yaml` declaring: target_table (+ DDL if new),
> LOADERS registry name, config.yaml block (series/HS/endpoint/ticker-map), rate_limit.
> NO git push, NO PR (repo local-only). Hybrid verify: run ONE live smoke call against the free
> endpoint (`python -c ...`), report rows/shape. Report final line: `LOADER: <id> staged=<n> table=<table>`.

## Coordinator integration (after all 12 agents finish)
1. Merge the 12 worktree branches (distinct new files → clean).
2. Apply the 4 schema tables + 12 `TABLES` entries to `src/storage/dataset_db.py`.
3. Register 12 loaders in `src/dataset/build.py` `LOADERS`.
4. Add the `supply_chain:` config section + `rate_limits` to `config.yaml` from the manifest fragments.
5. `python -m pytest tests/ -q` (transforms) + `python -m src.dataset.build --source <id> --merge`
   against a scratch reference.sqlite; confirm rows land per table.
6. Commit locally (no push). Report per-loader staged counts.

## PROGRESS (landing in waves — agents kept hitting the session limit)

- **DONE + integrated + tested (5/12):** `fred_series`, `census_imports`, `openfda_enforcement`,
  `fda_drug_shortages`, `cbp_uflpa`. New tables `commodity_series` + `import_flow` +
  `supply_shortage` in `dataset_db.py`; all 5 registered in `build.py`; `config.yaml` has the
  `supply_chain:` section + 5 `rate_limits` (+ required `cbp_uflpa.sector_ticker_map`).
  **191 tests pass**; new-table UPSERT + supply_shortage status-flip verified idempotent. UNCOMMITTED.
  - Fixed while salvaging the 2 session-limit-killed partials: `fda_drug_shortages._maker_map`
    used `cfg.get()` (Config has only `.section()`) → config override was silently dead; FIXED.
    `cbp_uflpa` had no test → WROTE `tests/test_supply_cbp_uflpa.py`.
- **NOT STARTED (7):** fda_orange_book, fda_device_shortages, usda_wasde, usda_cold_storage,
  usda_aphis_hpai, port_teu, cdc_nhsn_respiratory. Still-needed NEW table: `patent_cliff`
  (orange_book); `fda_device_shortages` reuses the now-existing `supply_shortage`; the rest use
  `commodity_series` / `security_sentiment`.

Next wave: spawn the 7 remaining (1 worktree agent each).

## How to fire Round 2
Next local session after the 6:20am reset: say "run Round 2". I rebuild the 3 manifests, then
spawn the 12 worktree agents in parallel from this file.
