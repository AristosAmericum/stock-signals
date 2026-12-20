"""RSS/Atom + GDELT watchers (src/watch/rss.py, src/watch/gdelt.py): pure
parsers on inline fixtures, injectable fetchers, per-source failure isolation."""
from src.dataset.base import Throttle
from src.watch import gdelt, rss

RSS2 = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>CNN Money</title>
<item><title>Tariffs hit chipmakers &amp; suppliers</title>
<link>https://cnn.com/a?utm_source=rss</link>
<pubDate>Sun, 06 Sep 2026 18:30:00 GMT</pubDate>
<description><![CDATA[<p>Semis <b>fall</b> after the announcement.</p>]]></description></item>
<item><title>Second story</title><link>https://cnn.com/b</link></item>
<item><title></title><link>https://cnn.com/empty</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Feed</title>
<entry><title>Atom headline</title><link href="https://example.com/x"/>
<updated>2026-09-06T18:31:00Z</updated><summary>Short summary</summary></entry>
</feed>"""

GDELT = {"articles": [
    {"url": "https://cnn.com/z", "title": "Sanctions expand", "seendate": "20260906T183000Z",
     "domain": "cnn.com", "language": "English", "sourcecountry": "United States"},
    {"url": "https://elpais.com/y", "title": "Sanciones", "seendate": "20260906T183000Z",
     "domain": "elpais.com", "language": "Spanish"},
    {"url": "", "title": "no url", "seendate": "20260906T183000Z", "language": "English"},
]}


def test_parse_rss2():
    evs = rss.parse(RSS2, "rss:cnn_money")
    assert [e.title for e in evs] == ["Tariffs hit chipmakers & suppliers", "Second story"]
    e = evs[0]
    assert e.source == "rss:cnn_money" and e.kind == "article"
    assert e.url == "https://cnn.com/a?utm_source=rss"
    assert e.published_at == "2026-09-06T18:30:00+00:00"
    assert e.text == "Semis fall after the announcement."        # HTML stripped
    assert evs[1].published_at is None and evs[1].text is None


def test_parse_atom():
    evs = rss.parse(ATOM, "rss:atom")
    assert len(evs) == 1
    assert evs[0].url == "https://example.com/x" and evs[0].published_at == "2026-09-06T18:31:00+00:00"
    assert evs[0].text == "Short summary"


def test_parse_garbage_returns_empty():
    assert rss.parse("<html>not a feed</html>", "rss:x") == []
    assert rss.parse("", "rss:x") == []


def test_poll_isolates_feed_failures():
    def fetch(url, ua, timeout=20):
        if "bad" in url:
            raise RuntimeError("boom")
        return RSS2
    evs = rss.poll({"good": "https://g", "bad": "https://bad"}, "UA", fetch_fn=fetch)
    assert len(evs) == 2 and all(e.source == "rss:good" for e in evs)


def test_gdelt_parse_english_only_and_dates():
    evs = gdelt.parse(GDELT, term="sanctions")
    assert len(evs) == 1
    e = evs[0]
    assert e.source == "gdelt" and e.kind == "article" and e.title == "Sanctions expand"
    assert e.published_at == "2026-09-06T18:30:00+00:00"
    assert e.meta == {"term": "sanctions", "domain": "cnn.com", "country": "United States"}


def test_gdelt_poll_respects_throttle_and_failures():
    calls = []

    def fetch(term, ua, timespan="15min", maxrecords=50):
        calls.append(term)
        if term == "bad":
            return None
        return GDELT
    th = Throttle(sleep_seconds=0, max_calls=2)
    evs = gdelt.poll(["tariff", "bad", "third"], "UA", th, fetch_fn=fetch)
    assert calls == ["tariff", "bad"]           # third blocked by the call cap
    assert len(evs) == 1 and evs[0].meta["term"] == "tariff"


def test_gdelt_url_builder():
    u = gdelt.build_url("executive order", timespan="15min", maxrecords=50)
    assert u.startswith("https://api.gdeltproject.org/api/v2/doc/doc?")
    assert "query=%22executive+order%22" in u and "mode=artlist" in u and "format=json" in u
    assert gdelt.build_url("tariff").count("query=tariff") == 1   # single word unquoted
