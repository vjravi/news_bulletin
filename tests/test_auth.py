import os
import subprocess
import sys

import pytest
from authlib.integrations.starlette_client import OAuthError
from fastapi.routing import APIRoute

from src import api, auth, job
from tests.conftest import client_with_session, signed_in

PUBLIC = {"/", "/health", "/login", "/auth/callback", "/logout"}


def test_every_other_route_needs_a_login():
    routes = [r for r in api.app.routes if isinstance(r, APIRoute) and r.path not in PUBLIC]
    assert len(routes) >= 10
    client = client_with_session()
    for route in routes:
        for method in route.methods:
            assert client.request(method, route.path).status_code == 401, route.path
    assert client.get("/docs").status_code == client.get("/openapi.json").status_code == 404


def test_signed_out_page_contains_no_app():
    page = client_with_session().get("/")
    assert "Sign in with Google" in page.text and "app.js" not in page.text


def test_forged_cookie_is_ignored():
    client = client_with_session()
    client.cookies.set("session", "eyJ1c2VyIjogeyJpZCI6IDEsICJlbWFpbCI6ICJhbm5hQGV4YW1wbGUuY29tIn19.x.y")
    assert client.get("/api/saved").status_code == 401


def test_removing_an_email_works_at_once(database, monkeypatch):
    ben = signed_in("ben@example.com")
    assert ben.get("/api/saved").status_code == 200
    monkeypatch.setenv("ALLOWED_EMAILS", "anna@example.com")
    assert ben.get("/api/saved").status_code == 401
    monkeypatch.setenv("ALLOWED_EMAILS", "")
    assert signed_in("anna@example.com").get("/api/saved").status_code == 401


@pytest.mark.parametrize("origin", ["https://evil.example", "null", ""])
def test_changes_from_other_sites_are_refused(database, origin):
    anna = signed_in("anna@example.com")
    assert anna.put("/api/saved/x", headers={"origin": origin}).status_code == 403
    assert anna.post("/api/refresh", headers={"origin": origin}).status_code == 403
    assert anna.post("/logout", headers={"origin": origin}).status_code == 403


def google_answers(monkeypatch, result):
    async def answer(request):
        if isinstance(result, Exception):
            raise result
        return {"userinfo": result}
    monkeypatch.setattr(auth.oauth.google, "authorize_access_token", answer)


def test_invited_user_gets_in_and_out(database, monkeypatch):
    google_answers(monkeypatch, {"sub": "1", "email": "anna@example.com", "email_verified": True})
    client = client_with_session()
    response = client.get("/auth/callback")
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert client.get("/api/saved").status_code == 200
    client.post("/logout")
    assert client.get("/api/saved").status_code == 401


@pytest.mark.parametrize("answer, reason", [
    ({"sub": "2", "email": "stranger@example.com", "email_verified": True}, "refused"),
    ({"sub": "3", "email": "anna@example.com", "email_verified": False}, "refused"),
    (OAuthError("mismatching_state"), "failed"),
])
def test_everyone_else_stays_out(monkeypatch, answer, reason):
    google_answers(monkeypatch, answer)
    client = client_with_session()
    response = client.get("/auth/callback")
    assert response.headers["location"] == f"/?login={reason}"
    assert client.get("/api/saved").status_code == 401
    assert client.get("/?login=refused").status_code == 403


def test_refresh_starts_the_cloud_run_job(monkeypatch):
    calls = []

    class Reply:
        def raise_for_status(self):
            return self

        def json(self):
            return {"access_token": "t"}

    monkeypatch.setenv("DAILY_JOB", "projects/p/locations/r/jobs/j")
    monkeypatch.setattr(job.httpx, "get", lambda url, **kw: Reply())
    monkeypatch.setattr(job.httpx, "post", lambda url, **kw: calls.append((url, kw["headers"])) or Reply())
    job.start({}, None)
    assert calls == [("https://run.googleapis.com/v2/projects/p/locations/r/jobs/j:run", {"Authorization": "Bearer t"})]


def test_local_mode_needs_no_login(database, monkeypatch):
    monkeypatch.setattr(auth, "LOCAL_MODE", True)
    client = client_with_session()
    assert client.get("/api/saved").status_code == 200
    assert client.put("/api/saved/x", headers={"origin": "https://evil.example"}).status_code == 403


def test_local_mode_refuses_to_start_online():
    env = {**os.environ, "LOCAL_MODE": "1", "K_SERVICE": "oasis-reader"}
    result = subprocess.run([sys.executable, "-c", "import src.auth"], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and "must not be used online" in result.stderr
