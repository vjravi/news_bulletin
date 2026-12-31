# News Summarizer — Oasis Reader

Collects AI and tech news from Hacker News, Medium publications, TLDR AI and Hugging Face Papers, reads the promising articles, and serves a daily edition with short summaries.

**Pipeline:** collect about 130-150 headlines → drop the weakest by headline → read about 80 articles in full → summarize, label and check each headline → show up to 50

**Stack:** FastAPI, plain JavaScript, Supabase Postgres, OpenAI `gpt-6-luna`

The design and the planned next phases are in [`docs/redesign.md`](docs/redesign.md).

Only invited Google accounts can sign in. Each person has their own votes and reading list. To put it online, see [`docs/deploy.md`](docs/deploy.md).

---

## Setup

Needs Python 3.11 or newer, a Supabase project and an OpenAI API key.

1. Install the dependencies:

   ```bash
   pip install -r requirements.txt
   ```

2. Create `.env.local` in the project folder. Git and Docker ignore it.

   ```
   DATABASE_URL=postgresql://postgres.<project>:<password>@<region>.pooler.supabase.com:6543/postgres
   OPENAI_API_KEY=sk-...
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   SESSION_SECRET=<output of: openssl rand -hex 32>
   ALLOWED_EMAILS=first@example.com,second@example.com
   ```

   Use Supabase's **transaction pooler** string. For the Google values, create a web client as described in step 2 of [`docs/deploy.md`](docs/deploy.md). Variables already set in your shell win over this file.

3. Create the tables. This is safe to repeat.

   ```bash
   python -m src.db
   ```

4. Start the server and open `http://localhost:8000`:

   ```bash
   uvicorn src.api:app --reload --port 8000
   ```

## Building an edition

Click **Refresh**, or run:

```bash
python -m src.pipeline
```

- Once deployed, GitHub starts this daily at 03:05 and 04:05 (Berlin time).
- A finished day is left alone. A run that was interrupted, or in which a source failed, continues where it stopped.
- Only one run can work on a day. If one is killed, the next can start once its 25-minute claim has expired.
- The command exits with code 1 if the edition is still incomplete.

## How articles are chosen

1. **Headlines only.** The model labels each headline. Off-topic and less popular ones are skipped, except for a few random picks that show what this step gets wrong.
2. **The article itself.** The rest are fetched and read. The model writes the summary, sets the final labels and marks headlines that are overstated or misleading.

Articles whose text cannot be read appear as "Headline only", without a summary. Everything left out stays in the "Not shown" list, and clicking a skipped headline reads it on the spot.

Likes and dislikes are saved, but **do not change the order yet** (phase 4). For now, popularity within each source decides.

## Configuration

`config.yaml` holds the model, time zone, edition sizes, sources and the list of topics. To add a source, see [`docs/adding-sources.md`](docs/adding-sources.md).

## Docker

```bash
docker build -t oasis-reader .
docker run --rm -p 127.0.0.1:8000:8010 --env-file .env.local oasis-reader
```

## Tests

Database tests need a throwaway Postgres, because **they wipe it**. Without `TEST_DATABASE_URL` they are skipped.

```bash
pip install pytest
docker run --rm -d --name oasis-test-db -p 127.0.0.1:54329:5432 -e POSTGRES_PASSWORD=test postgres:17
TEST_DATABASE_URL="postgresql://postgres:test@127.0.0.1:54329/postgres?sslmode=disable" python -m pytest tests
```

## Project structure

```
schema.sql            # database tables
config.yaml
src/
  api.py              # FastAPI routes
  auth.py             # Google login and the list of invited accounts
  job.py              # starts the pipeline, here or as a Cloud Run job
  pipeline.py         # builds the daily edition
  enrich.py           # the two model stages
  fetch_article.py    # safe page fetching and text extraction
  recommender.py      # ranking, no model calls
  llm.py              # OpenAI call
  db.py               # all database access
  config.py
  scrapers/           # one file per source; ids.py makes stable article IDs
static/app.js         # page logic
templates/            # page shell
tests/
docs/
```
