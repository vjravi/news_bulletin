# Oasis Reader as a shared web app: design, call flows and changes

Status, 30 December 2026: phases 1 and 2 are built. Phase 3 is built but not deployed; see [`deploy.md`](deploy.md). Phases 4 and 5 are not started.
An architect agent wrote the design and a separate reviewer agent tested it. This is the merged result; [section 9](#9-what-the-review-changed) lists what the review changed.

**Updated after your answers:** Google Cloud Run instead of Vercel, a two-stage headline and article process, Medium as a source, 50 articles per person per day, like and dislike as the only feedback, and European time. These parts came after the review, so the reviewer has not checked them.

## 1. Summary

- **Feasible, without a rewrite.** Keep FastAPI and the vanilla JS page and run them on Google Cloud Run. Replace the JSON files with Supabase Postgres, and put Google login with an email allowlist in front.
- **The recommender needs a redesign.** Today the LLM turns votes into a free-form personality. In the new design the LLM only *labels* articles, while code learns from your likes and dislikes. Learned preference statements can be added later.
- **Two stages.** Headlines only remove the clearly unwanted. The real article text then produces the summary, the final labels and a check on whether the headline was misleading.
- **Cost:** about $1.10 a month for OpenAI (allow $4). Hosting should stay within the free tiers of Cloud Run and Supabase.
- **Deadline:** OpenAI shuts down `gpt-4o-mini` and `gpt-4.1` on **14 January 2027** [11]. Both are in `config.yaml`. The named replacement, `gpt-6-luna`, is the model used here.

## 2. What is wrong today

| Problem | Evidence | Effect |
|---|---|---|
| Votes lose their article | TLDR and paper IDs use Python's `hash()`, which changes per process (`tldr.py:54`, `papers.py:38`). Bulletins are deleted after 30 days | Your one saved vote matches no stored article, so the profile is frozen |
| The profile is invented | One dislike of a job listing became five sentences, including a liking for "personal narratives" | Every article is scored against fiction |
| Scores barely separate | On 27 June, 35 of 62 items scored 65-80. Failed calls silently become 50 | The ranking means little |
| Summaries are invented | Hacker News supplies only a title. The TLDR selector finds text for 1 of 16 articles in the 29 December issue | "OpenRA" became "recent updates enhance gameplay mechanics" |
| Reddit is dead | 0 items in all four bulletins; 403 today; errors swallowed (`reddit.py:29`) | A source is missing without notice |
| Unsafe links | `app.js:158` and `:162` put scraped URLs into `href` unescaped. The reviewer injected a working `onmouseover` | Script injection, which matters more once there are logins |
| Cannot be hosted as is | Local files, in-process scheduler, lock and progress state; no login | On-demand hosting keeps none of these, and anyone could use it |

## 3. Decisions

| Topic | Choice | Reason |
|---|---|---|
| Hosting | Google Cloud Run: one web service, one daily job, same Docker image | See the comparison below |
| Database | Supabase Postgres | Your suggestion; no blocker found |
| Login | Authlib + signed cookie, not Supabase Auth | Supabase Auth works from Python, but nothing else here would use it. Authlib is less code to own |
| Schedule | Cloud Scheduler starts the Cloud Run job daily at 03:05 and 04:05 Europe/Berlin (GitHub Actions until 2 January 2027) | Your request. GitHub only triggers; the scraping runs on Google. See below |
| Model | `gpt-6-luna`, reasoning off, structured output | $0.10 in / $0.50 out per 1M tokens [12]. Fall back to `gpt-6.1-terra` ($1 / $5) only if it fails the test in section 6 |
| Feedback | Like and dislike only | Your call. Reason buttons and self-written rules are left out |
| Embeddings | None in v1 | Supabase has pgvector if labels turn out to be too coarse |
| LangGraph, LiteLLM, APScheduler | Remove | Five steps in a row, one provider, no long-running process |
| Article text | `trafilatura` library | Got usable text from 84 of 109 of your stored links (77%) |
| Medium | Add, from chosen publication feeds only | See section 4 |
| Reddit | Remove | Closed to new API users; see section 10 |

### Why Cloud Run

| Option | Monthly cost | Fit |
|---|---|---|
| **Google Cloud Run** (recommended) | About $0 at this size | Uses your existing Dockerfile. Free HTTPS address, EU regions, and jobs that can run for hours [1][2]. Google's usage policy does not mention scraping [4]. Needs a billing account with a card |
| Render | $0, with limits | Simplest setup, but the free service sleeps after 15 minutes and takes about a minute to wake [5] |
| Small rented server | A few euros | Always on and closest to today's code, but you handle updates, HTTPS and backups |

Cloud Run also sleeps when idle, so expect a first load of some seconds. The free tier covers 240,000 vCPU-seconds of job time a month; two 10-minute runs a day would use about 36,000. Set a budget alert, because Cloud Run bills beyond the free tier instead of stopping.

### Schedule in GitHub Actions

> **Changed on 2 January 2027:** Cloud Scheduler now starts the job at the same times. GitHub started the 03:05 run at 10:38 and 09:59 on the first two days. The rest of this section describes the original plan; the manual start and the deployment still use GitHub.

- `.github/workflows/daily.yml` runs at 03:05 and 04:05 Europe/Berlin. GitHub can delay or drop runs at the start of the hour, so it avoids :00 [3].
- **Target window: 03:00-04:30.** Each run should take minutes, so both normally finish inside it. GitHub does not guarantee start times; a late run still goes ahead, because a late edition beats none. If the window must be strict, use Cloud Scheduler.
- **Clock changes:** no special handling needed. Berlin's clocks change between 02:00 and 03:00, so both times exist exactly once every day.
- It can also be started by hand from the Actions tab.
- **It only starts the Cloud Run job.** Running the scraper inside GitHub is technically possible, but the repo is public, so the logs would be too. GitHub's terms also exclude activity unrelated to building the project and use as part of a serverless application [14].
- **No stored Google key.** GitHub signs in through Workload Identity Federation, limited to this repo's main branch. The OpenAI and database secrets stay in Google.
- **Watch out:** in a public repo, GitHub switches schedules off after 60 days without repo activity [3]. Making the repo private avoids that rule. The page should also show a notice when the newest edition is more than a day old.
- **Fallback:** Cloud Scheduler can start the same job, with no 60-day rule and 3 free jobs per billing account [15].
- A second workflow, `deploy.yml`, runs the tests and deploys when you push to main.

```
Browser --signed cookie--> Cloud Run service (FastAPI) --pooler :6543--> Supabase Postgres (EU)
                                 | Refresh button starts the job              ^
GitHub Actions (daily) ---> Cloud Run job (pipeline) -------------------------+
                                 |--> HN, TLDR, HF Papers, Medium, then article pages
                                 \--> OpenAI gpt-6-luna
```

The daily run is a private job with no public address, so there is no cron URL to protect.

Articles, summaries and labels are shared, so each is paid for once. Votes and reading lists belong to one user. Scores are computed on page load and never stored, so they cannot go stale.

## 4. Call flows

### Login
```
GET /login -> Google -> GET /auth/callback
  -> Authlib checks state, nonce and ID token
  -> email verified AND in ALLOWED_EMAILS?
       no  -> 403
       yes -> upsert user by Google ID, set cookie (HttpOnly, Secure, Lax, 30 days) -> /
```
- The allowlist is checked on **every** request, so removing someone works as soon as the setting is updated.
- It is the only gate. With basic scopes, Google's "test users" list does not restrict sign-in [13].
- Every route needs a session except login, callback and health. Turn off FastAPI's `/docs` and `/openapi.json`.
- Requests that change data must also come from our own `Origin`.

### Daily pipeline
```
Cloud Run job starts
  -> today = date in Europe/Berlin; already done? exit
  -> claim lease (25 min) on today's row; not granted? exit
  -> COLLECT about 150 headlines: 60 HN, newest TLDR issue, newest HF Papers day,
     up to 20 Medium posts from the last 48 hours
       record per source: ok + number of NEW items | nothing new | error
       same canonical URL = same article; drop "(Sponsor)" items
       known "headline only" article, now with a TLDR blurb? process it again

  -> STAGE 1, headlines only (batches of about 30)
       LLM: provisional topics + format + "clear" or "unclear"
       code: score per user; build one shared shortlist of about 80:
         72 picked in turn from each user's ranking + 8 random rejects ("wildcards")
         "unclear" headlines get taste 0, so they compete on popularity alone
       the rest are kept as status "skipped", title still visible

  -> STAGE 2, shortlist only
       papers: use the abstract. Medium: use the feed text. Others: fetch the page and extract its text
       no usable text? use the TLDR blurb; if there is none, mark "headline only"
       LLM reads the text: summary + final topics/format
                           + headline verdict: fair | overstated | misleading
                           + one line: "What it actually says"
       save each article as it finishes

  -> later (phase 5), per user: update and match learned statements
  -> done if every source answered and the shortlist is processed, else partial
```
- **04:05 run:** exits if 03:05 finished, otherwise retries only what is missing.
- **Refresh button:** starts the same job. It finishes missing work and does **not** add stories to a completed edition. The page polls `/api/status`, which reads the database.
- **A failed article** is retried. It never becomes a fake score of 50.
- **TLDR and Papers** use the newest issue not yet collected, because US sources may publish after a European morning.

### From 150 headlines to 50 articles
```
~150 headlines  --stage 1-->  ~80 read in full (shared)  --your ranking-->  up to 50 shown to you
```
Each person gets their own 50 from the same 80, so articles are only paid for once. Everything else stays in one collapsed "Not shown (n)" list, grouped as: less for you, outside your top 50, skipped by headline.

### Medium
- **Use publication feeds**, listed in `config.yaml`. I tested 32 and picked 5 that are active and share text:

| Feed (`medium.com/feed/...`) | Posts with full text | Newest post |
|---|---|---|
| `google-cloud` | 10 of 10 | 1 day old |
| `google-developer-experts` | 10 of 10 | under 1 day |
| `netflix-techblog` | 10 of 10 | 2 days |
| `ai-advances` | 6 of 10 | under 1 day |
| `towards-artificial-intelligence` | 5 of 10 | 1-2 days |

- Many well-known feeds are unusable: Towards Data Science, Hugging Face and PyTorch have not posted there for years.
- **Avoid topic feeds** such as `tag/llm`. They hold only the newest 10 posts, which covered about one hour, so a daily run would see a random sliver. None had full text.
- **Never fetch Medium pages.** 4 of 8 test requests were refused. Member-only posts give just a preview, so they appear as "Headline only".
- **No popularity data** in the feeds, so these posts rank on taste alone.
- **Check the terms first.** Medium's robots.txt blocks named AI crawlers, including OpenAI's, and points to a licence file that refused to load. Feeds are officially offered, but I could not confirm that passing their text to an AI model is allowed.

### Why two stages, and how misleading headlines are handled
- **Stage 1 may only remove, never promote.** A great headline earns a closer look, nothing more. The final ranking uses only stage 2 labels wherever text was available.
- **The verdict is shown.** A misleading article gets a badge and the "What it actually says" line under its title. The original headline stays visible.
- **No text, no summary.** About a quarter of links block access or yield too little text. These cards say "Headline only" instead of inventing a summary.
- **Mistakes are recoverable.** Skipped headlines stay in the "Not shown" list. Tapping one runs stage 2 for it on the spot.
- **Mistakes are measured.** Wildcards show what stage 1 wrongly rejects. If more than about 1 in 5 end up in a user's top half after stage 2, loosen the cut.
- **Votes teach the right lesson,** because they count towards what the article *was*, not what its headline promised.

### Page load
```
GET /api/bulletins/{day}
  -> load articles + this user's votes
  -> score in Python (no LLM call); take this user's top 50, rest go to "Not shown"
  -> items with a band, a reason, a headline badge, and an "exploring" flag
```

### History
```
GET /api/bulletins/dates -> every day that has an edition -> calendar in the sidebar
pick a day -> same page-load flow as above, for that day
```
- **Every edition is kept,** with its articles, summaries, headline checks and links. The 30-day deletion is removed.
- **Articles stay on the day they were first collected,** so nothing repeats when you catch up on several days.
- **Old days use your current taste.** The 50 shown for a past day can therefore change as you vote. All other articles stay reachable in that day's "Not shown" list.
- **Votes on old days count** like any other, dated when you vote.
- Only the full article text is cleared after 30 days. The app fetches it again if you open a skipped article from an older day.

### Reading list
```
tap bookmark -> PUT /api/saved/{article} -> in your reading list
tap again    -> DELETE /api/saved/{article} -> removed
"Reading list" in the sidebar -> GET /api/saved -> saved articles from all days, newest save first
```
- One list per user, private to them. There is no separate "save" and "read later".
- **Saving does not affect recommendations.** Only likes and dislikes do.

### Vote
```
tap like or dislike -> POST /api/votes {article, 1 or -1} -> saved
  -> toast "Got it: fewer like this"; the order changes on next load, not under your finger
tap the same button again -> vote removed
```

### Learned statements (later, phase 5)
Needs no extra input from you: it reads the same likes and dislikes.
```
>= 3 new votes since last update
  -> LLM sees current statements + last 60 votes with labels and summaries
  -> proposes add / revise / retire, citing article IDs
  -> code rejects: fewer than 2 supporting votes, IDs that are not this user's votes,
     a direction the evidence contradicts, more than 12 statements
  -> save; store the evidence as matches; match against the last 60 voted articles
```

## 5. Recommendation design

### Two layers
1. **Labels, from the first vote.** Each article gets 1-2 topics from a fixed list of about 25, and one format: news, research, tutorial, opinion, launch, reference, discussion, job ad, other.
2. **Statements, for nuance.** Short sentences such as "AI hiring as a social issue: yes. Vacancies: no." Labels cannot express this. The app learns these from your votes in phase 5.

### What a vote counts towards
- **Credit is split by how unusual each label is.** If 2% of articles are job ads and 25% are AI engineering, a dislike mostly counts against job ads:
  `raw = base x -ln(share of last 30 days, floor 0.01)`, with base .4 for topic and .3 for format, then normalized to 1.
- **Papers:** topic only. Nearly every paper has the format "research", so otherwise disliking vision papers would bury robotics papers.
- **No vote** means unknown, never dislike.

### Scoring
```
w        = credit x 0.5^(age_days / 90)              old votes fade
affinity = (L - D) / (L + D + 2)                     L, D = summed w for likes, dislikes
strength = max(0, (s - c) / (s + c + 2))             s, c = votes agreeing/disagreeing on matched
                                                     articles (phase 5; 0 until then)
taste    = topic + format + 0.8 x clip(sum(direction x strength), -1, 1)
rank     = taste + 0.5 x (popularity percentile within source - 0.5)
```
TLDR and Medium provide no popularity, so that term is 0 for them. The `+ 2` keeps a single vote small. Equal likes and dislikes give 0 and show as "mixed". Constants are starting guesses.

### List rules
- Show at most 50 articles, by `rank`.
- At most 3 articles per main topic in the top 10.
- Slots 5 and 10 are for **exploring** topics you have hardly rated, and are labelled as such.
- An article folds (moves to "Not shown" as "less for you") when `taste <= -0.35` **and** this rests on at least 2 dislikes. Popularity cannot rescue it, and nothing is deleted.
- Replace "★ 72" with a real reason: "Less: job ads (2 dislikes)". Below 10 votes, say "Still learning".
- **New user:** popularity, topic cap and exploring, until votes arrive.

### Example: your job-listing dislike
Label shares are illustrative; the numbers were computed with the formula above.

| Taste score of a similar article | After 1 dislike | After 2 dislikes |
|---|---|---|
| Another AI-engineering job ad | -0.39 (lower, still visible) | **-0.65, folded** |
| Job ad on another topic | -0.25 | **-0.40, folded** |
| AI-engineering news | -0.14 | -0.24 (lower, still visible) |
| Article on another topic and format | 0 | 0 |

The last-but-one row is the cost of plain votes: disliking a job ad also counts a little against its topic. Liking AI-engineering articles cancels that out. With no further votes, these folds end after about 109 and 31 days.

### How good is it?
Simulated readers, chance = 0.50. The figure is how often the article a reader prefers ranks higher. Labels are assumed perfect, so trust the direction, not the decimals.

| 40 votes | Accuracy |
|---|---|
| Simple tastes, likes and dislikes only (v1) | 0.71 |
| Nuanced tastes, likes and dislikes only (v1) | 0.67 |
| Nuanced tastes, plus one perfectly matched learned statement (phase 5) | **0.74** |

- **Expect v1 to be good at broad tastes, not subtle ones.** In the simulation, votes on labels alone stopped improving after about 20. Learned statements are the planned next step beyond that.
- If those are not enough, optional reasons after a vote are the next thing to try. With a reason on half the votes, simple tastes rose from 0.71 to 0.80.
- The reviewer's test of the original formula found that when tastes reverse, one vote a week needs 8-14 weeks to flip a strong preference.

## 6. Is the cheap model enough?

Test it before relying on it. Label 50 real articles by hand, including lookalikes: a job ad, an article about hiring and an engineering handbook.
- **Pass:** format at least 90% right, topic at least 85%, and no unsupported claims in 30 summaries. For the headline verdict, hand-check 20 articles and read every "misleading" call.
- **Fail:** run the same set on `gpt-6.1-terra`.
- **In use:** store the score at vote time, then check how often liked items outscored disliked ones, compared with popularity alone. This is a warning light, not proof.

| Monthly work (150 headlines and 80 articles read a day, 3 users) | Tokens in / out | Cost |
|---|---|---|
| Stage 1: headlines | 0.25M / 0.11M | $0.08 |
| Stage 2: summaries, labels, headline check | 6.0M / 0.84M | $1.02 |
| Later: matching statements | 1.12M / 0.14M | $0.18 |
| Later: updating statements | 0.18M / 0.024M | $0.03 |
| **Total** (token counts are estimates) | | **about $1.10**, later about $1.31 |

Set a spending limit on the OpenAI project.

## 7. Supabase setup and security

Create the project in an EU region, close to the Cloud Run region.

```sql
create table users (
  id bigint generated always as identity primary key,
  google_sub text unique not null, email text not null,
  profile_updated_at timestamptz);

create table articles (
  id text primary key,                 -- sha256 of canonical URL
  day date not null,                   -- first seen
  source text not null, title text not null, url text not null,
  raw_text text,                       -- extracted text; cleared after 30 days
  stage text not null default 'new',   -- new | skipped | shortlisted | done | headline_only
  wildcard boolean not null default false,
  headline_verdict text, headline_note text,
  popularity int not null default 0, published_at timestamptz,
  summary text, topics text[], format text, enriched_at timestamptz);
create index on articles (day);

create table votes (
  user_id bigint references users, article_id text references articles,
  value smallint not null check (value in (-1, 1)),
  score_at_vote real,                  -- recomputed by the server, for evaluation
  voted_at timestamptz not null default now(),
  primary key (user_id, article_id));

create table saved (
  user_id bigint references users, article_id text references articles,
  saved_at timestamptz not null default now(),
  primary key (user_id, article_id));

-- phase 5 only: statements and matches
create table statements (
  id bigint generated always as identity primary key,
  user_id bigint not null references users,
  text text not null, direction smallint not null check (direction in (-1, 1)),
  active boolean not null default true,
  created_at timestamptz not null default now());

create table matches (                 -- includes each statement's evidence articles
  statement_id bigint references statements on delete cascade,
  article_id text references articles,
  primary key (statement_id, article_id));

create table runs (
  day date primary key, lease_until timestamptz not null,
  status text not null, sources jsonb not null default '{}', finished_at timestamptz);
-- on every table: enable row level security, add no policies,
-- and revoke all from anon, authenticated
```

- **Keys:** the browser never talks to Supabase. The server uses only `DATABASE_URL`, and the settings above close Supabase's public API to these tables.
- **Separating users:** the server's database role bypasses row level security. Isolation therefore depends on every query filtering by the logged-in user, enforced in `db.py` and covered by a two-user test.
- **Connection:** transaction pooler on port 6543, with prepared statements off [8].
- **Free plan:** 500 MB, no backups, and projects pause after a week without activity [9][10]. The daily run should prevent pausing, but Supabase does not guarantee it. Export the database now and then, since both votes and history would be lost with it.
- **History:** keep articles forever, but clear their full text after 30 days. That is roughly 50-100 MB a year. Start empty: old IDs are unstable and many old summaries are invented.

**Security**
- **Fetching article pages is the new risk,** because links come from strangers. Allow only http(s), refuse private and cloud-metadata addresses, repeat that check on every redirect, and connect to the address that was checked. Cap each fetch at 10 seconds and 2 MB.
- Respect sites that refuse access. No paywall or bot-block workarounds.
- Page text goes to the model marked as data. The model has no tools, and code validates its output.
- OpenAI receives article text and, from phase 5, votes and statements, never names or emails.
- Keep the OpenAI, Google and database secrets in Secret Manager, not in the image.

## 8. Changes and order of work

| File | Change |
|---|---|
| `src/scrapers/tldr.py` | Read `div.newsletter-html`, drop "(Sponsor)" items, strip tracking parameters, stable IDs |
| `src/scrapers/papers.py` | Use `huggingface.co/api/daily_papers` for abstracts, upvotes and real IDs |
| `src/scrapers/hackernews.py` | Fetch 60 in parallel; include post text where there is any |
| `src/scrapers/medium.py` (new) | Read the chosen publication feeds, including their text |
| `src/fetch_article.py` (new) | Safe page fetch and text extraction |
| `src/llm.py` | OpenAI SDK, structured output, 2 retries |
| `src/enrich.py` (new) | Stage 1 headline labels; stage 2 summary, labels and verdict. Replaces `src/summarizer.py` |
| `src/recommender.py` | Rewrite as plain scoring functions; statement calls come in phase 5 |
| `src/pipeline.py` | Rewrite with lease, two stages and resume; run as `python -m src.pipeline` |
| `src/api.py` | Auth, database, vote, reading list, profile and refresh routes; drop models, progress and startup code |
| `src/auth.py`, `src/db.py`, `schema.sql`, `tests/` | New |
| `.github/workflows/daily.yml`, `deploy.yml` (new) | Daily trigger; test and deploy |
| `Dockerfile` | Keep; listen on Cloud Run's `$PORT`, run as a non-root user |
| `src/config.py`, `config.yaml` | Topic list, one model, `Europe/Berlin`; drop Ollama, storage and scheduler settings |
| `static/app.js` | Escape links, headline badge, bookmark button and reading list, 50-article view, "Not shown" list, server's date, new refresh |
| `templates/bulletin.html.j2` | Profile panel and logout; remove model picker and Reddit |
| `requirements.txt` | Add authlib, itsdangerous, openai, psycopg, trafilatura. Remove langchain-community, langgraph, litellm, apscheduler |
| Delete | `src/graph.py`, `scheduler.py`, `storage.py`, `preferences.py`, `renderer.py`, `summarizer.py`, `scrapers/reddit.py`, `docker-compose.yml` |

| Phase | Done when |
|---|---|
| 1. Fix inputs, model and unsafe links | Two runs give identical IDs; 90% of TLDR items have a blurb; no sponsors; Medium posts arrive from every chosen feed |
| 2. Supabase and two-stage pipeline | Killing a run and restarting it leaves no gaps or duplicates; a finished day is not run again; private addresses are refused; no summary exists without source text; an edition older than 30 days still opens from the calendar |
| 3. Login and deploy to Cloud Run | Both scheduled runs fire at the right local time; logged out gets 401; an uninvited account gets 403; user B cannot see A's votes or reading list; a saved article stays listed after its day has passed |
| 4. Scoring from likes and dislikes, read-only profile panel | Model test passes; the example table above is reproduced by tests |
| 5. Learned statements | One vote never creates one; each lists at least 2 real votes and starts with strength above 0 |

Before votes exist, stage 1 ranks by popularity, so phase 2 works on its own. Use phase 4 for a couple of weeks before starting phase 5.

## 9. What the review changed

The verdict was "approve with changes".

| Finding | Resolution |
|---|---|
| Learned statements would always have had zero strength | Evidence is stored as matches, and new statements are matched to past votes |
| All nuance was left to the last phase | Your choice: v1 uses likes and dislikes only, and learned statements remain the later improvement |
| Five dislikes of one kind of paper hid unrelated papers | Unexplained paper votes count for topic only; source and depth no longer score |
| The "two dislikes" fold stopped working after one day | Threshold is now -0.35, ignores popularity and needs 2 dislikes |
| The second daily run repeated a finished first run | Exit when done |
| A title-only copy blocked a later copy with text | Fill in and relabel |
| Changing a vote kept the old reason | No longer applies: reasons were removed |

**Trade-off:** with likes and dislikes only, the simplified formula was slightly less accurate in simulation than the original (0.71 vs 0.72 at 40 votes). I chose it because it is simpler and stops the paper problem.

**Not tested:** real `gpt-6-luna` quality for labels or headline verdicts, how many good articles stage 1 rejects, pipeline duration, and any real Cloud Run, Supabase or Google login deployment. The 77% extraction rate was measured from your computer; some sites may block cloud servers more often.

## 10. Decisions

| Question | Outcome |
|---|---|
| Hosting | Your call: not Vercel. Recommended: Cloud Run |
| Commercial use | No, personal only |
| Title-only Hacker News cards | No: two-stage process |
| Time zone | European. `Europe/Berlin` is assumed; it is one line in `config.yaml` |
| Articles shown | At most 50 per person per day; about 80 are read to choose them |
| Medium | Added, through 5 publication feeds picked by testing |
| Feedback | Like and dislike only; improvements later |
| Reddit | You wanted the API, but it is no longer open to new users |

**Reddit.** Multiple independent reports agree on the dates; Reddit's own policy page could not be opened from here [6][7]:
- 31 October 2026: no new requests for public API access.
- 13 November 2026: RSS feeds ended. The feeds returned 404 when tested.
- 12 January 2027: unregistered apps start losing access.
- March 2027: remaining public access ends.

If you already have an approved Reddit app, it could work until March. Otherwise, leave Reddit out. Reddit's replacement platform, Devvit, runs apps on Reddit itself and does not support Python. Hacker News is not a full substitute: a search found only about 11 local-LLM and open-weight stories with more than 10 points in the past week.

**Still open**
1. Are you fine with a Google Cloud billing account, which needs a card even if the bill is $0? If not, use Render and accept the slow first load.
2. Do you already have an approved Reddit API app?

## Sources

1. https://cloud.google.com/run/pricing
2. https://cloud.google.com/run/docs/configuring/task-timeout
3. https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
4. https://cloud.google.com/terms/aup
5. https://render.com/docs/free
6. https://hyperresearch.ai/guides/reddit-api
7. https://ppc.land/reddit-to-halt-public-data-api-access-in-march-2027-as-14-000-apps-register/
8. https://supabase.com/docs/guides/database/connecting-to-postgres
9. https://supabase.com/pricing
10. https://supabase.com/docs/guides/platform/free-project-pausing
11. https://developers.openai.com/api/docs/deprecations
12. https://developers.openai.com/api/docs/pricing
13. https://support.google.com/cloud/answer/15549945
14. https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features
15. https://cloud.google.com/scheduler/pricing
