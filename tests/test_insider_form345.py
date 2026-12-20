"""insider_form345 loader + KB table tests: no network, synthetic fixtures."""
import sqlite3

import pandas as pd

from src.storage.dataset_db import DatasetStore


def _row(**over):
    base = {
        "ticker": "ACME", "issuer_cik": "0000012345", "insider_cik": "0000099999",
        "insider_name": "DOE JANE", "is_officer": 1, "is_director": 0,
        "is_ten_pct": 0, "officer_title": "CFO", "txn_code": "P",
        "txn_date": "2024-03-05", "filing_date": "2024-03-06",
        "shares": 1000.0, "price": 12.5, "value": 12500.0,
        "accession": "0000012345-24-000010", "source": "insider_form345",
    }
    base.update(over)
    return base


def test_insider_trades_upsert_idempotent(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    df = pd.DataFrame([_row(), _row()])            # exact duplicate rows
    store.upsert_frame("insider_trades", df)
    store.upsert_frame("insider_trades", df)       # re-merge: no growth
    con = sqlite3.connect(tmp_path / "ref.sqlite")
    n = con.execute("SELECT count(*) FROM insider_trades").fetchone()[0]
    row = con.execute(
        "SELECT ticker, txn_code, value FROM insider_trades").fetchone()
    con.close()
    assert n == 1
    assert row == ("ACME", "P", 12500.0)


def test_insider_trades_distinct_insiders_not_collapsed(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    df = pd.DataFrame([_row(), _row(insider_cik="0000088888")])
    store.upsert_frame("insider_trades", df)
    con = sqlite3.connect(tmp_path / "ref.sqlite")
    n = con.execute("SELECT count(*) FROM insider_trades").fetchone()[0]
    con.close()
    assert n == 2


# --------------------------------------------------------------------------- #
# wiring: build registry + autopull cadence + prices universe extras
# --------------------------------------------------------------------------- #
def test_loader_registered_in_build():
    from src.dataset import build
    assert "insider_form345" in build.LOADERS


def test_autopull_cadence_registered():
    from src.dataset import autopull
    assert "insider_form345" in autopull.DEFAULT_CADENCE_DAYS


def test_prices_universe_includes_extras(monkeypatch):
    """extra_tickers from config.dataset.prices are unioned into the universe
    even when the SEC seed fetch succeeds and returns other tickers."""
    from src.dataset import prices, universe

    class _Cfg:
        def section(self, name):
            return {"prices": {"extra_tickers": ["XLK", "XLV"]}} if name == "dataset" else {}

    class _Resp:
        content = b"{}"

        def raise_for_status(self):
            return None

    monkeypatch.setattr("requests.get", lambda *a, **k: _Resp())
    monkeypatch.setattr(universe, "seed_frame",
                        lambda payload: pd.DataFrame({"ticker": ["AAPL"]}))

    got = prices._universe_tickers(_Cfg(), ua="test")
    assert {"XLK", "XLV", "AAPL"} <= set(got)


def test_prices_universe_extras_survive_seed_fetch_failure(monkeypatch):
    """Degrade behavior: if the SEC universe seed fetch fails entirely, the
    configured extras (sector ETFs) must still come back, not an empty list."""
    from src.dataset import prices

    class _Cfg:
        def section(self, name):
            return {"prices": {"extra_tickers": ["XLK", "XLV"]}} if name == "dataset" else {}

    def _boom(*a, **k):
        raise ConnectionError("no network")

    monkeypatch.setattr("requests.get", _boom)

    got = prices._universe_tickers(_Cfg(), ua="test")
    assert set(got) == {"XLK", "XLV"}
