"""Loader: SEC insider transactions (Forms 3/4/5) -> `insider_trades`.

Source: SEC "Insider Transactions Data Sets" — quarterly ZIPs of TSVs the SEC
pre-parses from the Form 3/4/5 XML. Free, no key, no XML parsing on our side:
  https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets
This feeds the T4 insider study (docs/superpowers/specs/
2026-07-09-strategy-catalog-and-insider-study-design.md §4): open-market
purchases (code P) and sales (code S) only — awards/exercises/gifts are
compensation plumbing, not discretionary signal, and are dropped at normalize
time. Exact value = shares x price (no congress-style range midpoints).

Column names and role encodings vary slightly across vintages, so all column
access is defensive (candidate lists, like quiver._find_col), and roles accept
either 0/1 flag columns or the free-text RPTOWNER_RELATIONSHIP string.

Each quarter's transformed frame is cached to parquet, so re-runs only download
quarters not yet on disk. The newest quarter 404s until the SEC posts it —
that's a clean stop, not an error.
"""
from __future__ import annotations

import io
import logging
import zipfile
from datetime import date

import pandas as pd

from src.dataset.base import (
    LoaderResult,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.insider_form345")

SOURCE = "insider_form345"
ZIP_URL = ("https://www.sec.gov/files/structureddata/data/"
           "insider-transactions-data-sets/{q}_form345.zip")
DEFAULT_START = "2021q3"   # spec §4: study window opens 2021-07
KEEP_CODES = ("P", "S")    # open-market purchase / sale only

INSIDER_COLS = ["ticker", "issuer_cik", "insider_cik", "insider_name",
                "is_officer", "is_director", "is_ten_pct", "officer_title",
                "txn_code", "txn_date", "filing_date", "shares", "price",
                "value", "accession", "source"]


def _col(df: pd.DataFrame, *cands: str) -> str | None:
    """First matching column, case-insensitive (flat-file names vary)."""
    if df is None or df.empty:
        return None
    lower = {c.lower(): c for c in df.columns}
    for cand in cands:
        if cand.lower() in lower:
            return lower[cand.lower()]
    return None


def _iso(s: pd.Series) -> pd.Series:
    """SEC dates ('06-MAR-2024', occasionally ISO) -> 'YYYY-MM-DD' or None."""
    dt = pd.to_datetime(s, errors="coerce", format="mixed")
    return dt.dt.strftime("%Y-%m-%d").where(dt.notna(), None)


def _roles(owners: pd.DataFrame) -> pd.DataFrame:
    """Per-owner role flags from either 0/1 columns or the relationship text."""
    out = owners.copy()
    fo, fd, ft = (_col(owners, "ISOFFICER"), _col(owners, "ISDIRECTOR"),
                  _col(owners, "ISTENPERCENTOWNER"))
    rel = _col(owners, "RPTOWNER_RELATIONSHIP", "RPTOWNER_RELATIONSHIP_TXT")
    if fo or fd or ft:
        out["is_officer"] = pd.to_numeric(owners[fo], errors="coerce").fillna(0).astype(int) if fo else 0
        out["is_director"] = pd.to_numeric(owners[fd], errors="coerce").fillna(0).astype(int) if fd else 0
        out["is_ten_pct"] = pd.to_numeric(owners[ft], errors="coerce").fillna(0).astype(int) if ft else 0
    elif rel:
        txt = owners[rel].astype(str).str.lower()
        out["is_officer"] = txt.str.contains("officer").astype(int)
        out["is_director"] = txt.str.contains("director").astype(int)
        out["is_ten_pct"] = txt.str.contains("tenpercent").astype(int)
    else:
        out["is_officer"] = out["is_director"] = out["is_ten_pct"] = 0
    return out


def form345_to_frame(sub: pd.DataFrame, owners: pd.DataFrame,
                     txns: pd.DataFrame) -> pd.DataFrame:
    """SUBMISSION + REPORTINGOWNER + NONDERIV_TRANS -> tidy insider_trades rows.

    Network-free unit-tested core. Keeps DOCUMENT_TYPE == '4' (amendments 4/A
    would double-count originals), TRANS_CODE in {P,S}, price > 0, shares > 0,
    and a real trading symbol. One output row per transaction x reporting owner
    (joint filings fan out; the KB natural key absorbs re-ingest dupes).
    """
    empty = pd.DataFrame(columns=INSIDER_COLS)
    acc_s = _col(sub, "ACCESSION_NUMBER")
    acc_o = _col(owners, "ACCESSION_NUMBER")
    acc_t = _col(txns, "ACCESSION_NUMBER")
    if not (acc_s and acc_o and acc_t):
        return empty

    doc = _col(sub, "DOCUMENT_TYPE")
    s = sub[sub[doc].astype(str).str.strip() == "4"] if doc else sub
    s = pd.DataFrame({
        "accession": s[acc_s].astype(str),
        "ticker": s[_col(s, "ISSUERTRADINGSYMBOL")].astype(str).str.upper().str.strip()
                  if _col(s, "ISSUERTRADINGSYMBOL") else None,
        "issuer_cik": s[_col(s, "ISSUERCIK")].astype(str).str.strip()
                      if _col(s, "ISSUERCIK") else None,
        "filing_date": _iso(s[_col(s, "FILING_DATE")]) if _col(s, "FILING_DATE") else None,
    })
    s = s[s["ticker"].notna() & ~s["ticker"].isin(["", "NONE", "N/A", "NAN"])]

    o = _roles(owners)
    o = pd.DataFrame({
        "accession": o[acc_o].astype(str),
        "insider_cik": o[_col(o, "RPTOWNERCIK")].astype(str).str.strip()
                       if _col(o, "RPTOWNERCIK") else None,
        "insider_name": o[_col(o, "RPTOWNERNAME")].astype(str).str.strip()
                        if _col(o, "RPTOWNERNAME") else None,
        "officer_title": o[_col(o, "RPTOWNER_TITLE")]
                         if _col(o, "RPTOWNER_TITLE") else None,
        "is_officer": o["is_officer"], "is_director": o["is_director"],
        "is_ten_pct": o["is_ten_pct"],
    })

    code = _col(txns, "TRANS_CODE")
    if not code:
        return empty
    t = txns[txns[code].astype(str).str.strip().str.upper().isin(KEEP_CODES)]
    t = pd.DataFrame({
        "accession": t[acc_t].astype(str),
        "txn_code": t[code].astype(str).str.strip().str.upper(),
        "txn_date": _iso(t[_col(t, "TRANS_DATE")]) if _col(t, "TRANS_DATE") else None,
        "shares": pd.to_numeric(t[_col(t, "TRANS_SHARES")], errors="coerce")
                  if _col(t, "TRANS_SHARES") else None,
        "price": pd.to_numeric(t[_col(t, "TRANS_PRICEPERSHARE")], errors="coerce")
                 if _col(t, "TRANS_PRICEPERSHARE") else None,
    })
    t = t[(t["shares"] > 0) & (t["price"] > 0)]

    df = t.merge(s, on="accession", how="inner").merge(o, on="accession", how="inner")
    if df.empty:
        return empty
    df["value"] = df["shares"] * df["price"]
    df["source"] = SOURCE
    df = df.dropna(subset=["ticker", "txn_date", "filing_date", "insider_cik"])
    return df.reindex(columns=INSIDER_COLS).reset_index(drop=True)


def _quarters(start: str, today: date | None = None) -> list[str]:
    """['2021q3', ..., <last fully ended quarter>] inclusive."""
    today = today or date.today()
    y, q = int(start[:4]), int(start[-1])
    endy, endq = today.year, (today.month - 1) // 3  # last COMPLETE quarter
    if endq == 0:
        endy, endq = endy - 1, 4
    out = []
    while (y, q) <= (endy, endq):
        out.append(f"{y}q{q}")
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)
    return out


def _read_tsv(zf: zipfile.ZipFile, name: str) -> pd.DataFrame:
    """Read a member TSV by case-insensitive basename ('SUBMISSION.tsv')."""
    for member in zf.namelist():
        if member.rsplit("/", 1)[-1].lower() == name.lower():
            with zf.open(member) as fh:
                return pd.read_csv(fh, sep="\t", dtype=str, low_memory=False)
    return pd.DataFrame()


def _fetch_quarter(q: str, ua: str, cache_dir) -> pd.DataFrame | None:
    """Download+transform one quarter (parquet-cached). None = not available."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{q}.parquet"
    if cached.exists():
        return pd.read_parquet(cached)
    import requests
    r = requests.get(ZIP_URL.format(q=q), timeout=120, headers={"User-Agent": ua})
    if r.status_code == 404:
        return None                      # quarter not posted yet
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        df = form345_to_frame(_read_tsv(zf, "SUBMISSION.tsv"),
                              _read_tsv(zf, "REPORTINGOWNER.tsv"),
                              _read_tsv(zf, "NONDERIV_TRANS.tsv"))
    if not df.empty:            # house rule: never cache an empty result
        df.to_parquet(cached, index=False)
    return df


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source=SOURCE)
    ua = user_agent(cfg)
    th = throttle_from_cfg(cfg, SOURCE, name=SOURCE)

    ds = cfg.section("dataset") if hasattr(cfg, "section") else {}
    start = ((ds.get(SOURCE, {}) or {}).get("start_quarter")) or DEFAULT_START

    frames: list[pd.DataFrame] = []
    fetched = 0
    for q in _quarters(str(start)):
        if limit and fetched >= int(limit):
            res.status = "partial"
            break
        if not th.acquire():
            res.status = "partial"
            break
        try:
            df = _fetch_quarter(q, ua, p["cache"] / "dataset" / SOURCE)
        except Exception as e:            # degrade, never crash (house rule)
            log.warning("%s: quarter %s failed: %s", SOURCE, q, e)
            res.status = "error"
            res.notes = f"quarter {q}: {e}"
            break
        if df is None:
            log.info("%s: quarter %s not posted yet — stopping", SOURCE, q)
            break
        frames.append(df)
        fetched += 1

    out = (pd.concat(frames, ignore_index=True)
           if frames else pd.DataFrame(columns=INSIDER_COLS))
    write_staging(p["staging"], SOURCE, "insider_trades", out)
    res.staged("insider_trades", len(out))
    if res.status == "ok" and out.empty:
        res.status = "empty"
    res.notes = res.notes or (f"{len(out)} P/S rows from {fetched} quarters "
                              f"(start {start})")
    return res
