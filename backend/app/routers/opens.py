"""Where the tracker Worker delivers opens (see tracker/README.md).

It takes its own shared token and does not exist unless
TRACKING_FORWARD_TOKEN is set.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.services.opens import OpenEvent, record_open
from app.validation import RowId
from app.web_security import require_shared_token

MAX_BATCH = 100


def require_forward_token(x_tracking_token: str | None = Header(None)) -> None:
    require_shared_token(settings.tracking_forward_token, x_tracking_token)


router = APIRouter(
    prefix="/internal",
    include_in_schema=False,
    dependencies=[Depends(require_forward_token)],
)


class ForwardedOpen(BaseModel):
    event_id: uuid.UUID
    user_id: RowId
    tracking_id: Annotated[str, StringConstraints(min_length=1, max_length=255, pattern=r"^[!-~]+$")]
    opened_at: AwareDatetime
    # Cut to fit rather than refused: a refused batch would be retried forever.
    ip: str | None = None
    user_agent: str | None = None


class OpenBatch(BaseModel):
    events: list[ForwardedOpen] = Field(max_length=MAX_BATCH)


@router.post("/opens")
async def receive_opens(batch: OpenBatch, session: AsyncSession = Depends(get_session)):
    """Record a batch. ``done`` names every event that need not be sent again,
    including those for emails that do not exist (any more)."""
    done = []
    for item in batch.events:
        event_id = str(item.event_id)
        await record_open(
            session,
            OpenEvent(
                user_id=item.user_id,
                tracking_id=item.tracking_id,
                opened_at=item.opened_at,
                ip=item.ip,
                user_agent=item.user_agent,
                event_id=event_id,
            ),
        )
        done.append(event_id)
    return {"done": done}
