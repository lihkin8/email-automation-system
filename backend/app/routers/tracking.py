"""The built-in open-tracking pixel.

- ``GET /track/{user_id}/{tracking_id}.gif``
- ``GET /track/pixel``: a deprecated URL form, answered with 410.

These are unauthenticated because mail clients call them. The image is always
returned, so a reply never says whether an email exists or the database is up.
The tracker Worker (tracker/) serves the same path for TRACKING_BASE_URL.
"""

import ipaddress
import logging
import re

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.services.opens import OpenEvent, record_open
from app.timeutils import utcnow

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/track", tags=["tracking"])


# 1x1 transparent GIF
_GIF_1X1_TRANSPARENT = (
    b"GIF89a"
    b"\x01\x00\x01\x00"  # width=1, height=1
    b"\x80"  # GCT follows for 2 colors
    b"\x00"  # background color index
    b"\x00"  # pixel aspect ratio
    b"\x00\x00\x00"  # color #0: black
    b"\xff\xff\xff"  # color #1: white
    b"!\xf9\x04\x01\x00\x00\x00\x00"  # graphics control extension
    b","  # image descriptor
    b"\x00\x00\x00\x00\x01\x00\x01\x00"  # position + size
    b"\x00"  # no local color table, no interlace
    b"\x02\x02D\x01\x00"  # image data
    b";"  # trailer
)

def _gif_response() -> Response:
    return Response(
        content=_GIF_1X1_TRANSPARENT,
        media_type="image/gif",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
        },
    )


# A positive integer that fits the id column, as the tracker Worker accepts.
_USER_ID_RE = re.compile(r"[1-9][0-9]{0,9}")
_MAX_USER_ID = 2**31 - 1


def _client_ip(request: Request) -> str | None:
    peer = request.client.host if request.client else None
    if not settings.trusted_proxy:
        return peer
    # The last entry is the one our proxy added; earlier ones are the caller's.
    forwarded = ",".join(request.headers.getlist("x-forwarded-for")).split(",")[-1].strip()
    try:
        return str(ipaddress.ip_address(forwarded))
    except ValueError:
        return peer


@router.get("/{user_id}/{tracking_id}.gif")
async def track_open_gif(
    user_id: str,
    tracking_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    if _USER_ID_RE.fullmatch(user_id) and int(user_id) <= _MAX_USER_ID:
        try:
            await record_open(
                session,
                OpenEvent(
                    user_id=int(user_id),
                    tracking_id=tracking_id,
                    opened_at=utcnow(),
                    ip=_client_ip(request),
                    user_agent=request.headers.get("user-agent"),
                ),
            )
        except Exception as exc:
            # The type only: database errors can carry statements and values.
            logger.warning("Could not record an open: %s", type(exc).__name__)
    return _gif_response()


@router.get("/pixel")
async def track_open_compat(
    email_id: int,
):
    """Deprecated compatibility endpoint for old pixel URLs."""
    return Response(
        status_code=status.HTTP_410_GONE,
        headers={"X-Deprecated": "use /track/{user_id}/{tracking_id}.gif"},
    )

