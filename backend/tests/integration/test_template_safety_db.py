"""Broken templates queue nothing, and follow-ups are limited to their owner."""
import pytest
from sqlalchemy import func, select

import seed
from app.models import Campaign, Email, User

# Passes validation, but comparing an unknown value fails while rendering it.
FAILS_FOR_GRACE = "{% if first_name == 'Grace' %}{{ nope > 1 }}{% endif %}<p>Hi</p>"
ERROR = "This template could not be rendered."


async def _connect_gmail(session, user):
    user.gmail_refresh_token = "encrypted"
    await session.commit()


async def _emails(session, email_type):
    rows = await session.execute(select(Email).where(Email.email_type == email_type))
    return rows.scalars().all()


async def _campaign_due_for_follow_up(session, user_id, body="<p>Again</p>", names=("Ada Lovelace",)):
    intro = await seed.template(session, user_id)
    follow_up = await seed.template(session, user_id, type="FOLLOW_UP", body_html=body)
    contacts, recruiters = await seed.contact_list(session, user_id, *names)
    spring = await seed.campaign(
        session,
        user_id,
        intro.id,
        contacts.id,
        follow_up_template_id=follow_up.id,
        status="COMPLETED",
    )
    for recruiter in recruiters:
        await seed.email(session, user_id, spring.id, recruiter.id)
    return spring, recruiters


@pytest.mark.asyncio
async def test_send_with_a_broken_template_queues_nothing(client, session, user, jobs):
    await _connect_gmail(session, user)
    intro = await seed.template(session, user.id, body_html=FAILS_FOR_GRACE)
    contacts, _ = await seed.contact_list(
        session, user.id, "Ada Lovelace", "Grace Hopper", "Alan Turing"
    )
    spring = await seed.campaign(session, user.id, intro.id, contacts.id)

    response = await client.post(f"/api/campaigns/{spring.id}/send")

    assert response.status_code == 400
    assert response.json()["detail"].startswith(ERROR)
    assert jobs.triggers == []
    assert await _emails(session, "MAIN") == []
    await session.refresh(spring)
    assert spring.status == "DRAFT"


@pytest.mark.asyncio
async def test_follow_up_with_a_broken_template_queues_nothing(client, session, user, jobs):
    await _connect_gmail(session, user)
    spring, _ = await _campaign_due_for_follow_up(
        session, user.id, FAILS_FOR_GRACE, ("Ada Lovelace", "Grace Hopper", "Alan Turing")
    )

    response = await client.post(f"/api/campaigns/{spring.id}/follow-ups/run")

    assert response.status_code == 400
    assert response.json()["detail"].startswith(ERROR)
    assert jobs.triggers == []
    assert await _emails(session, "FOLLOW_UP") == []
    await session.refresh(spring)
    assert spring.status == "COMPLETED"


@pytest.mark.asyncio
async def test_follow_ups_of_another_users_campaign_are_not_found(client, session, jobs):
    other = await seed.add(
        session,
        User(
            google_id="google-2",
            email="other@example.com",
            name="Other",
            gmail_refresh_token="encrypted",
        ),
    )
    theirs, _ = await _campaign_due_for_follow_up(session, other.id)
    without_follow_up = await seed.campaign(
        session, other.id, theirs.template_id, theirs.contact_list_id
    )
    missing_id = (await session.execute(select(func.max(Campaign.id)))).scalar_one() + 1

    for campaign_id in (theirs.id, without_follow_up.id, missing_id):
        response = await client.post(f"/api/campaigns/{campaign_id}/follow-ups/run")
        assert response.status_code == 404
        assert response.json() == {"detail": "Campaign not found"}
    assert jobs.triggers == []
    assert await _emails(session, "FOLLOW_UP") == []


@pytest.mark.asyncio
async def test_a_contact_emailed_twice_gets_one_follow_up(client, session, user):
    await _connect_gmail(session, user)
    spring, (recruiter,) = await _campaign_due_for_follow_up(session, user.id)
    await seed.email(session, user.id, spring.id, recruiter.id)

    response = await client.post(f"/api/campaigns/{spring.id}/follow-ups/run")

    assert response.json()["queued"] == 1
    assert len(await _emails(session, "FOLLOW_UP")) == 1
