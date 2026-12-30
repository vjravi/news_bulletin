import httpx
from datetime import date, timedelta

from src.scrapers.ids import article_id


HEADERS = {"User-Agent": "news-summarizer/1.0"}
API_URL = "https://huggingface.co/api/daily_papers"


def parse_papers(entries: list[dict]) -> list[dict]:
    items = []
    for entry in entries:
        paper = entry["paper"]
        url = f"https://huggingface.co/papers/{paper['id']}"
        items.append({
            "id": article_id(url),
            "title": paper["title"],
            "url": url,
            "source": "papers",
            "category": "Research Papers",
            "timestamp": paper.get("submittedOnDailyAt") or entry["publishedAt"],
            "score": paper.get("upvotes", 0),
            "raw_text": paper.get("summary", ""),
        })
    return items


async def scrape_huggingface_papers() -> list[dict]:
    """Newest day with papers. Weekends and early mornings are empty, so look back a few days."""
    async with httpx.AsyncClient(timeout=20, headers=HEADERS, follow_redirects=True) as client:
        for days_ago in range(5):
            day = (date.today() - timedelta(days=days_ago)).isoformat()
            resp = await client.get(API_URL, params={"date": day, "limit": 100})
            resp.raise_for_status()
            if resp.json():
                return parse_papers(resp.json())
    return []
