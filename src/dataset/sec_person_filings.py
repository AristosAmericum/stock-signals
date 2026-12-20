"""Loader: SEC EDGAR filings by specific PEOPLE -> `principal_filings` (events)
plus parsed Form 4/5 open-market transactions -> `insider_trades`.

Where the sibling `insider_form345` loader ingests the SEC's quarterly pre-parsed
flat files across the WHOLE market, this loader polls a handful of named
reporting-owner CIKs (Donald Trump Jr. 0002016181, Eric Trump 0002057754) so a
new Section 16 filing from someone we care about surfaces within a day, months
before the quarterly ZIP posts. Two outputs per run:

  (a) an EVENT row per filing (every form) into `principal_filings` — a "new
      filing released" tripwire, no PDF/XML parsing needed; and
  (b) for forms EXACTLY '4' or '5', the open-market purchase/sale transactions
      parsed from the raw ownership XML into `insider_trades`, sharing that
      table's natural key so the same filing that later arrives via the
      quarterly loader dedupes to ONE row.

Amendments (4/A, 5/A) get an event row but their transactions are NOT parsed —
`insider_form345` drops amendments too (they restate an original), so parsing
them here would double-count. Form 3 is initial holdings only (no transactions).

Design mirrors the other loaders: pure, network-free transforms
(`filings_frame`, `form4_trades`) are split from the two thin network functions
(`_fetch_submissions`, `_fetch_xml`), which tests monkeypatch. Each accession's
parsed trade frame is parquet-cached so a re-run skips the XML refetch; the
submissions JSON (2 cheap calls/run) is not cached. SEC returns 403 without a
contact-email User-Agent, so every request carries `user_agent(cfg)`.
"""
from __future__ import annotations

import logging
import os
import xml.etree.ElementTree as ET

import pandas as pd

from src.dataset.base import (
    LoaderResult,
    get_json,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)
# Reuse the sibling loader's column contract + date normaliser so the shared
# `insider_trades` natural key produces IDENTICAL uids for the same filing.
from src.dataset.insider_form345 import INSIDER_COLS, KEEP_CODES, _iso

log = logging.getLogger("agent.dataset.sec_person_filings")

SOURCE = "sec_person_filings"
FILING_COLS = ["principal_id", "person", "cik", "form", "filed_date",
               "source", "title", "url"]

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"
ARCHIVE_BASE = "https://www.sec.gov/Archives/edgar/data/{cik}/{accn}/"
# Forms whose raw XML we parse into insider_trades. Exactly '4'/'5' — amendments
# (4/A, 5/A) and '3' (holdings) are event-only, matching insider_form345's drops.
TXN_FORMS = ("4", "5")


# --------------------------------------------------------------------------- #
# XML helpers (SEC ownership docs wrap most leaf values in <value>...</value>)
# --------------------------------------------------------------------------- #
def _text(el) -> str | None:
    return el.text.strip() if (el is not None and el.text and el.text.strip()) else None


def _find_text(root, path: str) -> str | None:
    if root is None:
        return None
    return _text(root.find(path))


def _find_val(el, path: str) -> str | None:
    """Value of a node that is either <x>v</x> or <x><value>v</value></x>."""
    if el is None:
        return None
    node = el.find(path)
    if node is None:
        return None
    inner = node.find("value")
    return _text(inner) if inner is not None else _text(node)


def _flag(rel, tag: str) -> int:
    """Relationship boolean ('1'/'true'/'yes' -> 1, else 0)."""
    val = _find_val(rel, tag) if rel is not None else None
    return 1 if str(val or "").strip().lower() in ("1", "true", "yes", "y") else 0


def _unpad(cik) -> str | None:
    """SEC CIK -> unpadded canonical form ('0002016181' -> '2016181')."""
    s = str(cik or "").strip()
    if not s:
        return None
    try:
        return str(int(s))
    except (TypeError, ValueError):
        return s or None


# --------------------------------------------------------------------------- #
# recent-filings iteration (shared by filings_frame + load's txn parse)
# --------------------------------------------------------------------------- #
def _recent_rows(subm: dict, cik: str) -> list[dict]:
    """Zip `filings.recent` arrays into per-filing dicts.

    Each dict carries: form, accession (DASHED), filed_date, url, has_xml.
    url is the RAW primary-document URL (xsl viewer prefix stripped so a Form
    4/5 URL reaches the ownership XML); a missing primaryDocument falls back to
    the accession index URL and marks has_xml False (no transaction parse).
    """
    recent = (((subm or {}).get("filings") or {}).get("recent") or {})
    forms = list(recent.get("form") or [])
    accns = list(recent.get("accessionNumber") or [])
    dates = list(recent.get("filingDate") or [])
    docs = list(recent.get("primaryDocument") or [])
    cik_int = _unpad(cik) or "0"

    out: list[dict] = []
    for i in range(len(forms)):
        form = str(forms[i]).strip()
        accn = str(accns[i]).strip() if i < len(accns) else ""
        fdate = str(dates[i]).strip() if i < len(dates) else ""
        doc = str(docs[i]).strip() if i < len(docs) else ""
        base = ARCHIVE_BASE.format(cik=cik_int, accn=accn.replace("-", ""))
        if doc and doc.lower() not in ("nan", "none"):
            url, has_xml = base + os.path.basename(doc), True
        else:
            url, has_xml = base, False
        out.append({"form": form, "accession": accn,
                    "filed_date": fdate or None, "url": url, "has_xml": has_xml})
    return out


def filings_frame(subm: dict, name: str, principal_id: str, cik: str) -> pd.DataFrame:
    """SEC submissions JSON -> one `principal_filings` event row per filing.

    Network-free unit-tested core. EVERY form becomes an event row (source
    'sec', cik unpadded, title = form — enriched with the issuer ticker later
    for parsed 4/5s). Amendments like 13D/A are ordinary event rows.
    """
    rows = _recent_rows(subm, cik)
    cik_u = _unpad(cik)
    data = [{
        "principal_id": principal_id,
        "person": name,
        "cik": cik_u,
        "form": r["form"],
        "filed_date": r["filed_date"],
        "source": "sec",
        "title": r["form"],
        "url": r["url"],
    } for r in rows]
    return pd.DataFrame(data, columns=FILING_COLS)


# --------------------------------------------------------------------------- #
# Form 4/5 transaction parse
# --------------------------------------------------------------------------- #
def form4_trades(xml_text: str, filing_date: str, accession: str) -> pd.DataFrame:
    """Raw Form 4/5 ownership XML -> tidy `insider_trades` rows.

    Network-free. Keeps nonDerivativeTransaction rows with transactionCode in
    {P,S}, shares > 0, price > 0 — exactly what insider_form345 keeps. Column
    semantics mirror that loader so a shared natural key
    [accession, insider_cik, ticker, txn_date, txn_code, shares, price] hashes
    to the SAME uid: accession stays DASHED, insider_cik is unpadded str(int),
    ticker is uppercased, value = shares * price. Form 3 (no transactions),
    malformed XML, or an all-dropped filing -> empty typed frame (no crash).
    """
    empty = pd.DataFrame(columns=INSIDER_COLS)
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return empty

    ticker = (_find_text(root, "issuer/issuerTradingSymbol") or "").upper().strip()
    issuer_cik = _unpad(_find_text(root, "issuer/issuerCik"))
    insider_cik = _unpad(_find_text(root, "reportingOwner/reportingOwnerId/rptOwnerCik"))
    insider_name = _find_text(root, "reportingOwner/reportingOwnerId/rptOwnerName")
    rel = root.find("reportingOwner/reportingOwnerRelationship")
    is_officer = _flag(rel, "isOfficer")
    is_director = _flag(rel, "isDirector")
    is_ten_pct = _flag(rel, "isTenPercentOwner")
    officer_title = _find_text(rel, "officerTitle") if rel is not None else None

    recs = []
    for tx in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        recs.append({
            "txn_code": (_find_val(tx, "transactionCoding/transactionCode") or "").strip().upper(),
            "txn_date_raw": _find_val(tx, "transactionDate"),
            "shares_raw": _find_val(tx, "transactionAmounts/transactionShares"),
            "price_raw": _find_val(tx, "transactionAmounts/transactionPricePerShare"),
        })
    if not recs:
        return empty

    t = pd.DataFrame(recs)
    t = t[t["txn_code"].isin(KEEP_CODES)]
    if t.empty:
        return empty
    # pd.to_numeric (same as insider_form345) so identical inputs yield identical
    # dtypes -> identical make_uid string parts across the two loaders.
    t["shares"] = pd.to_numeric(t["shares_raw"], errors="coerce")
    t["price"] = pd.to_numeric(t["price_raw"], errors="coerce")
    t = t[(t["shares"] > 0) & (t["price"] > 0)]
    if t.empty:
        return empty

    out = pd.DataFrame({
        "ticker": ticker or None,
        "issuer_cik": issuer_cik,
        "insider_cik": insider_cik,
        "insider_name": insider_name,
        "is_officer": is_officer,
        "is_director": is_director,
        "is_ten_pct": is_ten_pct,
        "officer_title": officer_title,
        "txn_code": t["txn_code"].to_numpy(),
        "txn_date": _iso(t["txn_date_raw"]).to_numpy(),
        "filing_date": _iso(pd.Series([filing_date] * len(t))).to_numpy(),
        "shares": t["shares"].to_numpy(),
        "price": t["price"].to_numpy(),
        "value": (t["shares"] * t["price"]).to_numpy(),
        "accession": accession,
        "source": SOURCE,
    })
    out = out.dropna(subset=["ticker", "txn_date", "insider_cik"])
    return out.reindex(columns=INSIDER_COLS).reset_index(drop=True)


def _issuer_label(xml_text: str) -> tuple[str | None, str | None]:
    """(ticker, issuerName) for best-effort event-row title enrichment."""
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return None, None
    tkr = (_find_text(root, "issuer/issuerTradingSymbol") or "").upper().strip() or None
    return tkr, _find_text(root, "issuer/issuerName")


# --------------------------------------------------------------------------- #
# network (thin; monkeypatched in tests)
# --------------------------------------------------------------------------- #
def _fetch_submissions(cik: str, ua: str) -> dict | None:
    """GET the reporting-owner submissions JSON. None on any non-200/bad body."""
    url = SUBMISSIONS_URL.format(cik10=str(_unpad(cik) or "0").zfill(10))
    status, body = get_json(url, ua=ua, timeout=45)
    if status != 200 or not isinstance(body, dict):
        log.warning("%s: submissions fetch CIK=%s -> HTTP %s", SOURCE, cik, status)
        return None
    return body


def _fetch_xml(url: str, ua: str) -> str | None:
    """GET raw ownership XML text. None on failure (loader degrades, never crashes)."""
    import requests
    try:
        r = requests.get(url, headers={"User-Agent": ua}, timeout=60)
    except Exception as e:
        log.warning("%s: XML fetch failed %s: %s", SOURCE, url, e)
        return None
    if r.status_code != 200:
        log.warning("%s: XML fetch %s -> HTTP %s", SOURCE, url, r.status_code)
        return None
    return r.text


# --------------------------------------------------------------------------- #
# orchestrator
# --------------------------------------------------------------------------- #
def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source=SOURCE)
    ua = user_agent(cfg)
    th = throttle_from_cfg(cfg, SOURCE, name=SOURCE)

    persons = (cfg.dataset.get("sec_persons", {}) or {})
    cache_dir = p["cache"] / "dataset" / SOURCE
    cache_dir.mkdir(parents=True, exist_ok=True)

    all_events: list[pd.DataFrame] = []
    all_trades: list[pd.DataFrame] = []
    n_persons = 0
    n_ok = 0
    n_failed = 0
    limited = False
    throttled = False

    for slug, spec in persons.items():
        spec = spec or {}
        cik = spec.get("cik")
        if not cik:
            continue
        n_persons += 1
        name = spec.get("name") or slug
        pid = spec.get("principal_id") or slug

        subm = _fetch_submissions(cik, ua)
        if subm is None:
            n_failed += 1
            continue
        n_ok += 1

        events = filings_frame(subm, name, pid, cik)
        processed = 0
        for r in _recent_rows(subm, cik):
            if throttled:
                break
            if r["form"] not in TXN_FORMS or not r["has_xml"]:
                continue
            if limit is not None and processed >= int(limit):
                limited = True
                break

            cached = cache_dir / f"{r['accession']}.parquet"
            if cached.exists():
                try:
                    all_trades.append(pd.read_parquet(cached))
                except Exception as e:
                    log.warning("%s: cache read %s failed: %s", SOURCE, cached, e)
                processed += 1
                continue

            if not th.acquire():
                throttled = True
                break
            xml_text = _fetch_xml(r["url"], ua)
            if xml_text is None:
                continue  # degrade this accession, keep going
            tf = form4_trades(xml_text, r["filed_date"], r["accession"])
            try:
                tf.to_parquet(cached, index=False)   # cache even empty for resume
            except Exception as e:
                log.warning("%s: cache write %s failed: %s", SOURCE, cached, e)
            all_trades.append(tf)
            # best-effort title enrichment on the parsed filing's event row
            tkr, issuer = _issuer_label(xml_text)
            if tkr:
                label = f"{r['form']} {tkr}" + (f" ({issuer})" if issuer else "")
                events.loc[events["url"] == r["url"], "title"] = label
            processed += 1

        all_events.append(events)
        if throttled:
            break

    events_out = (pd.concat(all_events, ignore_index=True)
                  if all_events else pd.DataFrame(columns=FILING_COLS))
    trades_out = (pd.concat(all_trades, ignore_index=True)
                  if all_trades else pd.DataFrame(columns=INSIDER_COLS))

    write_staging(p["staging"], SOURCE, "principal_filings", events_out)
    write_staging(p["staging"], SOURCE, "insider_trades", trades_out)
    res.staged("principal_filings", len(events_out))
    res.staged("insider_trades", len(trades_out))

    # status: all fetches failed -> error; some failed / throttled / limited ->
    # partial; nothing anywhere -> empty; otherwise ok.
    if n_persons and n_ok == 0:
        res.status = "error"
        res.notes = f"all {n_persons} submissions fetches failed"
    elif n_failed or throttled or limited:
        res.status = "partial"
        bits = []
        if n_failed:
            bits.append(f"{n_failed}/{n_persons} submissions failed")
        if throttled:
            bits.append("throttle cap reached")
        if limited:
            bits.append(f"limit={limit} per person")
        res.notes = "; ".join(bits)
    elif events_out.empty and trades_out.empty:
        res.status = "empty"
    else:
        res.status = "ok"

    res.notes = res.notes or (f"{len(events_out)} filing events, "
                              f"{len(trades_out)} P/S trades from {n_ok} people")
    return res
