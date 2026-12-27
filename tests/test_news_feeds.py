"""RSS collection and robots.txt rules, offline. The feed in fixtures/news is made up."""

from datetime import datetime
from pathlib import Path

import httpx

from career_buddy.http import PoliteClient
from career_buddy.sources import news_feeds
from career_buddy.sources.news_feeds import robots_allows

FEED = (Path(__file__).parent / "fixtures" / "news" / "feed.xml").read_bytes()
NOW = datetime(2026, 3, 15, 6, 0)


def test_robots_longest_rule_wins_and_wildcards_work():
    text = "User-agent: *\nDisallow: /*?*\nDisallow: /private/\nAllow: /private/feed\n"
    assert robots_allows(text, "https://x.com/feed/")
    assert not robots_allows(text, "https://x.com/feed/?paged=2")
    assert not robots_allows(text, "https://x.com/private/page")
    assert robots_allows(text, "https://x.com/private/feed")


def test_robots_default_deny_applies_to_unknown_clients():
    text = "User-agent: Googlebot\nAllow: /\n\nUser-agent: *\nDisallow: /\n"
    assert not robots_allows(text, "https://x.com/headlines.atom")
    assert robots_allows("", "https://x.com/anything")


def one_feed(monkeypatch, feed):
    load = news_feeds.config.load_yaml
    monkeypatch.setattr(
        news_feeds.config, "load_yaml", lambda name: {"feeds": [feed]} if name == "news" else load(name)
    )
    monkeypatch.setattr(news_feeds.config, "companies", lambda: [{"id": "amazon", "name": "Amazon"}])


def collect(store, handler):
    with PoliteClient(transport=httpx.MockTransport(handler), sleep=lambda _: None) as web:
        return news_feeds.collect(store, web, NOW)


def test_keeps_recent_relevant_items_only(store, monkeypatch):
    one_feed(monkeypatch, {"name": "test", "url": "https://news.example.com/feed", "country": "IN"})

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, content=FEED)

    (result,) = collect(store, handler)
    assert (result.ok, result.new) == (True, 1)
    (row,) = store.read("articles")
    assert (row["url"], row["source"], row["query"]) == ("https://news.example.com/a", "rss", "test")


def test_company_newsroom_is_marked(store, monkeypatch):
    one_feed(monkeypatch, {"name": "amazon_news", "url": "https://a.example.com/rss", "company": "amazon"})
    collect(store, lambda request: httpx.Response(200, content=FEED if "rss" in str(request.url) else b""))
    assert store.read("articles")[0]["source"] == "newsroom:amazon"


def test_refused_path_is_not_fetched(store, monkeypatch):
    one_feed(monkeypatch, {"name": "test", "url": "https://news.example.com/feed"})
    asked = []

    def handler(request):
        asked.append(request.url.path)
        return httpx.Response(200, text="User-agent: *\nDisallow: /\n")

    (result,) = collect(store, handler)
    assert not result.ok and "robots" in result.note
    assert asked == ["/robots.txt"]
