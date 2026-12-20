"""Loader: FEC candidate-committee totals -> `fec_totals`.

Campaign-money magnitude per member per cycle, feeding the corruption score's
donation component (`src/analytics/corruption.py`). Quiver's `corporatedonors`
is plan-gated on this subscription, so this replaces it with the official FEC
API (free key from api.data.gov, `FEC_API_KEY` in .env, ~1000 calls/hr).

The bioguide -> FEC-candidate-ID bridge is the same no-key congress-legislators
YAML the members loader ingests: each legislator's `id.fec` lists their
candidate IDs (a member can carry House + Senate IDs). One cheap call per
candidate ID:

    GET https://api.open.fec.gov/v1/candidate/{id}/totals/
        ?api_key=<KEY>&per_page=100&sort=-cycle

returns per-cycle committee totals (receipts/disbursements/itemized/PAC/cash).
This is MAGNITUDE only — donor-industry overlap with traded sectors needs
Schedule A itemization (future work). A missing key degrades to status
`missing`; per-candidate daily parquet cache makes reruns resumable under the
rate cap. Pure transforms (`fec_ids_from_legislators`, `totals_frame`) are
network-free for tests.
"""
from __future__ import annotations

import logging
import os

import pandas as pd
from dotenv import load_dotenv

from src.config import ROOT
from src.data.congress_gov import LEGISLATORS_URL
from src.dataset.base import (
    LoaderResult,
    cached_fetch,
    get_json,
    get_yaml,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.fec_donations")

TOTALS_URL = ("https://api.open.fec.gov/v1/candidate/{candidate_id}/totals/"
              "?api_key={api_key}&per_page=100&sort=-cycle")

FEC_COLS = ["bioguide_id", "fec_candidate_id", "cycle", "receipts",
            "disbursements", "individual_itemized", "pac_contributions",
            "cash_on_hand"]

SOURCE = "fec_donations"


def _fec_api_key() -> str:
    """FEC_API_KEY from .env; empty just gates the pull (status=missing)."""
    load_dotenv(ROOT / ".env")
    return os.environ.get("FEC_API_KEY", "")


def fec_ids_from_legislators(legislators: list) -> list[tuple[str, str]]:
    """legislators-current.yaml -> [(bioguide, fec_candidate_id), ...].

    `id.fec` is usually a list (House + Senate candidacies); a scalar is
    tolerated. Members without a bioguide or any FEC id are skipped.
    """
    out: list[tuple[str, str]] = []
    for L in legislators or []:
        ids = (L.get("id") or {}) if isinstance(L, dict) else {}
        bio = ids.get("bioguide")
        fec = ids.get("fec")
        if not bio or not fec:
            continue
        for cid in fec if isinstance(fec, list) else [fec]:
            if cid:
                out.append((bio, str(cid)))
    return out


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def totals_frame(bioguide: str, candidate_id: str, payload: object,
                 cycles: list[int] | None = None) -> pd.DataFrame:
    """A `/candidate/{id}/totals/` JSON body -> tidy `fec_totals` rows.

    Pure + network-free. One row per parseable cycle; junk items are skipped,
    never fatal. `cycles`, when given, keeps only those election cycles.
    """
    results = payload.get("results") if isinstance(payload, dict) else None
    rows = []
    for r in results or []:
        if not isinstance(r, dict):
            continue
        try:
            cycle = int(r.get("cycle"))
        except (TypeError, ValueError):
            continue
        if cycles and cycle not in cycles:
            continue
        rows.append({
            "bioguide_id": bioguide,
            "fec_candidate_id": candidate_id,
            "cycle": cycle,
            "receipts": _num(r.get("receipts")),
            "disbursements": _num(r.get("disbursements")),
            "individual_itemized": _num(r.get("individual_itemized_contributions")),
            "pac_contributions": _num(r.get("other_political_committee_contributions")),
            "cash_on_hand": _num(r.get("last_cash_on_hand_end_period")),
        })
    return pd.DataFrame(rows, columns=FEC_COLS)


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source=SOURCE)
    ua = user_agent(cfg)

    api_key = _fec_api_key()
    if not api_key:
        write_staging(p["staging"], SOURCE, "fec_totals",
                      pd.DataFrame(columns=FEC_COLS))
        res.status = "missing"
        res.notes = "FEC_API_KEY not set in .env -> no totals pulled (free key: api.data.gov)"
        return res

    cycles = [int(c) for c in (cfg.dataset.get("fec", {}) or {}).get("cycles", []) or []]

    try:
        legislators = get_yaml(LEGISLATORS_URL, ua)
    except Exception as e:
        log.warning("fec_donations: legislators feed failed: %s", e)
        res.status, res.notes = "error", f"legislators feed failed: {e}"
        return res
    pairs = fec_ids_from_legislators(legislators)
    if limit:  # --limit caps how many candidate IDs to pull (smoke/dev)
        pairs = pairs[: int(limit)]
    if not pairs:
        res.status, res.notes = "empty", "no FEC candidate ids in legislators feed"
        write_staging(p["staging"], SOURCE, "fec_totals", pd.DataFrame(columns=FEC_COLS))
        return res

    th = throttle_from_cfg(cfg, "fec", name="fec")
    cache = p["cache"] / "dataset" / "fec_totals"
    frames: list[pd.DataFrame] = []
    pulled = 0
    for bio, cid in pairs:
        if not th.acquire():
            res.status = "partial"
            break

        def _fetch(bio=bio, cid=cid):
            url = TOTALS_URL.format(candidate_id=cid, api_key=api_key)
            status, j = get_json(url, ua)
            if status != 200 or j is None:
                log.warning("fec_donations: %s -> HTTP %s (no data)", cid, status)
                return pd.DataFrame(columns=FEC_COLS)
            return totals_frame(bio, cid, j, cycles=cycles or None)

        df = cached_fetch(cache, f"{bio}_{cid}", _fetch)
        if not df.empty:
            pulled += 1
        frames.append(df)

    out = (pd.concat(frames, ignore_index=True) if frames
           else pd.DataFrame(columns=FEC_COLS))
    if not out.empty:
        out = out[FEC_COLS].drop_duplicates(
            subset=["bioguide_id", "fec_candidate_id", "cycle"], keep="last")

    write_staging(p["staging"], SOURCE, "fec_totals", out)
    res.staged("fec_totals", len(out))
    if res.status == "ok" and out.empty:
        res.status = "empty"
    res.notes = f"FEC committee totals for {pulled}/{len(pairs)} candidate ids"
    return res
