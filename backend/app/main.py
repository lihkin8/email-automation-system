import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.middleware import UploadLimitMiddleware
from app.repositories import InUseError
from app.routers import analytics, auth, campaigns, contacts, onboarding, templates, tracking, users
from app.services.template_render import TemplateError
from app.web_security import (
    CSRFMiddleware,
    SecurityHeadersMiddleware,
    origin_of,
    session_secret,
)

logger = logging.getLogger(__name__)


async def _follow_up_loop():
    while True:
        # Sleep first so the scheduler never fires immediately on startup.
        await asyncio.sleep(24 * 60 * 60)
        try:
            from app.database import async_session
            from app.repositories import CampaignRepository
            from app.services.scheduler_service import run_follow_ups_for_campaign

            async with async_session() as session:
                campaign_repo = CampaignRepository(session)
                campaign_ids = await campaign_repo.get_ids_with_follow_up_template()

            logger.info("Scheduler: found %d campaign(s) with follow-up templates", len(campaign_ids))

            for campaign_id in campaign_ids:
                async with async_session() as session:
                    summary = await run_follow_ups_for_campaign(campaign_id, session)
                if summary.get("skipped"):
                    logger.info(
                        "Scheduler: campaign %d skipped — %s",
                        campaign_id,
                        summary["skipped"],
                    )
                elif summary.get("error"):
                    logger.error(
                        "Scheduler: campaign %d error — %s",
                        campaign_id,
                        summary["error"],
                    )
                else:
                    logger.info(
                        "Scheduler: campaign %d — queued=%d sent=%d failed=%d",
                        campaign_id,
                        summary["queued"],
                        summary["sent"],
                        summary["failed"],
                    )
        except Exception as e:
            logger.error("Scheduler error: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run the follow-up scheduler while the app is up (KAN-25 MVP).

    Opt-in via env var to avoid surprising behavior in dev/test environments.
    This is not durable across restarts or multi-instance deployments.
    """
    task = None
    if os.getenv("ENABLE_FOLLOWUP_SCHEDULER") == "1":
        task = asyncio.create_task(_follow_up_loop())
    yield
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Email Automation API", lifespan=lifespan)

# SessionMiddleware is required by Authlib to store OAuth state between
# the /auth/login redirect and the /auth/callback response.
app.add_middleware(
    SessionMiddleware,
    secret_key=session_secret(),
    https_only=settings.base_url.startswith("https://"),
)

_extra_origins = [
    origin.strip()
    for origin in os.getenv("CORS_EXTRA_ORIGINS", "").split(",")
    if origin.strip()
]
_allowed_origins = list(
    filter(None, map(origin_of, [settings.frontend_url, *_extra_origins]))
)

app.add_middleware(UploadLimitMiddleware)
# The API's own origin may write too, for when it serves the frontend itself.
app.add_middleware(CSRFMiddleware, allowed_origins=[*_allowed_origins, settings.base_url])

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(auth.router)
app.include_router(contacts.router)
app.include_router(templates.router)
app.include_router(campaigns.router)
app.include_router(tracking.router)
app.include_router(analytics.router)
app.include_router(users.router)
app.include_router(onboarding.router)


@app.exception_handler(TemplateError)
async def _template_error(request: Request, exc: TemplateError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(InUseError)
async def _in_use_error(request: Request, exc: InUseError):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.get("/health")
async def health():
    return {"status": "ok"}
