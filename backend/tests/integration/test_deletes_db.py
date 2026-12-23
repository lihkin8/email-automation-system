"""Deleting rows that others still refer to is a conflict, and changes nothing."""
import pytest
from sqlalchemy import func, select

import seed
from app.models import Recruiter


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["template_id", "follow_up_template_id"])
async def test_deleting_a_template_in_use_is_a_conflict(client, session, user, role):
    intro = await seed.template(session, user.id)
    other = await seed.template(session, user.id)
    contacts, _ = await seed.contact_list(session, user.id)
    references = {"template_id": other.id, role: intro.id}
    await seed.campaign(session, user.id, contact_list_id=contacts.id, **references)

    response = await client.delete(f"/api/templates/{intro.id}")

    assert response.status_code == 409
    assert "1 campaign" in response.json()["detail"]
    assert (await client.get(f"/api/templates/{intro.id}")).status_code == 200


@pytest.mark.asyncio
async def test_deleting_an_emailed_contact_list_is_a_conflict(client, session, user):
    _, contacts, _, spring, _ = await seed.sent_campaign(session, user.id)
    # Point the campaign at another list, so only the sent email refers to this one.
    other, _ = await seed.contact_list(session, user.id, "Grace Hopper")
    moved = await client.put(f"/api/campaigns/{spring.id}", json={"contact_list_id": other.id})
    assert moved.status_code == 200

    response = await client.delete(f"/api/contacts/lists/{contacts.id}")

    assert response.status_code == 409
    assert "emailed" in response.json()["detail"]
    assert len((await client.get(f"/api/contacts/lists/{contacts.id}")).json()["contacts"]) == 1


@pytest.mark.asyncio
async def test_removing_an_emailed_contact_is_a_conflict_and_saves_nothing(
    client, session, user
):
    _, contacts, _, _, _ = await seed.sent_campaign(session, user.id)

    response = await client.put(
        f"/api/contacts/lists/{contacts.id}",
        json={
            "name": "Renamed",
            "contacts": [{"name": "New", "email": "new@example.com", "company": "Acme"}],
        },
    )

    assert response.status_code == 409
    saved = (await client.get(f"/api/contacts/lists/{contacts.id}")).json()
    assert saved["name"] == "Leads"
    assert [c["name"] for c in saved["contacts"]] == ["Ada Lovelace"]
    assert await session.scalar(select(func.count(Recruiter.id))) == 1


@pytest.mark.asyncio
async def test_a_contact_never_emailed_can_be_removed(client, session, user):
    contacts, _ = await seed.contact_list(session, user.id)

    response = await client.put(
        f"/api/contacts/lists/{contacts.id}", json={"name": "Leads", "contacts": []}
    )

    assert response.status_code == 200
    assert response.json()["contacts"] == []


@pytest.mark.asyncio
async def test_everything_can_be_deleted_once_the_campaign_is(client, session, user):
    intro, contacts, _, spring, _ = await seed.sent_campaign(session, user.id, opens=1)

    for url in (f"/api/campaigns/{spring.id}", f"/api/templates/{intro.id}",
                f"/api/contacts/lists/{contacts.id}"):
        assert (await client.delete(url)).status_code == 204, url
