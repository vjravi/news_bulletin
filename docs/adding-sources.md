# Adding a source

## Another Medium publication

Add its feed name to `config.yaml`; no code is needed:

```yaml
sources:
  medium:
    publications:
      - "google-cloud"
      - "netflix-techblog"   # medium.com/feed/netflix-techblog
```

Posts from the last 48 hours are used. Member-only posts have no text in the feed, so they appear as "Headline only".

## A new source

A scraper is an `async` function that returns a list of dicts with these keys:

| Key | Type | Meaning |
|---|---|---|
| `id` | `str` | `article_id(url)` from `src/scrapers/ids.py`, so the same link always gets the same ID |
| `title` | `str` | Headline |
| `url` | `str` | Link to the article, cleaned with `clean_url` |
| `source` | `str` | Short key, the same as in `config.yaml` |
| `timestamp` | `str` | Publication time, ISO 8601 with time zone |
| `score` | `int` | Upvotes, or 0 if there are none |
| `raw_text` | `str` | Text the source provides, or `""`. The article page is fetched later |

**Raise an exception when the source fails.** The pipeline records it and retries that source on the next run. An empty list means "nothing new today".

Example, `src/scrapers/example.py`:

```python
import httpx

from src.scrapers.ids import article_id, clean_url


async def scrape_example(max_items: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get("https://example.com/feed.json")
        resp.raise_for_status()

    items = []
    for entry in resp.json()["articles"][:max_items]:
        url = clean_url(entry["url"])
        items.append({
            "id": article_id(url),
            "title": entry["title"],
            "url": url,
            "source": "example",
            "timestamp": entry["published_at"],
            "score": entry.get("votes", 0),
            "raw_text": "",
        })
    return items
```

Then:

1. Add it to `SCRAPERS` in `src/pipeline.py`:
   ```python
   "example": lambda cfg: scrape_example(cfg["max_items"]),
   ```
2. Add it to `config.yaml`:
   ```yaml
   sources:
     example:
       enabled: true
       max_items: 10
   ```
3. If it has no upvotes, add it to `NO_POPULARITY` in `src/recommender.py`.
4. Add a link with `data-source="example"` to the source list in `templates/bulletin.html.j2`.
