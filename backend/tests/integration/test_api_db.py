"""API requests through the ASGI app with real database sessions."""
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select, update

import seed
from app.models import Email
from app.services.auth_service import create_jwt


@pytest.mark.asyncio
async def test_session_cookie_authenticates_against_the_database(anonymous_client, user):
    assert (await anonymous_client.get("/auth/me")).status_code == 401

    anonymous_client.cookies.set("session_token", create_jwt(user.id))
    response = await anonymous_client.get("/auth/me")

    assert response.status_code == 200
    assert response.json()["email"] == user.email


@pytest.mark.asyncio
async def test_template_lifecycle(client):
    created = await client.post(
        "/templates",
        json={"name": "Intro", "type": "MAIN", "subject": "Hi", "body_html": "<p>x</p>"},
    )
    assert created.status_code == 201
    template_id = created.json()["id"]

    updated = await client.put(f"/templates/{template_id}", json={"subject": "Hello"})
    assert updated.json()["subject"] == "Hello"
    assert len((await client.get("/templates")).json()) == 1

    assert (await client.delete(f"/templates/{template_id}")).status_code == 204
    assert (await client.get(f"/templates/{template_id}")).status_code == 404


@pytest.mark.asyncio
async def test_create_send_track_and_delete_a_campaign(client, session, user):
    user.gmail_refresh_token = "encrypted"
    await session.commit()

    template = await client.post(
        "/templates",
        json={"name": "Intro", "type": "MAIN", "subject": "Hi {{ first_name }}", "body_html": "<p>x</p>"},
    )
    contacts = await client.post(
        "/contacts",
        json={
            "list_name": "Leads",
            "source": "TEXT_FILE",
            "contacts": [{"name": "Ada Lovelace", "email": "ada@example.com", "company": "Acme"}],
        },
    )
    campaign = await client.post(
        "/campaigns",
        json={
            "name": "Spring",
            "template_id": template.json()["id"],
            "contact_list_id": contacts.json()["contact_list_id"],
        },
    )
    assert campaign.status_code == 201
    campaign_id = campaign.json()["id"]

    preview = await client.get(f"/campaigns/{campaign_id}/preview")
    assert preview.json()["subject_rendered"] == "Hi Ada"

    gmail = AsyncMock()
    gmail.send_email.return_value = True
    with patch("app.routers.campaigns.GmailService") as gmail_class, patch(
        "app.routers.campaigns.decrypt_token", return_value="refresh-token"
    ):
        gmail_class.from_refresh_token.return_value = gmail
        sent = await client.post(f"/campaigns/{campaign_id}/send", params={"delay_seconds": 0})
    assert sent.json() == {"campaign_id": campaign_id, "sent": 1, "failed": 0}

    progress = (await client.get(f"/campaigns/{campaign_id}/send-progress")).json()
    assert (progress["status"], progress["sent"]) == ("COMPLETED", 1)

    # Move the send into the past so the open is not ignored as automatic.
    await session.execute(update(Email).values(sent_at=seed.LONG_AGO))
    await session.commit()
    tracking_id = (await session.execute(select(Email.tracking_id))).scalar_one()
    pixel = await client.get(f"/track/{user.id}/{tracking_id}.gif")
    assert pixel.status_code == 200
    assert pixel.headers["content-type"] == "image/gif"

    metrics = (await client.get(f"/campaigns/{campaign_id}/metrics")).json()
    assert metrics["opened_main_count"] == 1
    analytics = (await client.get("/analytics")).json()
    assert analytics["analytics"][0]["open_count"] == 1
    assert (await client.get("/companies")).json() == {"companies": ["Acme"]}
    emails = (await client.get("/company/Acme/emails")).json()["company_emails"]
    assert [row["recruiter_name"] for row in emails] == ["Ada Lovelace"]

    assert (await client.delete(f"/campaigns/{campaign_id}")).status_code == 204
    assert (await client.get("/analytics")).json()["pagination"]["total"] == 0


@pytest.mark.asyncio
async def test_unopened_contacts_after_a_cutoff(client, session, user):
    _, _, recruiter, spring, _ = await seed.sent_campaign(session, user.id)

    response = await client.get(f"/campaigns/{spring.id}/unopened", params={"cutoff_days": 3})

    assert [row["recruiter_id"] for row in response.json()] == [recruiter.id]


@pytest.mark.asyncio
async def test_contact_with_emails_can_be_edited(client, session, user):
    _, contacts, recruiter, _, _ = await seed.sent_campaign(session, user.id)

    response = await client.put(
        f"/contacts/lists/{contacts.id}",
        json={
            "name": "Renamed",
            "contacts": [
                {"id": recruiter.id, "name": "Ada King", "email": recruiter.email, "company": "Acme"}
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["contacts"][0]["name"] == "Ada King"


@pytest.mark.asyncio
async def test_list_used_by_a_campaign_is_not_deleted(client, session, user):
    _, contacts, _, _, _ = await seed.sent_campaign(session, user.id)

    response = await client.delete(f"/contacts/lists/{contacts.id}")

    assert response.status_code == 400
    assert (await client.get(f"/contacts/lists/{contacts.id}")).status_code == 200


@pytest.mark.asyncio
async def test_settings_and_onboarding_status(client):
    patched = await client.patch("/users/settings", json={"follow_up_days": 7})
    assert patched.status_code == 200
    assert (await client.get("/users/settings")).json()["follow_up_days"] == 7

    status = (await client.get("/onboarding/status")).json()
    assert status["has_template"] is False
