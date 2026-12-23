"""Unsafe or broken templates through the API."""
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

import seed
from app.models import Email

ESCAPE = "{{ cycler.__init__.__globals__.os.popen('id').read() }}"
VALID = {"name": "Intro", "type": "MAIN", "subject": "Hi", "body_html": "<p>x</p>"}


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["subject", "body_html"])
@pytest.mark.parametrize("source", [ESCAPE, "{{ broken "])
async def test_unsafe_or_broken_templates_cannot_be_saved(client, field, source):
    created = await client.post("/templates", json={**VALID, field: source})
    assert created.status_code == 422
    assert isinstance(created.json()["detail"], str)

    ok = await client.post("/templates", json=VALID)
    updated = await client.put(f"/templates/{ok.json()['id']}", json={field: source})
    assert updated.status_code == 422


@pytest.mark.asyncio
async def test_oversized_templates_cannot_be_saved(client):
    response = await client.post("/templates", json={**VALID, "body_html": "x" * 100_001})

    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("source", [ESCAPE, "{{ broken "])
async def test_stored_bad_template_is_a_clean_error(client, session, user, source):
    """Rows saved before validation existed must not run or give a 500."""
    user.gmail_refresh_token = "encrypted"
    await session.commit()
    intro = await seed.template(session, user.id, body_html=source)
    contacts, (recruiter,) = await seed.contact_list(session, user.id)
    spring = await seed.campaign(
        session, user.id, intro.id, contacts.id, follow_up_template_id=intro.id
    )
    # One old unopened email, so the follow-up run has something to render.
    await seed.email(session, user.id, spring.id, recruiter.id)

    preview = await client.get(f"/campaigns/{spring.id}/preview")
    assert preview.status_code == 400

    gmail = AsyncMock()
    with patch("app.routers.campaigns.GmailService") as send_gmail, patch(
        "app.services.scheduler_service.GmailService"
    ) as follow_gmail, patch("app.routers.campaigns.decrypt_token", return_value="t"), patch(
        "app.services.scheduler_service.decrypt_token", return_value="t"
    ):
        send_gmail.from_refresh_token.return_value = gmail
        follow_gmail.from_refresh_token.return_value = gmail
        sent = await client.post(f"/campaigns/{spring.id}/send", params={"delay_seconds": 0})
        followed = await client.post(
            f"/campaigns/{spring.id}/follow-ups/run", params={"delay_seconds": 0}
        )

    assert (sent.status_code, followed.status_code) == (400, 400)
    gmail.send_email.assert_not_awaited()
    assert await session.scalar(select(func.count(Email.id))) == 1
    assert (await client.get(f"/campaigns/{spring.id}")).json()["status"] == "DRAFT"
