import os
import time
from pathlib import Path

import httpx
import pytest

from sesamek.intel import news
from sesamek.intel.contracts import validate

NOW = 1_795_860_000
FX = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _nothrottle(monkeypatch):
    monkeypatch.setattr(news, "MIN_INTERVAL", 0.0)
    news._last_hit.clear()


def test_mock_all_feeds_valid():
    items = news.fetch_news(mock=True)
    assert len(items) >= 15
    for it in items:
        assert validate("NewsItem", it) == []
        assert len(it["summary"]) <= 500 and "<" not in it["summary"]
    assert {i["source"] for i in items} == set(news.FEEDS)


def test_env_mock_mode(monkeypatch):
    monkeypatch.setenv("KASPA_MODE", "mock")
    def boom(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(httpx.Client, "get", boom)
    assert news.fetch_news()


def test_dedupe_and_id():
    items = news.fetch_news(feeds=["decrypt", "decrypt"], mock=True)
    assert len({i["id"] for i in items}) == len(items) == 4
    assert items[0]["id"] == news.item_id(items[0]["url"])


def test_limit_and_unknown_feed():
    assert len(news.fetch_news(limit=3, mock=True)) == 3
    assert news.fetch_news(feeds=["nope"], mock=True) == []
    assert news.fetch_news(limit=0, mock=True) == []


def test_kas_first_ordering_and_tags():
    items = news.fetch_news(mock=True)
    tags = news.tag_items(items)
    kas = [tags[i["id"]]["kas"] for i in items]
    assert any(kas) and not all(kas)
    assert kas == sorted(kas, reverse=True)  # relevant block first
    rel = [i for i in items if i["source"] == "rusty_kaspa_releases"]
    assert rel and all(news.is_kas_relevant(i) for i in rel)


def _mk(title, summary="", source="coindesk"):
    return {"id": "x", "source": source, "title": title, "url": "https://e/x", "published_ts": 1, "summary": summary, "fetched_ts": 1}


def test_relevance_rules():
    assert news.kas_relevance(_mk("Kaspa ships upgrade")) >= 0.7
    assert news.kas_relevance(_mk("Bitcoin ETF flows")) == 0
    assert news.kas_relevance(_mk("Bitcoin", "mentions KAS miners")) >= 0.3
    assert news.kas_relevance(_mk("anything", source="kaspa_medium")) >= 0.6


RSS = """<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
<item><title>A &amp; B</title><link>https://x.io/a?utm_source=t&amp;id=1#frag</link><pubDate>Tue, 25 Nov 2026 10:00:00 GMT</pubDate><description>&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</description></item>
<item><title>No link</title></item>
<item><title>Bad date</title><link>https://x.io/b</link><pubDate>garbage</pubDate></item>
</channel></rss>"""


def test_parse_rss_details():
    a, b = news.parse_feed(RSS, "t", now=NOW)
    assert a["title"] == "A & B" and a["summary"] == "Hello world"
    assert a["url"] == "https://x.io/a?id=1"
    assert a["published_ts"] == 1795600800
    assert b["published_ts"] == NOW  # bad date -> fetched_ts


def test_parse_atom():
    atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>v1</title>
    <link rel="alternate" href="https://g.com/r/v1"/><updated>2026-11-01T00:00:00Z</updated>
    <content type="html">&lt;p&gt;notes&lt;/p&gt;</content></entry></feed>"""
    (it,) = news.parse_feed(atom, "g", now=NOW)
    assert it["url"] == "https://g.com/r/v1" and it["summary"] == "notes" and it["published_ts"] == 1793491200


def test_hostile_xml_rejected():
    bomb = '<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "aaaa">]><rss><channel><item><title>&x;</title><link>https://a.b/c</link></item></channel></rss>'
    assert news.parse_feed(bomb, "t") == []
    assert news.parse_feed("not xml at all", "t") == []
    assert news.parse_feed(b"x" * (news.MAX_BYTES + 1), "t") == []


def test_summary_truncated():
    big = RSS.replace("Hello", "y" * 2000)
    assert len(news.parse_feed(big, "t")[0]["summary"]) == 500


# ---- network path with injected httpx MockTransport (no real network) ----
def _client(calls, feed_status=200, robots="User-agent: *\nDisallow: /private\n"):
    body = (FX / "news_decrypt.xml").read_bytes()

    def handler(req: httpx.Request):
        calls.append(str(req.url))
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return httpx.Response(feed_status, content=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_live_path_cache_and_robots(tmp_path):
    calls: list[str] = []
    c = _client(calls)
    a = news.fetch_news(feeds=["decrypt"], mock=False, http=c, cache_dir=str(tmp_path))
    assert len(a) == 4 and (tmp_path / "decrypt.xml").exists()
    n = len(calls)
    assert any(u.endswith("/robots.txt") for u in calls)
    b = news.fetch_news(feeds=["decrypt"], mock=False, http=c, cache_dir=str(tmp_path))
    assert len(calls) == n and [i["id"] for i in b] == [i["id"] for i in a]  # served from disk cache


def test_robots_disallow_blocks(tmp_path):
    calls: list[str] = []
    c = _client(calls, robots="User-agent: *\nDisallow: /\n")
    assert news.fetch_news(feeds=["decrypt"], mock=False, http=c, cache_dir=str(tmp_path)) == []
    assert not any(u.endswith("/feed") for u in calls)


def test_http_error_falls_back_to_stale_cache(tmp_path):
    calls: list[str] = []
    c = _client(calls)
    news.fetch_news(feeds=["decrypt"], mock=False, http=c, cache_dir=str(tmp_path))
    old = time.time() - 10_000
    os.utime(tmp_path / "decrypt.xml", (old, old))
    c2 = _client([], feed_status=503)
    assert len(news.fetch_news(feeds=["decrypt"], mock=False, http=c2, cache_dir=str(tmp_path))) == 4


def test_network_down_never_raises(tmp_path):
    def h(req):
        raise httpx.ConnectError("down")
    c = httpx.Client(transport=httpx.MockTransport(h))
    assert news.fetch_news(mock=False, http=c, cache_dir=str(tmp_path)) == []


def test_throttle_one_per_second_per_host(monkeypatch):
    monkeypatch.setattr(news, "MIN_INTERVAL", 0.2)
    news._last_hit.clear()
    t = time.monotonic()
    news._throttle("h"); news._throttle("h")
    assert time.monotonic() - t >= 0.19
