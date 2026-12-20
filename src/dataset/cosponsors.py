"""Loader: co-sponsorship network -> `member_interactions` (source=cosponsor).

The strongest, most reliable edge in a member's "sphere of interaction": who
backs whose bills. Both ends are BioGuide IDs, so the graph joins straight to
`members` with no name matching.

Source is **GovInfo bulk data** (https://www.govinfo.gov/bulkdata/BILLSTATUS) —
no key, no rate limit, no per-bill API calls (the api.congress.gov per-member
endpoint was timing out). One ZIP per (congress, bill-type) carries every bill's
status XML, including its sponsor and cosponsors with sponsorshipDates. We parse
those into (sponsor, cosponsor) pairs and emit a member<->member edge whenever
EITHER end is one of the top-N most-frequent traders — capturing both "the bills
this member authored that others back" and "whose bills this member backs".

Pure transforms (`parse_billstatus_zip`, `edges_from_records`) are split from the
download so they unit-test on a synthetic ZIP with no network.
"""
from __future__ import annotations

import io
import logging
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from src.dataset.base import (
    INTERACTION_COLS,
    LoaderResult,
    cached_fetch,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)
from src.dataset.trades import top_traders_from_cfg

log = logging.getLogger("agent.dataset.cosponsors")

GOVINFO_ZIP = ("https://www.govinfo.gov/bulkdata/BILLSTATUS/"
               "{congress}/{btype}/BILLSTATUS-{congress}-{btype}.zip")
REC_COLS = ["bill_id", "date_introduced", "sponsor_bio", "sponsor_name",
            "cosponsor_bio", "cosponsor_name", "cosponsor_date"]


def _txt(elem, path) -> str | None:
    e = elem.find(path)
    return e.text.strip() if (e is not None and e.text and e.text.strip()) else None


def _bill_records(bill) -> list[dict]:
    """One <bill> element -> (sponsor, cosponsor) pair rows (one per cosponsor)."""
    cong, typ, num = _txt(bill, "congress"), _txt(bill, "type"), _txt(bill, "number")
    if not (cong and typ and num):
        return []
    bill_id = f"{typ.lower()}{num}-{cong}"
    introduced = _txt(bill, "introducedDate")
    sp = bill.find("sponsors")
    first = sp.find("item") if sp is not None else None
    sponsor_bio = _txt(first, "bioguideId") if first is not None else None
    sponsor_name = (first.findtext("fullName") if first is not None else None)
    cs = bill.find("cosponsors")
    rows = []
    for item in (cs.findall("item") if cs is not None else []):
        cb = _txt(item, "bioguideId")
        if not cb:
            continue
        rows.append({
            "bill_id": bill_id, "date_introduced": introduced,
            "sponsor_bio": sponsor_bio, "sponsor_name": sponsor_name,
            "cosponsor_bio": cb, "cosponsor_name": item.findtext("fullName"),
            "cosponsor_date": _txt(item, "sponsorshipDate"),
        })
    return rows


def parse_billstatus_zip(content: bytes) -> pd.DataFrame:
    """A BILLSTATUS bulk ZIP -> tidy (sponsor, cosponsor) pair records.

    Defensive: a bad ZIP or a bill XML that won't parse is skipped, never fatal.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except Exception as e:
        log.warning("cosponsors: bad/empty zip: %s", e)
        return pd.DataFrame(columns=REC_COLS)
    rows: list[dict] = []
    with zf:
        for nm in zf.namelist():
            if not nm.lower().endswith(".xml"):
                continue
            try:
                root = ET.fromstring(zf.read(nm))
            except Exception:
                continue
            bill = root.find("bill")
            if bill is not None:
                rows += _bill_records(bill)
    return pd.DataFrame(rows, columns=REC_COLS)


def _edge(bio: str, cp_id: str, cp_name, date, bill_id: str) -> dict:
    return {
        "bioguide_id": bio, "source": "cosponsor", "kind": "cosponsor",
        "counterparty_type": "member", "counterparty_id": cp_id,
        "counterparty_name": cp_name, "date": date or None,
        "ticker": None, "detail": bill_id,
    }


def edges_from_records(records: pd.DataFrame, top: set) -> list[dict]:
    """(sponsor, cosponsor) pairs -> member<->member edges touching a top trader.

    BOTH directions: when the top trader is the sponsor, each cosponsor is a
    counterparty in their sphere; when the top trader is a cosponsor, the bill's
    sponsor is. Dated by the cosponsor's sponsorshipDate (the moment the
    relationship is expressed), falling back to the bill's introduced date.
    Self-edges are dropped.
    """
    if records is None or records.empty:
        return []
    out = []
    for r in records.itertuples(index=False):
        date = r.cosponsor_date or r.date_introduced
        sb, cb = r.sponsor_bio, r.cosponsor_bio
        if not (sb and cb) or sb == cb:
            continue
        if sb in top:
            out.append(_edge(sb, cb, r.cosponsor_name, date, r.bill_id))
        if cb in top:
            out.append(_edge(cb, sb, r.sponsor_name, date, r.bill_id))
    return out


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source="cosponsors")
    net = cfg.dataset.get("network", {}) or {}
    n = int(net.get("top_traders_n", 20))
    congresses = [str(x) for x in (net.get("cosponsor_congresses") or [119])]
    btypes = [str(x).lower() for x in (net.get("cosponsor_bill_types")
                                       or ["hr", "s", "hjres", "sjres"])]
    lookback = int(net.get("cosponsor_lookback_days", 730))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback)).strftime("%Y-%m-%d")

    ua = user_agent(cfg)
    top = set(top_traders_from_cfg(cfg, n))
    if not top:
        res.status, res.notes = "empty", "no top traders (Quiver congress pull empty/gated)"
        return res

    jobs = [(c, b) for c in congresses for b in btypes]
    if limit:  # --limit caps how many (congress, bill-type) ZIPs to pull (smoke/dev)
        jobs = jobs[: int(limit)]
    th = throttle_from_cfg(cfg, "govinfo", name="govinfo")
    cache = p["cache"] / "dataset" / "billstatus"
    frames: list[pd.DataFrame] = []
    for cong, b in jobs:
        if not th.acquire():
            res.status = "partial"
            break

        def _fetch(cong=cong, b=b):
            url = GOVINFO_ZIP.format(congress=cong, btype=b)
            try:
                r = requests.get(url, headers={"User-Agent": ua}, timeout=180)
            except Exception as e:
                log.warning("cosponsors: download failed %s: %s", url, e)
                return pd.DataFrame(columns=REC_COLS)
            if r.status_code != 200:
                log.warning("cosponsors: %s -> HTTP %s", url, r.status_code)
                return pd.DataFrame(columns=REC_COLS)
            return parse_billstatus_zip(r.content)

        frames.append(cached_fetch(cache, f"{cong}_{b}", _fetch))

    records = (pd.concat(frames, ignore_index=True) if frames
               else pd.DataFrame(columns=REC_COLS))
    df = pd.DataFrame(edges_from_records(records, top), columns=INTERACTION_COLS).drop_duplicates()
    if not df.empty:
        df = df[df["date"].isna() | (df["date"] >= cutoff)]
    write_staging(p["staging"], "cosponsors", "member_interactions", df)
    res.staged("member_interactions", len(df))
    if res.status == "ok":
        res.status = "ok" if not df.empty else "empty"
    res.notes = (f"GovInfo BILLSTATUS {congresses}x{btypes}: "
                 f"member<->member edges for top-{len(top)} traders")
    return res
