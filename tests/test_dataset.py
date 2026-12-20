"""Reference-dataset tests — pure transforms + schema + merge, all network-free.

Mirrors the split-out-transform discipline of test_data.py / test_scotus.py: each
loader's fetch is separated from its transform so the transforms test on small
fixtures with no API access. The schema + merge tests prove idempotent UPSERT and
the COALESCE partial-update behavior the multi-loader design relies on.
"""
import types
from pathlib import Path

import pandas as pd

from src.dataset import (
    associates,
    base,
    bluesky,
    contacts,
    contracts,
    cosponsors,
    donors,
    fec_donations,
    lobbying,
    member_detail,
    members,
    merge,
    prices,
    sentiment,
    trades,
    trump,
    universe,
)
from src.storage.dataset_db import DatasetStore, make_uid


# --------------------------------------------------------------------------- #
# base helpers
# --------------------------------------------------------------------------- #
def test_valid_ticker_mask_drops_junk():
    s = pd.Series(["AAPL", "N/A", "NAN", "", "--", "BRK/B", "MSFT"])
    keep = s[base.valid_ticker_mask(s)].tolist()
    assert keep == ["AAPL", "MSFT"]


def test_shard_partitions_each_ticker_once():
    tickers = ["AAPL", "MSFT", "GOOG", "TSLA", "AMZN", "META", "NVDA", "IBM"]
    n = 4
    seen = sum(base.in_shard(t, k, n) for t in tickers for k in range(n))
    assert seen == len(tickers)  # each ticker in exactly one shard
    assert base.parse_shard("2/5") == (2, 5)
    assert base.parse_shard(None) == (0, 1)


def test_throttle_caps_calls():
    th = base.Throttle(sleep_seconds=0, max_calls=3)
    assert sum(th.acquire() for _ in range(10)) == 3


# --------------------------------------------------------------------------- #
# members / detail / associates
# --------------------------------------------------------------------------- #
_LEGIS = [
    {"id": {"bioguide": "P000197", "wikipedia": "Nancy Pelosi", "wikidata": "Q170581"},
     "name": {"first": "Nancy", "last": "Pelosi", "official_full": "Nancy Pelosi"},
     "bio": {"birthday": "1940-03-26", "gender": "F"},
     "terms": [{"type": "rep", "start": "1987-06-02", "state": "CA", "party": "Democrat", "district": 5},
               {"type": "rep", "start": "2023-01-03", "state": "CA", "party": "Democrat", "district": 11}]},
    {"id": {"bioguide": "S000001"},
     "name": {"first": "Jo", "last": "Smith"}, "bio": {"gender": "F"},
     "terms": [{"type": "sen", "start": "2015-01-03", "state": "TX", "party": "Republican"}]},
]


def test_members_from_legislators():
    df = members.members_from_legislators(_LEGIS).set_index("bioguide_id")
    p = df.loc["P000197"]
    assert (p.party, p.chamber, p.state, p.district) == ("D", "H", "CA", "11")
    assert p.first_elected == "1987-06-02" and p.years_serving >= 36
    s = df.loc["S000001"]
    assert s.chamber == "S" and pd.isna(s.district)  # senators have no district


def test_committees_and_social_frames():
    cf = members.committees_frame({"P000197": {"House Financial Services"}})
    assert cf.iloc[0].to_dict() == {"bioguide_id": "P000197",
                                    "committee": "House Financial Services", "role": None}
    sf = members.social_frame([{"id": {"bioguide": "P000197"},
                                "social": {"twitter": "SpeakerPelosi", "linkedin": "x"}}])
    assert sf["platform"].tolist() == ["twitter"]  # only known platforms kept


def test_member_detail_and_associates():
    assert member_detail.wiki_titles(_LEGIS) == {"P000197": "Nancy Pelosi"}
    bf = member_detail.bio_frame({"P000197": "Speaker emerita."})
    assert bf.iloc[0]["bio"] == "Speaker emerita."
    assert associates.wikidata_qids(_LEGIS) == {"P000197": "Q170581"}
    binds = [{"person": {"value": "http://www.wikidata.org/entity/Q170581"},
              "rel": {"value": "spouse"}, "relativeLabel": {"value": "Paul Pelosi"}}]
    af = associates.associates_frame(binds, {"Q170581": "P000197"})
    assert af.iloc[0].to_dict() == {"bioguide_id": "P000197", "relation": "spouse",
                                    "name": "Paul Pelosi", "notes": "wikidata"}


# --------------------------------------------------------------------------- #
# trades / donors / trump
# --------------------------------------------------------------------------- #
def test_parse_amount_range():
    assert trades.parse_amount_range("$1,001 - $15,000") == (1001.0, 15000.0)
    assert trades.parse_amount_range("$500") == (500.0, 500.0)
    assert trades.parse_amount_range(None) == (None, None)


def test_trades_frame_and_holdings():
    raw = pd.DataFrame([
        {"BioGuideID": "P000197", "Ticker": "nvda", "Transaction": "Purchase",
         "Traded": "2024-06-01", "Filed": "2024-07-01", "Range": "$1,001 - $15,000"},
        {"BioGuideID": "P000197", "Ticker": "NVDA", "Transaction": "Sale",
         "Traded": "2024-08-01", "Filed": "2024-08-20", "Range": "$15,001 - $50,000"},
        {"BioGuideID": "X1", "Ticker": "AAPL", "Transaction": "Purchase",
         "Traded": "2024-05-01", "Filed": "2024-05-15", "Range": "$1,001 - $15,000"},
        {"BioGuideID": "Z", "Ticker": "N/A", "Transaction": "Purchase",
         "Traded": "2024-05-01", "Filed": "2024-05-15", "Range": "$1,001"},
    ])
    tf = trades.trades_frame(raw)
    assert len(tf) == 3 and "N/A" not in tf["ticker"].tolist()  # junk dropped
    assert tf.iloc[0]["disclosure_lag_days"] == 30
    held = trades.holdings_from_trades(tf).set_index("ticker")
    # Pelosi net NVDA is negative (sold more) -> not held; X1 holds AAPL.
    assert "NVDA" not in held.index and "AAPL" in held.index
    assert held.loc["AAPL"]["as_of"] == "2024-05-15"


def test_donors_and_trump_frames():
    draw = pd.DataFrame([{"Ticker": "LMT", "Company": "Lockheed Martin",
                          "BioGuideID": "P000197", "Amount": "$5,000", "Cycle": "2024"}])
    d = donors.donors_frame(draw).iloc[0]
    assert d["company_ticker"] == "LMT" and d["recipient_bioguide"] == "P000197" and d["amount"] == 5000
    pr, assoc, soc = trump.principals_frames(
        {"trump": {"name": "Donald J. Trump", "role": "president",
                   "social": {"twitter": "realDonaldTrump"},
                   "associates": [{"relation": "family", "name": "Melania Trump", "role": "spouse"}]}})
    assert pr.iloc[0]["id"] == "trump" and assoc.iloc[0]["name"] == "Melania Trump"
    assert soc.iloc[0]["platform"] == "twitter"
    traw = pd.DataFrame([{"Ticker": "djt", "Transaction": "Buy", "Date": "2025-03-01", "Amount": "$100,000"}])
    tt = trump.trump_trades_frame(traw).iloc[0]
    assert tt["ticker"] == "DJT" and tt["txn_type"] == "buy" and tt["amount"] == 100000


# --------------------------------------------------------------------------- #
# universe / prices / contracts / lobbying / sentiment
# --------------------------------------------------------------------------- #
def test_universe_transforms():
    seed = universe.seed_frame({"0": {"cik_str": 320193, "ticker": "aapl", "title": "Apple Inc."}})
    assert seed.iloc[0].to_dict() == {"ticker": "AAPL", "name": "Apple Inc.", "cik": "0000320193"}
    flagged = universe.apply_index_flags(seed, {"AAPL"}, set(), set())
    assert flagged.iloc[0]["in_sp500"] == 1 and flagged.iloc[0]["in_nasdaq100"] == 0
    enr = universe.merge_enrichment(flagged, {"AAPL": {"sector": "Technology", "market_cap": 3e12,
                                                       "num_employees": 160000, "average_volume": 5e7}},
                                    {"AAPL": True})
    assert enr.iloc[0]["sector"] == "Technology" and enr.iloc[0]["rh_tradable"] == 1


def test_prices_frame():
    bars = [{"begins_at": "2026-01-02T00:00:00Z", "open_price": "190.0", "high_price": "192.0",
             "low_price": "189.0", "close_price": "191.5", "volume": "5000000"}]
    pf = prices.prices_frame("aapl", bars).iloc[0]
    assert pf["ticker"] == "AAPL" and pf["date"] == "2026-01-02" and pf["close"] == 191.5
    assert prices.prices_frame("X", []).empty


def test_contracts_and_lobbying_frames():
    g = contracts.gov_contracts_frame(
        pd.DataFrame([{"Ticker": "LMT", "Amount": "$1,000,000", "Agency": "DoD", "Year": "2024"}])).iloc[0]
    assert g["date"] == "2024-12-31" and g["amount"] == 1_000_000 and g["source"] == "quiver_bulk"
    lo = lobbying.lobbying_frame(
        pd.DataFrame([{"Ticker": "GOOG", "Amount": "$250,000", "Client": "Google LLC",
                       "Registrant": "Acme LLP", "Date": "2024-03-01"}])).iloc[0]
    assert lo["client"] == "Google LLC" and lo["registrant"] == "Acme LLP"


def test_sentiment_transform():
    canon = pd.DataFrame({"ticker": ["AAPL", "META"],
                          "date": pd.to_datetime(["2026-01-02", "2026-02-03"]),
                          "value": [1.0, -1.0]})
    sf = sentiment.canonical_to_sentiment(canon, "scotus")
    assert sf["source"].unique().tolist() == ["scotus"]
    assert sf.iloc[1]["signed_value"] == -1.0


# --------------------------------------------------------------------------- #
# schema + merge
# --------------------------------------------------------------------------- #
def test_make_uid_stable_and_null_safe():
    assert make_uid(["AAPL", None, 1.0]) == make_uid(["AAPL", float("nan"), 1.0])
    assert make_uid(["AAPL"]) != make_uid(["MSFT"])


def test_upsert_coalesce_and_idempotency(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    store.upsert_frame("members", pd.DataFrame([{"bioguide_id": "A1", "full_name": "Jane", "party": "D"}]))
    store.upsert_frame("members", pd.DataFrame([{"bioguide_id": "A1", "bio": "Senator"}]))  # partial
    fact = pd.DataFrame([{"bioguide_id": "A1", "ticker": "AAPL", "txn_type": "buy",
                          "txn_date": "2026-01-02", "raw_amount": "$1k"}])
    store.upsert_frame("trades", fact)
    store.upsert_frame("trades", fact)  # idempotent via uid
    assert store.counts()["members"] == 1 and store.counts()["trades"] == 1


def _fake_cfg(tmp_path: Path):
    return types.SimpleNamespace(
        dataset={"staging_dir": str(tmp_path / "staging"),
                 "raw_cache_dir": str(tmp_path / "cache"),
                 "reference_db_path": str(tmp_path / "reference.sqlite")},
        path=lambda p: Path(p))


def test_merge_end_to_end_join_and_idempotent(tmp_path):
    cfg = _fake_cfg(tmp_path)
    S = Path(cfg.dataset["staging_dir"])
    base.write_staging(S, "members", "members",
                       pd.DataFrame([{"bioguide_id": "P000197", "full_name": "Nancy Pelosi", "party": "D"}]))
    base.write_staging(S, "member_detail", "members",
                       pd.DataFrame([{"bioguide_id": "P000197", "bio": "Speaker emerita."}]))
    base.write_staging(S, "trades", "trades",
                       pd.DataFrame([{"bioguide_id": "P000197", "ticker": "NVDA", "txn_type": "buy",
                                      "txn_date": "2024-06-01", "raw_amount": "$1k"}]))
    base.write_staging(S, "universe", "securities",
                       pd.DataFrame([{"ticker": "NVDA", "name": "NVIDIA", "sector": "Technology"}]))

    store = DatasetStore(cfg.dataset["reference_db_path"])
    merge.run(cfg, store)
    import sqlite3
    c = sqlite3.connect(cfg.dataset["reference_db_path"])
    c.row_factory = sqlite3.Row
    row = dict(c.execute(
        "SELECT m.full_name, m.bio, m.party, t.ticker, s.sector FROM members m "
        "JOIN trades t ON t.bioguide_id=m.bioguide_id "
        "JOIN securities s ON s.ticker=t.ticker").fetchone())
    assert row == {"full_name": "Nancy Pelosi", "bio": "Speaker emerita.",
                   "party": "D", "ticker": "NVDA", "sector": "Technology"}
    merge.run(cfg, store)  # re-merge
    assert store.counts()["members"] == 1 and store.counts()["trades"] == 1


# --------------------------------------------------------------------------- #
# interaction graph: top-trader selection + cosponsors / bluesky / contacts
# --------------------------------------------------------------------------- #
def test_rank_traders_by_frequency():
    tf = pd.DataFrame({"bioguide_id": ["A", "A", "A", "B", "B", "C", None, ""]})
    assert trades.rank_traders(tf, n=2) == ["A", "B"]  # most trades first; junk dropped
    assert trades.rank_traders(pd.DataFrame(), n=5) == []


def test_cosponsors_govinfo_parse_and_edges():
    xml = b"""<billStatus><bill>
      <congress>119</congress><type>HR</type><number>152</number>
      <introducedDate>2025-01-03</introducedDate>
      <sponsors><item><bioguideId>E000235</bioguideId><fullName>Rep. Ezell</fullName></item></sponsors>
      <cosponsors>
        <item><bioguideId>H001103</bioguideId><fullName>Rep. Hernandez</fullName><sponsorshipDate>2025-01-13</sponsorshipDate></item>
        <item><bioguideId>P000610</bioguideId><fullName>Del. Plaskett</fullName><sponsorshipDate>2025-01-13</sponsorshipDate></item>
      </cosponsors></bill></billStatus>"""
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("BILLSTATUS-119hr152.xml", xml)
        z.writestr("notxml.txt", b"ignore me")  # non-xml entries skipped
    recs = cosponsors.parse_billstatus_zip(buf.getvalue())
    assert len(recs) == 2 and set(recs["cosponsor_bio"]) == {"H001103", "P000610"}
    assert recs.iloc[0]["sponsor_bio"] == "E000235" and recs.iloc[0]["bill_id"] == "hr152-119"

    # sponsor is a top trader -> one edge to each cosponsor (forward direction)
    e1 = cosponsors.edges_from_records(recs, {"E000235"})
    assert {x["counterparty_id"] for x in e1} == {"H001103", "P000610"}
    assert all(x["bioguide_id"] == "E000235" and x["date"] == "2025-01-13"
               and x["kind"] == "cosponsor" and x["counterparty_type"] == "member" for x in e1)
    # cosponsor is a top trader -> one reverse edge to the sponsor
    e2 = cosponsors.edges_from_records(recs, {"H001103"})
    assert len(e2) == 1 and e2[0]["counterparty_id"] == "E000235"
    assert cosponsors.parse_billstatus_zip(b"not a zip").empty  # bad zip degrades


def test_bluesky_handles_for_feed_and_config():
    social = [{"id": {"bioguide": "P000197"}, "social": {"bluesky": "feed.handle", "twitter": "x"}},
              {"id": {"bioguide": "OUT01"}, "social": {"bluesky": "notintop.handle"}}]
    # config map overrides the feed; feed-derived handles are restricted to the
    # top set but curated config handles are NOT (they must work without Quiver)
    out = bluesky.handles_for({"P000197", "S000001"}, social,
                              {"P000197": "config.handle", "S000001": "sen.handle",
                               "C000999": "curated.handle"})
    assert dict(out) == {"P000197": "config.handle", "S000001": "sen.handle",
                         "C000999": "curated.handle"}
    assert "OUT01" not in dict(out)  # feed handle not in top -> excluded
    # empty top (Quiver gated) still yields the curated handles
    out2 = bluesky.handles_for(set(), social, {"C000999": "curated.handle"})
    assert dict(out2) == {"C000999": "curated.handle"}


def test_bluesky_edges_from_feed():
    feed = [
        {"post": {"author": {"did": "did:plc:bob", "handle": "bob.test"},
                  "record": {"createdAt": "2026-01-01T10:00:00Z"}},
         "reason": {"$type": "app.bsky.feed.defs#reasonRepost", "indexedAt": "2026-02-01T10:00:00Z"}},
        {"post": {"author": {"did": "did:plc:owner", "handle": "owner.test"},
                  "record": {"createdAt": "2026-03-01T10:00:00Z",
                             "reply": {"parent": {"uri": "at://did:plc:carol/app.bsky.feed.post/x"}}}}},
        {"post": {"author": {"did": "did:plc:owner"},
                  "record": {"createdAt": "2026-04-01T10:00:00Z", "facets": [
                      {"features": [{"$type": "app.bsky.richtext.facet#mention", "did": "did:plc:dave"}]}]}}},
    ]
    edges = bluesky.edges_from_feed("P000197", feed)
    got = {(e["kind"], e["counterparty_id"], e["date"]) for e in edges}
    assert got == {("repost", "did:plc:bob", "2026-02-01"),
                   ("reply", "did:plc:carol", "2026-03-01"),
                   ("mention", "did:plc:dave", "2026-04-01")}
    assert all(e["source"] == "bluesky" and e["counterparty_type"] == "handle" for e in edges)


def test_bluesky_posts_from_feed():
    feed = [
        # authored post with text + engagement counts
        {"post": {"uri": "at://did:plc:owner/app.bsky.feed.post/p1",
                  "author": {"did": "did:plc:owner", "handle": "owner.test"},
                  "record": {"createdAt": "2026-03-01T10:00:00Z", "text": "big bill vote today"},
                  "replyCount": 3, "repostCount": 7, "likeCount": 41, "quoteCount": 2}},
        # repost of someone else's post
        {"post": {"uri": "at://did:plc:bob/app.bsky.feed.post/p2",
                  "author": {"did": "did:plc:bob", "handle": "bob.test"},
                  "record": {"createdAt": "2026-01-01T10:00:00Z", "text": "original text"},
                  "likeCount": 5},
         "reason": {"$type": "app.bsky.feed.defs#reasonRepost", "indexedAt": "2026-02-01T09:00:00Z"}},
        "junk",  # non-dict item skipped
    ]
    df = pd.DataFrame(bluesky.posts_from_feed("P000197", "owner.test", feed),
                      columns=bluesky.POST_COLS)
    assert len(df) == 2
    own = df[df["is_repost"] == 0].iloc[0]
    assert own["bioguide_id"] == "P000197" and own["handle"] == "owner.test"
    assert own["text"] == "big bill vote today"
    assert own["created_at"] == "2026-03-01T10:00:00Z"
    assert own["author_did"] == "did:plc:owner"
    assert (own["reply_count"], own["repost_count"], own["like_count"], own["quote_count"]) == (3, 7, 41, 2)
    rp = df[df["is_repost"] == 1].iloc[0]
    assert rp["author_handle"] == "bob.test" and rp["text"] == "original text"
    assert rp["created_at"] == "2026-02-01T09:00:00Z"  # repost time, not original
    assert rp["uri"] == "at://did:plc:bob/app.bsky.feed.post/p2"


def test_member_posts_upsert_natural_key(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    post = {"bioguide_id": "P000197", "handle": "owner.test",
            "author_did": "did:plc:owner", "author_handle": "owner.test",
            "uri": "at://did:plc:owner/app.bsky.feed.post/p1",
            "text": "big bill vote today", "created_at": "2026-03-01T10:00:00Z",
            "is_repost": 0, "reply_count": 3, "repost_count": 7,
            "like_count": 41, "quote_count": 2}
    store.upsert_frame("member_posts", pd.DataFrame([post]))
    refreshed = dict(post, like_count=50)  # engagement counts refresh on re-ingest
    store.upsert_frame("member_posts", pd.DataFrame([refreshed]))
    assert store.counts()["member_posts"] == 1
    import sqlite3
    c = sqlite3.connect(tmp_path / "ref.sqlite")
    assert c.execute("SELECT like_count FROM member_posts").fetchone()[0] == 50


def test_contacts_edges_and_cycle():
    assert contacts._cycle_to_date("2024") == "2024-12-31"
    assert contacts._cycle_to_date("2023-2024") == "2024-12-31"
    assert contacts._cycle_to_date(None) is None

    donors_df = pd.DataFrame([{"recipient_bioguide": "P000197", "donor_name": "Lockheed Martin",
                               "company_ticker": "LMT", "amount": 5000.0, "cycle": "2024"}])
    de = contacts.donor_edges(donors_df, {"P000197"})
    assert len(de) == 1 and de[0]["counterparty_id"] == "Lockheed Martin"
    assert de[0]["ticker"] == "LMT" and de[0]["date"] == "2024-12-31" and de[0]["kind"] == "donation"

    trades_df = pd.DataFrame([{"bioguide_id": "P000197", "ticker": "GOOG"}])
    lob_df = pd.DataFrame([{"ticker": "GOOG", "registrant": "Acme LLP", "date": "2024-03-01"},
                           {"ticker": "AAPL", "registrant": "Other", "date": "2024-03-01"}])
    le = contacts.lobby_edges(trades_df, lob_df, {"P000197"})
    assert len(le) == 1 and le[0]["counterparty_name"] == "Acme LLP"  # only traded ticker
    assert le[0]["kind"] == "lobby_contact" and le[0]["ticker"] == "GOOG"


def test_rebuild_member_contacts_rollup(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    rows = pd.DataFrame([
        {"bioguide_id": "P000197", "source": "cosponsor", "kind": "cosponsor",
         "counterparty_type": "member", "counterparty_id": "S000001",
         "counterparty_name": "Jo Smith", "date": "2024-05-02", "detail": "hr1-118"},
        {"bioguide_id": "P000197", "source": "cosponsor", "kind": "cosponsor",
         "counterparty_type": "member", "counterparty_id": "S000001",
         "counterparty_name": "Jo Smith", "date": "2024-09-10", "detail": "hr9-118"},
        {"bioguide_id": "P000197", "source": "bluesky", "kind": "mention",
         "counterparty_type": "handle", "counterparty_id": "did:plc:bob",
         "date": "2026-01-01"},
        # indirect-lobbying edge: kept as a raw event but EXCLUDED from the sphere
        # rollup (its date is a filing date, not an interaction).
        {"bioguide_id": "P000197", "source": "lobbying", "kind": "lobby_contact",
         "counterparty_type": "org", "counterparty_id": "Acme LLP",
         "date": "1999-01-05", "ticker": "GOOG"},
    ])
    store.upsert_frame("member_interactions", rows)
    assert store.counts()["member_interactions"] == 4
    n = store.rebuild_member_contacts()
    assert n == 2  # cosponsor(S000001) + bluesky(did:plc:bob); lobbying excluded
    import sqlite3
    c = sqlite3.connect(tmp_path / "ref.sqlite")
    c.row_factory = sqlite3.Row
    r = dict(c.execute("SELECT first_seen, last_seen, interaction_count, counterparty_name "
                       "FROM member_contacts WHERE counterparty_id='S000001'").fetchone())
    assert r == {"first_seen": "2024-05-02", "last_seen": "2024-09-10",
                 "interaction_count": 2, "counterparty_name": "Jo Smith"}
    store.rebuild_member_contacts()  # idempotent
    assert store.counts()["member_contacts"] == 2


# --------------------------------------------------------------------------- #
# fec_donations loader
# --------------------------------------------------------------------------- #
def test_fec_ids_from_legislators():
    legislators = [
        {"id": {"bioguide": "P000197", "fec": ["H8CA05035", "S0CA00999"]}},
        {"id": {"bioguide": "B001230", "fec": "S6WI00061"}},   # scalar tolerated
        {"id": {"bioguide": "X000001"}},                        # no fec ids -> skipped
        {"id": {"fec": ["H0XX00000"]}},                         # no bioguide -> skipped
    ]
    got = fec_donations.fec_ids_from_legislators(legislators)
    assert got == [("P000197", "H8CA05035"), ("P000197", "S0CA00999"),
                   ("B001230", "S6WI00061")]


def test_fec_totals_frame():
    payload = {"results": [
        {"cycle": 2024, "receipts": 1_234_567.0, "disbursements": 1_000_000.0,
         "individual_itemized_contributions": 800_000.0,
         "other_political_committee_contributions": 300_000.0,
         "last_cash_on_hand_end_period": 50_000.0},
        {"cycle": 2022, "receipts": 900_000.0},
        {"cycle": "bogus"},          # unparseable cycle -> skipped
        "not-a-dict",                # junk item -> skipped
    ]}
    df = fec_donations.totals_frame("P000197", "H8CA05035", payload)
    assert list(df.columns) == fec_donations.FEC_COLS
    assert len(df) == 2
    r = df[df["cycle"] == 2024].iloc[0]
    assert r["bioguide_id"] == "P000197" and r["fec_candidate_id"] == "H8CA05035"
    assert r["receipts"] == 1_234_567.0 and r["pac_contributions"] == 300_000.0
    assert r["cash_on_hand"] == 50_000.0

    # cycles filter keeps only the named cycles
    df2 = fec_donations.totals_frame("P000197", "H8CA05035", payload, cycles=[2024])
    assert df2["cycle"].tolist() == [2024]


def test_fec_load_without_key_degrades(tmp_path, monkeypatch):
    cfg = types.SimpleNamespace(
        raw={}, dataset={"staging_dir": str(tmp_path / "staging"),
                         "raw_cache_dir": str(tmp_path / "cache"),
                         "reference_db_path": str(tmp_path / "ref.sqlite")},
        path=lambda p: Path(p))
    monkeypatch.setattr(fec_donations, "_fec_api_key", lambda: "")
    res = fec_donations.load(cfg)
    assert res.status == "missing" and res.rows == 0
    staged = tmp_path / "staging" / "fec_donations" / "fec_totals.parquet"
    assert staged.exists()  # schema-carrying empty frame
