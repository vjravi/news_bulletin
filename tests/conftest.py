"""Database tests need a throwaway Postgres in TEST_DATABASE_URL. They wipe it, so they never use
DATABASE_URL."""

import base64
import json
import os

import itsdangerous
import psycopg
import pytest
from fastapi.testclient import TestClient

# Set before the app is imported, so real settings from .env.local are never used
os.environ.update(SESSION_SECRET="test", GOOGLE_CLIENT_ID="test-client", GOOGLE_CLIENT_SECRET="test",
                  ALLOWED_EMAILS="Anna@example.com, ben@example.com", DAILY_JOB="", LOCAL_MODE="")

from src import api, db  # noqa: E402


def client_with_session(session: dict = None) -> TestClient:
    client = TestClient(api.app, headers={"origin": "http://testserver"}, follow_redirects=False)
    if session is not None:
        data = base64.b64encode(json.dumps(session).encode())
        client.cookies.set("session", itsdangerous.TimestampSigner("test").sign(data).decode())
    return client


def signed_in(email: str) -> TestClient:
    """A browser signed in as this user."""
    return client_with_session({"user": {"id": db.save_user(f"sub-{email}", email), "email": email}})


@pytest.fixture
def database(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("drop schema public cascade; create schema public")
        for role in ("anon", "authenticated"):  # Supabase has these built in
            if not conn.execute("select 1 from pg_roles where rolname = %s", [role]).fetchone():
                conn.execute(f"create role {role}")
    monkeypatch.setenv("DATABASE_URL", url)
    db.pool.cache_clear()
    db.create_tables()
    yield db
    db.pool().close()
    db.pool.cache_clear()
