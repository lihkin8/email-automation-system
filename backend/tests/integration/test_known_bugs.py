"""Bugs that only a real database shows. Each asserts the correct behaviour.

The markers are strict and name the current failure, so fixing a bug turns its
test red until the marker is removed.
"""
import pytest
from sqlalchemy.exc import IntegrityError, InvalidRequestError, MissingGreenlet

import seed


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Phase 2: double join inflates total_opens")
@pytest.mark.asyncio
async def test_company_analytics_counts_each_open_once(client, session, user):
    await seed.sent_campaign(session, user.id, opens=3)

    response = await client.get("/company-analytics")

    assert response.json()["company_analytics"][0]["total_opens"] == 3


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Phase 2: double join inflates total_opens")
@pytest.mark.asyncio
async def test_company_details_counts_each_open_once(client, session, user):
    await seed.sent_campaign(session, user.id, opens=3)

    response = await client.get("/company/Acme")

    assert response.json()["company_details"]["total_opens"] == 3


@pytest.mark.xfail(strict=True, raises=MissingGreenlet, reason="Phase 2: lazy load in async code")
@pytest.mark.asyncio
async def test_contact_open_history_lists_the_opens(client, session, user):
    _, _, recruiter, spring, _ = await seed.sent_campaign(session, user.id, opens=2)

    response = await client.get(f"/campaigns/{spring.id}/contacts/{recruiter.id}/opens")

    assert response.status_code == 200
    assert len(response.json()[0]["opens"]) == 2


@pytest.mark.xfail(
    strict=True, raises=InvalidRequestError, reason="Phase 2: exclude_followed_up gives a 500"
)
@pytest.mark.asyncio
async def test_unopened_contacts_can_exclude_followed_up(client, session, user):
    _, _, recruiter, spring, _ = await seed.sent_campaign(session, user.id)
    url = f"/campaigns/{spring.id}/unopened"
    params = {"exclude_followed_up": True}
    assert len((await client.get(url, params=params)).json()) == 1

    await seed.email(session, user.id, spring.id, recruiter.id, email_type="FOLLOW_UP")

    assert (await client.get(url, params=params)).json() == []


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
