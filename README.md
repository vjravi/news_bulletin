# Oasis Reader

A daily edition of AI and tech news for a small group of invited people. It collects headlines from Hacker News, Medium publications, TLDR AI and Hugging Face Papers, reads the promising articles, and shows up to 50 with short summaries and links to the originals.

- [How it works](#how-it-works)
- [Run it on your computer](#run-it-on-your-computer)
- [Put it online](docs/deploy.md)
- [Design and next phases](docs/redesign.md)

## How it works

```mermaid
flowchart TB
    reader(["Reader's browser"])
    login["Google login"]

    subgraph run["Google Cloud Run"]
        web["<b>Website</b><br/>pages, votes, reading lists"]
        job["<b>Daily job</b><br/>builds the edition"]
    end

    scheduler["Cloud Scheduler<br/>03:05 and 04:05, Berlin"]
    db[("<b>Supabase Postgres</b><br/>articles, votes, reading lists")]
    sources["News sources<br/>and article pages"]
    openai["OpenAI<br/>gpt-6-luna"]
    github["GitHub Actions<br/>tests and deploys main"]

    reader --> web
    web --> login
    web -- "Refresh button" --> job
    scheduler -- "starts" --> job
    web <--> db
    job -- "saves each article" --> db
    job -- "1. collects headlines<br/>3. reads about 80 articles" --> sources
    job -- "2. sorts headlines<br/>4. summarizes and checks" --> openai
    github -. "new version" .-> run
```

| Component | What it does | Code |
|---|---|---|
| **Website** | Shows editions and saves votes and reading lists. Ranks the articles on each page load, without the AI model | `src/api.py`, `src/recommender.py`, `static/`, `templates/` |
| **Google login** | Lets in only invited accounts, checked on every request | `src/auth.py` |
| **Daily job** | Collects, selects, reads and summarizes. Runs for about a minute, then stops | `src/pipeline.py`, `src/enrich.py`, `src/scrapers/`, `src/fetch_article.py` |
| **Cloud Scheduler** | Starts the job at 03:05. The 04:05 run only finishes what the first one could not | [`docs/deploy.md`](docs/deploy.md) |
| **Supabase Postgres** | Keeps every edition. Only the server can reach it, never the browser | `src/db.py`, `schema.sql` |
| **OpenAI** | Labels headlines, writes summaries and flags exaggerated headlines. About $0.02 per edition | `src/llm.py` |
| **GitHub Actions** | Tests every pull request and deploys `main` | `.github/workflows/` |

The website and the job are the same Docker image, started with different commands. Their keys come from Google Secret Manager.

### How articles are chosen

1. **Headlines only.** The model labels each headline. Off-topic and less popular ones are skipped, except for a few random picks that show what this step gets wrong.
2. **The article itself.** The rest are fetched and read. The model writes the summary, sets the final labels and marks headlines that are overstated or misleading.

Articles whose text cannot be read appear as "Headline only", without a summary. Everything left out stays in the "Not shown" list, and clicking a skipped headline reads it on the spot.

Likes and dislikes are saved, but **do not change the order yet** (phase 4). For now, popularity within each source decides.

## Run it on your computer

You need [Docker](https://docs.docker.com/get-docker/) and an [OpenAI API key](https://platform.openai.com/api-keys). Supabase and a Google login are not needed: the local version has its own database and a single user.

```bash
git clone https://github.com/vjravi/news_bulletin.git
cd news_bulletin
echo "OPENAI_API_KEY=sk-..." > .env
docker compose up --build
```

Open **http://localhost:8000** and click **Refresh** to build the first edition. That takes about a minute and costs about $0.02.

- **Port 8000 is taken?** Start it with `PORT=8001 docker compose up --build`.
- **Stop:** `Ctrl+C`. Your articles and votes are kept.
- **Delete everything:** `docker compose down --volumes`.
- There is no daily schedule on your computer; click **Refresh** each day.

`LOCAL_MODE` in `docker-compose.yml` turns the login off. The app refuses to start with it on Cloud Run. Never use it on a server that others can reach.

### Changing the code

Use Python 3.11 or newer and keep only the database in Docker:

```bash
docker compose up -d db
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest

export DATABASE_URL="postgresql://postgres:local@127.0.0.1:54329/postgres?sslmode=disable"
export LOCAL_MODE=1 SESSION_SECRET=local OPENAI_API_KEY=sk-...
python -m src.db                                # creates the tables
uvicorn src.api:app --reload --port 8000        # the website
python -m src.pipeline                          # or build an edition from the command line
```

How the pipeline behaves:

- A finished day is left alone. A run that was interrupted, or in which a source failed, continues where it stopped.
- Only one run can work on a day. If one is killed, the next can start once its 25-minute claim has expired.
- The command exits with code 1 if the edition is still incomplete.

### Tests

Database tests **wipe the database they use**, so give them their own. Without `TEST_DATABASE_URL` they are skipped.

```bash
docker compose exec db createdb -U postgres test
TEST_DATABASE_URL="postgresql://postgres:local@127.0.0.1:54329/test?sslmode=disable" python -m pytest tests
```

### Using the real login or Supabase locally

Put the settings in `.env.local`, which Git and Docker ignore, and leave `LOCAL_MODE` unset:

```
DATABASE_URL=postgresql://postgres.<project>:<password>@<region>.pooler.supabase.com:6543/postgres
OPENAI_API_KEY=sk-...
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
SESSION_SECRET=<output of: openssl rand -hex 32>
ALLOWED_EMAILS=first@example.com,second@example.com
```

Use Supabase's **transaction pooler** string. The Google values come from step 2 of [`docs/deploy.md`](docs/deploy.md). Variables set in your shell win over this file.

## Configuration

`config.yaml` holds the model, time zone, edition sizes, sources and the list of topics. To add a source, see [`docs/adding-sources.md`](docs/adding-sources.md).
