"""oge_disclosures loader tests: pure `parse_index` transform + `load()` wiring,
all network-free (inline Lotus-Notes-style HTML fixture + monkeypatched
requests.get). Models the live OGE "President and Vice President Index" page:
comic-sans font wrappers everywhere, single-quoted hrefs, an <img> inside one
anchor, a second (unconfigured) person category "Vance, JD" with its own anchor,
a legacy oge.box.com row, an `Annual (2026)` row, and several `278 Transaction`
rows including two DIFFERENT hrefs that share the same label date.
"""
import types
from pathlib import Path

import pandas as pd

from src.dataset import oge_disclosures as oge
from src.storage.dataset_db import TABLES

# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
TRUMP = {"match": "Trump, Donald J", "principal_id": "trump",
         "person": "Donald J. Trump"}
VANCE = {"match": "Vance, JD", "principal_id": "vance", "person": "J.D. Vance"}
BIDEN = {"match": "Biden, Joseph R", "principal_id": "biden",
         "person": "Joseph R. Biden"}

# Two Trump 278-T anchors share the label date 08/19/2025 but have distinct
# hrefs (the second also carries an <img> before its label). Both must survive.
FIXTURE = """
<html><body><table>
<tr><td><font size='2' face='Comic Sans MS'><b>Trump, Donald J, White House Office, President</b></font></td></tr>
<tr><td><font face='Comic Sans MS'>
  <a href='/201/Presiden.nsf/PAS+Index/0123456789abcdef0123456789abcdef/$FILE/Donald-J-Trump-08.12.2025-278T.pdf'>278 Transaction (08/19/2025)</a>
</font></td></tr>
<tr><td><font face='Comic Sans MS'>
  <a href='/201/Presiden.nsf/PAS+Index/abcdef0123456789abcdef0123456789/$FILE/Donald-J-Trump-08.13.2025-278T.pdf'><img src='/icons/pdf.gif' border='0'>278 Transaction (08/19/2025)</a>
</font></td></tr>
<tr><td><font face='Comic Sans MS'>
  <a href='/201/Presiden.nsf/PAS+Index/fedcba9876543210fedcba9876543210/$FILE/Donald-J-Trump-05.15.2025-278T.pdf'>278 Transaction (05/15/2025)</a>
</font></td></tr>
<tr><td><font face='Comic Sans MS'>
  <a href='/201/Presiden.nsf/PAS+Index/1111111122222222333333334444abcd/$FILE/Donald-J-Trump-2026-Annual-278.pdf'>Annual (2026)</a>
</font></td></tr>
<tr><td><font face='Comic Sans MS'>
  <a href='https://oge.box.com/s/legacy2018trumpannual'>Annual (2018)</a>
</font></td></tr>
<tr><td><font size='2' face='Comic Sans MS'><b>Vance, JD, White House Office, Vice President</b></font></td></tr>
<tr><td><font face='Comic Sans MS'>
  <a href='/201/Presiden.nsf/PAS+Index/9999888877776666555544443333eeee/$FILE/JD-Vance-06.30.2025-278T.pdf'>278 Transaction (06/30/2025)</a>
</font></td></tr>
</table></body></html>
"""

EXTAPPS = "https://extapps2.oge.gov"


def _fake_cfg(tmp_path: Path, people):
    """SimpleNamespace cfg mirroring tests/test_dataset.py's _fake_cfg, plus the
    oge_disclosures block + a zero-sleep rate-limit so load() never blocks."""
    return types.SimpleNamespace(
        dataset={
            "staging_dir": str(tmp_path / "staging"),
            "raw_cache_dir": str(tmp_path / "cache"),
            "reference_db_path": str(tmp_path / "reference.sqlite"),
            "user_agent": "stockMarket-test/1.0",
            "oge_disclosures": {
                "index_url": "https://extapps2.oge.gov/201/Presiden.nsf/x?OpenView",
                "people": people,
            },
            "rate_limits": {"oge_disclosures": {"sleep_seconds": 0.0,
                                                "max_calls_per_run": 5}},
        },
        path=lambda p: Path(p),
    )


class _Resp:
    def __init__(self, text="", status_code=200):
        self.text = text
        self.status_code = status_code


# --------------------------------------------------------------------------- #
# parse_index: pure transform
# --------------------------------------------------------------------------- #
def test_278t_row_absolute_url_form_and_config_identity():
    """(1) A `278 Transaction (MM/DD/YYYY)` row -> form 278-T, ISO filed_date,
    absolute extapps2 URL, principal_id/person copied from config."""
    df = oge.parse_index(FIXTURE, [TRUMP])
    assert list(df.columns) == oge.FILING_COLS
    row = df[df["filed_date"] == "2025-05-15"].iloc[0]
    assert row["form"] == "278-T"
    assert row["url"] == (EXTAPPS + "/201/Presiden.nsf/PAS+Index/"
                          "fedcba9876543210fedcba9876543210/$FILE/"
                          "Donald-J-Trump-05.15.2025-278T.pdf")
    assert row["url"].startswith("https://extapps2.oge.gov/")
    assert row["principal_id"] == "trump" and row["person"] == "Donald J. Trump"
    assert row["source"] == "oge" and row["cik"] is None
    assert row["title"] == "278 Transaction (05/15/2025)"


def test_same_label_date_two_hrefs_both_kept():
    """Two 278-T anchors sharing label date 08/19/2025 but with distinct hrefs
    (one carrying an <img>) must both survive; label = anchor text only."""
    df = oge.parse_index(FIXTURE, [TRUMP])
    dupe = df[df["filed_date"] == "2025-08-19"]
    assert len(dupe) == 2
    assert dupe["url"].nunique() == 2
    assert set(dupe["form"]) == {"278-T"}
    # the <img> inside the second anchor must be stripped out of the title
    assert all(t == "278 Transaction (08/19/2025)" for t in dupe["title"])
    assert not dupe["title"].str.contains("<img").any()


def test_annual_row_form_278_null_date_raw_title():
    """(2) `Annual (2026)` -> form 278, filed_date None, raw label preserved."""
    df = oge.parse_index(FIXTURE, [TRUMP])
    ann = df[df["title"] == "Annual (2026)"]
    assert len(ann) == 1
    row = ann.iloc[0]
    assert row["form"] == "278"
    assert row["filed_date"] is None


def test_vance_segment_excluded_when_only_trump_configured():
    """(3) Anchors under the unconfigured "Vance, JD" category must NOT leak
    into Trump's segment."""
    df = oge.parse_index(FIXTURE, [TRUMP])
    assert (df["principal_id"] == "trump").all()
    assert not df["url"].str.contains("JD-Vance").any()
    assert not (df["filed_date"] == "2025-06-30").any()   # Vance's 278-T date
    # Trump segment = 3x278-T + 1 annual + 1 box.com legacy = 5 rows
    assert len(df) == 5


def test_two_people_split_anchors_to_right_person():
    """(4) With both configured, each person's anchors land on that person."""
    df = oge.parse_index(FIXTURE, [TRUMP, VANCE])
    vance = df[df["principal_id"] == "vance"]
    trump = df[df["principal_id"] == "trump"]
    assert len(vance) == 1 and len(trump) == 5
    v = vance.iloc[0]
    assert v["person"] == "J.D. Vance"
    assert v["filed_date"] == "2025-06-30" and v["form"] == "278-T"
    assert "JD-Vance" in v["url"]
    # no Vance URL got attributed to Trump
    assert not trump["url"].str.contains("JD-Vance").any()


def test_boxcom_legacy_url_passthrough_untouched():
    """(5) A legacy oge.box.com href is an absolute URL and passes through
    without urljoin rewriting it onto the extapps2 host."""
    df = oge.parse_index(FIXTURE, [TRUMP])
    box = df[df["url"].str.contains("oge.box.com")]
    assert len(box) == 1
    row = box.iloc[0]
    assert row["url"] == "https://oge.box.com/s/legacy2018trumpannual"
    assert row["form"] == "278" and row["title"] == "Annual (2018)"


def test_garbage_html_returns_empty_frame_no_exception():
    """(6) Junk / empty HTML -> empty DataFrame with FILING_COLS, no raise."""
    for junk in ("", "not html at all", "<html><body>nothing here</body></html>",
                 "<a href='oops'>broken"):
        df = oge.parse_index(junk, [TRUMP])
        assert list(df.columns) == oge.FILING_COLS
        assert df.empty


# Condensed from the REAL live page (captured 2026-07-10): the index has TWO
# layouts for the same person — a legacy intro block whose rows each repeat
# "Trump, Donald J. White House Office, President" inline (double-quoted
# box.com hrefs), then a collapsible table whose category row appears ONCE
# ("Trump, Donald J, White House Office, President", also inside an alt="Hide
# details for ..." attribute) followed by anchor-only rows (single-quoted
# hrefs whose $FILE filenames contain spaces/commas and even the person's own
# name). Per-anchor nearest-preceding-marker attribution must catch ALL of it.
LIVE_STRUCTURE = """
<html><body>
<font size="4" face="Arial">Trump, Donald J. White House Office, President </font><a href="https://oge.box.com/s/zf82awjnzxgdwxqxkirlsdnc9i1gzj8s"><u><font size="4" color="#0000FF" face="Arial">Termination Financial Disclosure Report</font></u></a><br>
<font size="4" face="Arial">Trump, Donald J. White House Office, President </font><a href="https://oge.box.com/shared/static/klpehawz06x4h1ydhse97v7wt1l6d5le.pdf"><u><font size="4" color="#0000FF" face="Arial">2020 Financial Disclosure Report</font></u></a><br>
<table cellpadding="2" cellspacing="0">
<tr valign="top"><td colspan="2" nowrap><a href="/201/Presiden.nsf/President%20and%20Vice%20President%20Index?OpenView&amp;Start=1&amp;Count=400&amp;Collapse=1#1" target="_self"><img src="/icons/collapse.gif" border="0" alt="Hide details for Trump, Donald J, White House Office, President"></a>Trump, Donald J, White House Office, President</td><td></td></tr>
<tr valign="top"><td nowrap></td><td nowrap><i><font size="2" face="Comic Sans MS"><div style="margin-left:20px;"><a href='/201/Presiden.nsf/PAS+Index/6E78B163F816EF6A852586630075291D/$FILE/Trump, Donald J. 2021Termination 278.pdf'><img alt='download pdf' src='Adobe_PDF_file_icon_24x24.png'>Termination (2021)</a></div></font></i></td></tr>
<tr valign="top"><td nowrap></td><td nowrap><i><font size="2" face="Comic Sans MS"><div style="margin-left:20px;"><a href='/201/Presiden.nsf/PAS+Index/AC43530823BD60D485258E27002DDEF7/$FILE/Donald-J-Trump-06.25.2026-278T.pdf'><img alt='download pdf' src='Adobe_PDF_file_icon_24x24.png'>278 Transaction (06/30/2026)</a></div></font></i></td></tr>
<tr valign="top"><td nowrap></td><td nowrap><i><font size="2" face="Comic Sans MS"><div style="margin-left:20px;"><a href='/201/Presiden.nsf/PAS+Index/4EC9A8E6DD078F2985258CA9002C9377/$FILE/Trump, Donald J. 2025 Annual 278.pdf'><img alt='download pdf' src='Adobe_PDF_file_icon_24x24.png'>Annual (2025)</a></div></font></i></td></tr>
</table></body></html>
"""


def test_live_structure_repeated_inline_names_all_anchors_attributed():
    """REGRESSION (first live run parsed 1/20 rows): inline name-per-row legacy
    rows must not terminate the segment — every anchor on the real page shape
    lands on Trump."""
    df = oge.parse_index(LIVE_STRUCTURE, [TRUMP])
    assert len(df) == 5, f"expected 5 rows, got {len(df)}:\n{df[['title', 'url']]}"
    assert (df["principal_id"] == "trump").all()
    # both layouts represented
    assert df["url"].str.contains("oge.box.com").sum() == 2
    assert df["url"].str.contains(r"\$FILE").sum() == 3
    # modern rows parse their labels
    t = df[df["filed_date"] == "2026-06-30"]
    assert len(t) == 1 and t.iloc[0]["form"] == "278-T"
    assert (df[df["title"] == "Annual (2025)"]["form"] == "278").all()


# --------------------------------------------------------------------------- #
# load(): fetch + status + staging wiring
# --------------------------------------------------------------------------- #
def test_load_ok_stages_parquet_and_reports_tables(tmp_path, monkeypatch):
    """(7 ok) A 200 response with real anchors -> status ok, parquet staged at
    staging/oge_disclosures/principal_filings.parquet, res.tables populated."""
    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp(FIXTURE, 200))
    cfg = _fake_cfg(tmp_path, [TRUMP])

    res = oge.load(cfg)

    assert res.status == "ok"
    assert res.tables == {"principal_filings": 5}
    staged = tmp_path / "staging" / "oge_disclosures" / "principal_filings.parquet"
    assert staged.exists()
    out = pd.read_parquet(staged)
    assert list(out.columns) == oge.FILING_COLS
    assert len(out) == 5


def test_load_writes_empty_frame_with_columns_on_no_people(tmp_path, monkeypatch):
    """House rule: even a 0-row result stages an EMPTY frame WITH columns so the
    absence of data is observable (people=[] -> nothing matched -> empty)."""
    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp(FIXTURE, 200))
    cfg = _fake_cfg(tmp_path, [])

    res = oge.load(cfg)

    assert res.status == "empty"
    staged = tmp_path / "staging" / "oge_disclosures" / "principal_filings.parquet"
    assert staged.exists()
    assert list(pd.read_parquet(staged).columns) == oge.FILING_COLS
    assert res.tables == {"principal_filings": 0}


def test_load_exception_sets_status_error(tmp_path, monkeypatch):
    """(7 error) A network exception -> status error, notes carry the message,
    no raise, still stages an empty frame."""
    def _boom(*a, **k):
        raise RuntimeError("connection reset")
    monkeypatch.setattr("requests.get", _boom)
    cfg = _fake_cfg(tmp_path, [TRUMP])

    res = oge.load(cfg)

    assert res.status == "error"
    assert "connection reset" in res.notes
    staged = tmp_path / "staging" / "oge_disclosures" / "principal_filings.parquet"
    assert staged.exists()


def test_load_non_200_sets_status_error_with_http_status(tmp_path, monkeypatch):
    """A non-200 response -> status error with http_status recorded."""
    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp("upstream down", 503))
    cfg = _fake_cfg(tmp_path, [TRUMP])

    res = oge.load(cfg)

    assert res.status == "error"
    assert res.http_status == 503


def test_load_zero_anchor_person_is_partial(tmp_path, monkeypatch):
    """(7 partial) A configured person with zero matched anchors trips the
    layout-drift tripwire -> status partial (Biden isn't in the fixture)."""
    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp(FIXTURE, 200))
    cfg = _fake_cfg(tmp_path, [TRUMP, BIDEN])

    res = oge.load(cfg)

    assert res.status == "partial"
    assert "Biden" in res.notes or "Joseph" in res.notes
    # Trump's real filings still staged despite the partial flag
    assert res.tables["principal_filings"] == 5


def test_load_limit_truncates_staged_frame(tmp_path, monkeypatch):
    """limit -> df.head(limit) for staging."""
    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp(FIXTURE, 200))
    cfg = _fake_cfg(tmp_path, [TRUMP])

    res = oge.load(cfg, limit=2)

    assert res.tables["principal_filings"] == 2


# --------------------------------------------------------------------------- #
# contract pin
# --------------------------------------------------------------------------- #
def test_filing_cols_match_schema_minus_uid():
    """(8) FILING_COLS must equal the principal_filings schema columns minus the
    merge-computed uid, so the loader can't drift from dataset_db.py."""
    schema_cols = set(TABLES["principal_filings"]["columns"])
    assert set(oge.FILING_COLS) == schema_cols - {"uid"}
