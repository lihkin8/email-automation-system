"""Putting campaign emails on the send queue, and reporting on it."""
import datetime
import logging
import uuid

from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Campaign, Email, Recruiter, Template, User
from app.repositories import ContactRepository, RecruiterRepository, TemplateRepository
from app.services.jobs import Jobs
from app.services.outbox import complete_if_done
from app.services.template_render import (
    build_recruiter_context,
    render_body,
    render_subject,
    validate_template,
)
from app.timeutils import utcnow

logger = logging.getLogger(__name__)

_GMAIL_NOT_CONNECTED = "Gmail is not connected. Please connect Gmail in Settings before sending."


class CampaignError(Exception):
    """A request that cannot be carried out. The message is safe to show."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def check_references(
    session: AsyncSession,
    user_id: int,
    *,
    template_id: int | None = None,
    follow_up_template_id: int | None = None,
    contact_list_id: int | None = None,
) -> None:
    """404 unless every row named is the user's own.

    Another user's row is reported like a missing one, so ids reveal nothing.
    """
    templates = TemplateRepository(session)
    for label, value in (("Template", template_id), ("Follow-up template", follow_up_template_id)):
        if value is not None and await templates.get_by_id(value, user_id) is None:
            raise CampaignError(404, f"{label} not found")
    if contact_list_id is not None:
        if await ContactRepository(session).get_by_id(contact_list_id, user_id) is None:
            raise CampaignError(404, "Contact list not found")


async def start_sending(jobs: Jobs, user_id: int) -> None:
    """Best effort: the rows are committed, and the sweep finds them if this fails."""
    try:
        await jobs.trigger(user_id)
    except Exception as exc:
        logger.error("Could not start sending for user %d: %s", user_id, type(exc).__name__)


async def _owned_campaign(
    session: AsyncSession, user_id: int, campaign_id: int, *, lock: bool = False
) -> Campaign:
    query = select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user_id)
    if lock:
        # Held until commit, so requests that queue take turns and see each other's rows.
        query = query.with_for_update().execution_options(populate_existing=True)
    campaign = await session.scalar(query)
    if campaign is None:
        raise CampaignError(404, "Campaign not found")
    return campaign


async def _owned_template(session: AsyncSession, user_id: int, template_id: int) -> Template:
    template = await TemplateRepository(session).get_by_id(template_id, user_id)
    if template is None:
        raise CampaignError(404, "Template not found")
    # Checked even if there turns out to be nobody new to render it for.
    validate_template(template.subject, max_length=None)
    validate_template(template.body_html, max_length=None)
    return template


async def _sender(session: AsyncSession, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None or not user.gmail_refresh_token:
        raise CampaignError(400, _GMAIL_NOT_CONNECTED)
    return user


def _address(recruiter: Recruiter) -> str:
    return recruiter.email.strip().lower()


def _queue_row(
    campaign: Campaign, template: Template, recruiter: Recruiter, user: User, email_type: str
) -> dict:
    context = build_recruiter_context(recruiter, user)
    return {
        "user_id": campaign.user_id,
        "campaign_id": campaign.id,
        "recruiter_id": recruiter.id,
        "email_type": email_type,
        "subject": render_subject(template.subject, context),
        "body_html": render_body(template.body_html, context),
        "status": "PENDING",
        "tracking_id": str(uuid.uuid4()),
        "dedupe_key": f"{campaign.id}:{recruiter.id}:{email_type}",
    }


async def _insert(session: AsyncSession, rows: list[dict]) -> int:
    """Add rows to the queue, leaving out any that are already there."""
    if not rows:
        return 0
    statement = (
        insert(Email)
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(Email.id)
    )
    return len((await session.execute(statement, rows)).all())


async def enqueue_campaign(
    session: AsyncSession, user_id: int, campaign_id: int
) -> tuple[int, int]:
    """Queue the campaign's MAIN emails in one transaction. Returns (queued, skipped).

    Contacts who already have one are skipped, as are repeated addresses.
    Emails Gmail refused are queued again; ones it may have sent never are.
    """
    campaign = await _owned_campaign(session, user_id, campaign_id, lock=True)
    template = await _owned_template(session, user_id, campaign.template_id)
    recruiters = await RecruiterRepository(session).get_by_contact_list(
        campaign.contact_list_id, user_id
    )
    if not recruiters:
        raise CampaignError(400, "Contact list is empty")
    user = await _sender(session, user_id)

    emailed = (
        await session.execute(
            select(Email.recruiter_id, func.lower(func.trim(Recruiter.email)))
            .join(Recruiter, Recruiter.id == Email.recruiter_id)
            .where(Email.campaign_id == campaign_id, Email.email_type == "MAIN")
        )
    ).all()
    seen_ids = {row[0] for row in emailed}
    seen_addresses = {row[1] for row in emailed}
    rows = []
    for recruiter in sorted(recruiters, key=lambda r: r.id):
        if recruiter.id in seen_ids or _address(recruiter) in seen_addresses:
            continue
        seen_addresses.add(_address(recruiter))
        # Renders everything before writing, so a broken template changes nothing.
        rows.append(_queue_row(campaign, template, recruiter, user, "MAIN"))

    added = await _insert(session, rows)
    # Only rows that certainly were not sent still have a body and a key.
    requeued = (
        await session.execute(
            update(Email)
            .where(
                Email.campaign_id == campaign_id,
                Email.status == "FAILED",
                Email.dedupe_key.is_not(None),
                Email.body_html.is_not(None),
            )
            .values(
                status="PENDING",
                attempts=0,
                last_error=None,
                claimed_at=None,
                next_attempt_at=None,
            )
            .returning(Email.email_type)
        )
    ).all()
    queued = added + len(requeued)
    skipped = max(0, len(recruiters) - added - sum(row[0] == "MAIN" for row in requeued))

    campaign.status = "RUNNING"
    campaign.pause_reason = None
    await session.flush()
    await complete_if_done(session, campaign_id)  # There may be nothing to send.
    await session.commit()
    return queued, skipped


async def queue_follow_ups(
    session: AsyncSession,
    user_id: int,
    campaign_id: int,
    *,
    now: datetime.datetime | None = None,
) -> int:
    """Queue a follow-up for each contact whose email is old enough and unopened."""
    campaign = await _owned_campaign(session, user_id, campaign_id, lock=True)
    if not campaign.follow_up_template_id:
        raise CampaignError(400, "Follow-up template not configured")
    template = await _owned_template(session, user_id, campaign.follow_up_template_id)
    user = await _sender(session, user_id)
    if campaign.status in ("PAUSED", "DRAFT"):
        raise CampaignError(409, "Send or resume this campaign before following up.")

    cutoff = (now or utcnow()) - datetime.timedelta(days=campaign.follow_up_days)
    main, other = aliased(Email), aliased(Email)

    def has_other(*conditions):
        return exists().where(
            other.campaign_id == campaign_id,
            other.recruiter_id == main.recruiter_id,
            *conditions,
        )

    due = (
        await session.execute(
            select(Recruiter)
            .join(main, main.recruiter_id == Recruiter.id)
            .where(
                main.campaign_id == campaign_id,
                main.user_id == user_id,
                main.email_type == "MAIN",
                main.status == "SENT",
                main.is_opened.is_not(True),
                func.coalesce(main.sent_at, main.created_at) < cutoff,
                ~has_other(other.email_type == "FOLLOW_UP"),
                # Old double sends left two copies; one of them may have been opened.
                ~has_other(other.email_type == "MAIN", other.is_opened.is_(True)),
            )
            .order_by(Recruiter.id)
        )
    ).scalars().unique().all()

    followed = (
        await session.execute(
            select(func.lower(func.trim(Recruiter.email)))
            .join(Email, Email.recruiter_id == Recruiter.id)
            .where(Email.campaign_id == campaign_id, Email.email_type == "FOLLOW_UP")
        )
    ).scalars()
    seen = set(followed)
    rows = []
    for recruiter in due:
        if _address(recruiter) in seen:
            continue
        seen.add(_address(recruiter))
        rows.append(_queue_row(campaign, template, recruiter, user, "FOLLOW_UP"))

    queued = await _insert(session, rows)
    await session.commit()
    return queued


async def send_progress(session: AsyncSession, user_id: int, campaign_id: int) -> dict:
    campaign = await _owned_campaign(session, user_id, campaign_id)
    counted = (
        await session.execute(
            select(Email.email_type, Email.status, func.count(Email.id))
            .where(Email.campaign_id == campaign_id, Email.user_id == user_id)
            .group_by(Email.email_type, Email.status)
        )
    ).all()
    counts = {(email_type, status): count for email_type, status, count in counted}
    main = {
        status.lower(): counts.get(("MAIN", status), 0)
        for status in ("PENDING", "SENDING", "SENT", "FAILED")
    }

    reason = None
    if campaign.status == "PAUSED":
        reason = campaign.pause_reason
    else:
        reason = await session.scalar(
            select(Email.last_error)
            .where(
                Email.campaign_id == campaign_id,
                Email.status == "PENDING",
                Email.next_attempt_at > utcnow(),
                Email.last_error.is_not(None),
            )
            .limit(1)
        )
    return {
        "campaign_id": campaign_id,
        "status": campaign.status,
        "total": sum(main.values()),
        **main,
        "follow_ups_pending": counts.get(("FOLLOW_UP", "PENDING"), 0)
        + counts.get(("FOLLOW_UP", "SENDING"), 0),
        "reason": reason,
    }
