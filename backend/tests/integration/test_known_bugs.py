"""Bugs that only a real database shows. Each asserts the correct behaviour.

The markers are strict and name the current failure, so fixing a bug turns its
test red until the marker is removed.
"""
import pytest
from sqlalchemy.exc import IntegrityError

import seed


@pytest.mark.xfail(strict=True, raises=IntegrityError, reason="Phase 2: template in use gives a 500")
@pytest.mark.asyncio
async def test_deleting_a_template_in_use_is_a_conflict(client, session, user):
    intro, _, _, _, _ = await seed.sent_campaign(session, user.id)

    response = await client.delete(f"/templates/{intro.id}")

    assert response.status_code == 409
    assert (await client.get(f"/templates/{intro.id}")).status_code == 200


@pytest.mark.xfail(strict=True, raises=IntegrityError, reason="Phase 2: emailed contacts give a 500")
@pytest.mark.asyncio
async def test_deleting_an_emailed_contact_list_is_a_conflict(client, session, user):
    intro, contacts, _, spring, _ = await seed.sent_campaign(session, user.id)
    # Point the campaign at another list, so only the sent email refers to this one.
    other, _ = await seed.contact_list(session, user.id, "Grace Hopper")
    moved = await client.put(f"/campaigns/{spring.id}", json={"contact_list_id": other.id})
    assert moved.status_code == 200

    response = await client.delete(f"/contacts/lists/{contacts.id}")

    assert response.status_code == 409


@pytest.mark.xfail(strict=True, raises=IntegrityError, reason="Phase 2: emailed contacts give a 500")
@pytest.mark.asyncio
async def test_removing_an_emailed_contact_is_a_conflict(client, session, user):
    _, contacts, _, _, _ = await seed.sent_campaign(session, user.id)

    response = await client.put(
        f"/contacts/lists/{contacts.id}", json={"name": "Leads", "contacts": []}
    )

    assert response.status_code == 409
