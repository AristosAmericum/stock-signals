"""External government-ties tools (src/research/ext_tools.py) with injected
HTTP getters/posters and a tmp KB. JSON strings out, never raise."""
import json
import sqlite3

import pytest

from src.research.ext_tools import make_ext_tools


class Cfg:
    def __init__(self, fec_key=""):
        self.secrets = type("S", (), {"fec_key": fec_key, "congress_gov_key": ""})()
        self.dataset = {"user_agent": "UA", "rate_limits": {}}

    def section(self, name):
        return {}

    def path(self, p):
        return p


@pytest.fixture
def kb(tmp_path):
    db = tmp_path / "ref.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE members (bioguide_id TEXT PRIMARY KEY, full_name TEXT, party TEXT, chamber TEXT, state TEXT, in_office INTEGER);
    CREATE TABLE member_committees (bioguide_id TEXT, committee TEXT, role TEXT);
    CREATE TABLE trades (bioguide_id TEXT, ticker TEXT, txn_type TEXT, txn_date TEXT, amount_min REAL, amount_max REAL);
    CREATE TABLE member_contacts (bioguide_id TEXT, counterparty_type TEXT, counterparty_id TEXT, counterparty_name TEXT,
                                  source TEXT, first_seen TEXT, last_seen TEXT, interaction_count INTEGER);
    CREATE TABLE member_scores (bioguide_id TEXT PRIMARY KEY, trading_score REAL, donation_score REAL, composite REAL, hit_rate REAL);
    CREATE TABLE insider_trades (ticker TEXT, insider_name TEXT, officer_title TEXT, is_officer INTEGER, is_director INTEGER,
                                 txn_code TEXT, txn_date TEXT, filing_date TEXT);
    CREATE TABLE securities (ticker TEXT PRIMARY KEY, name TEXT, cik TEXT);
    """)
    con.execute("INSERT INTO members VALUES ('P000197','Nancy Pelosi','D','H','CA',1)")
    con.execute("INSERT INTO members VALUES ('B001230','Tammy Baldwin','D','S','WI',1)")
    con.executemany("INSERT INTO member_committees VALUES (?,?,?)",
                    [("P000197", "House Committee on Financial Services", "member")])
    con.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?)",
                    [("P000197", "NVDA", "buy", "2026-08-01", 1001, 15000), ("B001230", "NVDA", "sell", "2026-07-01", 1001, 15000)])
    con.executemany("INSERT INTO member_contacts VALUES (?,?,?,?,?,?,?,?)",
                    [("P000197", "member", "B001230", "Tammy Baldwin", "cosponsor", "2025-01-01", "2026-08-01", 12),
                     ("P000197", "handle", "did:plc:x", "someone", "bluesky", "2026-01-01", "2026-02-01", 2)])
    con.execute("INSERT INTO member_scores VALUES ('P000197', 88.0, 70.0, 82.6, 0.61)")
    con.executemany("INSERT INTO insider_trades VALUES (?,?,?,?,?,?,?,?)",
                    [("NUE", "Leon Topalian", "CEO", 1, 1, "S", "2026-06-01", "2026-06-03"),
                     ("NUE", "Steve Laxton", "CFO", 1, 0, "P", "2026-05-01", "2026-05-03"),
                     ("NUE", "Old Board", "Director", 0, 1, "S", "2023-01-01", "2023-01-03")])
    con.execute("INSERT INTO securities VALUES ('NUE', 'Nucor Corp', '0000073309')")
    con.commit(); con.close()
    return db


def _tools(kb, cfg=None, get_json=None, post_json=None):
    calls = []

    def gj(url, ua, headers=None, timeout=45):
        calls.append(("GET", url, headers))
        if "efts.sec.gov" in url:
            return 200, {"hits": {"total": {"value": 2}, "hits": [
                {"_id": "0001-26-000001:doc.htm", "_source": {"display_names": ["NUCOR CORP (NUE) (CIK 0000073309)"],
                                                              "form": "8-K", "file_date": "2026-09-03", "period_ending": "2026-09-02"}}]}}
        if "open.fec.gov" in url:
            return 200, {"results": [{"contributor_name": "TOPALIAN, LEON", "committee": {"name": "STEEL PAC"},
                                       "contribution_receipt_amount": 5000.0, "contribution_receipt_date": "2026-03-01",
                                       "contributor_employer": "NUCOR"}] * 2}
        if "lda.gov" in url:
            return 200, {"count": 1, "results": [{"filing_year": 2026, "filing_period_display": "Q2",
                                                  "registrant": {"name": "Firm A"}, "client": {"name": "Nucor Corp"},
                                                  "income": "120000.00", "lobbying_activities": [{"general_issue_code_display": "Trade"}],
                                                  "filing_document_url": "https://lda/doc"}]}
        return 404, None

    def pj(url, payload, ua, timeout=45):
        calls.append(("POST", url, payload))
        return 200, {"results": [{"Award ID": "A1", "Recipient Name": "NUCOR STEEL", "Award Amount": 1.5e6,
                                  "Awarding Agency": "Department of Defense", "Start Date": "2026-05-01",
                                  "Description": "steel plate"}]}

    tools = {t.__name__: t for t in make_ext_tools(cfg or Cfg(fec_key="k"), kb,
                                                  get_json=get_json or gj, post_json=post_json or pj,
                                                  today="2026-09-07")}
    return tools, calls


def test_tool_names(kb):
    tools, _ = _tools(kb)
    assert {"edgar_fulltext", "company_leadership", "fec_contributions", "lobbying_filings",
            "usaspending_awards", "member_profile", "member_connections"} <= set(tools)


def test_edgar_fulltext(kb):
    tools, calls = _tools(kb)
    out = json.loads(tools["edgar_fulltext"]("tariff steel", forms="8-K", days=30))
    assert out["total"] == 2 and out["hits"][0]["form"] == "8-K" and out["hits"][0]["ticker"] == "NUE"
    assert out["hits"][0]["url"].startswith("https://www.sec.gov/Archives/edgar/data/")
    url = calls[0][1]
    assert "efts.sec.gov" in url and "forms=8-K" in url and "startdt=2026-08-08" in url


def test_company_leadership_from_form4(kb):
    tools, _ = _tools(kb)
    out = json.loads(tools["company_leadership"]("nue"))
    names = {p["name"]: p for p in out["people"]}
    assert names["Leon Topalian"]["title"] == "CEO" and names["Leon Topalian"]["last_filing"] == "2026-06-03"
    assert "Old Board" not in names                       # older than 2 years
    assert out["cik"] == "0000073309"


def test_fec_contributions_requires_key_and_aggregates(kb, monkeypatch):
    monkeypatch.delenv("FEC_API_KEY", raising=False)     # .env may have loaded a real key
    tools, calls = _tools(kb, cfg=Cfg(fec_key=""))
    assert "FEC_API_KEY" in json.loads(tools["fec_contributions"]("NUCOR"))["error"]
    tools, calls = _tools(kb)
    out = json.loads(tools["fec_contributions"]("NUCOR", by="employer", cycle=2026))
    assert out["by_committee"][0] == {"committee": "STEEL PAC", "usd": 10000.0, "n": 2}
    url = calls[-1][1]
    assert "contributor_employer=NUCOR" in url and "two_year_transaction_period=2026" in url
    assert calls[-1][2] == {"X-Api-Key": "k"}               # key travels in a header, not the URL


def test_lobbying_filings(kb):
    tools, _ = _tools(kb)
    out = json.loads(tools["lobbying_filings"]("Nucor", year=2026))
    assert out["count"] == 1 and out["filings"][0]["registrant"] == "Firm A" and out["filings"][0]["income"] == 120000.0
    assert out["filings"][0]["issues"] == ["Trade"]


def test_usaspending_awards(kb):
    tools, calls = _tools(kb)
    out = json.loads(tools["usaspending_awards"]("Nucor", days=365))
    assert out["total_usd"] == 1.5e6 and out["awards"][0]["agency"] == "Department of Defense"
    assert calls[-1][0] == "POST" and calls[-1][2]["filters"]["recipient_search_text"] == ["Nucor"]
    assert "fuzzy" in out["note"].lower()


def test_member_profile_and_connections(kb):
    tools, _ = _tools(kb)
    out = json.loads(tools["member_profile"]("Pelosi"))
    assert out["bioguide_id"] == "P000197" and out["committees"] == ["House Committee on Financial Services"]
    assert out["recent_trades"][0]["ticker"] == "NVDA" and out["scores"]["composite"] == 82.6
    assert json.loads(tools["member_profile"]("Nobody Real"))["error"].startswith("no member")
    assert json.loads(tools["member_profile"]("B001230"))["full_name"] == "Tammy Baldwin"   # bioguide direct
    con = json.loads(tools["member_connections"]("P000197"))
    assert con["contacts"][0] == {"counterparty": "Tammy Baldwin", "bioguide_id": "B001230", "type": "member",
                                  "source": "cosponsor", "interactions": 12, "last_seen": "2026-08-01"}
    assert con["shared_tickers"] == [{"bioguide_id": "B001230", "name": "Tammy Baldwin", "tickers": ["NVDA"]}]


def test_tools_never_raise(tmp_path):
    def boom(*a, **k):
        raise RuntimeError("net down")
    tools, _ = _tools(tmp_path / "missing.sqlite", get_json=boom, post_json=boom)
    for name in ("edgar_fulltext", "company_leadership", "lobbying_filings", "usaspending_awards", "member_profile"):
        out = json.loads(tools[name]("x"))
        assert "error" in out
