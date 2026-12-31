"""Database tests need a throwaway Postgres in TEST_DATABASE_URL. They wipe it, so they never use
DATABASE_URL."""

import os

import psycopg
import pytest

from src import db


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
    db.local_user_id.cache_clear()
    db.create_tables()
    yield db
    db.pool().close()
    db.pool.cache_clear()
    db.local_user_id.cache_clear()
