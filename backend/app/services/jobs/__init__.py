"""How queued emails get sent: something has to start a batch.

``trigger`` asks for one user's queue to be worked, now or after a delay. It
never raises, because the hourly sweep finds anything that was missed.
"""
from typing import Protocol

from app.config import Settings
from app.services.jobs.cloud_tasks import CloudTasksJobs
from app.services.jobs.inline import InlineJobs, RunBatch, Sweep

__all__ = ["CloudTasksJobs", "InlineJobs", "Jobs", "NoJobs", "build_jobs"]


class Jobs(Protocol):
    async def trigger(self, user_id: int, delay_seconds: float = 0) -> bool: ...
    async def start(self) -> None: ...
    async def stop(self) -> None: ...


class NoJobs:
    """This instance sends nothing; another one sharing the database does."""

    async def trigger(self, user_id: int, delay_seconds: float = 0) -> bool:
        return False

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass


def build_jobs(settings: Settings, run_batch: RunBatch, sweep: Sweep) -> Jobs:
    if settings.job_backend == "none":
        return NoJobs()
    if settings.job_backend == "cloud_tasks":
        return CloudTasksJobs(
            queue=settings.cloud_tasks_queue,
            target_url=settings.job_target_url or settings.base_url,
            job_token=settings.internal_job_token,
        )
    return InlineJobs(run_batch, sweep, sweep_interval_seconds=settings.sweep_interval_seconds)
