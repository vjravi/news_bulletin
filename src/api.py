import asyncio
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.requests import Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from src import auth, db, job
from src.auth import current_user
from src.config import load_config
from src.enrich import read_article
from src.pipeline import edition_day
from src.recommender import rank

BASE_DIR = Path(__file__).parent.parent

config = load_config()
app = FastAPI(title="Oasis Reader", docs_url=None, redoc_url=None, openapi_url=None)
auth.add_sessions(app)
app.include_router(auth.router)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# Everything on this router needs a signed-in, invited user.
api = APIRouter(prefix="/api", dependencies=[Depends(current_user), Depends(auth.same_origin)])

# Plain `def` routes run in a thread, so database calls do not block other requests.


# ── HTML shell ────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index(request: Request, date: str = None, login: str = None):
    if auth.signed_in_user(request) is None:
        status = 403 if login == "refused" else 200
        return templates.TemplateResponse("login.html.j2", {"request": request, "login": login}, status_code=status)
    return templates.TemplateResponse(
        "bulletin.html.j2",
        {"request": request, "initial_date": date or ""},
    )


# ── JSON API ──────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"ok": True}


@api.get("/bulletins/dates")
def get_dates():
    return {"dates": db.edition_dates(), "today": edition_day(config).isoformat()}


@api.get("/bulletins/{day}")
def get_bulletin(day: date, user_id: int = Depends(current_user)):
    articles, run = db.load_edition(day, user_id)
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


@api.post("/articles/{article_id}/read")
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


@api.post("/votes")
def post_vote(body: VoteRequest, user_id: int = Depends(current_user)):
    if not db.set_vote(user_id, body.article_id, body.value):
        raise HTTPException(status_code=404, detail="No such article")
    return {"ok": True}


@api.delete("/votes/{article_id}")
def delete_vote(article_id: str, user_id: int = Depends(current_user)):
    db.clear_vote(user_id, article_id)
    return {"ok": True}


@api.get("/saved")
def get_saved(user_id: int = Depends(current_user)):
    return {"items": db.load_saved(user_id)}


@api.put("/saved/{article_id}")
def put_saved(article_id: str, user_id: int = Depends(current_user)):
    if not db.save_for_later(user_id, article_id):
        raise HTTPException(status_code=404, detail="No such article")
    return {"ok": True}


@api.delete("/saved/{article_id}")
def delete_saved(article_id: str, user_id: int = Depends(current_user)):
    db.remove_saved(user_id, article_id)
    return {"ok": True}


@api.get("/status")
def status():
    return db.get_status(edition_day(config))


@api.post("/refresh", status_code=202)
def refresh(background_tasks: BackgroundTasks):
    """Builds or completes today's edition. A finished edition is left alone."""
    current = db.get_status(edition_day(config))
    if current["running"]:
        raise HTTPException(status_code=409, detail="Already running")
    if current["status"] == "done":
        return {"started": False}
    job.start(config, background_tasks)
    return {"started": True}


app.include_router(api)
