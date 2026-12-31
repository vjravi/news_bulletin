import asyncio
from datetime import timedelta

import pytest

from src import api, pipeline
from src.config import load_config
from tests.conftest import signed_in

CONFIG = load_config()
TODAY = pipeline.edition_day(CONFIG)


def items(source, n, text=""):
    return [{"id": f"{source}{i}", "title": f"{source} {i}", "url": f"https://x.com/{source}/{i}", "source": source,
             "timestamp": "2026-12-30T10:00:00+00:00", "score": i, "raw_text": text} for i in range(n)]


@pytest.fixture
def world(database, monkeypatch):
    """Fake sources and model. `calls` records what was scraped and read."""
    calls = {"scraped": [], "read": [], "broken": set(), "crash_after": None}
    content = {"hackernews": items("hackernews", 60), "medium": items("medium", 20, "t"),
               "tldr": items("tldr", 14, "t"), "papers": items("papers", 32, "t")}

    def scraper(name):
        async def scrape(cfg):
            calls["scraped"].append(name)
            if name in calls["broken"]:
                raise RuntimeError("site is down")
            return content[name]
        return scrape

    async def label(articles, config):
        return {a["id"]: {"topics": ["science"], "format": "news", "clear": True} for a in articles}

    async def read(article, config):
        if calls["crash_after"] is not None and len(calls["read"]) >= calls["crash_after"]:
            raise asyncio.CancelledError  # what a shutdown looks like
        await asyncio.sleep(0)
        calls["read"].append(article["id"])
        return {"stage": "done", "summary": "S", "topics": ["science"], "format": "news",
                "headline_verdict": "fair", "headline_note": None, "raw_text": "text"}

    monkeypatch.setattr(pipeline, "SCRAPERS", {n: scraper(n) for n in content})
    monkeypatch.setattr(pipeline, "label_headlines", label)
    monkeypatch.setattr(pipeline, "read_article", read)
    monkeypatch.setattr(api, "read_article", read)
    calls["db"], calls["content"] = database, content
    return calls


def run():
    return asyncio.run(pipeline.run_pipeline(CONFIG))


def stages(db):
    return {r["stage"]: r["n"] for r in db._query("select stage, count(*) n from articles group by stage")}


def test_finished_day_is_not_run_again(world):
    assert run() == "done"
    assert stages(world["db"]) == {"done": 80, "skipped": 46}
    assert run() == "skipped"
    assert len(world["scraped"]) == 4 and len(world["read"]) == 80


def test_interrupted_run_continues_without_gaps_or_duplicates(world):
    world["crash_after"] = 30
    with pytest.raises(asyncio.CancelledError):
        run()
    assert 30 <= stages(world["db"])["done"] < 80
    world["crash_after"] = None
    assert run() == "done"
    assert stages(world["db"]) == {"done": 80, "skipped": 46}
    assert len(world["read"]) == len(set(world["read"])) == 80
    assert len(world["scraped"]) == 4


def test_only_one_run_at_a_time_and_a_dead_one_expires(world):
    assert world["db"].claim_run(TODAY) is not None
    assert run() == "skipped"
    world["db"]._query("update runs set lease_until = now() - interval '1 second'")
    assert run() == "done"


def test_only_the_failed_source_is_retried(world):
    world["broken"] = {"tldr"}
    assert run() == "partial"
    world["broken"], world["scraped"][:] = set(), []
    assert run() == "done"
    assert world["scraped"] == ["tldr"]
    assert all(world["db"].get_article(f"tldr{i}")["stage"] == "done" for i in range(14))


def test_failed_article_is_retried(world, monkeypatch):
    good = pipeline.read_article

    async def flaky(article, config):
        if article["id"] == "tldr3":
            raise ValueError("no usable answer")
        return await good(article, config)
    monkeypatch.setattr(pipeline, "read_article", flaky)
    assert run() == "partial"
    assert world["db"].get_article("tldr3")["summary"] is None
    monkeypatch.setattr(pipeline, "read_article", good)
    assert run() == "done"


def test_text_for_a_headline_only_article_reopens_it(world):
    db, old = world["db"], TODAY - timedelta(days=1)
    db.claim_run(old)
    db.save_collected(old, items("hackernews", 1), {"hackernews": None})
    db._query("update articles set stage = 'headline_only'")
    world["content"]["hackernews"] = items("hackernews", 1, "a blurb")
    assert run() == "done"
    article = db.get_article("hackernews0")
    assert (article["stage"], article["day"]) == ("done", old)


def test_stories_of_a_day_that_never_got_going_move_to_today(world):
    db, old = world["db"], TODAY - timedelta(days=1)
    db.claim_run(old)
    db.save_collected(old, items("papers", 32), {"papers": None})
    assert run() == "done"
    assert db.get_article("papers31")["day"] == TODAY


def test_old_edition_still_opens_after_its_text_is_cleared(world):
    db, old = world["db"], TODAY - timedelta(days=40)
    run()
    db._query("update articles set day = %(old)s where source = 'papers'", {"old": old})
    db.clear_old_text(TODAY - timedelta(days=30))
    client = signed_in("anna@example.com")
    assert old.isoformat() in client.get("/api/bulletins/dates").json()["dates"]
    edition = client.get(f"/api/bulletins/{old}").json()
    assert edition["items"][0]["summary"] == "S"
    assert db.get_article("papers31")["raw_text"] is None
    assert db.get_article("tldr1")["raw_text"] == "text"


def test_page_shows_50_and_lists_the_rest(world):
    run()
    client = signed_in("anna@example.com")
    edition = client.get(f"/api/bulletins/{TODAY}").json()
    assert (len(edition["items"]), len(edition["not_shown"])) == (50, 76)
    assert client.post("/api/refresh").json() == {"started": False}

    skipped = next(a for a in edition["not_shown"] if a["stage"] == "skipped")
    opened = client.post(f"/api/articles/{skipped['id']}/read").json()
    assert (opened["stage"], opened["summary"]) == ("done", "S") and "raw_text" not in opened


def test_votes_and_reading_lists_are_saved_and_private(world):
    run()
    anna, ben = signed_in("anna@example.com"), signed_in("ben@example.com")

    def seen(client):
        edition = client.get(f"/api/bulletins/{TODAY}").json()
        a = next(a for a in edition["items"] + edition["not_shown"] if a["id"] == "tldr1")
        return a["vote"], a["saved"]

    for value in (1, -1):
        assert anna.post("/api/votes", json={"article_id": "tldr1", "value": value}).status_code == 200
        assert seen(anna) == (value, False)
    assert anna.put("/api/saved/tldr1").status_code == 200
    assert (seen(anna), seen(ben)) == ((-1, True), (None, False))
    assert ben.get("/api/saved").json() == {"items": []}

    # Ben undoing the same things must not touch Anna's
    ben.delete("/api/votes/tldr1")
    ben.delete("/api/saved/tldr1")
    assert seen(anna) == (-1, True)

    # The list outlives the day; newest save first
    world["db"]._query("update articles set day = day - 60 where id = 'tldr1'")
    anna.put("/api/saved/tldr2")
    assert [a["id"] for a in anna.get("/api/saved").json()["items"]] == ["tldr2", "tldr1"]

    anna.delete("/api/votes/tldr1")
    anna.delete("/api/saved/tldr1")
    assert world["db"]._query("select * from votes") == []
    assert [a["id"] for a in anna.get("/api/saved").json()["items"]] == ["tldr2"]
    assert anna.post("/api/votes", json={"article_id": "nope", "value": 1}).status_code == 404
    assert anna.put("/api/saved/nope").status_code == 404
    assert anna.post("/api/votes", json={"article_id": "tldr1", "value": 5}).status_code == 422
