"""Loader: openFDA recall/enforcement reports -> `security_sentiment`.

A recall is a disruption event: when a firm pulls a product off the market for a
quality/safety failure it bleeds lost sales, remediation cost, and reputational
damage -> bearish that firm. openFDA exposes one enforcement endpoint per domain
(drug / device / food), each a JSON feed of recall records keyed by a free-text
`recalling_firm`. Cosmetics recalls have no dedicated endpoint; the FDA files them
under `food/enforcement` (verified: cosmetic recalls appear there with
product_type "Cosmetics"/"Food"), so the food domain doubles as cosmetics.

Mechanism: every matched recall stages ONE row into `security_sentiment` with
`signed_value=-1` (bearish), `source='openfda_<domain>'`, dated by `report_date`,
and a `detail` of "reason_for_recall | classification". `recalling_firm` -> ticker
goes through a starter dict (the coordinator refines it); rows whose firm doesn't
map are dropped (we only stage a sentiment row when we know the security).

Provider: openFDA (https://api.fda.gov). FREE, no key required (an optional
`api_key` raises the rate limit). All access is read-only GETs, daily
parquet-cached, STATUS_* tagged; a gated/missing response degrades to "empty"
and is logged, never a crash.

The network-free transform (`records_to_sentiment`) is split from the fetch so it
unit-tests on a synthetic openFDA JSON ({"results": [...]}) with no API access,
exactly like cosponsors.parse_billstatus_zip.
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
    valid_ticker_mask,
    write_staging,
)

log = logging.getLogger("agent.dataset.openfda_enforcement")

# Matches sentiment.py / the security_sentiment table exactly.
SENT_COLS = ["ticker", "date", "source", "signed_value", "detail"]

OPENFDA_URL = ("https://api.fda.gov/{domain}/enforcement.json"
               "?search=report_date:[{start}+TO+{end}]&limit={limit}")

DEFAULT_DOMAINS = ["drug", "device", "food"]

# Starter recalling_firm/brand -> ticker map. Keys are matched case-insensitively
# as substrings of the (uppercased) recalling_firm, so "PFIZER INC." -> PFE. The
# coordinator refines/extends this; it is intentionally a small set of sector
# pure-plays, not exhaustive.
DEFAULT_FIRM_TICKER_MAP = {
    # --- drug (pharma) ---
    "PFIZER": "PFE",
    "MERCK": "MRK",
    "TEVA": "TEVA",
    "VIATRIS": "VTRS",
    "MYLAN": "VTRS",
    "ELI LILLY": "LLY",
    "BRISTOL": "BMY",       # Bristol-Myers Squibb
    "ABBVIE": "ABBV",
    "AMGEN": "AMGN",
    "GILEAD": "GILD",
    "NOVARTIS": "NVS",
    "SANDOZ": "NVS",
    "JOHNSON & JOHNSON": "JNJ",
    "JANSSEN": "JNJ",
    # --- device ---
    "BAXTER": "BAX",
    "BECTON": "BDX",        # Becton Dickinson
    "STERIS": "STE",
    "MEDTRONIC": "MDT",
    "BOSTON SCIENTIFIC": "BSX",
    "STRYKER": "SYK",
    "ABBOTT": "ABT",
    "ZIMMER": "ZBH",
    "INTUITIVE SURGICAL": "ISRG",
    "EDWARDS LIFESCIENCES": "EW",
    # --- food / cosmetic ---
    "PROCTER & GAMBLE": "PG",
    "ESTEE LAUDER": "EL",
    "KIMBERLY-CLARK": "KMB",
    "GENERAL MILLS": "GIS",
    "TYSON": "TSN",
    "KELLANOVA": "K",
    "KELLOGG": "K",
    "CONAGRA": "CAG",
    "MONDELEZ": "MDLZ",
    "KRAFT HEINZ": "KHC",
    "HORMEL": "HRL",
    "COLGATE": "CL",
    "CLOROX": "CLX",
    "UNILEVER": "UL",
    "NESTLE": "NSRGY",
}


def map_firm(firm: object, firm_map: dict[str, str]) -> str | None:
    """recalling_firm free text -> ticker via case-insensitive substring match.

    Returns the first map key contained in the uppercased firm string (longer
    keys first so "JOHNSON & JOHNSON" wins over a hypothetical "JOHNSON"), else
    None. None means "we don't know the security" -> the row is dropped.
    """
    if not isinstance(firm, str) or not firm.strip():
        return None
    up = firm.upper()
    for key in sorted(firm_map, key=len, reverse=True):
        if key.upper() in up:
            return firm_map[key]
    return None


def _parse_report_date(v: object) -> object:
    """openFDA report_date is YYYYMMDD (sometimes YYYY-MM-DD) -> YYYY-MM-DD."""
    s = str(v).strip() if v is not None else ""
    if not s:
        return None
    d = pd.to_datetime(s, format="%Y%m%d", errors="coerce")
    if pd.isna(d):
        d = pd.to_datetime(s, errors="coerce")
    return None if pd.isna(d) else d.strftime("%Y-%m-%d")


def records_to_sentiment(results: list[dict], source: str,
                         firm_map: dict[str, str]) -> pd.DataFrame:
    """openFDA enforcement `results` -> tidy security_sentiment rows.

    One bearish (-1) row per recall whose recalling_firm maps to a ticker.
    `detail` = "reason_for_recall | classification". Pure / network-free.
    """
    if not results:
        return pd.DataFrame(columns=SENT_COLS)
    rows: list[dict] = []
    for rec in results:
        if not isinstance(rec, dict):
            continue
        ticker = map_firm(rec.get("recalling_firm"), firm_map)
        if not ticker:
            continue
        reason = str(rec.get("reason_for_recall") or "").strip()
        classification = str(rec.get("classification") or "").strip()
        detail = " | ".join(x for x in (reason, classification) if x)
        rows.append({
            "ticker": ticker,
            "date": _parse_report_date(rec.get("report_date")),
            "source": source,
            "signed_value": -1,
            "detail": detail or None,
        })
    df = pd.DataFrame(rows, columns=SENT_COLS)
    if not df.empty:
        df = df[valid_ticker_mask(df["ticker"])].drop_duplicates()
    return df


def _date_window(cfg) -> tuple[str, str]:
    """report_date search window [start, end] as YYYYMMDD."""
    sc = cfg.section("supply_chain").get("openfda_enforcement", {}) or {}
    lookback = int(sc.get("lookback_days", 365))
    end = pd.Timestamp.utcnow().normalize()
    start = end - pd.Timedelta(days=lookback)
    return start.strftime("%Y%m%d"), end.strftime("%Y%m%d")


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source="openfda_enforcement")
    sc = cfg.section("supply_chain").get("openfda_enforcement", {}) or {}
    domains = [str(d).lower() for d in (sc.get("domains") or DEFAULT_DOMAINS)]
    firm_map = dict(DEFAULT_FIRM_TICKER_MAP)
    firm_map.update(sc.get("firm_ticker_map", {}) or {})
    api_key = (sc.get("api_key") or "").strip()  # optional; lifts rate limit only

    ua = user_agent(cfg)
    start, end = _date_window(cfg)
    page_limit = int(sc.get("page_limit", 1000))
    if limit:  # --limit caps domains pulled (smoke/dev)
        domains = domains[: int(limit)]

    th = throttle_from_cfg(cfg, "openfda_enforcement", name="openfda_enforcement")
    cache = p["cache"] / "dataset" / "openfda_enforcement"
    frames: list[pd.DataFrame] = []
    statuses: list[str] = []
    for domain in domains:
        if not th.acquire():
            res.status = "partial"
            break

        def _fetch(domain=domain):
            url = OPENFDA_URL.format(domain=domain, start=start, end=end,
                                     limit=page_limit)
            if api_key:
                url += f"&api_key={api_key}"
            status, body = get_json(url, ua=ua, timeout=60)
            if status == 404:
                # openFDA returns 404 when a query matches zero records — normal.
                return pd.DataFrame(columns=SENT_COLS)
            if status != 200 or not isinstance(body, dict):
                log.warning("openfda_enforcement: %s/enforcement -> HTTP %s",
                            domain, status)
                return pd.DataFrame(columns=SENT_COLS)
            results = body.get("results") or []
            return records_to_sentiment(results, f"openfda_{domain}", firm_map)

        df = cached_fetch(cache, domain, _fetch)
        statuses.append(df.attrs.get("status", "ok"))
        frames.append(df)

    df = (pd.concat(frames, ignore_index=True) if frames
          else pd.DataFrame(columns=SENT_COLS))
    if not df.empty:
        df = df.drop_duplicates()
    write_staging(p["staging"], "openfda_enforcement", "security_sentiment", df)
    res.staged("security_sentiment", len(df))
    if res.status == "ok":
        res.status = "ok" if not df.empty else "empty"
    res.notes = (f"openFDA enforcement {domains}: bearish recall events for "
                 f"{len(firm_map)} mapped firms (cosmetics -> food domain)")
    return res
