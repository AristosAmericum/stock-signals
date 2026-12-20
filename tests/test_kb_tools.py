"""Read-only KB/RH tools for the research ladder (src/research/kb_tools.py)
over a tmp reference.sqlite; compact JSON strings, size-capped, never raise."""
import json
import sqlite3

import pytest

from src.research.kb_tools import KBContext, make_tools


@pytest.fixture
def kb(tmp_path):
    db = tmp_path / "ref.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE securities (ticker TEXT PRIMARY KEY, name TEXT, sector TEXT, industry TEXT, market_cap REAL,
                             num_employees INTEGER, pe_ratio REAL, in_sp500 INTEGER);
    CREATE TABLE gov_contracts (ticker TEXT, date TEXT, amount REAL, agency TEXT);
    CREATE TABLE lobbying (ticker TEXT, date TEXT, amount REAL, client TEXT, registrant TEXT);
    CREATE TABLE insider_trades (ticker TEXT, insider_name TEXT, officer_title TEXT, txn_code TEXT,
                                 txn_date TEXT, filing_date TEXT, shares REAL, price REAL, value REAL);
    CREATE TABLE trades (bioguide_id TEXT, ticker TEXT, txn_type TEXT, txn_date TEXT, amount_min REAL, amount_max REAL);
    CREATE TABLE members (bioguide_id TEXT PRIMARY KEY, full_name TEXT, party TEXT, chamber TEXT);
    CREATE TABLE security_sentiment (ticker TEXT, date TEXT, source TEXT, signed_value REAL, detail TEXT);
    CREATE TABLE supply_shortage (ticker TEXT, product TEXT, date_added TEXT, status TEXT);
    """)
    con.executemany("INSERT INTO securities VALUES (?,?,?,?,?,?,?,?)", [
        ("X", "United States Steel", "Materials", "Steel", 8e9, 22000, 12.0, 0),
        ("NUE", "Nucor", "Materials", "Steel", 40e9, 30000, 15.0, 1),
        ("STLD", "Steel Dynamics", "Materials", "Steel", 20e9, 12000, 11.0, 1),
        ("NVDA", "NVIDIA", "Technology", "Semis", 3e12, 30000, 60.0, 1)])
    con.executemany("INSERT INTO gov_contracts VALUES (?,?,?,?)",
                    [("X", "2026-08-01", 1.5e6, "DOD"), ("X", "2024-01-01", 9e6, "DOE")])
    con.executemany("INSERT INTO lobbying VALUES (?,?,?,?,?)",
                    [("X", "2026-07-15", 120000, "US Steel", "Firm A")])
    con.executemany("INSERT INTO insider_trades VALUES (?,?,?,?,?,?,?,?,?)",
                    [("X", "Jane Doe", "CEO", "P", "2026-08-20", "2026-08-22", 1000, 30.0, 30000),
                     ("X", "Old Guy", "CFO", "S", "2025-01-01", "2025-01-03", 100, 20.0, 2000)])
    con.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?)",
                    [("P000197", "X", "buy", "2026-08-10", 1001, 15000)])
    con.execute("INSERT INTO members VALUES ('P000197', 'Nancy Pelosi', 'D', 'House')")
    con.executemany("INSERT INTO security_sentiment VALUES (?,?,?,?,?)",
                    [("X", "2026-08-30", "openfda", -1.0, "recall")])
    con.executemany("INSERT INTO supply_shortage VALUES (?,?,?,?)",
                    [("X", "rebar", "2026-08-01", "current")])
    con.commit(); con.close()
    return db


class FakeBroker:
    def news(self, symbol, limit=10):
        return [{"title": f"{symbol} news", "url": "https://n", "published_at": "2026-09-06T00:00:00Z", "source": "cnbc"}]

    def fundamentals(self, symbols):
        return {s: {"name": s, "market_cap": 1.0, "pe_ratio": 2.0, "description": "d" * 5000} for s in symbols}


def _tools(kb, broker=None):
    return {t.__name__: t for t in make_tools(kb, broker=broker, today="2026-09-07")}


def test_tool_names_and_json(kb):
    t = _tools(kb)
    assert {"security_profile", "sector_peers", "gov_contracts", "lobbying", "insider_trades",
            "congress_trades", "supply_chain_signals"} <= set(t)
    assert "recent_news" not in t                          # no broker -> no RH tools
    prof = json.loads(t["security_profile"]("x"))
    assert prof["ticker"] == "X" and prof["sector"] == "Materials" and prof["market_cap"] == 8e9
    assert json.loads(t["security_profile"]("ZZZ")) == {"error": "unknown ticker ZZZ"}


def test_peers_contracts_lobbying_windows(kb):
    t = _tools(kb)
    peers = json.loads(t["sector_peers"]("X", limit=5))
    assert [p["ticker"] for p in peers["peers"]] == ["NUE", "STLD"]        # same sector, by market cap, self excluded
    gc = json.loads(t["gov_contracts"]("X", days=365))
    assert gc["count"] == 1 and gc["total_usd"] == 1.5e6 and gc["recent"][0]["agency"] == "DOD"
    lob = json.loads(t["lobbying"]("X", days=365))
    assert lob["count"] == 1 and lob["recent"][0]["client"] == "US Steel"


def test_insiders_congress_supply(kb):
    t = _tools(kb)
    ins = json.loads(t["insider_trades"]("X", days=180))
    assert ins["buys"] == 1 and ins["sells"] == 0 and ins["recent"][0]["insider"] == "Jane Doe"
    ct = json.loads(t["congress_trades"]("X", days=365))
    assert ct["count"] == 1 and ct["recent"][0]["member"] == "Nancy Pelosi"
    sc = json.loads(t["supply_chain_signals"]("X"))
    assert sc["sentiment_events"][0]["source"] == "openfda" and sc["shortages"][0]["product"] == "rebar"


def test_broker_tools_capped(kb):
    t = _tools(kb, FakeBroker())
    news = json.loads(t["recent_news"]("X"))
    assert news["articles"][0]["title"] == "X news"
    f = json.loads(t["fundamentals"]("X"))
    assert len(f["description"]) <= 1500                    # capped


def test_tools_never_raise(tmp_path):
    t = _tools(tmp_path / "missing.sqlite")
    out = json.loads(t["security_profile"]("X"))
    assert "error" in out


def test_kb_context(kb):
    ctx = KBContext.for_tickers(kb, ["X", "ZZZ"], today="2026-09-07")
    assert "United States Steel" in ctx and "gov contracts (365d): 1" in ctx and "ZZZ: not in KB" in ctx
    assert len(ctx) < 4000
