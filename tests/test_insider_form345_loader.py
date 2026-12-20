"""insider_form345 loader transform + _quarters tests: no network, synthetic
fixtures. Separate file from tests/test_insider_form345.py (owned by a
parallel agent covering the insider_trades KB table)."""
import io
import zipfile
from datetime import date

import pandas as pd

from src.dataset import insider_form345 as ins


def _sub():
    return pd.DataFrame([
        {"ACCESSION_NUMBER": "A-1", "FILING_DATE": "06-MAR-2024",
         "DOCUMENT_TYPE": "4", "ISSUERCIK": 12345, "ISSUERTRADINGSYMBOL": "ACME"},
        {"ACCESSION_NUMBER": "A-2", "FILING_DATE": "10-MAR-2024",
         "DOCUMENT_TYPE": "4", "ISSUERCIK": 12345, "ISSUERTRADINGSYMBOL": "ACME"},
        {"ACCESSION_NUMBER": "A-3", "FILING_DATE": "12-MAR-2024",
         "DOCUMENT_TYPE": "4/A", "ISSUERCIK": 12345, "ISSUERTRADINGSYMBOL": "ACME"},
        {"ACCESSION_NUMBER": "A-4", "FILING_DATE": "15-MAR-2024",
         "DOCUMENT_TYPE": "4", "ISSUERCIK": 67890, "ISSUERTRADINGSYMBOL": "NONE"},
    ])


def _owners():
    return pd.DataFrame([
        {"ACCESSION_NUMBER": "A-1", "RPTOWNERCIK": 99999, "RPTOWNERNAME": "DOE JANE",
         "RPTOWNER_RELATIONSHIP": "Officer", "RPTOWNER_TITLE": "CFO"},
        {"ACCESSION_NUMBER": "A-2", "RPTOWNERCIK": 88888, "RPTOWNERNAME": "ROE RICHARD",
         "RPTOWNER_RELATIONSHIP": "Director,TenPercentOwner", "RPTOWNER_TITLE": None},
        {"ACCESSION_NUMBER": "A-3", "RPTOWNERCIK": 99999, "RPTOWNERNAME": "DOE JANE",
         "RPTOWNER_RELATIONSHIP": "Officer", "RPTOWNER_TITLE": "CFO"},
        {"ACCESSION_NUMBER": "A-4", "RPTOWNERCIK": 77777, "RPTOWNERNAME": "POE PAT",
         "RPTOWNER_RELATIONSHIP": "Officer", "RPTOWNER_TITLE": "CEO"},
    ])


def _txns():
    return pd.DataFrame([
        # open-market buy -> kept
        {"ACCESSION_NUMBER": "A-1", "TRANS_CODE": "P", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 1000, "TRANS_PRICEPERSHARE": 12.5},
        # open-market sale -> kept
        {"ACCESSION_NUMBER": "A-2", "TRANS_CODE": "S", "TRANS_DATE": "08-MAR-2024",
         "TRANS_SHARES": 200, "TRANS_PRICEPERSHARE": 10.0},
        # award -> dropped
        {"ACCESSION_NUMBER": "A-2", "TRANS_CODE": "A", "TRANS_DATE": "08-MAR-2024",
         "TRANS_SHARES": 500, "TRANS_PRICEPERSHARE": 0.0},
        # option exercise -> dropped
        {"ACCESSION_NUMBER": "A-1", "TRANS_CODE": "M", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 300, "TRANS_PRICEPERSHARE": 5.0},
        # amendment filing (4/A) -> dropped via DOCUMENT_TYPE
        {"ACCESSION_NUMBER": "A-3", "TRANS_CODE": "P", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 1000, "TRANS_PRICEPERSHARE": 12.5},
        # no usable ticker ("NONE") -> dropped
        {"ACCESSION_NUMBER": "A-4", "TRANS_CODE": "P", "TRANS_DATE": "14-MAR-2024",
         "TRANS_SHARES": 100, "TRANS_PRICEPERSHARE": 50.0},
        # zero price -> dropped (cannot value)
        {"ACCESSION_NUMBER": "A-1", "TRANS_CODE": "P", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 400, "TRANS_PRICEPERSHARE": 0.0},
    ])


def test_form345_to_frame_filters_and_shapes():
    df = ins.form345_to_frame(_sub(), _owners(), _txns())
    assert list(df.columns) == ins.INSIDER_COLS
    assert len(df) == 2                                  # only the P and S rows
    buy = df[df["txn_code"] == "P"].iloc[0]
    assert buy["ticker"] == "ACME"
    assert buy["insider_cik"] == "99999"
    assert buy["is_officer"] == 1 and buy["is_director"] == 0
    assert buy["officer_title"] == "CFO"
    assert buy["txn_date"] == "2024-03-05"
    assert buy["filing_date"] == "2024-03-06"
    assert buy["value"] == 12500.0
    sell = df[df["txn_code"] == "S"].iloc[0]
    assert sell["is_director"] == 1 and sell["is_ten_pct"] == 1
    assert sell["value"] == 2000.0


def test_form345_to_frame_boolean_flag_columns():
    owners = _owners().drop(columns=["RPTOWNER_RELATIONSHIP"])
    owners["ISOFFICER"] = [1, 0, 1, 1]
    owners["ISDIRECTOR"] = [0, 1, 0, 0]
    owners["ISTENPERCENTOWNER"] = [0, 1, 0, 0]
    df = ins.form345_to_frame(_sub(), owners, _txns())
    buy = df[df["txn_code"] == "P"].iloc[0]
    assert buy["is_officer"] == 1 and buy["is_ten_pct"] == 0


def test_form345_to_frame_empty_inputs():
    empty = pd.DataFrame()
    df = ins.form345_to_frame(empty, empty, empty)
    assert list(df.columns) == ins.INSIDER_COLS and df.empty


def test_quarters_span():
    qs = ins._quarters("2021q3", today=date(2026, 7, 9))
    assert qs[0] == "2021q3" and qs[-1] == "2026q2"
    assert "2024q4" in qs and len(qs) == 20


def test_quarters_january_rolls_back_to_q4():
    qs = ins._quarters("2025q4", today=date(2026, 1, 15))
    assert qs == ["2025q4"]


def _zip_bytes(sub_rows=None, owner_rows=None, txn_rows=None) -> bytes:
    """Build an in-memory ZIP of the three SEC TSVs the loader reads.
    Header-only (zero data rows) when the corresponding *_rows is None."""
    sub_cols = ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE",
                "ISSUERCIK", "ISSUERTRADINGSYMBOL"]
    owner_cols = ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME",
                  "RPTOWNER_RELATIONSHIP", "RPTOWNER_TITLE"]
    txn_cols = ["ACCESSION_NUMBER", "TRANS_CODE", "TRANS_DATE",
                "TRANS_SHARES", "TRANS_PRICEPERSHARE"]
    sub_df = pd.DataFrame(sub_rows or [], columns=sub_cols)
    owner_df = pd.DataFrame(owner_rows or [], columns=owner_cols)
    txn_df = pd.DataFrame(txn_rows or [], columns=txn_cols)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("SUBMISSION.tsv", sub_df.to_csv(sep="\t", index=False))
        zf.writestr("REPORTINGOWNER.tsv", owner_df.to_csv(sep="\t", index=False))
        zf.writestr("NONDERIV_TRANS.tsv", txn_df.to_csv(sep="\t", index=False))
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, content: bytes, status_code: int = 200):
        self.content = content
        self.status_code = status_code

    def raise_for_status(self):
        pass


def test_fetch_quarter_does_not_cache_empty_result(tmp_path, monkeypatch):
    """Reviewer finding: an empty transform result (e.g. a future TSV vintage
    renaming a column so form345_to_frame degrades to empty) must NOT be
    cached — otherwise no future run ever re-fetches that quarter."""
    fake = lambda *a, **k: _FakeResponse(_zip_bytes())  # header-only TSVs
    monkeypatch.setattr("requests.get", fake)

    df = ins._fetch_quarter("2024q1", ua="test", cache_dir=tmp_path)

    assert df is not None and df.empty
    assert not (tmp_path / "2024q1.parquet").exists()


def test_fetch_quarter_caches_nonempty_result(tmp_path, monkeypatch):
    """Complementary happy path: a real P-row does get cached to parquet."""
    sub_rows = [{"ACCESSION_NUMBER": "A-1", "FILING_DATE": "06-MAR-2024",
                 "DOCUMENT_TYPE": "4", "ISSUERCIK": 12345,
                 "ISSUERTRADINGSYMBOL": "ACME"}]
    owner_rows = [{"ACCESSION_NUMBER": "A-1", "RPTOWNERCIK": 99999,
                   "RPTOWNERNAME": "DOE JANE",
                   "RPTOWNER_RELATIONSHIP": "Officer", "RPTOWNER_TITLE": "CFO"}]
    txn_rows = [{"ACCESSION_NUMBER": "A-1", "TRANS_CODE": "P",
                 "TRANS_DATE": "05-MAR-2024", "TRANS_SHARES": 1000,
                 "TRANS_PRICEPERSHARE": 12.5}]
    fake = lambda *a, **k: _FakeResponse(_zip_bytes(sub_rows, owner_rows, txn_rows))
    monkeypatch.setattr("requests.get", fake)

    df = ins._fetch_quarter("2024q1", ua="test", cache_dir=tmp_path)

    assert df is not None and len(df) == 1
    cached = tmp_path / "2024q1.parquet"
    assert cached.exists()
    assert len(pd.read_parquet(cached)) == 1
