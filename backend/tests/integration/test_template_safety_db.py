"""Broken templates change nothing, and follow-ups are limited to their owner."""
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

import seed
from app.models import Campaign, Email, User
from app.services.scheduler_service import run_follow_ups_for_campaign

# Renders for everyone except the contact in the middle of the list.
FAILS_FOR_GRACE = "{% if first_name == 'Grace' %}{{ 1 / 0 }}{% endif %}<p>Hi</p>"
ERROR = "Template could not be rendered. Check its subject and body."


@pytest.fixture
def gmail():
    """Stands in for Gmail on both the send and the follow-up paths."""
    service = AsyncMock()
    service.send_email.return_value = True
    with patch("app.routers.campaigns.GmailService") as send_class, patch(
        "app.services.scheduler_service.GmailService"
    ) as follow_up_class, patch(
        "app.routers.campaigns.decrypt_token", return_value="refresh-token"
    ), patch("app.services.scheduler_service.decrypt_token", return_value="refresh-token"):
        send_class.from_refresh_token.return_value = service
        follow_up_class.from_refresh_token.return_value = service
        yield service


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
        session, user_id, intro.id, contacts.id, follow_up_template_id=follow_up.id
    )
    for recruiter in recruiters:
        await seed.email(session, user_id, spring.id, recruiter.id)
    return spring, recruiters


@pytest.mark.asyncio
async def test_send_with_a_broken_template_creates_and_sends_nothing(client, session, user, gmail):
    await _connect_gmail(session, user)
    intro = await seed.template(session, user.id, body_html=FAILS_FOR_GRACE)
    contacts, _ = await seed.contact_list(
        session, user.id, "Ada Lovelace", "Grace Hopper", "Alan Turing"
    )
    spring = await seed.campaign(session, user.id, intro.id, contacts.id)

    response = await client.post(f"/campaigns/{spring.id}/send", params={"delay_seconds": 0})

    assert response.status_code == 400
    assert response.json() == {"detail": ERROR}
    gmail.send_email.assert_not_awaited()
    assert await _emails(session, "MAIN") == []
    await session.refresh(spring)
    assert spring.status == "DRAFT"


@pytest.mark.asyncio
async def test_preview_with_a_broken_template_is_a_bad_request(client, session, user):
    intro = await seed.template(session, user.id, subject="{% if %}")
    contacts, _ = await seed.contact_list(session, user.id)
    spring = await seed.campaign(session, user.id, intro.id, contacts.id)

    response = await client.get(f"/campaigns/{spring.id}/preview")

    assert response.status_code == 400
    assert response.json() == {"detail": ERROR}


@pytest.mark.asyncio
async def test_follow_up_with_a_broken_template_creates_and_sends_nothing(
    client, session, user, gmail
):
    await _connect_gmail(session, user)
    spring, _ = await _campaign_due_for_follow_up(
        session, user.id, FAILS_FOR_GRACE, ("Ada Lovelace", "Grace Hopper", "Alan Turing")
    )

    response = await client.post(
        f"/campaigns/{spring.id}/follow-ups/run", params={"delay_seconds": 0}
    )

    assert response.status_code == 400
    assert response.json() == {"detail": ERROR}
    gmail.send_email.assert_not_awaited()
    assert await _emails(session, "FOLLOW_UP") == []


@pytest.mark.asyncio
async def test_follow_ups_of_another_users_campaign_are_not_found(client, session, gmail):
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
        response = await client.post(
            f"/campaigns/{campaign_id}/follow-ups/run", params={"delay_seconds": 0}
        )
        assert response.status_code == 404
        assert response.json() == {"detail": "Campaign not found"}
    gmail.send_email.assert_not_awaited()
    assert await _emails(session, "FOLLOW_UP") == []


@pytest.mark.asyncio
async def test_scheduler_runs_follow_ups_without_a_signed_in_user(session, user, gmail):
    await _connect_gmail(session, user)
    spring, _ = await _campaign_due_for_follow_up(session, user.id)

    summary = await run_follow_ups_for_campaign(spring.id, session, delay_seconds=0)

    assert (summary["skipped"], summary["queued"], summary["sent"]) == (None, 1, 1)


@pytest.mark.asyncio
async def test_a_contact_emailed_twice_gets_one_follow_up(client, session, user, gmail):
    await _connect_gmail(session, user)
    spring, (recruiter,) = await _campaign_due_for_follow_up(session, user.id)
    await seed.email(session, user.id, spring.id, recruiter.id)

    response = await client.post(
        f"/campaigns/{spring.id}/follow-ups/run", params={"delay_seconds": 0}
    )

    assert response.json()["sent"] == 1
    assert len(await _emails(session, "FOLLOW_UP")) == 1
