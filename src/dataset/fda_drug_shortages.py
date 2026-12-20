"""Loader: FDA drug shortages -> `supply_shortage` (source=fda_drug_shortages).

A drug shortage is a supply-chain edge that hands pricing power to the remaining
makers of a molecule (and supply risk to the firm whose plant failure caused it).
This loader gathers the openFDA drug-shortage roster and maps each record's
manufacturer/company to a ticker via a curated starter dict, so the shortage
roster joins straight to our `securities` anchor.

Source is **openFDA** (https://api.fda.gov/drug/shortages.json) — free, no key.
Verified live (~1,637 records): each record carries generic_name, proprietary_name,
company_name, status ("Current"/"Resolved"/"To Be Discontinued"/"Discontinued"),
initial_posting_date, change_date/update_date (MM/DD/YYYY), and a nested .openfda
block with manufacturer_name. If a key/endpoint is missing the loader degrades to
"no signal" (logged), never crashes.

The pure transform (`shortages_to_frame`) is split from the paged fetch so it
unit-tests on a synthetic shortages JSON with no network.

Target table `supply_shortage` columns (EXACTLY):
    ticker, product, date_added, date_resolved, status, source
  - source  = 'fda_drug_shortages'
  - product = proprietary (brand) name when present, else generic name
  - status  = 'current' | 'resolved'  (FDA "Resolved" -> resolved; everything
              else, incl. "Current"/"To Be Discontinued"/"Discontinued", is an
              ongoing/active shortage -> current)
  - date_added    = initial_posting_date (ISO YYYY-MM-DD)
  - date_resolved = change/update date for a resolved record, else NULL (ongoing)
  - ticker = manufacturer/company mapped via the maker->ticker starter dict
"""
from __future__ import annotations

import logging

import pandas as pd

from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    get_json,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.fda_drug_shortages")

ENDPOINT = "https://api.fda.gov/drug/shortages.json"
SHORTAGE_COLS = ["ticker", "product", "date_added", "date_resolved",
                 "status", "source"]
SOURCE = "fda_drug_shortages"

# Curated starter manufacturer/company -> ticker map. openFDA company_name and
# .openfda.manufacturer_name are free-text legal entities (subsidiaries, "a Pfizer
# Company", etc.), so we match on a normalized substring. Override/extend via
# config `supply_chain.fda_drug_shortages.maker_ticker_map`.
DEFAULT_MAKER_TICKER_MAP: dict[str, str] = {
    "pfizer": "PFE",
    "hospira": "PFE",          # Hospira, Inc., a Pfizer Company
    "merck": "MRK",
    "teva": "TEVA",
    "viatris": "VTRS",
    "mylan": "VTRS",           # Mylan -> Viatris
    "amneal": "AMRX",
    "eli lilly": "LLY",
    "lilly": "LLY",
    "abbvie": "ABBV",
    "allergan": "ABBV",        # Allergan -> AbbVie
    "bristol": "BMY",          # Bristol-Myers Squibb / Bristol Myers Squibb
    "amgen": "AMGN",
    "gilead": "GILD",
    "sun pharma": "SUNPHARMA",
    "baxter": "BAX",
    "fresenius": "FMS",
    "sandoz": "SDZ",
    "novartis": "NVS",
    "johnson & johnson": "JNJ",
    "janssen": "JNJ",
    "astrazeneca": "AZN",
    "glaxosmithkline": "GSK",
    "glaxo": "GSK",
    "sanofi": "SNY",
    "novo nordisk": "NVO",
    "regeneron": "REGN",
    "vertex": "VRTX",
    "biogen": "BIIB",
    "moderna": "MRNA",
    "catalent": "CTLT",
    "zoetis": "ZTS",
    "jazz": "JAZZ",
    "endo": "ENDP",
    "perrigo": "PRGO",
}


def _maker_map(cfg) -> dict[str, str]:
    """Merge the config override onto the starter map; keys lower-cased.

    The maker map is declared under the top-level `supply_chain` config block,
    accessed defensively so a missing block just uses the starter dict.
    """
    base = dict(DEFAULT_MAKER_TICKER_MAP)
    # Config exposes sections via .section() (NOT .get()); guard with hasattr so a
    # plain-dict test stub still works. A missing block -> just the starter map.
    sc = cfg.section("supply_chain") if hasattr(cfg, "section") else {}
    over = (sc.get(SOURCE, {}) or {}).get("maker_ticker_map", {}) or {}
    for k, v in over.items():
        if k and v:
            base[str(k).lower().strip()] = str(v).upper().strip()
    return base


def _resolve_ticker(company: str | None, maker_map: dict[str, str]) -> str | None:
    """Free-text manufacturer/company -> ticker by normalized substring match."""
    if not company:
        return None
    name = str(company).lower()
    for needle, tic in maker_map.items():
        if needle in name:
            return tic
    return None


def _norm_date(raw) -> str | None:
    """openFDA dates are MM/DD/YYYY (occasionally YYYY-MM-DD/YYYYMMDD). -> ISO
    YYYY-MM-DD; unparseable/empty -> None."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%Y%m%d", "%m-%d-%Y"):
        try:
            return pd.to_datetime(s, format=fmt).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            continue
    # last-ditch flexible parse; never raise
    dt = pd.to_datetime(s, errors="coerce")
    return None if pd.isna(dt) else dt.strftime("%Y-%m-%d")


def _status(raw) -> str:
    """FDA status -> our 2-value status. 'Resolved' -> resolved; every other
    state (Current / To Be Discontinued / Discontinued / blank) is an active
    shortage -> current."""
    return "resolved" if str(raw or "").strip().lower() == "resolved" else "current"


def _product(rec: dict) -> str | None:
    """Prefer proprietary/brand name, then openfda.brand_name, then generic."""
    of = rec.get("openfda") or {}
    brand = of.get("brand_name")
    if isinstance(brand, list):
        brand = brand[0] if brand else None
    for cand in (rec.get("proprietary_name"), brand, rec.get("generic_name")):
        if cand and str(cand).strip():
            return str(cand).strip()
    return None


def shortages_to_frame(records, maker_map: dict[str, str]) -> pd.DataFrame:
    """openFDA shortage records -> tidy `supply_shortage` frame (6 cols).

    Network-free; this is the unit-tested core. Each record:
      - product       <- proprietary/brand else generic
      - date_added    <- initial_posting_date (ISO)
      - status        <- resolved | current
      - date_resolved <- change_date/update_date when resolved, else None
      - ticker        <- company_name / openfda.manufacturer_name via maker_map
      - source        <- 'fda_drug_shortages'
    Rows with no product are dropped (nothing to key on). Dupes removed on the
    natural key (product, date_added, source).
    """
    rows: list[dict] = []
    for rec in (records or []):
        if not isinstance(rec, dict):
            continue
        product = _product(rec)
        if not product:
            continue
        status = _status(rec.get("status"))
        of = rec.get("openfda") or {}
        mfr = of.get("manufacturer_name")
        if isinstance(mfr, list):
            mfr = mfr[0] if mfr else None
        ticker = (_resolve_ticker(rec.get("company_name"), maker_map)
                  or _resolve_ticker(mfr, maker_map))
        # date_resolved only meaningful once a shortage is resolved; for an
        # ongoing shortage it stays NULL even though change_date may exist.
        resolved = None
        if status == "resolved":
            resolved = _norm_date(rec.get("change_date")
                                  or rec.get("update_date"))
        rows.append({
            "ticker": ticker,
            "product": product,
            "date_added": _norm_date(rec.get("initial_posting_date")),
            "date_resolved": resolved,
            "status": status,
            "source": SOURCE,
        })
    df = pd.DataFrame(rows, columns=SHORTAGE_COLS)
    if not df.empty:
        df = df.drop_duplicates(
            subset=["product", "date_added", "source"]).reset_index(drop=True)
    return df


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source=SOURCE)
    maker_map = _maker_map(cfg)
    ua = user_agent(cfg)

    page_size = 100
    th = throttle_from_cfg(cfg, SOURCE, name=SOURCE)
    cache = p["cache"] / "dataset" / "fda_shortages"

    records: list[dict] = []
    skip = 0
    http: int | None = None
    while True:
        if not th.acquire():
            res.status = "partial"
            break
        page_skip = skip

        def _fetch(page_skip=page_skip):
            url = f"{ENDPOINT}?limit={page_size}&skip={page_skip}"
            status, body = get_json(url, ua=ua, timeout=60)
            cols = ["__http", "__payload"]
            if status is None:
                return pd.DataFrame(columns=cols)
            results = (body or {}).get("results") if isinstance(body, dict) else None
            # Wrap the page in a 1-row frame so cached_fetch can persist it; the
            # raw records ride along in a single object column.
            return pd.DataFrame([{"__http": status,
                                  "__payload": results or []}], columns=cols)

        page = cached_fetch(cache, f"page_{page_skip}", _fetch)
        if page.empty:
            if res.status == "ok":
                res.status = "error"
                res.notes = "openFDA request failed (no response)"
            break
        http = int(page.iloc[0]["__http"])
        res.http_status = http
        payload = page.iloc[0]["__payload"]
        results = list(payload) if payload is not None else []
        if http != 200:
            # 404 with no records can mean "skip past the end" on openFDA; only
            # treat a first-page non-200 as gated/error.
            if not records:
                res.status = "gated" if http in (401, 403) else "error"
                res.notes = f"openFDA HTTP {http}"
            break
        records.extend(results)
        if len(results) < page_size:
            break  # last page
        skip += page_size
        if limit and len(records) >= int(limit):
            records = records[: int(limit)]
            break

    df = shortages_to_frame(records, maker_map)
    write_staging(p["staging"], SOURCE, "supply_shortage", df)
    res.staged("supply_shortage", len(df))
    if res.status in ("ok", "partial"):
        res.status = "ok" if not df.empty else (
            res.status if res.status == "partial" else "empty")
    mapped = int(df["ticker"].notna().sum()) if not df.empty else 0
    res.notes = (f"openFDA drug shortages: {len(df)} records "
                 f"({mapped} ticker-mapped) from {len(records)} fetched")
    return res
