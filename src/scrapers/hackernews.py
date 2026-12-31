import asyncio

import httpx
from bs4 import BeautifulSoup
from datetime import datetime, timezone

from src.scrapers.ids import article_id, clean_url


HN_API = "https://hacker-news.firebaseio.com/v0"


async def scrape_hackernews(max_items: int = 20) -> list[dict]:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(f"{HN_API}/topstories.json")
        resp.raise_for_status()
        story_ids = resp.json()[:max_items]

        async def fetch(sid: int) -> dict | None:
            try:
                r = await client.get(f"{HN_API}/item/{sid}.json")
                r.raise_for_status()
                data = r.json()
            except Exception as e:
                print(f"[hackernews] Warning: story {sid} failed: {type(e).__name__}: {e}")
                return None
            if not data or data.get("type") != "story":
                return None
            url = clean_url(data.get("url") or f"https://news.ycombinator.com/item?id={sid}")
            return {
                "id": article_id(url),
                "title": data.get("title", ""),
                "url": url,
                "source": "hackernews",
                "category": "Technology",
                "timestamp": datetime.fromtimestamp(data.get("time", 0), tz=timezone.utc).isoformat(),
                "score": data.get("score", 0),
                # Only Ask/Show HN posts have text; link posts are title-only
                "raw_text": BeautifulSoup(data.get("text", ""), "html.parser").get_text(" ", strip=True),
            }

        stories = await asyncio.gather(*[fetch(sid) for sid in story_ids])
        stories = [s for s in stories if s]
        if not stories:
            raise RuntimeError("no story could be loaded")
        return stories
