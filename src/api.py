import asyncio
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.requests import Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from src import db
from src.config import load_config
from src.enrich import read_article
from src.pipeline import edition_day, run_pipeline
from src.recommender import rank

BASE_DIR = Path(__file__).parent.parent

config = load_config()
app = FastAPI(title="Oasis Reader")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# Plain `def` routes run in a thread, so database calls do not block other requests.


# ── HTML shell ────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index(request: Request, date: str = None):
    return templates.TemplateResponse(
        "bulletin.html.j2",
        {"request": request, "initial_date": date or ""},
    )


# ── JSON API ──────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/bulletins/dates")
def get_dates():
    return {"dates": db.edition_dates(), "today": edition_day(config).isoformat()}


@app.get("/api/bulletins/{day}")
def get_bulletin(day: date):
    articles, run = db.load_edition(day, db.local_user_id())
    if not articles:
        raise HTTPException(status_code=404, detail=f"No bulletin for {day}")

    read = rank([a for a in articles if a["stage"] != "skipped"])
    skipped = rank([a for a in articles if a["stage"] == "skipped"])
    shown = config["edition"]["shown"]
    return {
        "date": day,
        "generated_at": run and run["finished_at"],
        "items": read[:shown],
        "not_shown": read[shown:] + skipped,
    }


@app.post("/api/articles/{article_id}/read")
def read_skipped_article(article_id: str):
    """Stage 2 on demand, for a headline that stage 1 skipped."""
    article = db.get_article(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="No such article")
    if article["stage"] == "skipped":
        db.save_article(article_id, asyncio.run(read_article(article, config)))
        article = db.get_article(article_id)
    return {k: v for k, v in article.items() if k != "raw_text"}


class VoteRequest(BaseModel):
    article_id: str
    value: Literal[1, -1]


@app.post("/api/votes")
def post_vote(body: VoteRequest):
    if not db.set_vote(db.local_user_id(), body.article_id, body.value):
        raise HTTPException(status_code=404, detail="No such article")
    return {"ok": True}


@app.delete("/api/votes/{article_id}")
def delete_vote(article_id: str):
    db.clear_vote(db.local_user_id(), article_id)
    return {"ok": True}


@app.get("/api/status")
def status():
    return db.get_status(edition_day(config))


@app.post("/api/refresh", status_code=202)
def refresh(background_tasks: BackgroundTasks):
    """Builds or completes today's edition. A finished edition is left alone."""
    current = db.get_status(edition_day(config))
    if current["running"]:
        raise HTTPException(status_code=409, detail="Already running")
    if current["status"] == "done":
        return {"started": False}
    background_tasks.add_task(lambda: asyncio.run(run_pipeline(config)))
    return {"started": True}
