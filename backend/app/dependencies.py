import asyncio
from functools import lru_cache

from fastapi import Depends

from app import database
from app.config import settings
from app.models import User
from app.services.auth_service import get_current_user
from app.services.jobs import Jobs, build_jobs


async def get_current_user_id(user: User = Depends(get_current_user)) -> int:
    """FastAPI dependency that resolves the current user's ID."""
    return user.id


async def _run_batch(user_id: int, stopping: asyncio.Event) -> float | None:
    from app.services.outbox import Outbox

    return await Outbox(database.async_session).send_batch(user_id, stopping)


async def _sweep(jobs: Jobs) -> None:
    from app.services.sweep import run_sweep

    await run_sweep(database.async_session, jobs)


@lru_cache
def get_jobs() -> Jobs:
    """The one job queue of this process."""
    return build_jobs(settings, _run_batch, _sweep)
