"""External government-ties tools for research levels 4-5.

Read-only lookups the model calls when an event names a company and the
question becomes "who in government touches this, and how": SEC EDGAR
full-text search, the company's leadership (from its Form 4 filers already
in the KB), FEC individual contributions by employer or name, Senate/House
LDA lobbying filings by client, USAspending federal awards, and the KB's
member profiles + interaction graph (the sphere-of-interaction data).

Same contract as kb_tools: plain functions, compact JSON strings, never
raise (errors come back as `{"error": ...}`), HTTP via injected getters so
tests are network-free, provider pacing via the dataset Throttle. Secrets
travel in headers (FEC), never in URLs.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

from src.dataset.base import Throttle, get_json, post_json

log = logging.getLogger("agent.research.ext_tools")

EDGAR_FTS = "https://efts.sec.gov/LATEST/search-index"
FEC_SCHEDULE_A = "https://api.open.fec.gov/v1/schedules/schedule_a/"
LDA_FILINGS = "https://lda.gov/api/v1/filings/"
USASPENDING = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
MAX_ROWS = 10
_DISPLAY = re.compile(r"\(([A-Z][A-Z0-9.\-]{0,5})\)\s*\(CIK\s+(\d+)\)")
_BIOGUIDE = re.compile(r"^[A-Z]\d{6}$")


def _today(today) -> date:
    if isinstance(today, date):
        return today
    if isinstance(today, str):
        return date.fromisoformat(today[:10])
    return datetime.now(timezone.utc).date()


def _js(obj) -> str:
    return json.dumps(obj, default=str, separators=(",", ":"))


def _err(e: Exception) -> str:
    return _js({"error": f"{type(e).__name__}: {e}"[:300]})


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


def _num(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def make_ext_tools(cfg, kb_path, get_json=get_json, post_json=post_json, today=None) -> list:
    db = Path(kb_path)
    day = _today(today)
    ua = str((cfg.dataset or {}).get("user_agent") or "stockMarket-agent/1.0")
    limits = (cfg.dataset or {}).get("rate_limits") or {}

    def throttle(name: str, default_sleep: float) -> Throttle:
        rl = limits.get(name) or {}
        return Throttle(sleep_seconds=float(rl.get("sleep_seconds", default_sleep)),
                        max_calls=rl.get("max_calls_per_run"), name=name)

    th_sec = throttle("sec_fts", 0.5)
    th_fec = throttle("fec", 3.7)
    th_lda = throttle("lda", 1.0)
    th_usa = throttle("usaspending", 1.0)

    def fec_key() -> str:
        return str(getattr(getattr(cfg, "secrets", None), "fec_key", "") or os.environ.get("FEC_API_KEY", ""))

    def edgar_fulltext(query: str, forms: str = "8-K,10-K,10-Q,DEF 14A", days: int = 90) -> str:
        """Full-text search of SEC EDGAR filings (efts.sec.gov): who filed what mentioning `query` recently.

        Args:
            query: search phrase (quote exact phrases with double quotes)
            forms: comma-separated form types to include, e.g. "8-K,DEF 14A"
            days: lookback window in days
        """
        try:
            th_sec.acquire()
            start = (day - timedelta(days=int(days))).isoformat()
            url = (f"{EDGAR_FTS}?q={quote(query)}&forms={quote(forms)}&dateRange=custom"
                   f"&startdt={start}&enddt={day.isoformat()}")
            st, j = get_json(url, ua, timeout=30)
            if st != 200 or not isinstance(j, dict):
                return _js({"error": f"EDGAR FTS status {st}"})
            hits = (j.get("hits") or {})
            out = []
            for h in (hits.get("hits") or [])[:MAX_ROWS]:
                src = h.get("_source") or {}
                names = src.get("display_names") or []
                m = _DISPLAY.search(names[0]) if names else None
                ticker, cik = (m.group(1), m.group(2)) if m else (None, None)
                acc, _, doc = str(h.get("_id") or "").partition(":")
                url_h = (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}"
                         if cik and acc and doc else None)
                out.append({"name": names[0] if names else None, "ticker": ticker, "cik": cik,
                            "form": src.get("form"), "filed": src.get("file_date"), "url": url_h})
            return _js({"query": query, "total": int((hits.get("total") or {}).get("value") or 0),
                        "hits": out})
        except Exception as e:
            return _err(e)

    def company_leadership(ticker: str) -> str:
        """Officers and directors of `ticker` from their SEC Form 4 filings in the knowledge base (last 2 years): name, title, last filing date.

        Args:
            ticker: stock symbol
        """
        try:
            t = ticker.upper().strip()
            since = (day - timedelta(days=730)).isoformat()
            rows = _rows(db, "SELECT insider_name, officer_title, MAX(is_officer) AS is_officer, "
                             "MAX(is_director) AS is_director, MAX(filing_date) AS last_filing, COUNT(*) AS n "
                             "FROM insider_trades WHERE ticker=? AND filing_date>=? "
                             "GROUP BY insider_name ORDER BY last_filing DESC LIMIT 20", (t, since))
            sec = _rows(db, "SELECT name, cik FROM securities WHERE ticker=?", (t,))
            people = [{"name": r["insider_name"], "title": r["officer_title"],
                       "officer": bool(r["is_officer"]), "director": bool(r["is_director"]),
                       "last_filing": r["last_filing"], "filings": int(r["n"])} for r in rows]
            return _js({"ticker": t, "company": sec[0]["name"] if sec else None,
                        "cik": sec[0]["cik"] if sec else None, "people": people,
                        "note": "from Form 3/4/5 filers; officers without recent transactions are absent"})
        except Exception as e:
            return _err(e)

    def fec_contributions(query: str, cycle: int = 2026, by: str = "employer") -> str:
        """Federal individual political contributions (FEC Schedule A) filtered by contributor employer or contributor name, aggregated by recipient committee.

        Args:
            query: employer name (by="employer") or person name "LAST, FIRST" (by="name")
            cycle: two-year election cycle, e.g. 2026
            by: "employer" or "name"
        """
        try:
            key = fec_key()
            if not key:
                return _js({"error": "FEC_API_KEY not configured"})
            th_fec.acquire()
            param = "contributor_name" if by == "name" else "contributor_employer"
            url = (f"{FEC_SCHEDULE_A}?{param}={quote(query)}&two_year_transaction_period={int(cycle)}"
                   f"&per_page=100&sort=-contribution_receipt_date")
            st, j = get_json(url, ua, headers={"X-Api-Key": key}, timeout=30)
            if st != 200 or not isinstance(j, dict):
                return _js({"error": f"FEC status {st}"})
            agg: dict[str, dict] = {}
            names: dict[str, float] = {}
            total = 0.0
            res = j.get("results") or []
            for r in res:
                amt = _num(r.get("contribution_receipt_amount")) or 0.0
                cm = ((r.get("committee") or {}).get("name")) or "unknown"
                a = agg.setdefault(cm, {"committee": cm, "usd": 0.0, "n": 0})
                a["usd"] += amt
                a["n"] += 1
                total += amt
                nm = r.get("contributor_name") or "?"
                names[nm] = names.get(nm, 0.0) + amt
            by_committee = sorted(agg.values(), key=lambda a: -a["usd"])[:MAX_ROWS]
            top_names = sorted(names.items(), key=lambda kv: -kv[1])[:5]
            return _js({"query": query, "by": by, "cycle": int(cycle), "n": len(res),
                        "total_usd": round(total, 2), "by_committee": by_committee,
                        "top_contributors": [{"name": n, "usd": round(u, 2)} for n, u in top_names],
                        "note": "first 100 receipts, newest first"})
        except Exception as e:
            return _err(e)

    def lobbying_filings(client: str, year: int = 2026) -> str:
        """Lobbying Disclosure Act filings where `client` is the lobbying client (registrant, income, issues), from lda.gov.

        Args:
            client: client organization name
            year: filing year
        """
        try:
            th_lda.acquire()
            url = f"{LDA_FILINGS}?client_name={quote(client)}&filing_year={int(year)}&page_size=25"
            st, j = get_json(url, ua, timeout=30)
            if st != 200 or not isinstance(j, dict):
                return _js({"error": f"LDA status {st}"})
            out = []
            for f in (j.get("results") or [])[:MAX_ROWS]:
                out.append({"registrant": (f.get("registrant") or {}).get("name"),
                            "client": (f.get("client") or {}).get("name"),
                            "period": f.get("filing_period_display"), "year": f.get("filing_year"),
                            "income": _num(f.get("income")), "expenses": _num(f.get("expenses")),
                            "issues": sorted({(a or {}).get("general_issue_code_display")
                                              for a in (f.get("lobbying_activities") or [])} - {None}),
                            "url": f.get("filing_document_url")})
            return _js({"client": client, "year": int(year), "count": int(j.get("count") or 0), "filings": out})
        except Exception as e:
            return _err(e)

    def usaspending_awards(recipient: str, days: int = 365) -> str:
        """Federal contract awards (USAspending) to recipients matching `recipient` in the last `days` days, largest first.

        Args:
            recipient: recipient name fragment (matching is fuzzy — check the returned names)
            days: lookback window in days
        """
        try:
            th_usa.acquire()
            start = (day - timedelta(days=int(days))).isoformat()
            payload = {"filters": {"recipient_search_text": [recipient],
                                   "award_type_codes": ["A", "B", "C", "D"],
                                   "time_period": [{"start_date": start, "end_date": day.isoformat()}]},
                       "fields": ["Award ID", "Recipient Name", "Award Amount", "Awarding Agency",
                                  "Start Date", "Description"],
                       "limit": MAX_ROWS, "page": 1, "sort": "Award Amount", "order": "desc"}
            st, j = post_json(USASPENDING, payload, ua, timeout=40)
            if st != 200 or not isinstance(j, dict):
                return _js({"error": f"USAspending status {st}"})
            awards = [{"id": r.get("Award ID"), "recipient": r.get("Recipient Name"),
                       "amount": _num(r.get("Award Amount")), "agency": r.get("Awarding Agency"),
                       "start": r.get("Start Date"), "description": str(r.get("Description") or "")[:120]}
                      for r in (j.get("results") or [])]
            return _js({"recipient": recipient, "days": int(days), "awards": awards,
                        "total_usd": round(sum(a["amount"] or 0 for a in awards), 2),
                        "note": "recipient matching is fuzzy (name fragment); verify recipient names"})
        except Exception as e:
            return _err(e)

    def _resolve_member(name_or_bioguide: str) -> dict | None:
        key = name_or_bioguide.strip()
        if _BIOGUIDE.match(key):
            rows = _rows(db, "SELECT * FROM members WHERE bioguide_id=?", (key,))
            return rows[0] if rows else None
        from rapidfuzz import fuzz, process
        members = _rows(db, "SELECT bioguide_id, full_name FROM members")
        choices = {m["bioguide_id"]: m["full_name"] or "" for m in members}
        hit = process.extractOne(key, choices, scorer=fuzz.WRatio, score_cutoff=85)
        if not hit:
            return None
        rows = _rows(db, "SELECT * FROM members WHERE bioguide_id=?", (hit[2],))
        return rows[0] if rows else None

    def member_profile(name_or_bioguide: str) -> str:
        """A member of Congress from the knowledge base: party/chamber/state, committees, recent disclosed trades, and the study's suspicion scores (a heuristic, not an accusation).

        Args:
            name_or_bioguide: full or last name (fuzzy) or a BioGuide id like P000197
        """
        try:
            m = _resolve_member(name_or_bioguide)
            if not m:
                return _js({"error": f"no member matched {name_or_bioguide!r}"})
            bio = m["bioguide_id"]
            comms = [r["committee"] for r in _rows(db, "SELECT committee FROM member_committees WHERE bioguide_id=? "
                                                        "ORDER BY committee", (bio,))]
            trades = _rows(db, "SELECT ticker, txn_type, txn_date, amount_min, amount_max FROM trades "
                               "WHERE bioguide_id=? ORDER BY txn_date DESC LIMIT ?", (bio, MAX_ROWS))
            sc = _rows(db, "SELECT trading_score, donation_score, composite, hit_rate FROM member_scores "
                           "WHERE bioguide_id=?", (bio,))
            n_contacts = _rows(db, "SELECT COUNT(*) AS n FROM member_contacts WHERE bioguide_id=?", (bio,))
            return _js({"bioguide_id": bio, "full_name": m.get("full_name"), "party": m.get("party"),
                        "chamber": m.get("chamber"), "state": m.get("state"), "in_office": m.get("in_office"),
                        "committees": comms, "recent_trades": trades,
                        "scores": sc[0] if sc else None,
                        "contacts": int(n_contacts[0]["n"]) if n_contacts else 0,
                        "note": "scores are the corruption-study heuristic (excess return + receipts), not evidence"})
        except Exception as e:
            return _err(e)

    def member_connections(bioguide_id: str, limit: int = 15) -> str:
        """Who a member of Congress interacts with (co-sponsorships, Bluesky replies/reposts, donors) and which tickers they and their member contacts both traded.

        Args:
            bioguide_id: BioGuide id like P000197
            limit: max contacts to return
        """
        try:
            bio = bioguide_id.strip()
            rows = _rows(db, "SELECT c.counterparty_type, c.counterparty_id, c.counterparty_name, c.source, "
                             "c.interaction_count, c.last_seen, m.full_name AS member_name "
                             "FROM member_contacts c LEFT JOIN members m ON m.bioguide_id=c.counterparty_id "
                             "WHERE c.bioguide_id=? ORDER BY c.interaction_count DESC LIMIT ?",
                         (bio, max(1, min(int(limit), 50))))
            contacts = [{"counterparty": r["member_name"] or r["counterparty_name"] or r["counterparty_id"],
                         "bioguide_id": r["counterparty_id"] if r["counterparty_type"] == "member" else None,
                         "type": r["counterparty_type"], "source": r["source"],
                         "interactions": int(r["interaction_count"] or 0), "last_seen": r["last_seen"]}
                        for r in rows]
            mine = {r["ticker"] for r in _rows(db, "SELECT DISTINCT ticker FROM trades WHERE bioguide_id=?", (bio,))}
            shared = []
            for c in contacts:
                if not c["bioguide_id"]:
                    continue
                theirs = {r["ticker"] for r in _rows(db, "SELECT DISTINCT ticker FROM trades WHERE bioguide_id=?",
                                                     (c["bioguide_id"],))}
                common = sorted(mine & theirs)
                if common:
                    shared.append({"bioguide_id": c["bioguide_id"], "name": c["counterparty"],
                                   "tickers": common[:MAX_ROWS]})
            return _js({"bioguide_id": bio, "contacts": contacts, "shared_tickers": shared})
        except Exception as e:
            return _err(e)

    def congress_hearings(query: str, days: int = 30) -> str:
        """Upcoming congressional committee meetings and hearings (Congress.gov) whose title or committee mentions `query`.

        Args:
            query: keyword(s) to match in the hearing title / committee name
            days: how far ahead to look
        """
        try:
            from src.data.congress_gov import CongressGovClient
            key = str(getattr(getattr(cfg, "secrets", None), "congress_gov_key", "") or "")
            if not key:
                return _js({"error": "CONGRESS_GOV_API_KEY not configured"})
            cache = cfg.path(((cfg.section("external") or {}).get("cache_dir")) or "data/cache")
            df = CongressGovClient(key, cache, lookback_days=int(days)).upcoming_meetings()
            words = [w.lower() for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
            out = []
            for _, r in df.iterrows():
                hay = f"{r.get('title', '')} {r.get('committee_name', '')}".lower()
                if all(w in hay for w in words):
                    out.append({"date": r.get("date"), "committee": r.get("committee_name"),
                                "title": r.get("title"), "policy_area": r.get("policy_area")})
            return _js({"query": query, "matches": out[:MAX_ROWS], "scanned": int(len(df))})
        except Exception as e:
            return _err(e)

    return [edgar_fulltext, company_leadership, fec_contributions, lobbying_filings,
            usaspending_awards, member_profile, member_connections, congress_hearings]
