# Deploying to Google Cloud Run

One-time setup. Afterwards, every push to `main` tests and deploys by itself, and Cloud Scheduler starts the daily run.

Replace the values in the first block. Run everything in one terminal, in the project folder.

```bash
PROJECT_ID=your-project-id
REPO=your-github-name/your-repo
REGION=europe-west1
NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
IMAGE=$REGION-docker.pkg.dev/$PROJECT_ID/oasis/app:first
WEB=oasis-web@$PROJECT_ID.iam.gserviceaccount.com
DAILY=oasis-daily@$PROJECT_ID.iam.gserviceaccount.com
gcloud config set project $PROJECT_ID
```

## 1. Services and accounts

The website and the daily job each get their own account with only the rights they need.

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com
gcloud artifacts repositories create oasis --repository-format=docker --location=$REGION
gcloud iam service-accounts create oasis-web
gcloud iam service-accounts create oasis-daily
```

## 2. Google login

In the console, open **Google Auth Platform → Clients** and create a **Web application** client with these redirect URIs:

- `https://oasis-reader-<project number>.europe-west1.run.app/auth/callback`
- `http://localhost:8000/auth/callback`

## 3. Secrets

This copies the values from `.env.local` without showing them.

```bash
for NAME in DATABASE_URL OPENAI_API_KEY GOOGLE_CLIENT_SECRET SESSION_SECRET; do
  python -c "import os, sys, src.config; sys.stdout.write(os.environ['$NAME'])" |
    gcloud secrets create $NAME --data-file=-
  gcloud secrets add-iam-policy-binding $NAME --member=serviceAccount:$WEB --role=roles/secretmanager.secretAccessor
done
for NAME in DATABASE_URL OPENAI_API_KEY; do
  gcloud secrets add-iam-policy-binding $NAME --member=serviceAccount:$DAILY --role=roles/secretmanager.secretAccessor
done
```

## 4. First deployment

```bash
python -m src.db    # create or update the tables
gcloud builds submit --tag $IMAGE

gcloud run jobs create oasis-daily --image $IMAGE --region $REGION --service-account $DAILY \
  --command python --args=-m,src.pipeline --cpu 1 --memory 1Gi --task-timeout 25m --max-retries 0 \
  --set-secrets DATABASE_URL=DATABASE_URL:latest,OPENAI_API_KEY=OPENAI_API_KEY:latest
gcloud run jobs add-iam-policy-binding oasis-daily --region $REGION \
  --member=serviceAccount:$WEB --role=roles/run.invoker

gcloud run deploy oasis-reader --image $IMAGE --region $REGION --service-account $WEB \
  --allow-unauthenticated --cpu 1 --memory 512Mi --min-instances 0 --max-instances 1 --timeout 60 --cpu-boost \
  --set-secrets DATABASE_URL=DATABASE_URL:latest,OPENAI_API_KEY=OPENAI_API_KEY:latest,GOOGLE_CLIENT_SECRET=GOOGLE_CLIENT_SECRET:latest,SESSION_SECRET=SESSION_SECRET:latest \
  --set-env-vars "^;^DAILY_JOB=projects/$PROJECT_ID/locations/$REGION/jobs/oasis-daily;GOOGLE_CLIENT_ID=<client id>;ALLOWED_EMAILS=<first@example.com,second@example.com>"
```

`--allow-unauthenticated` makes the address reachable. The app itself then asks for the Google login.

## 5. Daily schedule

One schedule starts the job at 03:05 and 04:05. The second run finishes what the first could not, and otherwise does nothing.

```bash
gcloud services enable cloudscheduler.googleapis.com
SCHEDULER=oasis-scheduler@$PROJECT_ID.iam.gserviceaccount.com
gcloud iam service-accounts create oasis-scheduler
gcloud run jobs add-iam-policy-binding oasis-daily --region $REGION \
  --member=serviceAccount:$SCHEDULER --role=roles/run.invoker
gcloud scheduler jobs create http oasis-daily --location $REGION \
  --schedule "5 3,4 * * *" --time-zone Europe/Berlin --http-method POST \
  --uri https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/oasis-daily:run \
  --oauth-service-account-email $SCHEDULER
```

## 6. Let GitHub deploy

GitHub signs in without a stored key. Only the `main` branch of this repository is accepted.

```bash
gcloud iam workload-identity-pools create github --location=global
gcloud iam workload-identity-pools providers create-oidc github --location=global --workload-identity-pool=github \
  --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping=google.subject=assertion.sub,attribute.repository=assertion.repository \
  --attribute-condition="assertion.repository=='$REPO' && assertion.ref=='refs/heads/main'"

GITHUB=principalSet://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/github/attribute.repository/$REPO
gcloud projects add-iam-policy-binding $PROJECT_ID --member=$GITHUB --role=roles/run.developer --condition=None
gcloud artifacts repositories add-iam-policy-binding oasis --location=$REGION --member=$GITHUB --role=roles/artifactregistry.writer
for ACCOUNT in $WEB $DAILY; do
  gcloud iam service-accounts add-iam-policy-binding $ACCOUNT --member=$GITHUB --role=roles/iam.serviceAccountUser
done

gh variable set GCP_PROJECT_ID --body $PROJECT_ID
gh variable set GCP_REGION --body $REGION
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --body projects/$NUMBER/locations/global/workloadIdentityPools/github/providers/github
```

The workflows start working once they are on `main`.

## Later

- **Invite or remove someone:** `gcloud run services update oasis-reader --region $REGION --update-env-vars "^;^ALLOWED_EMAILS=a@example.com,b@example.com"`. It works at once. Give the full list every time.
- **Changed `schema.sql`:** run `python -m src.db` before pushing.
- **Start a run by hand:** use the Refresh button, or **Actions → Daily edition → Run workflow** on GitHub.
