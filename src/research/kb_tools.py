"""Read-only tools the research ladder hands to the model.

Every tool is a plain function (ticker in, compact JSON string out) so it is
unit-testable and never raises — an error becomes `{"error": ...}` the model
can read. `as_beta_tools` wraps them with the SDK's `@beta_tool` for the tool
runner (schemas come from the signatures + docstrings). KB queries open
reference.sqlite with mode=ro (same discipline as src/inspect); RH reads go
through the broker's existing read methods (news, fundamentals). Outputs are
size-capped so a chatty tool cannot blow the context or the budget.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger("agent.research.kb_tools")

MAX_ROWS = 10
MAX_TEXT = 1500


def _today(today) -> date:
    if isinstance(today, date):
        return today
    if isinstance(today, str):
        return date.fromisoformat(today[:10])
    return datetime.now(timezone.utc).date()


def _rows(db_path, sql: str, args: tuple = ()) -> list[dict]:
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"knowledge base missing: {path.name}")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def _js(obj) -> str:
    return json.dumps(obj, default=str, separators=(",", ":"))


def _err(e: Exception) -> str:
    return _js({"error": f"{type(e).__name__}: {e}"[:300]})


def make_tools(db_path, broker=None, today=None) -> list:
    """Plain functions over the KB (+ RH reads when a broker is given)."""
    db = Path(db_path)
    day = _today(today)

    def since(days: int) -> str:
        return (day - timedelta(days=int(days))).isoformat()

    def security_profile(ticker: str) -> str:
        """Company profile from the knowledge base: name, sector, industry, market cap, employees, P/E, index membership.

        Args:
            ticker: stock symbol, e.g. NVDA
        """
        try:
            t = ticker.upper().strip()
            rows = _rows(db, "SELECT ticker, name, sector, industry, market_cap, num_employees, "
                             "pe_ratio, in_sp500 FROM securities WHERE ticker=?", (t,))
            if not rows:
                return _js({"error": f"unknown ticker {t}"})
            return _js(rows[0])
        except Exception as e:
            return _err(e)

    def sector_peers(ticker: str, limit: int = 10) -> str:
        """Largest companies in the same sector as `ticker` (by market cap), for substitution / spillover reasoning.

        Args:
            ticker: stock symbol
            limit: max peers to return (1-25)
        """
        try:
            t = ticker.upper().strip()
            me = _rows(db, "SELECT sector FROM securities WHERE ticker=?", (t,))
            if not me or not me[0].get("sector"):
                return _js({"error": f"no sector for {t}"})
            peers = _rows(db, "SELECT ticker, name, industry, market_cap FROM securities "
                              "WHERE sector=? AND ticker<>? AND market_cap IS NOT NULL "
                              "ORDER BY market_cap DESC LIMIT ?",
                          (me[0]["sector"], t, max(1, min(int(limit), 25))))
            return _js({"ticker": t, "sector": me[0]["sector"], "peers": peers})
        except Exception as e:
            return _err(e)

    def gov_contracts(ticker: str, days: int = 365) -> str:
        """Federal contract awards to `ticker` in the last `days` days (count, total USD, most recent).

        Args:
            ticker: stock symbol
            days: lookback window in days
        """
        try:
            t = ticker.upper().strip()
            agg = _rows(db, "SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS total FROM gov_contracts "
                            "WHERE ticker=? AND date>=?", (t, since(days)))[0]
            recent = _rows(db, "SELECT date, amount, agency FROM gov_contracts WHERE ticker=? AND date>=? "
                               "ORDER BY date DESC LIMIT ?", (t, since(days), MAX_ROWS))
            return _js({"ticker": t, "days": int(days), "count": int(agg["n"]),
                        "total_usd": float(agg["total"]), "recent": recent})
        except Exception as e:
            return _err(e)

    def lobbying(ticker: str, days: int = 365) -> str:
        """Lobbying filings naming `ticker` in the last `days` days (count, total USD, recent clients/registrants).

        Args:
            ticker: stock symbol
            days: lookback window in days
        """
        try:
            t = ticker.upper().strip()
            agg = _rows(db, "SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS total FROM lobbying "
                            "WHERE ticker=? AND date>=?", (t, since(days)))[0]
            recent = _rows(db, "SELECT date, amount, client, registrant FROM lobbying WHERE ticker=? "
                               "AND date>=? ORDER BY date DESC LIMIT ?", (t, since(days), MAX_ROWS))
            return _js({"ticker": t, "days": int(days), "count": int(agg["n"]),
                        "total_usd": float(agg["total"]), "recent": recent})
        except Exception as e:
            return _err(e)

    def insider_trades(ticker: str, days: int = 180) -> str:
        """SEC Form 4 open-market insider buys (P) and sells (S) for `ticker` in the last `days` days.

        Args:
            ticker: stock symbol
            days: lookback window in days
        """
        try:
            t = ticker.upper().strip()
            rows = _rows(db, "SELECT insider_name, officer_title, txn_code, txn_date, shares, price, value "
                             "FROM insider_trades WHERE ticker=? AND txn_date>=? AND txn_code IN ('P','S') "
                             "ORDER BY txn_date DESC LIMIT 50", (t, since(days)))
            buys = sum(1 for r in rows if r["txn_code"] == "P")
            sells = sum(1 for r in rows if r["txn_code"] == "S")
            recent = [{"insider": r["insider_name"], "title": r["officer_title"], "code": r["txn_code"],
                       "date": r["txn_date"], "shares": r["shares"], "price": r["price"],
                       "value": r["value"]} for r in rows[:MAX_ROWS]]
            return _js({"ticker": t, "days": int(days), "buys": buys, "sells": sells, "recent": recent})
        except Exception as e:
            return _err(e)

    def congress_trades(ticker: str, days: int = 365) -> str:
        """Disclosed trades of `ticker` by members of Congress in the last `days` days (member, side, date, amount range).

        Args:
            ticker: stock symbol
            days: lookback window in days
        """
        try:
            t = ticker.upper().strip()
            rows = _rows(db, "SELECT t.txn_type, t.txn_date, t.amount_min, t.amount_max, "
                             "COALESCE(m.full_name, t.bioguide_id) AS member, m.party, m.chamber "
                             "FROM trades t LEFT JOIN members m ON m.bioguide_id=t.bioguide_id "
                             "WHERE t.ticker=? AND t.txn_date>=? ORDER BY t.txn_date DESC LIMIT 50",
                         (t, since(days)))
            recent = [{"member": r["member"], "party": r["party"], "chamber": r["chamber"],
                       "side": r["txn_type"], "date": r["txn_date"],
                       "amount_min": r["amount_min"], "amount_max": r["amount_max"]}
                      for r in rows[:MAX_ROWS]]
            return _js({"ticker": t, "days": int(days), "count": len(rows), "recent": recent})
        except Exception as e:
            return _err(e)

    def supply_chain_signals(ticker: str) -> str:
        """Supply-chain / regulatory events tied to `ticker`: signed sentiment events (recalls, enforcement, litigation) and shortage roster entries.

        Args:
            ticker: stock symbol
        """
        try:
            t = ticker.upper().strip()
            sent = _rows(db, "SELECT date, source, signed_value, detail FROM security_sentiment "
                             "WHERE ticker=? ORDER BY date DESC LIMIT ?", (t, MAX_ROWS))
            short = _rows(db, "SELECT product, date_added, status FROM supply_shortage WHERE ticker=? "
                              "ORDER BY date_added DESC LIMIT ?", (t, MAX_ROWS))
            return _js({"ticker": t, "sentiment_events": sent, "shortages": short})
        except Exception as e:
            return _err(e)

    tools = [security_profile, sector_peers, gov_contracts, lobbying, insider_trades,
             congress_trades, supply_chain_signals]

    if broker is not None:
        def recent_news(ticker: str) -> str:
            """Latest news articles for `ticker` from the brokerage feed (title, source, date, url).

            Args:
                ticker: stock symbol
            """
            try:
                arts = broker.news(ticker.upper().strip(), limit=MAX_ROWS) or []
                for a in arts:
                    if a.get("summary"):
                        a["summary"] = str(a["summary"])[:300]
                return _js({"ticker": ticker.upper().strip(), "articles": arts[:MAX_ROWS]})
            except Exception as e:
                return _err(e)

        def fundamentals(ticker: str) -> str:
            """Live fundamentals and company description for `ticker` (market cap, P/E, volume, CEO, HQ, description).

            Args:
                ticker: stock symbol
            """
            try:
                t = ticker.upper().strip()
                f = (broker.fundamentals([t]) or {}).get(t)
                if not f:
                    return _js({"error": f"no fundamentals for {t}"})
                f = dict(f)
                if f.get("description"):
                    f["description"] = str(f["description"])[:MAX_TEXT]
                return _js({"ticker": t, **f})
            except Exception as e:
                return _err(e)

        tools += [recent_news, fundamentals]
    return tools


def as_beta_tools(funcs) -> list:
    """Wrap plain tool functions for `client.beta.messages.tool_runner`."""
    from anthropic import beta_tool
    return [beta_tool(f) for f in funcs]


class KBContext:
    """Inlined (no-tool) context for the cheap L2 extraction: a few lines per
    ticker from the KB so the model reasons over facts, not just the headline."""

    @staticmethod
    def for_tickers(db_path, tickers: list[str], today=None, max_tickers: int = 6) -> str:
        db = Path(db_path)
        day = _today(today)
        lines: list[str] = []
        for t in [str(x).upper() for x in tickers][:max_tickers]:
            try:
                prof = _rows(db, "SELECT name, sector, industry, market_cap FROM securities WHERE ticker=?", (t,))
                if not prof:
                    lines.append(f"- {t}: not in KB")
                    continue
                p = prof[0]
                s365 = (day - timedelta(days=365)).isoformat()
                s180 = (day - timedelta(days=180)).isoformat()
                gc = _rows(db, "SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS usd FROM gov_contracts "
                               "WHERE ticker=? AND date>=?", (t, s365))[0]
                lob = _rows(db, "SELECT COUNT(*) AS n FROM lobbying WHERE ticker=? AND date>=?", (t, s365))[0]
                ins = _rows(db, "SELECT SUM(txn_code='P') AS b, SUM(txn_code='S') AS s FROM insider_trades "
                                "WHERE ticker=? AND txn_date>=?", (t, s180))[0]
                cg = _rows(db, "SELECT COUNT(*) AS n FROM trades WHERE ticker=? AND txn_date>=?", (t, s365))[0]
                cap = p.get("market_cap")
                cap_s = f"${cap/1e9:.1f}B" if cap else "n/a"
                lines.append(
                    f"- {t}: {p.get('name')} | {p.get('sector')} / {p.get('industry')} | mcap {cap_s} | "
                    f"gov contracts (365d): {int(gc['n'])} (${float(gc['usd'])/1e6:.1f}M) | "
                    f"lobbying filings (365d): {int(lob['n'])} | insider P/S (180d): "
                    f"{int(ins['b'] or 0)}/{int(ins['s'] or 0)} | congress trades (365d): {int(cg['n'])}")
            except Exception as e:
                lines.append(f"- {t}: KB unavailable ({type(e).__name__})")
        return "\n".join(lines) if lines else "(no tickers identified)"
