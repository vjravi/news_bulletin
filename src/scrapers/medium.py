import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx
from bs4 import BeautifulSoup

from src.scrapers.ids import article_id


HEADERS = {"User-Agent": "news-summarizer/1.0"}
CONTENT_TAG = "{http://purl.org/rss/1.0/modules/content/}encoded"
MAX_AGE = timedelta(hours=48)
MAX_TEXT = 8000


def parse_feed(xml: bytes, now: datetime) -> list[dict]:
    """Posts from the last 48 hours. Text comes from the feed only; Medium pages are never fetched."""
    items = []
    for post in ET.fromstring(xml).iter("item"):
        published = parsedate_to_datetime(post.findtext("pubDate"))
        if now - published > MAX_AGE:
            continue
        url = post.findtext("link").split("?")[0]
        # Member-only posts carry no full text, just a teaser in <description>.
        html = post.findtext(CONTENT_TAG) or ""
        items.append({
            "id": article_id(url),
            "title": post.findtext("title").strip(),
            "url": url,
            "source": "medium",
            "category": "Medium",
            "timestamp": published.isoformat(),
            "score": 0,
            "raw_text": BeautifulSoup(html, "html.parser").get_text(" ", strip=True)[:MAX_TEXT],
        })
    return items


async def scrape_medium(publications: list[str], max_items: int = 20) -> list[dict]:
    now = datetime.now(tz=timezone.utc)
    async with httpx.AsyncClient(timeout=20, headers=HEADERS, follow_redirects=True) as client:

        async def fetch(name: str) -> list[dict] | None:
            try:
                resp = await client.get(f"https://medium.com/feed/{name}")
                resp.raise_for_status()
                return parse_feed(resp.content, now)
            except Exception as e:
                print(f"[medium] Warning: feed '{name}' failed: {type(e).__name__}: {e}")
                return None

        feeds = await asyncio.gather(*[fetch(name) for name in publications])

    if all(feed is None for feed in feeds):
        raise RuntimeError("every feed failed")
    items = [item for feed in feeds for item in feed or []]
    items.sort(key=lambda it: it["timestamp"], reverse=True)
    return items[:max_items]
