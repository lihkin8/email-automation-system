"""Per-campaign contact queries."""
import pytest

import seed


@pytest.mark.asyncio
async def test_contact_open_history_lists_the_opens_of_that_campaign(client, session, user):
    intro, contacts, recruiter, spring, sent = await seed.sent_campaign(session, user.id, opens=2)
    autumn = await seed.campaign(session, user.id, intro.id, contacts.id)
    await seed.email(session, user.id, autumn.id, recruiter.id, opens=1)

    response = await client.get(f"/api/campaigns/{spring.id}/contacts/{recruiter.id}/opens")

    assert response.status_code == 200
    (history,) = response.json()
    assert history["email_id"] == sent.id
    assert len(history["opens"]) == 2


@pytest.mark.asyncio
async def test_unopened_contacts_can_exclude_followed_up(client, session, user):
    _, _, recruiter, spring, _ = await seed.sent_campaign(session, user.id)
    url = f"/api/campaigns/{spring.id}/unopened"
    params = {"exclude_followed_up": True}
    assert len((await client.get(url, params=params)).json()) == 1

    await seed.email(session, user.id, spring.id, recruiter.id, email_type="FOLLOW_UP")

    assert (await client.get(url, params=params)).json() == []
    assert len((await client.get(url)).json()) == 1
