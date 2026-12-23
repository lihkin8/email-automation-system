"""Unsafe or broken templates through the API."""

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
    created = await client.post("/api/templates", json={**VALID, field: source})
    assert created.status_code == 422
    assert isinstance(created.json()["detail"], str)

    ok = await client.post("/api/templates", json=VALID)
    updated = await client.put(f"/api/templates/{ok.json()['id']}", json={field: source})
    assert updated.status_code == 422


@pytest.mark.asyncio
async def test_oversized_templates_cannot_be_saved(client):
    response = await client.post("/api/templates", json={**VALID, "body_html": "x" * 100_001})

    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("source", [ESCAPE, "{{ broken "])
async def test_stored_bad_template_is_a_clean_error(client, session, user, source, jobs):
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

    preview = await client.get(f"/api/campaigns/{spring.id}/preview")
    assert preview.status_code == 400

    sent = await client.post(f"/api/campaigns/{spring.id}/send")
    followed = await client.post(f"/api/campaigns/{spring.id}/follow-ups/run")

    assert (sent.status_code, followed.status_code) == (400, 400)
    assert jobs.triggers == []
    assert await session.scalar(select(func.count(Email.id))) == 1
    assert (await client.get(f"/api/campaigns/{spring.id}")).json()["status"] == "DRAFT"
