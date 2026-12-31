"""Builds today's edition. Run with: python -m src.pipeline
Safe to run again: a finished day is left alone, an interrupted one continues where it stopped."""

import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from src import db
from src.config import load_config
from src.enrich import label_headlines, read_article
from src.recommender import pick_shortlist
from src.scrapers.hackernews import scrape_hackernews
from src.scrapers.medium import scrape_medium
from src.scrapers.papers import scrape_huggingface_papers
from src.scrapers.tldr import scrape_tldr

MAX_MINUTES = 20           # below the 25-minute lease, so two runs never overlap
LATE_SOURCE_SLOTS = 15     # a source that failed at first still gets this many when it returns
RETRY_DAYS = 7

SCRAPERS = {
    "hackernews": lambda cfg: scrape_hackernews(cfg["max_items"]),
    "medium": lambda cfg: scrape_medium(cfg["publications"], cfg["max_items"]),
    "tldr": lambda cfg: scrape_tldr(),
    "papers": lambda cfg: scrape_huggingface_papers(),
}


def edition_day(config: dict) -> date:
    return datetime.now(ZoneInfo(config["timezone"])).date()


def merge_duplicates(items: list[dict]) -> list[dict]:
    """The same link can come from two sources. Keep the most popular copy with the longest text."""
    merged = {}
    for item in items:
        other = merged.get(item["id"], item)
        best = max(other, item, key=lambda i: i["score"])
        merged[item["id"]] = {**best, "raw_text": max(other["raw_text"], item["raw_text"], key=len)}
    return list(merged.values())


async def _collect(day: date, names: list[str], config: dict):
    results = await asyncio.gather(
        *[SCRAPERS[n](config["sources"][n]) for n in names], return_exceptions=True
    )
    items, outcome = [], {}
    for name, result in zip(names, results):
        failed = isinstance(result, Exception)
        outcome[name] = f"{type(result).__name__}: {result}"[:300] if failed else None
        items += [] if failed else result
    print(f"[collect] {db.save_collected(day, merge_duplicates(items), outcome)}")


async def _cut(day: date, config: dict):
    """Stage 1: from headlines to a shortlist."""
    articles = db.articles_in_stage("new", since=day)
    if not articles:
        return
    labels = await label_headlines(articles, config)
    # An unclear headline may not be dropped for its guessed topic: only its popularity counts
    judged = [{**a, "topics": labels[a["id"]]["topics"] if labels[a["id"]]["clear"] else None} for a in articles]

    size, wildcards = config["edition"]["shortlist"], config["edition"]["wildcards"]
    already = db.count_shortlist(day)
    if already:
        size, wildcards = max(size - already, LATE_SOURCE_SLOTS), 0
    chosen, wild = pick_shortlist(judged, size, wildcards)
    db.save_headline_stage([
        {"id": a["id"], "topics": labels[a["id"]]["topics"], "format": labels[a["id"]]["format"],
         "stage": "shortlisted" if a["id"] in chosen else "skipped", "wildcard": a["id"] in wild}
        for a in articles
    ])
    print(f"[headlines] {len(articles)} headlines, {len(chosen)} shortlisted")


async def _read_shortlist(day: date, config: dict):
    """Stage 2. Each article is saved as it finishes; a failed one stays shortlisted for the next run."""
    articles = db.articles_in_stage("shortlisted", since=day - timedelta(days=RETRY_DAYS))
    sem = asyncio.Semaphore(config["llm"]["max_concurrent"])

    async def read(article: dict) -> bool:
        async with sem:
            try:
                db.save_article(article["id"], await read_article(article, config))
                return True
            except Exception as e:
                print(f"[read] Failed, will retry next run: {article['title'][:60]!r}: {type(e).__name__}: {e}")
                return False

    results = await asyncio.gather(*[read(a) for a in articles])
    print(f"[read] {sum(results)} of {len(articles)} articles processed")


async def run_pipeline(config: dict = None) -> str:
    """Returns "done", "partial", or "skipped" when the day is finished or already being worked on."""
    config = config or load_config()
    day = edition_day(config)
    enabled = [n for n in SCRAPERS if config["sources"].get(n, {}).get("enabled")]

    run = db.claim_run(day)
    if run is None:
        print(f"[pipeline] {day} is already finished or running")
        return "skipped"
    try:
        async with asyncio.timeout(MAX_MINUTES * 60):
            missing = [n for n in enabled if run["sources"].get(n, {}).get("status") in (None, "error")]
            if missing:
                await _collect(day, missing, config)
            await _cut(day, config)
            await _read_shortlist(day, config)
            db.clear_old_text(day - timedelta(days=config["edition"]["text_retention_days"]))
    finally:
        status = db.finish_run(day, enabled)
        print(f"[pipeline] {day}: {status}")
    return status


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(run_pipeline()) != "partial" else 1)
