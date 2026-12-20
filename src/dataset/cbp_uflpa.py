"""Loader: CBP UFLPA / WRO forced-labor enforcement stats -> `security_sentiment`.

Mechanism = **disruption**. When U.S. Customs & Border Protection detains imports
under the Uyghur Forced Labor Prevention Act (UFLPA) or a Withhold Release Order
(WRO), firms that depend on the detained commodity (cotton/apparel, polysilicon/
solar, tomatoes, aluminum, PVC, seafood, ...) eat blocked shipments, re-routing
costs and audit exposure. We treat a fresh enforcement record in a sector as a
BEARISH (signed_value = -1) sentiment row against the pure-play importers we map
to that sector.

Source (free, no key): CBP publishes UFLPA enforcement statistics monthly/quarterly
as an INTERACTIVE TABLEAU dashboard on cbp.gov — there is **no stable CSV/JSON
feed**. The numbers (shipments / value / by-industry / by-country) live in a
JavaScript-rendered Tableau viz, and the page returns HTML only. So this loader is
deliberately defensive:

  * a network-free TRANSFORM (`to_sentiment`) is the tested core — it maps CBP
    enforcement records {sector, period, shipment_value} onto our ticker universe
    via a config sector->ticker map and emits the canonical 5-column frame;
  * `fetch_records` best-effort GETs the stats page (so a smoke run can confirm
    the source is reachable) and tries to scrape any inline records, but if the
    page yields nothing parseable it returns [] and the loader STAGES EMPTY with a
    flagged note — it never crashes.

Pattern mirrors `sentiment.py` / `contracts.py`: split fetch from transform, daily
parquet cache, STATUS_* tagging, write ONLY staging parquet (merge.py is the sole
DB writer).

NOTE: because the source is a brittle Tableau scrape, the sector->ticker map in
`config.yaml` (`supply_chain.cbp_uflpa.sector_ticker_map`) is the load-bearing
part the coordinator refines; the scrape is opportunistic.
"""
from __future__ import annotations

import logging
import re

import pandas as pd

from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    get_json,
    paths,
    throttle_from_cfg,
    today_str,
    valid_ticker_mask,
    write_staging,
)

log = logging.getLogger("agent.dataset.cbp_uflpa")

SENT_COLS = ["ticker", "date", "source", "signed_value", "detail"]
SOURCE = "cbp_uflpa"

# CBP UFLPA enforcement statistics page (Tableau-embedded; HTML/JS only).
STATS_URL = ("https://www.cbp.gov/newsroom/stats/trade/"
             "uyghur-forced-labor-prevention-act-statistics")

# Canonical UFLPA high-priority sectors (DHS strategy, 2022->2025 expansions).
# Used to recognise sector labels scraped from the page and as the documented
# vocabulary for the config sector_ticker_map keys.
KNOWN_SECTORS = (
    "apparel", "cotton", "textiles", "footwear",
    "polysilicon", "solar", "silica",
    "tomatoes", "agriculture", "seafood", "red dates",
    "aluminum", "pvc", "vinyl",
    "electronics", "automotive", "steel", "copper", "lithium", "caustic soda",
)


def _norm_sector(label: str) -> str:
    """Lower/strip a sector label so map keys match scraped labels loosely."""
    return re.sub(r"[^a-z0-9 ]+", "", str(label).lower()).strip()


def to_sentiment(records, sector_map: dict, *, default_value: float = -1.0,
                 as_of: str | None = None) -> pd.DataFrame:
    """NETWORK-FREE transform: CBP enforcement records -> security_sentiment rows.

    `records` is an iterable of dicts with (any of):
        sector / industry / commodity : the affected commodity/sector label
        period / date / fiscal_year   : enforcement/period date (best-effort)
        shipment_value / value / detail : optional, folded into `detail`
    `sector_map` is {sector_key -> [tickers]} (config). Each record fans out to
    one BEARISH row per pure-play ticker mapped to its sector.

    A record whose sector isn't in the map contributes nothing (logged upstream).
    Always returns the canonical 5 columns, even when empty.
    """
    as_of = as_of or today_str()
    # Normalise the map once: lowercased key -> ticker list.
    norm_map = {_norm_sector(k): list(v) for k, v in (sector_map or {}).items()}

    rows: list[dict] = []
    for rec in records or []:
        sector = rec.get("sector") or rec.get("industry") or rec.get("commodity")
        if not sector:
            continue
        key = _norm_sector(sector)
        # Match the record's sector against any map key it contains or that
        # contains it (so "Apparel/Textiles/Footwear" matches "apparel").
        tickers: list[str] = []
        for mk, mt in norm_map.items():
            if mk and (mk in key or key in mk):
                tickers.extend(mt)
        if not tickers:
            continue

        period = (rec.get("period") or rec.get("date")
                  or rec.get("fiscal_year") or as_of)
        date = pd.to_datetime(period, errors="coerce")
        date = date.strftime("%Y-%m-%d") if pd.notna(date) else as_of

        ship_val = rec.get("shipment_value", rec.get("value"))
        detail_bits = [str(sector)]
        if ship_val not in (None, ""):
            detail_bits.append(f"shipment_value={ship_val}")
        if rec.get("detail"):
            detail_bits.append(str(rec["detail"]))
        detail = "; ".join(detail_bits)

        signed = rec.get("signed_value")
        signed = float(signed) if signed not in (None, "") else float(default_value)

        for t in dict.fromkeys(tickers):  # de-dupe, preserve order
            rows.append({
                "ticker": str(t).upper().strip(),
                "date": date,
                "source": SOURCE,
                "signed_value": signed,
                "detail": detail,
            })

    if not rows:
        return pd.DataFrame(columns=SENT_COLS)
    df = pd.DataFrame(rows, columns=SENT_COLS)
    df = df[valid_ticker_mask(df["ticker"])].reset_index(drop=True)
    return df


# --- HTML scrape extractor (best-effort, network-free given page text) ------- #
_SECTOR_RE = re.compile("|".join(re.escape(s) for s in KNOWN_SECTORS), re.I)


def extract_records_from_html(html: str) -> list[dict]:
    """Best-effort: pull {sector} hints out of the static stats-page HTML.

    The real numbers are inside a Tableau JS viz (not in the HTML), so this
    typically finds at most which high-priority SECTORS the page names — enough to
    emit a "this sector is under active enforcement" bearish row, dated today.
    Returns [] (loader degrades) when nothing is found. Pure string work, so it's
    unit-testable without the network.
    """
    if not html:
        return []
    found = {m.lower() for m in _SECTOR_RE.findall(html)}
    return [{"sector": s, "period": today_str()} for s in sorted(found)]


def fetch_records(cfg, cache_dir) -> tuple[list[dict], str, int | None]:
    """Best-effort live pull of the CBP UFLPA stats page (daily cached).

    Returns (records, status, http_status). NEVER raises: a 403/HTML-only/empty
    page degrades to ([], 'unavailable'/'empty', code). Cached as a 1-cell frame
    holding the raw HTML so the daily cache discipline still applies.
    """
    import requests

    ua = cfg.dataset.get("user_agent") or "stockMarket-agent/1.0"
    throttle_from_cfg(cfg, "cbp_uflpa", name="cbp_uflpa").acquire()

    def _fetch() -> pd.DataFrame:
        # Try a normal GET; some CDNs (incl. cbp.gov) 403 generic clients.
        try:
            r = requests.get(STATS_URL, headers={"User-Agent": ua}, timeout=45)
            return pd.DataFrame({"html": [r.text], "http_status": [r.status_code]})
        except Exception as e:  # noqa: BLE001 — best-effort, never crash a build
            log.warning("cbp_uflpa: fetch failed: %s", e)
            return pd.DataFrame()

    frame = cached_fetch(cache_dir, "cbp_uflpa_stats", _fetch)
    if frame is None or frame.empty:
        return [], "unavailable", None
    html = str(frame.iloc[0].get("html") or "")
    code = frame.iloc[0].get("http_status")
    code = int(code) if pd.notna(code) else None
    if code is not None and code >= 400:
        log.warning("cbp_uflpa: stats page returned HTTP %s — degrading", code)
        return [], "unavailable", code
    recs = extract_records_from_html(html)
    return recs, ("ok" if recs else "empty"), code


def _config_records(cfg) -> list[dict]:
    """Optional curated enforcement records straight from config (offline path).

    Lets the coordinator pin known enforcement periods/values without a scrape:
    `supply_chain.cbp_uflpa.records: [{sector, period, shipment_value}, ...]`.
    """
    sc = (cfg.section("supply_chain") or {}).get("cbp_uflpa", {}) or {}
    recs = sc.get("records") or []
    return [r for r in recs if isinstance(r, dict)]


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    sc = (cfg.section("supply_chain") or {}).get("cbp_uflpa", {}) or {}
    sector_map = sc.get("sector_ticker_map", {}) or {}
    res = LoaderResult(source=SOURCE)

    if not sector_map:
        write_staging(p["staging"], SOURCE, "security_sentiment",
                      pd.DataFrame(columns=SENT_COLS))
        res.status = "missing"
        res.notes = "no supply_chain.cbp_uflpa.sector_ticker_map configured"
        return res

    # Curated config records first (deterministic), then best-effort scrape.
    records = list(_config_records(cfg))
    scraped, status, http = fetch_records(cfg, p["cache"])
    res.http_status = http
    records.extend(scraped)

    df = to_sentiment(records, sector_map)
    if limit:
        df = df.head(int(limit))

    write_staging(p["staging"], SOURCE, "security_sentiment", df)
    res.staged("security_sentiment", len(df))
    res.status = "ok" if not df.empty else (status or "empty")
    res.notes = ("CBP UFLPA stats are a JS Tableau dashboard (no CSV/JSON feed); "
                 "this is a brittle best-effort scrape of named high-priority "
                 "sectors + config records. Refine sector_ticker_map/records.")
    return res
