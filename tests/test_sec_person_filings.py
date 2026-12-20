"""Network-free tests for the `sec_person_filings` loader.

The loader polls SEC EDGAR for ALL filings by specific PEOPLE (reporting-owner
CIKs) and stages (a) filing EVENT rows into `principal_filings` and (b) parsed
Form 4/5 open-market transactions into the shared `insider_trades` table,
dedupe-compatible with the quarterly `insider_form345` loader.

Following the split-transform discipline of the sibling loader tests: the two
pure transforms (`filings_frame`, `form4_trades`) are exercised on synthetic
SEC fixtures with zero network, and `load()` runs end-to-end with the two
network functions monkeypatched.
"""
from __future__ import annotations

import types
from pathlib import Path

import pandas as pd

from src.dataset import sec_person_filings as spf
from src.dataset.insider_form345 import INSIDER_COLS, form345_to_frame
from src.storage.dataset_db import TABLES, make_uid


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def _subm(forms, accns, dates, docs):
    """Minimal SEC submissions JSON (only the arrays the loader reads)."""
    return {"filings": {"recent": {
        "form": forms, "accessionNumber": accns,
        "filingDate": dates, "primaryDocument": docs}}}


# A synthetic Form 4 XML: open-market P + S (kept), an A award and an M
# exercise (dropped by code), and a zero-price P (dropped by price>0). Issuer
# ticker lower-cased to prove it is upper-cased; issuer name carries an
# entity-escaped ampersand.
FORM4_XML = """<?xml version="1.0"?>
<ownershipDocument>
  <documentType>4</documentType>
  <issuer>
    <issuerCik>0001849635</issuerCik>
    <issuerName>Trump Media &amp; Technology Group Corp.</issuerName>
    <issuerTradingSymbol>djt</issuerTradingSymbol>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerCik>0002016181</rptOwnerCik>
      <rptOwnerName>Trump Donald John Jr.</rptOwnerName>
    </reportingOwnerId>
    <reportingOwnerRelationship>
      <isDirector>1</isDirector>
      <isOfficer>0</isOfficer>
      <isTenPercentOwner>1</isTenPercentOwner>
      <officerTitle></officerTitle>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <securityTitle><value>Common Stock</value></securityTitle>
      <transactionDate><value>2024-06-01</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>1000</value></transactionShares>
        <transactionPricePerShare><value>30.50</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-06-02</value></transactionDate>
      <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>500</value></transactionShares>
        <transactionPricePerShare><value>40.00</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-06-03</value></transactionDate>
      <transactionCoding><transactionCode>A</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>200</value></transactionShares>
        <transactionPricePerShare><value>0</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-06-04</value></transactionDate>
      <transactionCoding><transactionCode>M</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>300</value></transactionShares>
        <transactionPricePerShare><value>10.00</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-06-05</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>100</value></transactionShares>
        <transactionPricePerShare><value>0</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>"""


# Form 3 = initial holdings, no nonDerivativeTransaction at all.
FORM3_XML = """<?xml version="1.0"?>
<ownershipDocument>
  <documentType>3</documentType>
  <issuer>
    <issuerCik>0001849635</issuerCik>
    <issuerName>Trump Media &amp; Technology Group Corp.</issuerName>
    <issuerTradingSymbol>DJT</issuerTradingSymbol>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerCik>0002016181</rptOwnerCik>
      <rptOwnerName>Trump Donald John Jr.</rptOwnerName>
    </reportingOwnerId>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeHolding>
      <securityTitle><value>Common Stock</value></securityTitle>
      <postTransactionAmounts>
        <sharesOwnedFollowingTransaction><value>5000</value></sharesOwnedFollowingTransaction>
      </postTransactionAmounts>
    </nonDerivativeHolding>
  </nonDerivativeTable>
</ownershipDocument>"""


# Single-transaction Form 4 for the dedupe pin (one row out).
FORM4_XML_SINGLE = """<?xml version="1.0"?>
<ownershipDocument>
  <documentType>4</documentType>
  <issuer>
    <issuerCik>0001849635</issuerCik>
    <issuerName>Trump Media Group</issuerName>
    <issuerTradingSymbol>DJT</issuerTradingSymbol>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerCik>0002016181</rptOwnerCik>
      <rptOwnerName>Trump Donald John Jr.</rptOwnerName>
    </reportingOwnerId>
    <reportingOwnerRelationship>
      <isDirector>1</isDirector>
      <isOfficer>0</isOfficer>
      <isTenPercentOwner>1</isTenPercentOwner>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2024-06-30</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>1000</value></transactionShares>
        <transactionPricePerShare><value>30.50</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>"""


def _fake_cfg(tmp_path: Path, *, cap: int | None = None, persons=None):
    """SimpleNamespace cfg mirroring the real Config surface the loader uses:
    a `.dataset` dict + a `.path()` resolver. sleep=0 so tests never block."""
    if persons is None:
        persons = {"trump_jr": {"name": "Donald Trump Jr.",
                                "cik": "0002016181", "principal_id": "trump_jr"}}
    rl = {"sleep_seconds": 0.0}
    if cap is not None:
        rl["max_calls_per_run"] = cap
    return types.SimpleNamespace(
        dataset={
            "staging_dir": str(tmp_path / "staging"),
            "raw_cache_dir": str(tmp_path / "cache"),
            "reference_db_path": str(tmp_path / "reference.sqlite"),
            "user_agent": "test-agent/1.0 (test@example.com)",
            "sec_persons": persons,
            "rate_limits": {"sec_person_filings": rl},
        },
        path=lambda p: Path(p))


# --------------------------------------------------------------------------- #
# 1. filings_frame
# --------------------------------------------------------------------------- #
def test_filings_frame_events_urls_and_columns():
    subm = _subm(
        forms=["4", "13D/A"],
        accns=["0002016181-24-000001", "0002016181-24-000002"],
        dates=["2024-06-01", "2024-04-01"],
        docs=["xslF345X05/wf-form4.xml", "primary_doc.html"])
    df = spf.filings_frame(subm, "Donald Trump Jr.", "trump_jr", "0002016181")

    # exact column contract (no uid — that is computed at merge)
    assert list(df.columns) == spf.FILING_COLS

    # every form becomes an event row, incl. the 13D/A amendment
    assert set(df["form"]) == {"4", "13D/A"}
    assert (df["source"] == "sec").all()
    assert (df["person"] == "Donald Trump Jr.").all()
    assert (df["principal_id"] == "trump_jr").all()

    # cik unpadded on every row
    assert (df["cik"] == "2016181").all()

    f4 = df[df["form"] == "4"].iloc[0]
    assert f4["filed_date"] == "2024-06-01"
    # xsl viewer prefix stripped so the URL reaches the RAW ownership XML
    assert f4["url"] == ("https://www.sec.gov/Archives/edgar/data/2016181/"
                         "000201618124000001/wf-form4.xml")

    d13 = df[df["form"] == "13D/A"].iloc[0]
    assert d13["url"] == ("https://www.sec.gov/Archives/edgar/data/2016181/"
                          "000201618124000002/primary_doc.html")


def test_filings_frame_missing_primary_doc_uses_index_url():
    subm = _subm(forms=["4"], accns=["0002016181-24-000007"],
                 dates=["2024-06-01"], docs=[""])
    df = spf.filings_frame(subm, "Donald Trump Jr.", "trump_jr", "0002016181")
    assert df.iloc[0]["url"] == ("https://www.sec.gov/Archives/edgar/data/"
                                 "2016181/000201618124000007/")


# --------------------------------------------------------------------------- #
# 2. form4_trades
# --------------------------------------------------------------------------- #
def test_form4_trades_keeps_ps_drops_am_and_zero_price():
    df = spf.form4_trades(FORM4_XML, "2024-06-06", "0002016181-24-000001")

    assert list(df.columns) == INSIDER_COLS
    # P + S survive; A, M, and the zero-price P are all dropped
    assert len(df) == 2
    assert set(df["txn_code"]) == {"P", "S"}

    # ticker upper-cased, accession stays DASHED, cik unpadded
    assert (df["ticker"] == "DJT").all()
    assert (df["accession"] == "0002016181-24-000001").all()
    assert (df["insider_cik"] == "2016181").all()
    assert (df["source"] == "sec_person_filings").all()
    assert (df["filing_date"] == "2024-06-06").all()

    p = df[df["txn_code"] == "P"].iloc[0]
    assert p["shares"] == 1000 and p["price"] == 30.5
    assert p["value"] == 30500.0
    assert p["txn_date"] == "2024-06-01"
    assert int(p["is_director"]) == 1 and int(p["is_officer"]) == 0

    s = df[df["txn_code"] == "S"].iloc[0]
    assert s["value"] == 20000.0


# --------------------------------------------------------------------------- #
# 3. Form 3 -> empty, no crash
# --------------------------------------------------------------------------- #
def test_form3_yields_empty_frame_no_crash():
    df = spf.form4_trades(FORM3_XML, "2024-05-01", "0002016181-24-000003")
    assert df.empty
    assert list(df.columns) == INSIDER_COLS


def test_form4_trades_garbage_xml_is_safe():
    df = spf.form4_trades("<not-xml", "2024-05-01", "x-1")
    assert df.empty and list(df.columns) == INSIDER_COLS


# --------------------------------------------------------------------------- #
# 4. non-3/4/5 forms trigger NO XML fetch
# --------------------------------------------------------------------------- #
def test_non_345_forms_trigger_no_xml_fetch(tmp_path, monkeypatch):
    subm = _subm(forms=["8-K", "13D/A", "SC 13G"],
                 accns=["a-1", "a-2", "a-3"],
                 dates=["2024-06-01", "2024-05-01", "2024-04-01"],
                 docs=["d1.htm", "d2.htm", "d3.htm"])
    monkeypatch.setattr(spf, "_fetch_submissions", lambda cik, ua: subm)

    calls = {"n": 0}

    def _no_xml(url, ua):
        calls["n"] += 1
        return None
    monkeypatch.setattr(spf, "_fetch_xml", _no_xml)

    res = spf.load(_fake_cfg(tmp_path))
    assert calls["n"] == 0
    # all three still land as events
    events = pd.read_parquet(
        tmp_path / "staging" / "sec_person_filings" / "principal_filings.parquet")
    assert set(events["form"]) == {"8-K", "13D/A", "SC 13G"}
    assert res.tables.get("insider_trades") == 0


# --------------------------------------------------------------------------- #
# 5. load() end-to-end
# --------------------------------------------------------------------------- #
def _e2e_subm():
    return _subm(
        forms=["4", "4/A", "3", "13D/A"],
        accns=["0002016181-24-000001", "0002016181-24-000002",
               "0002016181-24-000003", "0002016181-24-000004"],
        dates=["2024-06-01", "2024-06-05", "2024-05-01", "2024-04-01"],
        docs=["xslF345X05/wf-form4.xml", "xslF345X05/wf-form4a.xml",
              "xslF345X03/wf-form3.xml", "primary_doc.html"])


def _xml_router(url):
    if url.endswith("000201618124000001/wf-form4.xml"):
        return FORM4_XML
    if url.endswith("000201618124000002/wf-form4a.xml"):
        return FORM4_XML  # would-be 4/A trades, but 4/A must be skipped
    if url.endswith("wf-form3.xml"):
        return FORM3_XML
    return None


def test_load_end_to_end_stages_both_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(spf, "_fetch_submissions", lambda cik, ua: _e2e_subm())
    calls = {"n": 0}

    def _xml(url, ua):
        calls["n"] += 1
        return _xml_router(url)
    monkeypatch.setattr(spf, "_fetch_xml", _xml)

    cfg = _fake_cfg(tmp_path)
    res = spf.load(cfg)
    assert res.status == "ok"

    sdir = tmp_path / "staging" / "sec_person_filings"
    events = pd.read_parquet(sdir / "principal_filings.parquet")
    trades = pd.read_parquet(sdir / "insider_trades.parquet")

    # BOTH tables staged; every declared form is an event
    assert set(events["form"]) == {"4", "4/A", "3", "13D/A"}

    # only the exact-"4" filing produced trades (P+S); the 4/A did NOT
    assert list(trades.columns) == INSIDER_COLS
    assert len(trades) == 2
    assert set(trades["accession"]) == {"0002016181-24-000001"}
    assert set(trades["txn_code"]) == {"P", "S"}

    # only forms 4/5 fetch XML: exactly the "4" (the 4/A and 3 are NOT parsed)
    assert calls["n"] == 1

    # per-accession parquet cache written
    assert (tmp_path / "cache" / "dataset" / "sec_person_filings"
            / "0002016181-24-000001.parquet").exists()

    # best-effort title enrichment on the parsed 4
    f4_title = events[events["form"] == "4"].iloc[0]["title"]
    assert "DJT" in f4_title

    # second load short-circuits via the cache -> no new XML fetch
    res2 = spf.load(cfg)
    assert calls["n"] == 1
    trades2 = pd.read_parquet(sdir / "insider_trades.parquet")
    assert len(trades2) == 2
    assert res2.status == "ok"


def test_load_limit_caps_accessions_per_person(tmp_path, monkeypatch):
    subm = _subm(
        forms=["4", "4"],
        accns=["0002016181-24-000010", "0002016181-24-000011"],
        dates=["2024-06-01", "2024-06-02"],
        docs=["xslF345X05/a.xml", "xslF345X05/b.xml"])
    monkeypatch.setattr(spf, "_fetch_submissions", lambda cik, ua: subm)
    calls = {"n": 0}

    def _xml(url, ua):
        calls["n"] += 1
        return FORM4_XML_SINGLE
    monkeypatch.setattr(spf, "_fetch_xml", _xml)

    res = spf.load(_fake_cfg(tmp_path), limit=1)
    # only one accession's XML fetched despite two form-4 filings
    assert calls["n"] == 1
    assert res.status == "partial"


def test_load_one_person_submissions_fail_is_partial(tmp_path, monkeypatch):
    persons = {
        "trump_jr": {"name": "Donald Trump Jr.", "cik": "0002016181",
                     "principal_id": "trump_jr"},
        "eric_trump": {"name": "Eric Trump", "cik": "0002057754",
                       "principal_id": "eric_trump"},
    }

    def _subm_fn(cik, ua):
        return _e2e_subm() if str(int(cik)) == "2016181" else None
    monkeypatch.setattr(spf, "_fetch_submissions", _subm_fn)
    monkeypatch.setattr(spf, "_fetch_xml", lambda url, ua: _xml_router(url))

    res = spf.load(_fake_cfg(tmp_path, persons=persons))
    assert res.status == "partial"
    # the working person's rows still stage
    events = pd.read_parquet(
        tmp_path / "staging" / "sec_person_filings" / "principal_filings.parquet")
    assert len(events) > 0


def test_load_all_submissions_fail_is_error(tmp_path, monkeypatch):
    monkeypatch.setattr(spf, "_fetch_submissions", lambda cik, ua: None)
    monkeypatch.setattr(spf, "_fetch_xml", lambda url, ua: None)
    res = spf.load(_fake_cfg(tmp_path))
    assert res.status == "error"
    # both tables still staged (empty-with-columns)
    sdir = tmp_path / "staging" / "sec_person_filings"
    assert (sdir / "principal_filings.parquet").exists()
    assert (sdir / "insider_trades.parquet").exists()


def test_load_eric_trump_zero_form4_is_empty(tmp_path, monkeypatch):
    # Eric Trump legitimately files only 13D/G -> zero insider_trades is correct.
    subm = _subm(forms=["SC 13D/A", "SC 13G"], accns=["e-1", "e-2"],
                 dates=["2024-06-01", "2024-05-01"], docs=["d.htm", "g.htm"])
    monkeypatch.setattr(spf, "_fetch_submissions", lambda cik, ua: subm)
    monkeypatch.setattr(spf, "_fetch_xml", lambda url, ua: None)
    persons = {"eric_trump": {"name": "Eric Trump", "cik": "0002057754",
                              "principal_id": "eric_trump"}}
    res = spf.load(_fake_cfg(tmp_path, persons=persons))
    trades = pd.read_parquet(
        tmp_path / "staging" / "sec_person_filings" / "insider_trades.parquet")
    assert trades.empty
    # events present, trades empty -> overall run still has event rows -> ok
    assert res.tables.get("insider_trades") == 0
    assert res.status == "ok"


# --------------------------------------------------------------------------- #
# 6. DEDUPE PIN — same logical transaction through both loaders -> equal uid
# --------------------------------------------------------------------------- #
def test_dedupe_uid_matches_insider_form345():
    accession = "0002016181-24-000009"
    a = spf.form4_trades(FORM4_XML_SINGLE, "2024-07-01", accession)
    assert len(a) == 1
    row_a = a.iloc[0]

    # the SAME filing shaped the way insider_form345 pre-parses the SEC flat
    # files (unpadded RPTOWNERCIK, dashed accession, DOCUMENT_TYPE '4').
    sub = pd.DataFrame([{
        "ACCESSION_NUMBER": accession, "DOCUMENT_TYPE": "4",
        "ISSUERTRADINGSYMBOL": "DJT", "ISSUERCIK": "1849635",
        "FILING_DATE": "01-JUL-2024"}])
    owners = pd.DataFrame([{
        "ACCESSION_NUMBER": accession, "RPTOWNERCIK": "2016181",
        "RPTOWNERNAME": "Trump Donald John Jr.",
        "ISOFFICER": "0", "ISDIRECTOR": "1", "ISTENPERCENTOWNER": "1"}])
    txns = pd.DataFrame([{
        "ACCESSION_NUMBER": accession, "TRANS_CODE": "P",
        "TRANS_DATE": "30-JUN-2024", "TRANS_SHARES": "1000",
        "TRANS_PRICEPERSHARE": "30.50"}])
    b = form345_to_frame(sub, owners, txns)
    assert len(b) == 1
    row_b = b.iloc[0]

    nk = TABLES["insider_trades"]["natural_key"]
    uid_a = make_uid([row_a.get(k) for k in nk])
    uid_b = make_uid([row_b.get(k) for k in nk])
    assert uid_a == uid_b, (
        f"uid drift on natural key {nk}: "
        f"{[row_a.get(k) for k in nk]} vs {[row_b.get(k) for k in nk]}")


# --------------------------------------------------------------------------- #
# 7. contract pin
# --------------------------------------------------------------------------- #
def test_filing_cols_match_principal_filings_schema():
    assert set(spf.FILING_COLS) == (
        set(TABLES["principal_filings"]["columns"]) - {"uid"})
    assert spf.SOURCE == "sec_person_filings"
