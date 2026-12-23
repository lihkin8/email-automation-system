"""The one way an open is recorded, whether the built-in pixel or the tracker
Worker saw it.

Opens that come right after sending are usually a mail server or a scanner
fetching the image, not a person. They are kept, marked ``likely_automatic``,
and left out of everything that counts opens.
"""
import datetime
import re
from dataclasses import dataclass

from sqlalchemy import exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Email, EmailTracking
from app.timeutils import utcnow

# Loads of one email closer together than this are one open.
DUPLICATE_WINDOW = datetime.timedelta(seconds=5)
# How far the Worker's clock may differ from ours.
CLOCK_SKEW = datetime.timedelta(minutes=5)
# Gmail fetches every image through its proxy, genuine opens included, so the
# user agent only widens the window right after sending. It never decides alone.
_GMAIL_PROXY_UA_RE = re.compile(r"googleimageproxy|ggpht|googleusercontent", re.IGNORECASE)
_PROXY_WINDOW_SECONDS = 30

MAX_USER_AGENT = 512  # The column widths.
MAX_IP = 45


@dataclass(frozen=True)
class OpenEvent:
    user_id: int
    tracking_id: str
    opened_at: datetime.datetime
    ip: str | None = None
    user_agent: str | None = None
    event_id: str | None = None  # The Worker's, to ignore repeats.


def is_likely_automatic(
    sent: datetime.datetime | None,
    opened_at: datetime.datetime,
    user_agent: str | None,
) -> bool:
    if sent is None:
        return False
    seconds = (opened_at - sent).total_seconds()
    if seconds < settings.tracking_ignore_window_seconds:
        return True
    return bool(
        user_agent and seconds < _PROXY_WINDOW_SECONDS and _GMAIL_PROXY_UA_RE.search(user_agent)
    )


def _fit(value: str | None, length: int) -> str | None:
    # PostgreSQL refuses NUL bytes.
    return None if value is None else value.replace("\x00", "")[:length]


async def record_open(session: AsyncSession, event: OpenEvent) -> None:
    """Store one open and commit. Unknown emails and repeats are left alone."""
    # Locked, so concurrent deliveries for one email take turns and see each
    # other's rows.
    email = await session.scalar(
        select(Email)
        .where(Email.tracking_id == event.tracking_id, Email.user_id == event.user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if email is None or (
        event.event_id is not None
        and await session.scalar(
            select(exists().where(EmailTracking.event_id == event.event_id))
        )
    ):
        await session.commit()
        return

    # While an email is still being sent, only the claim time is known.
    sent = email.sent_at or email.claimed_at
    opened_at = min(event.opened_at, utcnow())
    earliest = sent or email.created_at
    if earliest is not None and opened_at < earliest - CLOCK_SKEW:
        opened_at = earliest
    automatic = is_likely_automatic(sent, opened_at, event.user_agent)

    duplicate = await session.scalar(
        select(
            exists().where(
                EmailTracking.email_id == email.id,
                EmailTracking.likely_automatic.is_(automatic),
                EmailTracking.opened_at > opened_at - DUPLICATE_WINDOW,
                EmailTracking.opened_at < opened_at + DUPLICATE_WINDOW,
            )
        )
    )
    if not duplicate:
        await session.execute(
            insert(EmailTracking)
            .values(
                user_id=email.user_id,
                email_id=email.id,
                opened_at=opened_at,
                ip_address=_fit(event.ip, MAX_IP),
                user_agent=_fit(event.user_agent, MAX_USER_AGENT),
                event_id=event.event_id,
                likely_automatic=automatic,
            )
            .on_conflict_do_nothing(index_elements=["event_id"])
        )
    if not automatic:
        email.is_opened = True
        # Events can arrive out of order.
        if email.first_opened_at is None or opened_at < email.first_opened_at:
            email.first_opened_at = opened_at
    await session.commit()
