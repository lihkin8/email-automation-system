"""What the API accepts, and who may refer to what."""
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

import seed
from app.models import Campaign, ContactList, Email, User

CONTACT = {"name": "Ada Lovelace", "email": "ada@example.com", "company": "Acme"}
TEMPLATE = {"name": "Intro", "type": "MAIN", "subject": "Hi", "body_html": "<p>x</p>"}


@pytest.fixture
def stranger(session):
    """Another user who owns a template, a list and a campaign."""

    async def _make():
        other = await seed.add(
            session, User(google_id="google-2", email="other@example.com", name="Other")
        )
        intro = await seed.template(session, other.id)
        contacts, (recruiter,) = await seed.contact_list(session, other.id)
        spring = await seed.campaign(
            session, other.id, intro.id, contacts.id, follow_up_template_id=intro.id
        )
        await seed.email(session, other.id, spring.id, recruiter.id)
        return other, intro, contacts, spring

    return _make


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["template_id", "follow_up_template_id", "contact_list_id"])
async def test_campaigns_cannot_refer_to_another_users_rows(
    client, session, user, stranger, field
):
    _, their_template, their_list, _ = await stranger()
    intro = await seed.template(session, user.id)
    contacts, _ = await seed.contact_list(session, user.id)
    mine = await seed.campaign(session, user.id, intro.id, contacts.id)
    theirs = their_list.id if field == "contact_list_id" else their_template.id
    body = {"name": "Spring", "template_id": intro.id, "contact_list_id": contacts.id}

    for value in (theirs, 999_999):
        created = await client.post("/campaigns", json={**body, field: value})
        updated = await client.put(f"/campaigns/{mine.id}", json={field: value})
        assert (created.status_code, updated.status_code) == (404, 404)

    # Someone else's row and a missing one look the same.
    missing = (await client.post("/campaigns", json={**body, field: 999_999})).json()
    foreign = (await client.post("/campaigns", json={**body, field: theirs})).json()
    assert missing == foreign


@pytest.mark.asyncio
async def test_follow_ups_of_another_users_campaign_cannot_be_run(
    client, session, stranger
):
    other, _, _, spring = await stranger()
    other.gmail_refresh_token = "encrypted"
    await session.commit()

    gmail = AsyncMock()
    with patch("app.services.scheduler_service.GmailService") as gmail_class, patch(
        "app.services.scheduler_service.decrypt_token", return_value="t"
    ):
        gmail_class.from_refresh_token.return_value = gmail
        response = await client.post(
            f"/campaigns/{spring.id}/follow-ups/run", params={"delay_seconds": 0}
        )

    assert response.status_code == 404
    gmail.send_email.assert_not_awaited()
    assert await session.scalar(select(func.count(Email.id))) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        {"status": "RUNNING"},
        {"status": "COMPLETED"},
        {"status": "nonsense"},
        {"follow_up_days": 0},
        {"follow_up_days": 31},
        {"name": ""},
        {"name": "x" * 256},
    ],
)
async def test_invalid_campaign_values_are_rejected(client, session, user, change):
    intro = await seed.template(session, user.id)
    contacts, _ = await seed.contact_list(session, user.id)
    mine = await seed.campaign(session, user.id, intro.id, contacts.id)
    body = {"name": "Spring", "template_id": intro.id, "contact_list_id": contacts.id}

    created = await client.post("/campaigns", json={**body, **change})
    updated = await client.put(f"/campaigns/{mine.id}", json=change)

    assert (created.status_code, updated.status_code) == (422, 422)
    assert await session.scalar(select(func.count(Campaign.id))) == 1


@pytest.mark.asyncio
async def test_clients_may_pause_a_campaign(client, session, user):
    _, _, _, spring, _ = await seed.sent_campaign(session, user.id)

    response = await client.put(f"/campaigns/{spring.id}", json={"status": "PAUSED"})

    assert (response.status_code, response.json()["status"]) == (200, "PAUSED")


@pytest.mark.asyncio
async def test_follow_up_template_can_be_cleared(client, session, user):
    intro = await seed.template(session, user.id)
    contacts, _ = await seed.contact_list(session, user.id)
    mine = await seed.campaign(
        session, user.id, intro.id, contacts.id, follow_up_template_id=intro.id
    )
    url = f"/campaigns/{mine.id}"

    kept = await client.put(url, json={"name": "Renamed"})
    assert kept.json()["follow_up_template_id"] == intro.id

    cleared = await client.put(url, json={"follow_up_template_id": None})
    assert cleared.json()["follow_up_template_id"] is None

    for field in ("name", "template_id", "contact_list_id", "follow_up_days", "status"):
        assert (await client.put(url, json={field: None})).status_code == 422, field


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["send", "follow-ups/run"])
@pytest.mark.parametrize("delay", ["-1", "31", "nan", "inf"])
async def test_send_delay_is_bounded(client, path, delay):
    response = await client.post(f"/campaigns/1/{path}", params={"delay_seconds": delay})

    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", [{"type": "OTHER"}, {"name": ""}, {"name": "x" * 256}, {"name": "a\x00b"},
               {"subject": "x" * 256}, {"body_html": "a\x00b"}]
)
async def test_invalid_template_values_are_rejected(client, change):
    response = await client.post("/templates", json={**TEMPLATE, **change})

    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        {"source": "OTHER"},
        {"list_name": ""},
        {"list_name": "x" * 256},
        {"contacts": [{**CONTACT, "email": "not-an-email"}]},
        {"contacts": [{**CONTACT, "email": "a@example.com, b@example.com"}]},
        {"contacts": [{**CONTACT, "email": "a@example.com\r\nBcc: b@example.com"}]},
        {"contacts": [{**CONTACT, "name": ""}]},
        {"contacts": [{**CONTACT, "company": "x" * 256}]},
        {"contacts": [CONTACT] * 5001},
    ],
)
async def test_invalid_imports_save_nothing(client, session, change):
    body = {"list_name": "Leads", "source": "TEXT_FILE", "contacts": [CONTACT], **change}

    response = await client.post("/contacts", json=body)

    assert response.status_code == 422
    assert await session.scalar(select(func.count(ContactList.id))) == 0


@pytest.mark.asyncio
async def test_list_edits_are_validated(client, session, user):
    contacts, _ = await seed.contact_list(session, user.id)

    response = await client.put(
        f"/contacts/lists/{contacts.id}",
        json={"name": "Leads", "contacts": [{**CONTACT, "email": "nope"}]},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_parsed_contacts_that_cannot_be_saved_are_reported(client):
    content = (
        b"Acme:\nada@example.com - Ada Lovelace\nbad@@example - Bad\n"
        b"jl@example.com - Jean-Luc Picard\n"
    )

    response = await client.post("/contacts/upload", files={"file": ("c.txt", content)})

    body = response.json()
    assert [c["name"] for c in body["contacts"]] == ["Ada Lovelace", "Jean-Luc Picard"]
    assert len(body["errors"]) == 1 and body["errors"][0].startswith("Line 3:")


@pytest.mark.asyncio
async def test_a_file_with_too_many_contacts_is_refused(client):
    content = b"".join(b"a%d@example.com - A\n" % i for i in range(5001))

    response = await client.post("/contacts/upload", files={"file": ("c.txt", content)})

    assert response.status_code == 400
    assert "5000" in response.json()["detail"]
