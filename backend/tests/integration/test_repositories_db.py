"""Repository behaviour that mocks cannot show."""
import pytest
from sqlalchemy import func, select

import seed
from app.importers.base import RecruiterData
from app.models import Email, EmailStatus, EmailTracking, EmailType, Recruiter, User
from app.repositories import (
    CampaignRepository,
    ContactRepository,
    EmailRepository,
    RecruiterRepository,
    UserRepository,
)


async def _count(session, model) -> int:
    return (await session.execute(select(func.count(model.id)))).scalar()


@pytest.mark.asyncio
async def test_upsert_creates_then_updates_and_keeps_the_token(session):
    repo = UserRepository(session)

    created = await repo.upsert("g-1", "a@example.com", "A", None, "token")
    updated = await repo.upsert("g-1", "a@example.com", "B", None, None)

    assert updated.id == created.id
    assert updated.name == "B"
    assert updated.gmail_refresh_token == "token"


@pytest.mark.asyncio
async def test_recruiters_are_scoped_to_their_owner(session, user):
    other = await seed.add(session, User(google_id="g-2", email="o@example.com", name="Other"))
    _, (recruiter,) = await seed.contact_list(session, user.id)
    repo = RecruiterRepository(session)

    assert await repo.get_by_id(recruiter.id, user.id) is not None
    assert await repo.get_by_id(recruiter.id, other.id) is None
    assert await repo.get_all(other.id) == []


@pytest.mark.asyncio
async def test_contact_list_can_be_created_edited_and_deleted(session, user):
    repo = ContactRepository(session)
    contacts = await repo.create_contact_list(user.id, "Leads", "TEXT_FILE")
    count = await repo.bulk_create_recruiters(
        contacts.id,
        user.id,
        [
            RecruiterData(name="A", email="a@example.com", company="Acme"),
            RecruiterData(name="B", email="b@example.com", company="Acme"),
        ],
    )
    assert count == 2

    recruiters = RecruiterRepository(session)
    first = await recruiters.get_by_email("a@example.com", user.id)
    await repo.update_list(
        contacts.id,
        user.id,
        "Renamed",
        [
            {"id": first.id, "name": "A2", "email": "a@example.com", "company": "Acme"},
            {"id": None, "name": "C", "email": "c@example.com", "company": "Acme"},
        ],
    )
    rows = await recruiters.get_by_contact_list(contacts.id, user.id)
    assert sorted(row.name for row in rows) == ["A2", "C"]

    assert await repo.delete_list(contacts.id, user.id) is True
    assert await _count(session, Recruiter) == 0


@pytest.mark.asyncio
async def test_email_status_counts_and_sent_at(session, user):
    _, _, recruiter, spring, _ = await seed.sent_campaign(session, user.id, opens=1)
    repo = EmailRepository(session)
    queued = await repo.create_for_campaign(
        user_id=user.id,
        campaign_id=spring.id,
        recruiter_id=recruiter.id,
        subject="Again",
        email_type=EmailType.MAIN,
    )
    assert queued.sent_at is None

    counts = await repo.get_campaign_status_counts(
        user_id=user.id, campaign_id=spring.id, email_type=EmailType.MAIN
    )
    assert counts == {
        EmailStatus.PENDING: 1,
        EmailStatus.SENDING: 0,
        EmailStatus.SENT: 1,
        EmailStatus.FAILED: 0,
    }

    updated = await repo.update_status(queued.id, EmailStatus.SENT)
    assert updated.sent_at is not None
    assert await repo.get_campaign_main_sent_opened_counts(
        user_id=user.id, campaign_id=spring.id
    ) == (2, 1)


@pytest.mark.asyncio
async def test_unopened_list_includes_followed_up_contacts_by_default(session, user):
    _, _, recruiter, spring, sent = await seed.sent_campaign(session, user.id)
    await seed.email(session, user.id, spring.id, recruiter.id, email_type="FOLLOW_UP")

    rows = await EmailRepository(session).list_campaign_unopened(
        user_id=user.id, campaign_id=spring.id, cutoff_date=None, exclude_followed_up=False
    )

    assert [(row.id, email.id) for row, email in rows] == [(recruiter.id, sent.id)]


@pytest.mark.asyncio
async def test_campaign_delete_removes_emails_and_opens(session, user):
    _, _, _, spring, _ = await seed.sent_campaign(session, user.id, opens=2)

    assert await CampaignRepository(session).delete(spring.id, user.id) is True

    assert await _count(session, Email) == 0
    assert await _count(session, EmailTracking) == 0


@pytest.mark.asyncio
async def test_database_cascades_a_campaign_delete(session, user):
    _, _, _, spring, _ = await seed.sent_campaign(session, user.id, opens=1)

    await session.delete(spring)
    await session.commit()

    assert await _count(session, Email) == 0
    assert await _count(session, EmailTracking) == 0
