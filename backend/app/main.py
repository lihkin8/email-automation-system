from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from app import shutdown
from app.config import settings
from app.dependencies import get_jobs
from app.frontend import DEFAULT_DIRECTORY, install_frontend
from app.middleware import UploadLimitMiddleware
from app.repositories import InUseError
from app.routers import (
    analytics,
    auth,
    campaigns,
    contacts,
    internal,
    onboarding,
    opens,
    templates,
    tracking,
    users,
)
from app.services.campaigns import CampaignError
from app.services.template_render import TemplateError
from app.web_security import (
    CSRFMiddleware,
    SecurityHeadersMiddleware,
    origin_of,
    session_secret,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run the job queue for as long as the app is up."""
    jobs = get_jobs()
    with shutdown.watch_signals():
        await jobs.start()
        try:
            yield
        finally:
            await jobs.stop()
            get_jobs.cache_clear()


app = FastAPI(title="Email Automation API", lifespan=lifespan)

# SessionMiddleware is required by Authlib to store OAuth state between
# the /auth/login redirect and the /auth/callback response.
app.add_middleware(
    SessionMiddleware,
    secret_key=session_secret(),
    https_only=settings.base_url.startswith("https://"),
)

_allowed_origins = list(
    filter(
        None,
        map(origin_of, [settings.frontend_url, *settings.cors_extra_origins.split(",")]),
    )
)

app.add_middleware(UploadLimitMiddleware)
# The API's own origin may write too, for when it serves the frontend itself.
app.add_middleware(CSRFMiddleware, allowed_origins=[*_allowed_origins, settings.base_url])

# Only a frontend hosted apart from the API needs CORS.
if set(_allowed_origins) - {origin_of(settings.base_url)}:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
app.add_middleware(SecurityHeadersMiddleware)

# The JSON API. Its paths are under /api because the frontend's pages have URLs
# such as /campaigns and /contacts.
for module in (analytics, campaigns, contacts, onboarding, templates, users):
    app.include_router(module.router, prefix="/api")

# These stay at the root: the OAuth callback URL is registered with Google, sent
# emails hold pixel URLs, and the tracker Worker and job runner call /internal.
for module in (auth, tracking, internal, opens):
    app.include_router(module.router)


@app.exception_handler(TemplateError)
async def _template_error(request: Request, exc: TemplateError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(CampaignError)
async def _campaign_error(request: Request, exc: CampaignError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(InUseError)
async def _in_use_error(request: Request, exc: InUseError):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.get("/health")
async def health():
    return {"status": "ok"}


install_frontend(
    app,
    Path(settings.static_dir) if settings.static_dir else DEFAULT_DIRECTORY,
    https=settings.base_url.startswith("https://"),
)
