"""Company aggregates, checked against real rows."""
import pytest

import seed


@pytest.mark.asyncio
async def test_company_analytics_counts_each_open_once(client, session, user):
    _, _, recruiter, spring, _ = await seed.sent_campaign(session, user.id, opens=3)
    await seed.email(session, user.id, spring.id, recruiter.id, email_type="FOLLOW_UP", opens=2)
    await seed.email(session, user.id, spring.id, recruiter.id)

    listed = (await client.get("/api/company-analytics")).json()["company_analytics"][0]
    details = (await client.get("/api/company/Acme")).json()["company_details"]

    expected = {"total_emails": 3, "opened_emails": 2, "follow_ups": 1, "total_opens": 5}
    for body in (listed, details):
        assert {key: body[key] for key in expected} == expected
        assert body["last_interaction"]
    assert listed["last_interaction"] == details["last_interaction"]
    assert listed["email_statuses"] == "SENT"


@pytest.mark.asyncio
async def test_unknown_company_is_not_found(client):
    assert (await client.get("/api/company/Nowhere")).status_code == 404
