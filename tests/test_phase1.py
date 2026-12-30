import asyncio
from datetime import datetime, timezone

from src import summarizer
from src.graph import _dedupe
from src.scrapers.ids import article_id, clean_url
from src.scrapers.medium import parse_feed
from src.scrapers.papers import parse_papers
from src.scrapers.tldr import parse_newsletter


def test_article_id_ignores_tracking_and_is_fixed():
    # Hard-coded so the test fails if IDs ever depend on the process again
    assert article_id("https://example.com/a") == "1d92be72d7db56fddb9c6e48"
    assert article_id("https://www.Example.com/a/?utm_source=tldrai#top") == article_id("https://example.com/a")
    assert article_id("https://example.com/a?id=1") != article_id("https://example.com/a?id=2")


def test_clean_url_keeps_real_parameters():
    assert clean_url("https://x.com/a?id=1&utm_medium=b&source=c") == "https://x.com/a?id=1&source=c"


def test_tldr_reads_blurb_and_drops_sponsors():
    html = """
    <article><a href="https://a.com/x?utm_source=tldrai&amp;amp;id=2"><h3>Real story (3 minute read)</h3></a>
      <div class="newsletter-html">The actual text.</div></article>
    <article><a href="https://ad.com"><h3>Buy this (Sponsor)</h3></a>
      <div class="newsletter-html">Ad.</div></article>"""
    items = parse_newsletter(html, "https://tldr.tech/ai/2026-12-29")
    assert [(i["url"], i["raw_text"]) for i in items] == [("https://a.com/x?id=2", "The actual text.")]


def test_medium_keeps_recent_posts_and_flags_missing_text():
    def post(slug, day, content):
        return (f"<item><title>{slug}</title><link>https://medium.com/p/{slug}?source=rss</link>"
                f"<pubDate>{day} Dec 2026 10:00:00 GMT</pubDate>{content}</item>")
    xml = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>'
           + post("full", "Wed, 30", "<content:encoded>&lt;p&gt;Body&lt;/p&gt;</content:encoded>")
           + post("locked", "Wed, 30", "<description>teaser</description>")
           + post("old", "Sun, 27", "") + "</channel></rss>")
    items = parse_feed(xml.encode(), datetime(2026, 12, 30, 12, tzinfo=timezone.utc))
    assert [(i["url"], i["raw_text"]) for i in items] == [
        ("https://medium.com/p/full", "Body"), ("https://medium.com/p/locked", "")]


def test_papers_use_abstract_and_upvotes():
    entry = {"publishedAt": "2026-12-23T00:00:00Z",
             "paper": {"id": "2612.1", "title": "T", "summary": "Abstract", "upvotes": 7}}
    [item] = parse_papers([entry])
    assert (item["url"], item["raw_text"], item["score"]) == ("https://huggingface.co/papers/2612.1", "Abstract", 7)


def test_dedupe_keeps_copy_with_text():
    items = [{"id": "a", "raw_text": ""}, {"id": "a", "raw_text": "text"}, {"id": "b", "raw_text": ""}]
    assert _dedupe(items) == [{"id": "a", "raw_text": "text"}, {"id": "b", "raw_text": ""}]


def test_title_only_item_gets_no_summary_and_no_llm_call(monkeypatch):
    async def fail(*args):
        raise AssertionError("LLM must not be called")
    monkeypatch.setattr(summarizer, "acomplete", fail)
    item = {"id": "a", "title": "OpenRA", "raw_text": ""}
    assert asyncio.run(summarizer.summarize_item(item, "m", None)) == {"id": "a", "title": "OpenRA", "summary": ""}
