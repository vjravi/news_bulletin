"""Start the pipeline: as the Cloud Run job named in DAILY_JOB, or in this process when run locally."""

import asyncio
import os

import httpx

from src.pipeline import run_pipeline

TOKEN_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"


def start(config: dict, background_tasks):
    job = os.environ.get("DAILY_JOB")  # projects/<id>/locations/<region>/jobs/<name>
    if not job:
        background_tasks.add_task(lambda: asyncio.run(run_pipeline(config)))
        return
    token = httpx.get(TOKEN_URL, headers={"Metadata-Flavor": "Google"}).raise_for_status().json()["access_token"]
    httpx.post(
        f"https://run.googleapis.com/v2/{job}:run",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    ).raise_for_status()
