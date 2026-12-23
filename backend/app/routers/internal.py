"""Endpoints for the job runner: Cloud Tasks, Cloud Scheduler or cron.

They take a shared token instead of a user's cookie, and do not exist unless
INTERNAL_JOB_TOKEN is set.
"""
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app import database
from app.config import settings
from app.dependencies import get_jobs
from app.services.jobs import Jobs
from app.services.outbox import Outbox
from app.services.sweep import run_sweep
from app.validation import RowId


def require_job_token(x_internal_job_token: str | None = Header(None)) -> None:
    expected = settings.internal_job_token
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    # Bytes, because compare_digest refuses text that is not ASCII.
    if not hmac.compare_digest((x_internal_job_token or "").encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid job token")


router = APIRouter(
    prefix="/internal/jobs",
    include_in_schema=False,
    dependencies=[Depends(require_job_token)],
)


class SendJob(BaseModel):
    user_id: RowId


@router.post("/send")
async def send(job: SendJob, jobs: Jobs = Depends(get_jobs)):
    """Work one user's queue, then ask for the next batch if one is needed."""
    if settings.job_backend == "none":
        return {"skipped": True}
    retry_in = await Outbox(database.async_session).send_batch(job.user_id)
    if retry_in is not None and not await jobs.trigger(job.user_id, retry_in):
        # A failure status makes Cloud Tasks run this request again.
        raise HTTPException(status_code=503, detail="Could not schedule the next batch")
    return {"retry_in": retry_in}


@router.post("/sweep")
async def sweep(jobs: Jobs = Depends(get_jobs)):
    if settings.job_backend == "none":
        return {"skipped": True}
    await run_sweep(database.async_session, jobs)
    return {"skipped": False}
