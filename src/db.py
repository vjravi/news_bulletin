"""All database access. Create the tables with: python -m src.db"""

import atexit
import os
from datetime import date
from functools import lru_cache
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

import src.config  # noqa: F401  (loads .env.local)

SCHEMA = Path(__file__).parent.parent / "schema.sql"


@lru_cache
def pool() -> ConnectionPool:
    url = os.environ["DATABASE_URL"]
    new_pool = ConnectionPool(
        url,
        min_size=0,
        max_size=5,
        open=True,
        check=ConnectionPool.check_connection,
        kwargs={
            "row_factory": dict_row,
            "prepare_threshold": None,  # Supabase's transaction pooler has no prepared statements
            "sslmode": conninfo_to_dict(url).get("sslmode", "require"),
            # Notice a dead connection within a minute instead of waiting on it
            "connect_timeout": 15,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
            "tcp_user_timeout": 60_000,
        },
    )
    atexit.register(new_pool.close)
    return new_pool


def _query(sql: str, params: dict = None) -> list[dict]:
    with pool().connection() as conn:
        cur = conn.execute(sql, params)
        return cur.fetchall() if cur.description else []


def create_tables():
    with pool().connection() as conn:
        conn.execute(SCHEMA.read_text())


# ── Runs ──────────────────────────────────────────────────────────────────────

def claim_run(day: date) -> dict | None:
    """Take the lease on a day. None if the day is finished or someone else is working on it."""
    rows = _query(
        """insert into runs (day, lease_until, status)
           values (%(day)s, now() + interval '25 minutes', 'running')
           on conflict (day) do update
             set lease_until = excluded.lease_until, status = 'running'
             where runs.status <> 'done' and runs.lease_until <= now()
           returning sources""",
        {"day": day},
    )
    return rows[0] if rows else None


def finish_run(day: date, enabled_sources: list[str]) -> str:
    """Done if every source answered and nothing is left to process, else partial."""
    return _query(
        """update runs r set
             status = case when
                 (select count(*) from jsonb_each(r.sources) s
                   where s.key = any(%(enabled)s) and s.value->>'status' <> 'error')
                   = cardinality(%(enabled)s::text[])
                 and not exists (select 1 from articles a
                   where a.day = r.day and a.stage in ('new', 'shortlisted'))
               then 'done' else 'partial' end,
             lease_until = now(), finished_at = now()
           where day = %(day)s returning status""",
        {"day": day, "enabled": enabled_sources},
    )[0]["status"]


def get_status(day: date) -> dict:
    return _query(
        """select
             coalesce((select status = 'running' and lease_until > now()
                       from runs where day = %(day)s), false) as running,
             (select status from runs where day = %(day)s) as status,
             (select finished_at from runs where day = %(day)s) as finished_at,
             count(*) filter (where stage in ('done', 'headline_only')) as done,
             count(*) filter (where stage in ('shortlisted', 'done', 'headline_only')) as total
           from articles where day = %(day)s""",
        {"day": day},
    )[0]


# ── Pipeline ──────────────────────────────────────────────────────────────────

def save_collected(day: date, items: list[dict], sources: dict):
    """Store new articles and each source's result together. Known articles keep their row, except:
    - text arriving for a 'headline only' article sends it through stage 2 again
    - an article left at 'new' by an earlier day that never got further moves to today"""
    with pool().connection() as conn:
        rows = conn.execute(
            """insert into articles (id, day, source, title, url, raw_text, popularity, published_at)
               select id, %(day)s, source, title, url, nullif(raw_text, ''), score, "timestamp"
               from jsonb_to_recordset(%(items)s) as t(id text, source text, title text, url text,
                 raw_text text, score int, "timestamp" timestamptz)
               on conflict (id) do update set
                   raw_text = coalesce(excluded.raw_text, articles.raw_text),
                   stage = case articles.stage when 'new' then 'new' else 'shortlisted' end,
                   day = case articles.stage when 'new' then excluded.day else articles.day end
                 where (articles.stage = 'headline_only' and excluded.raw_text is not null)
                    or (articles.stage = 'new' and articles.day < excluded.day)
               returning source, (xmax = 0) as inserted""",
            {"day": day, "items": Jsonb(items)},
        ).fetchall()
        result = {}
        for name, error in sources.items():
            new = sum(1 for r in rows if r["inserted"] and r["source"] == name)
            result[name] = (
                {"status": "error", "error": error} if error
                else {"status": "ok" if new else "nothing_new", "new": new}
            )
        conn.execute(
            "update runs set sources = sources || %(sources)s where day = %(day)s",
            {"sources": Jsonb(result), "day": day},
        )
    return result


def articles_in_stage(stage: str, since: date) -> list[dict]:
    return _query(
        "select * from articles where stage = %(stage)s and day >= %(since)s order by day desc, id",
        {"stage": stage, "since": since},
    )


def count_shortlist(day: date) -> int:
    return get_status(day)["total"]


def save_headline_stage(rows: list[dict]):
    """The whole cut is saved at once, so an interrupted run never leaves half a shortlist."""
    _query(
        """update articles a
           set topics = t.topics, format = t.format, stage = t.stage, wildcard = t.wildcard
           from jsonb_to_recordset(%(rows)s)
             as t(id text, topics text[], format text, stage text, wildcard boolean)
           where a.id = t.id and a.stage = 'new'""",
        {"rows": Jsonb(rows)},
    )


def save_article(article_id: str, result: dict):
    _query(
        """update articles set
             stage = %(stage)s, summary = %(summary)s,
             topics = coalesce(%(topics)s, topics), format = coalesce(%(format)s, format),
             headline_verdict = %(headline_verdict)s, headline_note = %(headline_note)s,
             raw_text = coalesce(%(raw_text)s, raw_text), enriched_at = now()
           where id = %(id)s""",
        {"id": article_id, **result},
    )


def clear_old_text(before: date):
    _query(
        """update articles set raw_text = null
           where day < %(before)s and raw_text is not null and stage <> 'shortlisted'""",
        {"before": before},
    )


# ── Reading ───────────────────────────────────────────────────────────────────

def edition_dates() -> list[str]:
    rows = _query("select distinct day from articles where stage in ('done', 'headline_only') order by day desc")
    return [r["day"].isoformat() for r in rows]


# An article as one user sees it
ARTICLE_FOR_USER = """
    select a.id, a.day, a.source, a.title, a.url, a.stage, a.headline_verdict, a.headline_note,
           a.popularity, a.published_at, a.summary, a.topics, a.format,
           v.value as vote, s.saved_at is not null as saved
    from articles a
    left join votes v on v.article_id = a.id and v.user_id = %(user)s
    left join saved s on s.article_id = a.id and s.user_id = %(user)s"""


def load_edition(day: date, user_id: int) -> tuple[list[dict], dict | None]:
    articles = _query(
        f"{ARTICLE_FOR_USER} where a.day = %(day)s and a.stage in ('skipped', 'done', 'headline_only')",
        {"day": day, "user": user_id},
    )
    run = _query("select finished_at, status, sources from runs where day = %(day)s", {"day": day})
    return articles, run[0] if run else None


def load_saved(user_id: int) -> list[dict]:
    return _query(
        f"{ARTICLE_FOR_USER} where s.saved_at is not null order by s.saved_at desc", {"user": user_id}
    )


def get_article(article_id: str) -> dict | None:
    rows = _query("select * from articles where id = %(id)s", {"id": article_id})
    return rows[0] if rows else None


# ── Users, votes and reading lists ────────────────────────────────────────────

def save_user(google_sub: str, email: str) -> int:
    return _query(
        """insert into users (google_sub, email) values (%(sub)s, %(email)s)
           on conflict (google_sub) do update set email = excluded.email returning id""",
        {"sub": google_sub, "email": email},
    )[0]["id"]


def set_vote(user_id: int, article_id: str, value: int) -> bool:
    """False if there is no such article."""
    return bool(_query(
        """insert into votes (user_id, article_id, value)
           select %(user)s, id, %(value)s from articles where id = %(article)s
           on conflict (user_id, article_id) do update set value = excluded.value, voted_at = now()
           returning article_id""",
        {"user": user_id, "article": article_id, "value": value},
    ))


def clear_vote(user_id: int, article_id: str):
    _query(
        "delete from votes where user_id = %(user)s and article_id = %(article)s",
        {"user": user_id, "article": article_id},
    )


def save_for_later(user_id: int, article_id: str) -> bool:
    """False if there is no such article."""
    _query(
        """insert into saved (user_id, article_id)
           select %(user)s, id from articles where id = %(article)s on conflict do nothing""",
        {"user": user_id, "article": article_id},
    )
    return get_article(article_id) is not None


def remove_saved(user_id: int, article_id: str):
    _query(
        "delete from saved where user_id = %(user)s and article_id = %(article)s",
        {"user": user_id, "article": article_id},
    )


if __name__ == "__main__":
    create_tables()
    print("Tables are ready.")
