"""The send, progress, follow-up, sweep and internal job endpoints."""
import asyncio
import datetime
import secrets

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import seed
from app.config import settings
from app.models import Campaign, Email, Recruiter
from app.services.auth_service import encrypt_token
from app.services.sweep import run_sweep

OLD = seed.LONG_AGO


@pytest_asyncio.fixture
async def connected(client, session, user):
    user.gmail_refresh_token = encrypt_token("refresh")
    await session.commit()


async def _campaign(session, user_id, *names, **fields):
    intro = await seed.template(session, user_id)
    contacts, recruiters = await seed.contact_list(session, user_id, *names)
    campaign = await seed.campaign(session, user_id, intro.id, contacts.id, **fields)
    return campaign, recruiters


async def _emails(session_factory, **filters):
    async with session_factory() as db:
        return (await db.execute(select(Email).filter_by(**filters))).scalars().all()


@pytest.mark.asyncio
async def test_send_queues_triggers_and_returns_at_once(
    client, session, user, connected, jobs
):
    spring, _ = await _campaign(session, user.id, "Ada L", "Bob S")

    response = await client.post(f"/api/campaigns/{spring.id}/send?delay_seconds=30")

    assert response.status_code == 202
    assert response.json() == {"campaign_id": spring.id, "queued": 2, "skipped": 0}
    assert jobs.triggers == [(user.id, 0)]
    progress = (await client.get(f"/api/campaigns/{spring.id}/send-progress")).json()
    assert progress == {
        "campaign_id": spring.id,
        "status": "RUNNING",
        "total": 2,
        "pending": 2,
        "sending": 0,
        "sent": 0,
        "failed": 0,
        "follow_ups_pending": 0,
        "reason": None,
    }


@pytest.mark.asyncio
async def test_concurrent_clicks_queue_each_person_once(
    client, session, session_factory, user, connected
):
    spring, _ = await _campaign(session, user.id, "Ada L", "Bob S", "Cy Y")

    responses = await asyncio.gather(
        *(client.post(f"/api/campaigns/{spring.id}/send") for _ in range(6))
    )

    assert [r.status_code for r in responses] == [202] * 6
    assert sorted(r.json()["queued"] for r in responses) == [0, 0, 0, 0, 0, 3]
    emails = await _emails(session_factory)
    assert len(emails) == 3 and len({e.recruiter_id for e in emails}) == 3


@pytest.mark.asyncio
async def test_one_email_per_address_whatever_the_case(client, session, user, connected):
    spring, _ = await _campaign(session, user.id, "Ada L")
    for address in ("ADA@example.com", "Ada@Example.com"):
        await seed.add(
            session,
            Recruiter(
                user_id=user.id,
                contact_list_id=spring.contact_list_id,
                name="Ada again",
                email=address,
                company="Acme",
            ),
        )

    assert (await client.post(f"/api/campaigns/{spring.id}/send")).json() == {
        "campaign_id": spring.id,
        "queued": 1,
        "skipped": 2,
    }


@pytest.mark.asyncio
async def test_send_adds_only_people_not_yet_emailed(client, session, user, connected):
    _, contacts, _, spring, _ = await seed.sent_campaign(session, user.id)
    await seed.add(
        session,
        Recruiter(
            user_id=user.id,
            contact_list_id=contacts.id,
            name="New Person",
            email="new@example.com",
            company="Acme",
        ),
    )

    assert (await client.post(f"/api/campaigns/{spring.id}/send")).json() == {
        "campaign_id": spring.id,
        "queued": 1,
        "skipped": 1,
    }


@pytest.mark.asyncio
async def test_send_succeeds_when_the_trigger_fails(client, session, user, connected, jobs):
    spring, _ = await _campaign(session, user.id)
    jobs.broken = True

    assert (await client.post(f"/api/campaigns/{spring.id}/send")).status_code == 202
    assert (await client.get(f"/api/campaigns/{spring.id}")).json()["status"] == "RUNNING"


@pytest.mark.asyncio
async def test_send_checks_everything_before_queueing(
    client, session, session_factory, user
):
    spring, _ = await _campaign(session, user.id)

    disconnected = await client.post(f"/api/campaigns/{spring.id}/send")
    assert disconnected.status_code == 400 and "Gmail" in disconnected.json()["detail"]

    user.gmail_refresh_token = encrypt_token("refresh")
    empty, _ = await seed.contact_list(session, user.id, "Temp P")
    await session.execute(Recruiter.__table__.delete().where(Recruiter.contact_list_id == empty.id))
    spring.contact_list_id = empty.id
    await session.commit()

    assert (await client.post(f"/api/campaigns/{spring.id}/send")).status_code == 400
    assert (await client.post("/api/campaigns/999/send")).status_code == 404
    assert await _emails(session_factory) == []
    assert (await client.get(f"/api/campaigns/{spring.id}")).json()["status"] == "DRAFT"


@pytest.mark.asyncio
async def test_auto_follow_up_is_off_until_chosen(client, session, user):
    intro = await seed.template(session, user.id)
    contacts, _ = await seed.contact_list(session, user.id)
    body = {"name": "A", "template_id": intro.id, "contact_list_id": contacts.id}

    created = (await client.post("/api/campaigns", json=body)).json()
    assert created["auto_follow_up"] is False
    url = f"/api/campaigns/{created['id']}"
    assert (await client.put(url, json={"auto_follow_up": True})).json()["auto_follow_up"]
    assert (await client.put(url, json={"auto_follow_up": None})).status_code == 422
    opted_in = await client.post("/api/campaigns", json={**body, "auto_follow_up": True})
    assert opted_in.json()["auto_follow_up"] is True


async def _followable(session, user_id, **fields):
    """A sent campaign with a follow-up template and one old unopened email."""
    intro, _, recruiter, campaign, _ = await seed.sent_campaign(session, user_id)
    campaign.follow_up_template_id = intro.id
    for key, value in {"status": "COMPLETED", **fields}.items():
        setattr(campaign, key, value)
    await session.commit()
    return campaign, recruiter


@pytest.mark.asyncio
async def test_manual_follow_ups_queue_once_and_send(
    client, session, session_factory, user, connected, outbox, gmail, jobs
):
    spring, _ = await _followable(session, user.id)  # auto_follow_up is off.
    url = f"/api/campaigns/{spring.id}/follow-ups/run?delay_seconds=0"

    first, second = await asyncio.gather(client.post(url), client.post(url))

    assert (first.status_code, second.status_code) == (202, 202)
    assert sorted([first.json()["queued"], second.json()["queued"]]) == [0, 1]
    assert jobs.triggers == [(user.id, 0)]
    progress = (await client.get(f"/api/campaigns/{spring.id}/send-progress")).json()
    assert (progress["follow_ups_pending"], progress["total"]) == (1, 1)

    await outbox.send_batch(user.id)

    assert gmail.recipients == ["ada@example.com"]
    (follow_up,) = await _emails(session_factory, email_type="FOLLOW_UP")
    assert (follow_up.status, follow_up.dedupe_key) == (
        "SENT",
        f"{spring.id}:{follow_up.recruiter_id}:FOLLOW_UP",
    )


@pytest.mark.asyncio
async def test_manual_follow_ups_refuse_what_cannot_be_sent(client, session, user):
    spring, _ = await _followable(session, user.id)
    url = f"/api/campaigns/{spring.id}/follow-ups/run"
    assert "Gmail" in (await client.post(url)).json()["detail"]

    user.gmail_refresh_token = encrypt_token("refresh")
    spring.status = "PAUSED"
    await session.commit()
    assert (await client.post(url)).status_code == 409

    spring.follow_up_template_id = None
    await session.commit()
    assert (await client.post(url)).status_code == 400
    assert (await client.post("/api/campaigns/999/follow-ups/run")).status_code == 404


async def _sweep(session_factory, jobs):
    await run_sweep(session_factory, jobs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "campaign_fields, queued",
    [
        ({"auto_follow_up": True}, 1),
        ({"auto_follow_up": True, "status": "RUNNING"}, 1),
        ({"auto_follow_up": False}, 0),
        ({"auto_follow_up": True, "status": "PAUSED"}, 0),
        ({"auto_follow_up": True, "status": "DRAFT"}, 0),
        ({"auto_follow_up": True, "follow_up_template_id": None}, 0),
        ({"auto_follow_up": True, "follow_up_days": 30000}, 0),
    ],
)
async def test_the_sweep_follows_up_only_where_asked(
    session, session_factory, user, connected, jobs, campaign_fields, queued
):
    await _followable(session, user.id, **campaign_fields)

    await _sweep(session_factory, jobs)
    await _sweep(session_factory, jobs)

    assert len(await _emails(session_factory, email_type="FOLLOW_UP")) == queued
    assert jobs.triggers == [(user.id, 0)] * (2 * queued)


@pytest.mark.asyncio
async def test_the_sweep_skips_opened_and_already_followed_up_contacts(
    session, session_factory, user, connected, jobs
):
    spring, recruiter = await _followable(session, user.id, auto_follow_up=True)
    # An old double send: a second copy that was opened.
    await seed.email(session, user.id, spring.id, recruiter.id, opens=1)

    await _sweep(session_factory, jobs)

    assert await _emails(session_factory, email_type="FOLLOW_UP") == []


@pytest.mark.asyncio
async def test_the_sweep_uses_the_creation_time_of_rows_without_sent_at(
    session, session_factory, user, connected, jobs
):
    await _followable(session, user.id, auto_follow_up=True)
    await session.execute(Email.__table__.update().values(sent_at=None))
    await session.commit()

    await _sweep(session_factory, jobs)

    assert len(await _emails(session_factory, email_type="FOLLOW_UP")) == 1


@pytest.mark.asyncio
async def test_one_broken_campaign_does_not_stop_the_sweep(
    session, session_factory, user, connected, jobs
):
    broken = await seed.template(session, user.id, subject="{% for x in y %}{% endfor %}")
    first, _ = await _followable(session, user.id, auto_follow_up=True)
    first.follow_up_template_id = broken.id
    await session.commit()
    second, _ = await _followable(session, user.id, auto_follow_up=True)

    await _sweep(session_factory, jobs)

    (follow_up,) = await _emails(session_factory, email_type="FOLLOW_UP")
    assert follow_up.campaign_id == second.id


@pytest.mark.asyncio
async def test_the_sweep_recovers_abandoned_sends_and_finishes_campaigns(
    session, session_factory, user, connected, jobs
):
    spring, (ada,) = await _campaign(session, user.id, status="RUNNING")
    long_ago = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)
    await seed.email(
        session,
        user.id,
        spring.id,
        ada.id,
        status="SENDING",
        sent_at=None,
        claimed_at=long_ago,
        dedupe_key="k",
        body_html="<p>x</p>",
    )

    await _sweep(session_factory, jobs)

    (email,) = await _emails(session_factory)
    assert (email.status, email.body_html) == ("FAILED", None)
    async with session_factory() as db:
        assert (await db.get(Campaign, spring.id)).status == "COMPLETED"
    assert jobs.triggers == []


@pytest.fixture
def token(monkeypatch):
    value = secrets.token_hex(16)
    monkeypatch.setattr(settings, "internal_job_token", value)
    return value


def _calls(client, headers=None):
    return [
        client.post("/internal/jobs/send", json={"user_id": 1}, headers=headers),
        client.post("/internal/jobs/sweep", headers=headers),
    ]


@pytest.mark.asyncio
async def test_internal_routes_do_not_exist_without_a_token_setting(
    anonymous_client, monkeypatch
):
    monkeypatch.setattr(settings, "internal_job_token", "")

    for call in _calls(anonymous_client, {"X-Internal-Job-Token": ""}):
        assert (await call).status_code == 404


@pytest.mark.asyncio
async def test_internal_routes_need_the_token(anonymous_client, token):
    for headers in (None, {"X-Internal-Job-Token": token + "x"}, {"X-Internal-Job-Token": "é".encode("latin-1")}):
        for call in _calls(anonymous_client, headers):
            assert (await call).status_code == 401


@pytest.mark.asyncio
async def test_internal_send_and_sweep_run_without_an_origin(
    anonymous_client, session, session_factory, user, connected, token, jobs, monkeypatch, gmail
):
    monkeypatch.setattr(
        "app.services.email_service.GmailService.from_refresh_token", lambda _: gmail
    )
    monkeypatch.setattr(settings, "send_delay_seconds", 0)
    spring, (ada,) = await _campaign(session, user.id)
    anonymous_client.cookies.clear()
    await session.execute(Campaign.__table__.update().values(status="RUNNING"))
    await session.commit()
    await seed.email(
        session,
        user.id,
        spring.id,
        ada.id,
        status="PENDING",
        sent_at=None,
        dedupe_key="k",
        body_html="<p>x</p>",
    )
    headers = {"X-Internal-Job-Token": token}

    swept = await anonymous_client.post("/internal/jobs/sweep", headers=headers)
    assert swept.status_code == 200 and jobs.triggers == [(user.id, 0)]
    sent = await anonymous_client.post(
        "/internal/jobs/send", json={"user_id": user.id}, headers=headers
    )

    assert sent.status_code == 200
    assert gmail.recipients == ["ada@example.com"]


@pytest.mark.asyncio
async def test_job_backend_none_sends_and_sweeps_nothing(
    anonymous_client, session, session_factory, user, connected, token, jobs, monkeypatch
):
    monkeypatch.setattr(settings, "job_backend", "none")
    await _followable(session, user.id, auto_follow_up=True)

    for call in _calls(anonymous_client, {"X-Internal-Job-Token": token}):
        assert (await call).json() == {"skipped": True}

    async with session_factory() as db:
        assert await db.scalar(select(func.count(Email.id))) == 1
    assert jobs.triggers == []
