# app/repositories.py
from typing import Optional, List
import datetime
import uuid
from sqlalchemy.future import select
from sqlalchemy import func, case, exists, delete, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload
from app.models import Recruiter, Email, EmailTracking, EmailStatus, EmailType, User, ContactList, Template, Campaign
from app.importers.base import RecruiterData
from app.timeutils import utcnow

class InUseError(Exception):
    """A row cannot be deleted because others refer to it. The message is safe to show."""


async def _commit_delete(session: AsyncSession, message: str) -> None:
    """Commit a delete; a row that gained a reference meanwhile is still a conflict."""
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise InUseError(message) from exc


_EMAILED = (
    "Contacts that have been emailed cannot be removed, because their send and open "
    "history refers to them. Delete those campaigns first."
)


class RecruiterRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_email(self, email: str, user_id: int) -> Optional[Recruiter]:
        result = await self.session.execute(
            select(Recruiter).where(Recruiter.email == email, Recruiter.user_id == user_id)
        )
        return result.scalars().first()

    async def get_all(self, user_id: int) -> List[Recruiter]:
        result = await self.session.execute(
            select(Recruiter).where(Recruiter.user_id == user_id).order_by(Recruiter.created_at.desc())
        )
        return result.scalars().all()

    async def get_by_id(self, recruiter_id: int, user_id: int) -> Optional[Recruiter]:
        result = await self.session.execute(
            select(Recruiter).where(Recruiter.id == recruiter_id, Recruiter.user_id == user_id)
        )
        return result.scalars().first()

    async def add(self, recruiter: Recruiter) -> Recruiter:
        self.session.add(recruiter)
        await self.session.commit()
        await self.session.refresh(recruiter)
        return recruiter

    async def get_by_contact_list(self, contact_list_id: int, user_id: int) -> List[Recruiter]:
        result = await self.session.execute(
            select(Recruiter)
            .where(Recruiter.contact_list_id == contact_list_id, Recruiter.user_id == user_id)
            .order_by(Recruiter.created_at.desc())
        )
        return result.scalars().all()

class EmailRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, email: Email) -> Email:
        self.session.add(email)
        await self.session.commit()
        await self.session.refresh(email)
        return email

    async def update_status(self, email_id: int, status: EmailStatus) -> Optional[Email]:
        result = await self.session.execute(select(Email).where(Email.id == email_id))
        email_obj = result.scalars().first()
        if email_obj:
            previous_status = email_obj.status
            email_obj.status = status
            if status == EmailStatus.SENT and previous_status != EmailStatus.SENT:
                email_obj.sent_at = utcnow()
            await self.session.commit()
            return email_obj
        return None

    async def get_unopened_emails(self, cutoff_date: datetime.datetime, user_id: int) -> List[Email]:
        result = await self.session.execute(
            select(Email)
            .join(Email.recruiter)
            .where(
                Email.user_id == user_id,
                Email.is_opened == False,  # noqa: E712 (SQL expression)
                Email.status == EmailStatus.SENT,
                Email.created_at < cutoff_date,
                ~Email.recruiter_id.in_(
                    select(Email.recruiter_id)
                    .where(Email.email_type == EmailType.FOLLOW_UP, Email.user_id == user_id)
                )
            )
        )
        return result.scalars().all()

    async def update_opened_status(self, email_id: int, is_opened: bool = True) -> Optional[Email]:
        result = await self.session.execute(select(Email).where(Email.id == email_id))
        email_obj = result.scalars().first()
        if email_obj:
            email_obj.is_opened = is_opened
            await self.session.commit()
            return email_obj
        return None

    async def list_for_campaign_recruiter(
        self, *, user_id: int, campaign_id: int, recruiter_id: int
    ) -> List[Email]:
        """One contact's emails in one campaign, with their open events loaded."""
        result = await self.session.execute(
            select(Email)
            .where(
                Email.user_id == user_id,
                Email.campaign_id == campaign_id,
                Email.recruiter_id == recruiter_id,
            )
            .options(selectinload(Email.tracking_events))
            .order_by(Email.created_at.desc())
        )
        return result.scalars().all()

    async def get_by_id(self, email_id: int) -> Optional[Email]:
        result = await self.session.execute(select(Email).where(Email.id == email_id))
        return result.scalars().first()

    async def get_by_tracking_id(self, tracking_id: str) -> Optional[Email]:
        result = await self.session.execute(select(Email).where(Email.tracking_id == tracking_id))
        return result.scalars().first()

    async def create_for_campaign(
        self,
        *,
        user_id: int,
        campaign_id: int,
        recruiter_id: int,
        subject: str,
        email_type: EmailType,
    ) -> Email:
        email = Email(
            user_id=user_id,
            campaign_id=campaign_id,
            recruiter_id=recruiter_id,
            subject=subject,
            email_type=email_type,
            status=EmailStatus.PENDING,
            tracking_id=str(uuid.uuid4()),
        )
        self.session.add(email)
        await self.session.commit()
        await self.session.refresh(email)
        return email

    async def get_unopened_main_emails_for_campaign(
        self,
        *,
        campaign_id: int,
        user_id: int,
        cutoff_date: datetime.datetime,
    ) -> List[Email]:
        result = await self.session.execute(
            select(Email)
            .where(
                Email.user_id == user_id,
                Email.campaign_id == campaign_id,
                Email.email_type == EmailType.MAIN,
                Email.status == EmailStatus.SENT,
                Email.is_opened == False,  # noqa: E712 (SQL expression)
                Email.created_at < cutoff_date,
            )
        )
        return result.scalars().all()

    async def has_follow_up_for_recruiter_campaign(
        self,
        *,
        user_id: int,
        campaign_id: int,
        recruiter_id: int,
    ) -> bool:
        result = await self.session.execute(
            select(Email.id).where(
                Email.user_id == user_id,
                Email.campaign_id == campaign_id,
                Email.recruiter_id == recruiter_id,
                Email.email_type == EmailType.FOLLOW_UP,
            )
        )
        return result.first() is not None

    async def get_campaign_main_sent_opened_counts(self, *, user_id: int, campaign_id: int) -> tuple[int, int]:
        stmt = select(
            func.count(Email.id).label("sent"),
            func.sum(case((Email.is_opened.is_(True), 1), else_=0)).label("opened"),
        ).where(
            Email.user_id == user_id,
            Email.campaign_id == campaign_id,
            Email.email_type == EmailType.MAIN,
            Email.status == EmailStatus.SENT,
        )
        row = (await self.session.execute(stmt)).one()
        sent = int(row.sent or 0)
        opened = int(row.opened or 0)
        return sent, opened

    async def get_campaign_status_counts(
        self,
        *,
        user_id: int,
        campaign_id: int,
        email_type: EmailType,
    ) -> dict[EmailStatus, int]:
        stmt = (
            select(Email.status.label("status"), func.count(Email.id).label("count"))
            .where(
                Email.user_id == user_id,
                Email.campaign_id == campaign_id,
                Email.email_type == email_type,
            )
            .group_by(Email.status)
        )
        rows = (await self.session.execute(stmt)).all()
        counts = {status: 0 for status in EmailStatus}
        for row in rows:
            counts[EmailStatus(row.status)] = int(row.count or 0)
        return counts

    async def list_campaign_unopened(
        self,
        *,
        user_id: int,
        campaign_id: int,
        cutoff_date: datetime.datetime | None,
        exclude_followed_up: bool,
    ) -> list[tuple[Recruiter, Email]]:
        stmt = (
            select(Recruiter, Email)
            .join(Email, Email.recruiter_id == Recruiter.id)
            .where(
                Recruiter.user_id == user_id,
                Email.user_id == user_id,
                Email.campaign_id == campaign_id,
                Email.email_type == EmailType.MAIN,
                Email.status == EmailStatus.SENT,
                Email.is_opened.is_(False),
            )
            .order_by(Email.created_at.asc())
        )
        if cutoff_date is not None:
            stmt = stmt.where(Email.created_at < cutoff_date)
        if exclude_followed_up:
            # An alias, so the subquery does not correlate with the outer emails.
            follow_up = aliased(Email)
            follow_up_exists = exists(
                select(follow_up.id).where(
                    follow_up.user_id == user_id,
                    follow_up.campaign_id == campaign_id,
                    follow_up.recruiter_id == Recruiter.id,
                    follow_up.email_type == EmailType.FOLLOW_UP,
                )
            )
            stmt = stmt.where(~follow_up_exists)
        rows = (await self.session.execute(stmt)).all()
        return [(r, e) for (r, e) in rows]

class EmailTrackingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, tracking: EmailTracking) -> EmailTracking:
        self.session.add(tracking)
        await self.session.commit()
        await self.session.refresh(tracking)
        return tracking

    async def get_tracking_events(self, email_id: int, user_id: int) -> List[EmailTracking]:
        result = await self.session.execute(
            select(EmailTracking)
            .where(EmailTracking.email_id == email_id, EmailTracking.user_id == user_id)
            .order_by(EmailTracking.opened_at.desc())
        )
        return result.scalars().all()

    async def add_open_event(
        self,
        user_id: int,
        email_id: int,
        user_agent: str | None,
        ip_address: str | None,
    ) -> EmailTracking:
        tracking = EmailTracking(
            user_id=user_id,
            email_id=email_id,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        self.session.add(tracking)
        await self.session.commit()
        await self.session.refresh(tracking)
        return tracking


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, user_id: int) -> Optional[User]:
        """Fetch a user by their integer primary key."""
        result = await self.session.execute(
            select(User).where(User.id == user_id)
        )
        return result.scalars().first()

    async def get_by_google_id(self, google_id: str) -> Optional[User]:
        """Fetch a user by their Google OAuth subject ID."""
        result = await self.session.execute(
            select(User).where(User.google_id == google_id)
        )
        return result.scalars().first()

    async def get_by_email(self, email: str) -> Optional[User]:
        """Fetch a user by email address."""
        result = await self.session.execute(
            select(User).where(User.email == email)
        )
        return result.scalars().first()

    async def upsert(self, google_id: str, email: str, name: str,
                     avatar_url: Optional[str],
                     encrypted_refresh_token: Optional[str]) -> User:
        """Insert or update a user record after OAuth callback."""
        user = await self.get_by_google_id(google_id)
        if user is None:
            user = User(
                google_id=google_id,
                email=email,
                name=name,
                avatar_url=avatar_url,
                gmail_refresh_token=encrypted_refresh_token,
            )
            self.session.add(user)
        else:
            user.email = email
            user.name = name
            user.avatar_url = avatar_url
            if encrypted_refresh_token is not None:
                user.gmail_refresh_token = encrypted_refresh_token
        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def update_settings(self, user_id: int, **fields) -> Optional[User]:
        """Partial update: apply every key/value in fields to the user row, including None."""
        user = await self.get_by_id(user_id)
        if user is None:
            return None
        for key, value in fields.items():
            setattr(user, key, value)
        await self.session.commit()
        await self.session.refresh(user)
        return user


class ContactRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_contact_list(
        self, user_id: int, name: str, source: str
    ) -> ContactList:
        contact_list = ContactList(user_id=user_id, name=name, source=source)
        self.session.add(contact_list)
        await self.session.flush()  # obtain PK without committing the transaction
        return contact_list

    async def bulk_create_recruiters(
        self, contact_list_id: int, user_id: int, contacts: list[RecruiterData]
    ) -> int:
        recruiters = [
            Recruiter(
                name=c.name,
                email=c.email,
                company=c.company,
                user_id=user_id,
                contact_list_id=contact_list_id,
            )
            for c in contacts
        ]
        self.session.add_all(recruiters)
        await self.session.commit()
        return len(recruiters)

    async def list_contact_lists(self, user_id: int) -> List[ContactList]:
        result = await self.session.execute(
            select(ContactList)
            .where(ContactList.user_id == user_id)
            .order_by(ContactList.created_at.desc())
        )
        return result.scalars().all()

    async def get_by_id(self, list_id: int, user_id: int) -> Optional[ContactList]:
        result = await self.session.execute(
            select(ContactList).where(
                ContactList.id == list_id, ContactList.user_id == user_id
            )
        )
        return result.scalars().first()

    async def count_campaigns_using_list(self, list_id: int, user_id: int) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Campaign)
            .where(Campaign.contact_list_id == list_id, Campaign.user_id == user_id)
        )
        return int(result.scalar() or 0)

    async def update_list(
        self,
        list_id: int,
        user_id: int,
        name: str,
        contacts: list[dict],
    ) -> Optional[ContactList]:
        """Rename the list and sync its recruiters in one transaction.

        ``contacts`` is a list of dicts shaped like
        ``{"id": int | None, "name": str, "email": str, "company": str}``.
        Existing recruiters with a matching ``id`` are updated in place;
        entries without an ``id`` are inserted; existing recruiters whose
        ``id`` is not in the incoming set are deleted.
        """
        contact_list = await self.get_by_id(list_id, user_id)
        if contact_list is None:
            return None

        contact_list.name = name

        result = await self.session.execute(
            select(Recruiter).where(
                Recruiter.contact_list_id == list_id,
                Recruiter.user_id == user_id,
            )
        )
        existing = result.scalars().all()
        existing_by_id = {r.id: r for r in existing}

        # Check before changing anything, so a refused edit saves nothing.
        kept = {c.get("id") for c in contacts}
        await self._ensure_not_emailed([rid for rid in existing_by_id if rid not in kept])

        seen_ids: set[int] = set()
        for c in contacts:
            cid = c.get("id")
            if cid is not None and cid in existing_by_id:
                r = existing_by_id[cid]
                r.name = c["name"]
                r.email = c["email"]
                r.company = c["company"]
                seen_ids.add(cid)
            else:
                self.session.add(
                    Recruiter(
                        user_id=user_id,
                        contact_list_id=list_id,
                        name=c["name"],
                        email=c["email"],
                        company=c["company"],
                    )
                )

        for rid, r in existing_by_id.items():
            if rid not in seen_ids:
                await self.session.delete(r)

        await _commit_delete(self.session, _EMAILED)
        await self.session.refresh(contact_list)
        return contact_list

    async def delete_list(self, list_id: int, user_id: int) -> bool:
        contact_list = await self.get_by_id(list_id, user_id)
        if contact_list is None:
            return False
        owned = (Recruiter.contact_list_id == list_id, Recruiter.user_id == user_id)
        await self._ensure_not_emailed(select(Recruiter.id).where(*owned))
        message = "This list is still referred to and cannot be deleted."
        try:
            await self.session.execute(delete(Recruiter).where(*owned))
        except IntegrityError as exc:
            await self.session.rollback()
            raise InUseError(message) from exc
        await self.session.delete(contact_list)
        await _commit_delete(self.session, message)
        return True

    async def _ensure_not_emailed(self, recruiter_ids) -> None:
        emailed = await self.session.scalar(
            select(exists().where(Email.recruiter_id.in_(recruiter_ids)))
        )
        if emailed:
            raise InUseError(_EMAILED)


class TemplateRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self, user_id: int, name: str, type: str,
        subject: str, body_html: str, variables: dict | None
    ) -> Template:
        template = Template(
            user_id=user_id,
            name=name,
            type=type,
            subject=subject,
            body_html=body_html,
            variables=variables,
        )
        self.session.add(template)
        await self.session.commit()
        await self.session.refresh(template)
        return template

    async def get_all(self, user_id: int) -> List[Template]:
        result = await self.session.execute(
            select(Template)
            .where(Template.user_id == user_id)
            .order_by(Template.created_at.desc())
        )
        return result.scalars().all()

    async def get_by_id(self, template_id: int, user_id: int) -> Optional[Template]:
        result = await self.session.execute(
            select(Template).where(Template.id == template_id, Template.user_id == user_id)
        )
        return result.scalars().first()

    async def update(self, template_id: int, user_id: int, **fields) -> Optional[Template]:
        template = await self.get_by_id(template_id, user_id)
        if template is None:
            return None
        for key, value in fields.items():
            if value is not None:
                setattr(template, key, value)
        await self.session.commit()
        await self.session.refresh(template)
        return template

    async def delete(self, template_id: int, user_id: int) -> bool:
        template = await self.get_by_id(template_id, user_id)
        if template is None:
            return False
        in_use = await self.session.scalar(
            select(func.count(Campaign.id)).where(
                Campaign.user_id == user_id,
                or_(
                    Campaign.template_id == template_id,
                    Campaign.follow_up_template_id == template_id,
                ),
            )
        )
        if in_use:
            raise InUseError(
                f"Cannot delete: template is used by {in_use} campaign(s). "
                "Delete them or pick another template first."
            )
        await self.session.delete(template)
        await _commit_delete(self.session, "This template is still in use.")
        return True


class CampaignRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        user_id: int,
        name: str,
        template_id: int,
        contact_list_id: int,
        follow_up_template_id: int | None,
        follow_up_days: int,
        status: str,
        auto_follow_up: bool = False,
    ) -> Campaign:
        campaign = Campaign(
            user_id=user_id,
            name=name,
            template_id=template_id,
            contact_list_id=contact_list_id,
            follow_up_template_id=follow_up_template_id,
            follow_up_days=follow_up_days,
            status=status,
            auto_follow_up=auto_follow_up,
        )
        self.session.add(campaign)
        await self.session.commit()
        await self.session.refresh(campaign)
        return campaign

    async def get_all(self, user_id: int) -> List[Campaign]:
        result = await self.session.execute(
            select(Campaign)
            .where(Campaign.user_id == user_id)
            .order_by(Campaign.created_at.desc())
        )
        return result.scalars().all()

    async def get_by_id(self, campaign_id: int, user_id: int) -> Optional[Campaign]:
        result = await self.session.execute(
            select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user_id)
        )
        return result.scalars().first()

    async def get_by_id_system(self, campaign_id: int) -> Optional[Campaign]:
        """Fetch a campaign by ID with no user_id filter.

        Intended for system/scheduler use only where there is no authenticated
        user context.  All user-facing code should use ``get_by_id`` instead.
        """
        result = await self.session.execute(
            select(Campaign).where(Campaign.id == campaign_id)
        )
        return result.scalars().first()

    async def get_ids_with_follow_up_template(self) -> List[int]:
        """Return the IDs of all campaigns that have a follow-up template set.

        Used by the scheduler to enumerate campaigns to process without
        requiring a user_id filter.
        """
        result = await self.session.execute(
            select(Campaign.id).where(Campaign.follow_up_template_id.isnot(None))
        )
        return [row[0] for row in result.all()]

    async def update(self, campaign_id: int, user_id: int, **fields) -> Optional[Campaign]:
        campaign = await self.get_by_id(campaign_id, user_id)
        if campaign is None:
            return None
        for key, value in fields.items():
            setattr(campaign, key, value)
        await self.session.commit()
        await self.session.refresh(campaign)
        return campaign

    async def delete(self, campaign_id: int, user_id: int) -> bool:
        """Delete a campaign and all of its dependent rows.

        Postgres enforces FK constraints on ``emails.campaign_id`` and
        ``email_tracking.email_id`` (no ``ON DELETE CASCADE`` in the
        schema), so we cascade in the application layer in the right
        order: tracking events, then emails, then the campaign.
        """
        campaign = await self.get_by_id(campaign_id, user_id)
        if campaign is None:
            return False

        email_ids_result = await self.session.execute(
            select(Email.id).where(
                Email.campaign_id == campaign_id,
                Email.user_id == user_id,
            )
        )
        email_ids = [row[0] for row in email_ids_result.all()]

        if email_ids:
            await self.session.execute(
                delete(EmailTracking).where(
                    EmailTracking.email_id.in_(email_ids),
                    EmailTracking.user_id == user_id,
                )
            )
            await self.session.execute(
                delete(Email).where(
                    Email.campaign_id == campaign_id,
                    Email.user_id == user_id,
                )
            )

        await self.session.delete(campaign)
        await self.session.commit()
        return True
