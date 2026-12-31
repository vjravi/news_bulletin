from html import unescape

import httpx
from bs4 import BeautifulSoup
from datetime import date, datetime, timezone

from src.scrapers.ids import article_id, clean_url


TLDR_ARCHIVE = "https://tldr.tech/ai/archives"
HEADERS = {"User-Agent": "news-summarizer/1.0"}


def parse_newsletter(html: str, newsletter_url: str) -> list[dict]:
    items = []
    # Each story is an <article>: a linked headline, then the blurb in div.newsletter-html
    for article in BeautifulSoup(html, "html.parser").find_all("article"):
        h3 = article.find(["h3", "h2"])
        if not h3:
            continue
        title = h3.get_text(strip=True)
        if "(Sponsor)" in title:
            continue
        link_tag = article.find("a", href=True)
        # Links arrive double-escaped (&amp;amp;), so unescape once more after parsing
        url = clean_url(unescape(link_tag["href"])) if link_tag else newsletter_url
        blurb_tag = article.find("div", class_="newsletter-html")

        items.append({
            # Without its own link the story shares the newsletter URL, so add the title
            "id": article_id(url) if link_tag else article_id(f"{url}/{title}"),
            "title": title,
            "url": url,
            "source": "tldr",
            "category": "AI Newsletter",
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            "score": 0,
            "raw_text": blurb_tag.get_text(" ", strip=True) if blurb_tag else "",
        })
    return items


async def scrape_tldr() -> list[dict]:
    async with httpx.AsyncClient(timeout=20, headers=HEADERS, follow_redirects=True) as client:
        # Get archives page to find the latest newsletter URL
        resp = await client.get(TLDR_ARCHIVE)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # Find the most recent newsletter link
        today = date.today().isoformat()
        newsletter_url = None
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/ai/" in href and today in href:
                newsletter_url = href if href.startswith("http") else f"https://tldr.tech{href}"
                break

        # Fall back to first archive link if today's not found
        if not newsletter_url:
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/ai/2" in href:
                    newsletter_url = href if href.startswith("http") else f"https://tldr.tech{href}"
                    break

        if not newsletter_url:
            raise RuntimeError("no newsletter found in the archive")

        resp2 = await client.get(newsletter_url)
        resp2.raise_for_status()
        items = parse_newsletter(resp2.text, newsletter_url)
        if not items:
            raise RuntimeError(f"no stories found in {newsletter_url}")
        return items
