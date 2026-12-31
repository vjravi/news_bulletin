import asyncio
import random
import socket
from types import SimpleNamespace

import httpx
import pytest

from src import enrich, fetch_article
from src.config import load_config
from src.recommender import pick_shortlist, rank

CONFIG = load_config()


def article(**kw):
    return {"id": "a", "source": "hackernews", "title": "T", "url": "https://x.com/a", "raw_text": None, **kw}


def answer(**kw):
    return SimpleNamespace(**{"text_is_article": True, "summary": "S", "topics": ["science"], "format": "news",
                              "headline_verdict": "misleading", "headline_note": "N", **kw})


def read(monkeypatch, art, page, answers):
    """Run stage 2 with a fake page and fake model answers. Returns (result, texts the model saw)."""
    seen = []

    async def fake_fetch(url):
        return page

    async def fake_ask(model, instructions, data, schema):
        seen.append(data)
        return answers[len(seen) - 1]

    monkeypatch.setattr(enrich, "fetch_text", fake_fetch)
    monkeypatch.setattr(enrich, "ask", fake_ask)
    return asyncio.run(enrich.read_article(art, CONFIG)), seen


def test_no_text_means_no_summary_and_no_llm_call(monkeypatch):
    result, seen = read(monkeypatch, article(), "", [])
    assert (result["stage"], result["summary"], seen) == ("headline_only", None, [])


def test_full_text_gets_a_verdict_but_a_blurb_does_not(monkeypatch):
    full, _ = read(monkeypatch, article(raw_text="blurb"), "full page", [answer()])
    assert (full["headline_verdict"], full["headline_note"], full["raw_text"]) == ("misleading", "N", "full page")
    blurb, _ = read(monkeypatch, article(raw_text="blurb"), "", [answer()])
    assert (blurb["stage"], blurb["headline_verdict"], blurb["headline_note"]) == ("done", None, None)


def test_login_wall_falls_back_to_blurb_or_headline_only(monkeypatch):
    wall = answer(text_is_article=False, summary="Please log in")
    result, seen = read(monkeypatch, article(raw_text="blurb"), "log in", [wall, answer(summary="From blurb")])
    assert result["summary"] == "From blurb" and "blurb" in seen[1]
    result, _ = read(monkeypatch, article(), "log in", [wall])
    assert (result["stage"], result["summary"]) == ("headline_only", None)


def test_medium_pages_are_never_fetched(monkeypatch):
    result, _ = read(monkeypatch, article(source="medium"), "must not be used", [])
    assert result["stage"] == "headline_only"


def test_model_may_only_use_our_topics_and_formats():
    for schema in enrich._schemas(CONFIG["topics"]):
        defs = schema.model_json_schema()["$defs"]
        assert defs["Topic"]["enum"] == list(CONFIG["topics"])
        assert defs["Format"]["enum"] == list(enrich.FORMATS)


# ── Safe fetching ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0"])
def test_private_addresses_are_refused(monkeypatch, address):
    # The name looks harmless; what counts is where it points
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (address, 443))])
    with pytest.raises(fetch_article.Refused):
        asyncio.run(fetch_article._public_address("innocent.example", 443))


def get(url, handler):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_article._get(client, url)
    return asyncio.run(run())


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x.com/a", "https://8.8.8.8:6379/", "https://medium.com/p/1",
                                 "https://blog.medium.com/p/1", "http://127.0.0.1/", "http://2130706433/", "http://[::1]/"])
def test_bad_links_are_refused_without_a_request(url):
    with pytest.raises((fetch_article.Refused, OSError)):
        get(url, lambda request: pytest.fail("request was sent"))


def test_redirect_to_private_address_is_refused():
    sent = []

    def handler(request):
        sent.append(request.url.host)
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})
    with pytest.raises(fetch_article.Refused):
        get("http://8.8.8.8/", handler)
    assert sent == ["8.8.8.8"]


def test_connects_to_checked_address_with_original_name(monkeypatch):
    async def fake(host, port):
        return "93.184.216.34"
    monkeypatch.setattr(fetch_article, "_public_address", fake)

    def handler(request):
        assert (request.url.host, request.headers["host"], request.extensions["sni_hostname"]) == \
            ("93.184.216.34", "example.com", "example.com")
        return httpx.Response(200, html="x" * 3_000_000)
    assert len(get("https://example.com/a", handler)) == fetch_article.MAX_BYTES


def test_network_failure_is_tried_twice_and_a_refusal_once(monkeypatch):
    calls = []

    def failing(error):
        async def fake(client, url):
            calls.append(url)
            raise error
        return fake

    async def no_wait(seconds):
        pass
    monkeypatch.setattr(fetch_article.asyncio, "sleep", no_wait)
    for error, expected in ((TimeoutError(), 2), (httpx.ConnectError("x"), 2), (fetch_article.Refused("x"), 1)):
        calls.clear()
        monkeypatch.setattr(fetch_article, "_get", failing(error))
        assert asyncio.run(fetch_article.fetch_text("https://x.com")) == ""
        assert len(calls) == expected


# ── Ranking ───────────────────────────────────────────────────────────────────

def listed(n, source="hackernews", topics=None):
    return [{"id": f"{source}{i}", "source": source, "popularity": i, "topics": topics,
             "published_at": "2026-12-30"} for i in range(n)]


def test_rank_puts_off_topic_last_and_unmeasured_sources_in_the_middle():
    articles = listed(4) + listed(1, "tldr")
    articles[3]["topics"] = ["off-topic"]  # the most popular one
    assert [a["id"] for a in rank(articles)] == [
        "hackernews2", "tldr0", "hackernews1", "hackernews0", "hackernews3"]


def test_shortlist_size_and_wildcards():
    chosen, wild = pick_shortlist(listed(150), 80, 8, random.Random(1))
    assert (len(chosen), len(wild)) == (80, 8)
    top = {f"hackernews{i}" for i in range(78, 150)}
    assert chosen - wild == top and not wild & top
    assert pick_shortlist(listed(5), 80, 8) == ({f"hackernews{i}" for i in range(5)}, set())
