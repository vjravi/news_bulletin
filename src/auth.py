"""Google login. Only accounts in ALLOWED_EMAILS get in, and that is checked on every request."""

import os
from urllib.parse import urlsplit

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, HTTPException
from fastapi.requests import Request
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from src import db

SESSION_DAYS = 30

# For your own computer only: everyone who reaches the server is the same user, without a login
LOCAL_MODE = os.environ.get("LOCAL_MODE") == "1"
if LOCAL_MODE and "K_SERVICE" in os.environ:  # set by Cloud Run
    raise RuntimeError("LOCAL_MODE turns the login off and must not be used online")

oauth = OAuth()
oauth.register(
    "google",
    client_id=os.environ.get("GOOGLE_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email"},
)
router = APIRouter()


def add_sessions(app):
    """The session is a signed, HttpOnly cookie. Cloud Run sets K_SERVICE and always has HTTPS."""
    app.add_middleware(
        SessionMiddleware,
        secret_key=os.environ["SESSION_SECRET"],
        max_age=SESSION_DAYS * 24 * 3600,
        same_site="lax",
        https_only="K_SERVICE" in os.environ,
    )


def is_allowed(email: str) -> bool:
    allowed = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",")} - {""}
    return email.lower() in allowed


def signed_in_user(request: Request) -> int | None:
    if LOCAL_MODE:
        return db.save_user("local", "local")
    user = request.session.get("user")
    return user["id"] if user and is_allowed(user["email"]) else None


def current_user(request: Request) -> int:
    user_id = signed_in_user(request)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user_id


def same_origin(request: Request):
    """Requests that change something must come from our own pages."""
    if request.method not in ("GET", "HEAD"):
        if urlsplit(request.headers.get("origin", "")).netloc != request.headers["host"]:
            raise HTTPException(status_code=403, detail="Request from another site")


@router.get("/login")
async def login(request: Request):
    return await oauth.google.authorize_redirect(
        request, str(request.url_for("callback")), prompt="select_account"
    )


@router.get("/auth/callback")
async def callback(request: Request):
    try:
        # Checks state, nonce and the ID token's signature
        token = await oauth.google.authorize_access_token(request)
    except OAuthError:
        return RedirectResponse("/?login=failed", status_code=303)
    google = token["userinfo"]
    request.session.clear()
    if not google.get("email_verified") or not is_allowed(google["email"]):
        return RedirectResponse("/?login=refused", status_code=303)
    user_id = db.save_user(google["sub"], google["email"])
    request.session["user"] = {"id": user_id, "email": google["email"]}
    return RedirectResponse("/", status_code=303)


@router.post("/logout", dependencies=[Depends(same_origin)])
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
