-- Apply with: python -m src.db   (safe to run again)

create table if not exists users (
  id bigint generated always as identity primary key,
  google_sub text unique not null,
  email text not null);

create table if not exists articles (
  id text primary key,                 -- hash of the cleaned URL, see src/scrapers/ids.py
  day date not null,                   -- edition in which it was first seen
  source text not null,
  title text not null,
  url text not null,
  raw_text text,                       -- source text; cleared after text_retention_days
  stage text not null default 'new'
    check (stage in ('new', 'skipped', 'shortlisted', 'done', 'headline_only')),
  wildcard boolean not null default false,
  headline_verdict text,
  headline_note text,
  popularity int not null default 0,
  published_at timestamptz,
  summary text,
  topics text[],
  format text,
  enriched_at timestamptz);
create index if not exists articles_day on articles (day);

create table if not exists votes (
  user_id bigint not null references users,
  article_id text not null references articles,
  value smallint not null check (value in (-1, 1)),
  score_at_vote real,                  -- filled from phase 4 on, for evaluation
  voted_at timestamptz not null default now(),
  primary key (user_id, article_id));

create table if not exists saved (
  user_id bigint not null references users,
  article_id text not null references articles,
  saved_at timestamptz not null default now(),
  primary key (user_id, article_id));

create table if not exists runs (
  day date primary key,
  lease_until timestamptz not null,
  status text not null check (status in ('running', 'partial', 'done')),
  sources jsonb not null default '{}',
  finished_at timestamptz);

-- Only the server talks to the database. Close Supabase's public API to these tables.
alter table users enable row level security;
alter table articles enable row level security;
alter table votes enable row level security;
alter table saved enable row level security;
alter table runs enable row level security;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then  -- only Supabase has these roles
    revoke all on users, articles, votes, saved, runs from anon, authenticated;
  end if;
end $$;
