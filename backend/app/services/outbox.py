"""The send queue: rows in ``emails``, worked one at a time per user.

A row is claimed (PENDING to SENDING) and committed before Gmail is called, and
the result is committed afterwards, so no transaction or lock is held while
sending or waiting. Claiming takes a transaction-level advisory lock on the user
and refuses while another of their rows is SENDING. That gives one sender per
user, with the delay between emails, using nothing that outlives a transaction,
which Neon's transaction-mode pooler requires.

An email is never sent twice. When nobody can tell whether Gmail took it (a lost
connection, a 5xx, a process killed mid-send) it becomes FAILED with "Delivery
unknown" and loses its body, so nothing can queue it again.
"""
import asyncio
import datetime
import logging
import random
from dataclasses import dataclass

from sqlalchemy import and_, exists, func, or_, select, update

from app.config import settings
from app.models import Campaign, Email, Recruiter, User
from app.services import storage
from app.services.auth_service import decrypt_token
from app.services.email_service import (
    GmailAuthError,
    GmailRejectedError,
    GmailRetryableError,
    GmailService,
)
from app.services.tracking_pixel import add_tracking_pixel
from app.timeutils import utcnow

logger = logging.getLogger(__name__)

SEND_TIMEOUT_SECONDS = 120
# Far longer than one send can take, so an older claim was abandoned.
STALE_AFTER = datetime.timedelta(minutes=10)
MAX_ATTEMPTS = 6
_MAX_UNKNOWN_IN_A_ROW = 3
_BACKOFF_BASE_SECONDS = 30
_BACKOFF_CAP_SECONDS = 3600
_DAILY_QUOTA_SECONDS = 4 * 3600
_OUTAGE_SECONDS = 300
_LOCK_NAMESPACE = 0x6F7574  # Keeps our advisory locks apart from any others.

DELIVERY_UNKNOWN = (
    "Delivery unknown: Gmail may or may not have sent this email, so it will not be sent again."
)
RECONNECT_GMAIL = "Gmail access has expired. Reconnect Gmail in Settings, then resume."


def queued():
    """Rows the sender may work on. Rows from before the queue never match."""
    return and_(Email.dedupe_key.is_not(None), Email.body_html.is_not(None))


def sendable():
    """Waiting rows whose campaign allows sending. Needs a join to Campaign.

    A campaign is COMPLETED once its MAIN emails are done, so follow-ups are
    sent in that state too.
    """
    return and_(
        Email.status == "PENDING",
        queued(),
        or_(
            Campaign.status == "RUNNING",
            and_(Email.email_type == "FOLLOW_UP", Campaign.status == "COMPLETED"),
        ),
    )


async def complete_if_done(session, campaign_id: int) -> None:
    """RUNNING becomes COMPLETED when no MAIN email is waiting. The caller commits."""
    # Locked first, so the check below also sees rows a concurrent send committed.
    campaign = await session.scalar(
        select(Campaign)
        .where(Campaign.id == campaign_id, Campaign.status == "RUNNING")
        .with_for_update()
    )
    if campaign is None:
        return
    waiting = await session.scalar(
        select(
            exists().where(
                Email.campaign_id == campaign_id,
                Email.email_type == "MAIN",
                Email.status.in_(("PENDING", "SENDING")),
                queued(),
            )
        )
    )
    if not waiting:
        campaign.status = "COMPLETED"


async def recover_abandoned(session, now: datetime.datetime, user_id: int | None = None) -> None:
    """Give up on claims whose sender died. The caller commits."""
    stale = [Email.status == "SENDING", Email.claimed_at < now - STALE_AFTER]
    if user_id is not None:
        stale.append(Email.user_id == user_id)
    result = await session.execute(
        update(Email)
        .where(*stale)
        .values(status="FAILED", body_html=None, last_error=DELIVERY_UNKNOWN)
        .returning(Email.campaign_id)
    )
    for campaign_id in sorted({row[0] for row in result.all() if row[0] is not None}):
        await complete_if_done(session, campaign_id)


async def users_with_due_work(session, now: datetime.datetime) -> list[int]:
    result = await session.execute(
        select(Email.user_id)
        .join(Campaign, Campaign.id == Email.campaign_id)
        .where(sendable(), or_(Email.next_attempt_at.is_(None), Email.next_attempt_at <= now))
        .distinct()
    )
    return [row[0] for row in result.all()]


@dataclass(frozen=True)
class _Claim:
    email_id: int
    campaign_id: int
    attempts: int
    to_email: str
    subject: str
    body_html: str
    tracking_id: str


@dataclass(frozen=True)
class _Wait:
    seconds: float


_BUSY = object()  # Another sender has one of this user's rows.


def _backoff(attempts: int) -> float:
    ceiling = min(_BACKOFF_BASE_SECONDS * 2 ** (attempts - 1), _BACKOFF_CAP_SECONDS)
    return random.uniform(ceiling / 2, ceiling)


class Outbox:
    def __init__(
        self,
        sessions,
        *,
        gmail_for=None,
        clock=utcnow,
        sleep=asyncio.sleep,
        delay_seconds: float | None = None,
        budget_seconds: float | None = None,
    ):
        self.sessions = sessions
        self.gmail_for = gmail_for or GmailService.from_refresh_token
        self.clock = clock
        self.sleep = sleep
        self.delay_seconds = (
            settings.send_delay_seconds if delay_seconds is None else delay_seconds
        )
        self.budget_seconds = budget_seconds or settings.send_time_budget_seconds

    async def send_batch(self, user_id: int, stopping: asyncio.Event | None = None) -> float | None:
        """Send what is due for one user, for at most the time budget.

        Returns the seconds until another batch is needed, or None. Setting
        ``stopping`` ends the batch between two emails; the answer then still
        says when the rest of the queue is due.
        """
        stopping = stopping or asyncio.Event()
        deadline = self.clock() + datetime.timedelta(seconds=self.budget_seconds)
        async with self.sessions() as session, session.begin():
            await recover_abandoned(session, self.clock(), user_id)
        due_in = await self._due_in(user_id)
        if due_in != 0:
            return due_in

        async with self.sessions() as session:
            user = await session.get(User, user_id)
        try:
            if not user.gmail_refresh_token:
                raise GmailAuthError("Gmail is not connected.")
            gmail = self.gmail_for(decrypt_token(user.gmail_refresh_token))
        except Exception:  # Not connected, or the stored token cannot be decrypted.
            await self._pause(user_id, RECONNECT_GMAIL)
            return None
        try:
            attachments = None
            if user.resume_url:
                try:
                    attachments = [
                        await storage.resume_attachment(user.resume_url, user.resume_filename)
                    ]
                except Exception as exc:
                    logger.error("Could not load a resume: %s", type(exc).__name__)
                    await self._defer(
                        user_id,
                        _OUTAGE_SECONDS,
                        "Your resume could not be loaded. Sending will retry automatically.",
                    )
                    return _OUTAGE_SECONDS
            return await self._work(user_id, gmail, attachments, deadline, stopping)
        finally:
            await gmail.aclose()

    async def _work(self, user_id, gmail, attachments, deadline, stopping) -> float | None:
        unknown_in_a_row = 0
        while not stopping.is_set() and self.clock() < deadline:
            claim = await self._claim(user_id)
            if claim is None:
                break
            if claim is _BUSY:
                # Look again once its claim would count as abandoned.
                return STALE_AFTER.total_seconds() + 1
            if isinstance(claim, _Wait):
                if self.clock() + datetime.timedelta(seconds=claim.seconds) >= deadline:
                    break
                await self._pause_for(claim.seconds, stopping)
                continue

            body = add_tracking_pixel(claim.body_html, user_id, claim.tracking_id)
            try:
                await asyncio.wait_for(
                    gmail.send_email(
                        claim.to_email, claim.subject, body, attachments=attachments
                    ),
                    SEND_TIMEOUT_SECONDS,
                )
            except GmailAuthError:
                await self._release_and_pause(user_id, claim)
                return None
            except GmailRetryableError as error:
                return await self._retry_later(user_id, claim, error)
            except GmailRejectedError as error:
                await self._finish(claim, status="FAILED", last_error=str(error))
                unknown_in_a_row = 0
            except Exception as exc:
                # Anything else may have happened after Gmail took the email.
                logger.warning("Delivery unknown for email %d: %s", claim.email_id,
                               type(exc).__name__)
                await self._finish(
                    claim, status="FAILED", last_error=DELIVERY_UNKNOWN, body_html=None
                )
                unknown_in_a_row += 1
                if unknown_in_a_row >= _MAX_UNKNOWN_IN_A_ROW:
                    # Do not use up the whole list while Gmail is failing.
                    await self._defer(
                        user_id,
                        _OUTAGE_SECONDS,
                        "Gmail is having problems. Sending will resume automatically.",
                    )
                    return _OUTAGE_SECONDS
            else:
                await self._finish(
                    claim,
                    status="SENT",
                    sent_at=self.clock(),
                    body_html=None,
                    last_error=None,
                    next_attempt_at=None,
                )
                unknown_in_a_row = 0
        return await self._due_in(user_id)

    async def _claim(self, user_id: int) -> "_Claim | _Wait | object | None":
        async with self.sessions() as session, session.begin():
            # Released by the commit at the end of this block.
            await session.execute(
                select(func.pg_advisory_xact_lock(_LOCK_NAMESPACE, user_id))
            )
            now = self.clock()
            await recover_abandoned(session, now, user_id)
            busy = await session.scalar(
                select(exists().where(Email.user_id == user_id, Email.status == "SENDING"))
            )
            if busy:
                return _BUSY
            row = (
                await session.execute(
                    select(Email, Recruiter.email)
                    .join(Campaign, Campaign.id == Email.campaign_id)
                    .join(Recruiter, Recruiter.id == Email.recruiter_id)
                    .where(
                        Email.user_id == user_id,
                        sendable(),
                        or_(Email.next_attempt_at.is_(None), Email.next_attempt_at <= now),
                    )
                    .order_by(Email.id)
                    .limit(1)
                    .with_for_update(skip_locked=True, of=Email)
                )
            ).first()
            if row is None:
                return None
            email, to_email = row
            last = await session.scalar(
                select(func.max(func.coalesce(Email.sent_at, Email.claimed_at))).where(
                    Email.user_id == user_id, Email.claimed_at.is_not(None)
                )
            )
            if last is not None:
                wait = self.delay_seconds - (now - last).total_seconds()
                if wait > 0:
                    return _Wait(min(wait, self.delay_seconds))
            email.status = "SENDING"
            email.claimed_at = now
            email.attempts += 1
            return _Claim(
                email_id=email.id,
                campaign_id=email.campaign_id,
                attempts=email.attempts,
                to_email=to_email,
                subject=email.subject,
                body_html=email.body_html,
                tracking_id=email.tracking_id,
            )

    async def _finish(self, claim: _Claim, **values) -> None:
        where = [Email.id == claim.email_id]
        if values["status"] != "SENT":
            # A confirmed send is recorded even if the claim was given up on.
            where.append(Email.status == "SENDING")
        async with self.sessions() as session, session.begin():
            await session.execute(update(Email).where(*where).values(**values))
            await complete_if_done(session, claim.campaign_id)

    async def _retry_later(self, user_id, claim: _Claim, error: GmailRetryableError) -> float:
        if error.daily_quota:
            delay = _DAILY_QUOTA_SECONDS * random.uniform(1, 1.25)
        else:
            delay = _backoff(claim.attempts)
        delay = max(delay, error.retry_after or 0)
        reason = f"{error} Sending will resume automatically."
        if not error.daily_quota and claim.attempts >= MAX_ATTEMPTS:
            await self._finish(
                claim,
                status="FAILED",
                last_error=f"Gave up after {claim.attempts} attempts. {error}",
            )
        else:
            values = {"status": "PENDING", "claimed_at": None, "last_error": reason}
            if error.daily_quota:
                values["attempts"] = claim.attempts - 1  # Not this email's fault.
            await self._finish(claim, **values)
        # The limit or outage affects all of the user's mail, not just this one.
        await self._defer(user_id, delay, reason)
        return delay

    async def _defer(self, user_id: int, seconds: float, reason: str) -> None:
        until = self.clock() + datetime.timedelta(seconds=seconds)
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(Email)
                .where(
                    Email.user_id == user_id,
                    Email.status == "PENDING",
                    queued(),
                    or_(Email.next_attempt_at.is_(None), Email.next_attempt_at <= until),
                )
                .values(next_attempt_at=until, last_error=reason)
            )

    async def _release_and_pause(self, user_id: int, claim: _Claim) -> None:
        """The grant stopped working: put the email back rather than fail the list."""
        await self._finish(claim, status="PENDING", claimed_at=None, attempts=claim.attempts - 1)
        await self._pause(user_id, RECONNECT_GMAIL)

    async def _pause(self, user_id: int, reason: str) -> None:
        async with self.sessions() as session, session.begin():
            waiting = select(Email.campaign_id).where(
                Email.user_id == user_id, Email.status == "PENDING", queued()
            )
            await session.execute(
                update(Campaign)
                .where(Campaign.id.in_(waiting), Campaign.status.in_(("RUNNING", "COMPLETED")))
                .values(status="PAUSED", pause_reason=reason)
            )

    async def _due_in(self, user_id: int) -> float | None:
        """Seconds until the user's queue needs attention: 0 for now, None for never."""
        now = self.clock()
        async with self.sessions() as session:
            earliest = (
                await session.execute(
                    select(func.min(func.coalesce(Email.next_attempt_at, now)))
                    .join(Campaign, Campaign.id == Email.campaign_id)
                    .where(Email.user_id == user_id, sendable())
                )
            ).scalar()
            if earliest is None:
                sending = await session.scalar(
                    select(exists().where(Email.user_id == user_id, Email.status == "SENDING"))
                )
                # If that sender dies, somebody has to come back and say so.
                return STALE_AFTER.total_seconds() + 1 if sending else None
        return max(0.0, (earliest - now).total_seconds())

    async def _pause_for(self, seconds: float, stopping: asyncio.Event) -> None:
        """Sleep, waking early if the process is shutting down."""
        tasks = [
            asyncio.ensure_future(self.sleep(seconds)),
            asyncio.ensure_future(stopping.wait()),
        ]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
