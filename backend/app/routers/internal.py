"""Endpoints for the job runner: Cloud Tasks, Cloud Scheduler or cron.

They take a shared token instead of a user's cookie, and do not exist unless
INTERNAL_JOB_TOKEN is set.
"""
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app import database, shutdown
from app.config import settings
from app.dependencies import get_jobs
from app.services.jobs import Jobs
from app.services.outbox import Outbox
from app.services.sweep import run_sweep
from app.validation import RowId
from app.web_security import require_shared_token


def require_job_token(x_internal_job_token: str | None = Header(None)) -> None:
    require_shared_token(settings.internal_job_token, x_internal_job_token)


router = APIRouter(
    prefix="/internal/jobs",
    include_in_schema=False,
    dependencies=[Depends(require_job_token)],
)


# A host gives a stopping instance about this long, so the next batch starts
# after it has gone.
_SHUTDOWN_RETRY_SECONDS = 10


class SendJob(BaseModel):
    user_id: RowId


@router.post("/send")
async def send(job: SendJob, jobs: Jobs = Depends(get_jobs)):
    """Work one user's queue, then ask for the next batch if one is needed."""
    if settings.job_backend == "none":
        return {"skipped": True}
    stopping = shutdown.stopping()
    retry_in = await Outbox(database.async_session).send_batch(job.user_id, stopping)
    if retry_in is not None and stopping.is_set():
        retry_in = max(retry_in, _SHUTDOWN_RETRY_SECONDS)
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
