"""Recording opens: from the tracker Worker and from the built-in pixel."""
import asyncio
import datetime
import uuid

import pytest
import seed
from sqlalchemy import func, select

from app.config import settings
from app.models import Email, EmailTracking
from app.services import opens
from app.timeutils import utcnow

SENT_AT = seed.LONG_AGO
HOUR = datetime.timedelta(hours=1)
SECOND = datetime.timedelta(seconds=1)
PROXY_UA = "Mozilla/5.0 (via ggpht.com GoogleImageProxy)"


@pytest.fixture
def token(monkeypatch):
    value = uuid.uuid4().hex
    monkeypatch.setattr(settings, "tracking_forward_token", value)
    return value


@pytest.fixture
def forward(anonymous_client, token):
    """Post events the way the Worker does: no cookie, no Origin."""

    async def post(*events):
        response = await anonymous_client.post(
            "/internal/opens",
            json={"events": list(events)},
            headers={"X-Tracking-Token": token},
        )
        assert response.status_code == 200, response.text
        return response.json()["done"]

    return post


def event(email, opened_at, **fields):
    return {
        "event_id": str(uuid.uuid4()),
        "user_id": email.user_id,
        "tracking_id": email.tracking_id,
        "opened_at": opened_at.isoformat(),
        "ip": "203.0.113.9",
        "user_agent": "Mail",
        **fields,
    }


async def stored(session):
    result = await session.scalars(
        select(EmailTracking)
        .order_by(EmailTracking.opened_at)
        .execution_options(populate_existing=True)
    )
    return result.all()


async def reload(session, email):
    await session.refresh(email)
    return email


async def one_email(session, user, **fields):
    _, _, recruiter, spring, sent = await seed.sent_campaign(session, user.id)
    for name, value in fields.items():
        setattr(sent, name, value)
    await session.commit()
    return sent


@pytest.mark.asyncio
async def test_an_event_is_stored_with_the_workers_time_and_client(forward, session, user):
    sent = await one_email(session, user)
    opened = event(sent, SENT_AT + HOUR)

    assert await forward(opened) == [opened["event_id"]]

    (row,) = await stored(session)
    assert (row.opened_at, row.ip_address, row.user_agent) == (
        SENT_AT + HOUR,
        "203.0.113.9",
        "Mail",
    )
    assert (row.event_id, row.likely_automatic, row.user_id) == (opened["event_id"], False, user.id)
    sent = await reload(session, sent)
    assert sent.is_opened is True
    assert sent.first_opened_at == SENT_AT + HOUR


@pytest.mark.asyncio
async def test_a_retried_event_is_counted_once(forward, session, user):
    sent = await one_email(session, user)
    opened = event(sent, SENT_AT + HOUR)

    await forward(opened)
    assert await forward(opened, opened) == [opened["event_id"]] * 2

    assert len(await stored(session)) == 1


@pytest.mark.asyncio
async def test_concurrent_deliveries_are_counted_once(session_factory, session, user):
    sent = await one_email(session, user)
    same = opens.OpenEvent(
        user_id=user.id,
        tracking_id=sent.tracking_id,
        opened_at=SENT_AT + HOUR,
        event_id=str(uuid.uuid4()),
    )
    near = [
        opens.OpenEvent(
            user_id=user.id,
            tracking_id=sent.tracking_id,
            opened_at=SENT_AT + 2 * HOUR + i * SECOND / 10,
            event_id=str(uuid.uuid4()),
        )
        for i in range(5)
    ]

    async def record(item):
        async with session_factory() as db:
            await opens.record_open(db, item)

    await asyncio.gather(*(record(item) for item in [same] * 5 + near))

    assert len(await stored(session)) == 2


@pytest.mark.asyncio
async def test_opens_within_a_few_seconds_count_once(forward, session, user):
    sent = await one_email(session, user)

    await forward(event(sent, SENT_AT + HOUR), event(sent, SENT_AT + HOUR + 3 * SECOND))
    await forward(event(sent, SENT_AT + HOUR + 30 * SECOND))

    assert len(await stored(session)) == 2


@pytest.mark.parametrize(
    "seconds, user_agent, automatic",
    [
        (2, "Mail", True),
        (20, "Mail", False),
        (20, PROXY_UA, True),
        (60, PROXY_UA, False),  # A real Gmail open also comes through the proxy.
    ],
)
@pytest.mark.asyncio
async def test_opens_right_after_sending_are_kept_but_not_counted(
    forward, client, session, user, seconds, user_agent, automatic
):
    sent = await one_email(session, user)

    await forward(event(sent, SENT_AT + seconds * SECOND, user_agent=user_agent))

    (row,) = await stored(session)
    assert row.likely_automatic is automatic
    sent = await reload(session, sent)
    assert sent.is_opened is (not automatic)
    assert (sent.first_opened_at is None) is automatic

    count = 0 if automatic else 1
    analytics = (await client.get("/api/analytics")).json()["analytics"][0]
    assert (analytics["is_opened"], analytics["open_count"]) == (not automatic, count)
    company = (await client.get("/api/company/Acme")).json()["company_details"]
    assert (company["total_opens"], company["opened_emails"]) == (count, count)
    assert (company["last_interaction"] is None) is automatic
    base = f"/api/campaigns/{sent.campaign_id}"
    assert (await client.get(f"{base}/metrics")).json()["opened_main_count"] == count
    history = (await client.get(f"{base}/contacts/{sent.recruiter_id}/opens")).json()
    assert len(history[0]["opens"]) == count
    assert len((await client.get(f"{base}/unopened")).json()) == 1 - count
    recent = (await client.get("/api/analytics/recent-opens")).json()["recent_opens"]
    assert len(recent) == count


@pytest.mark.asyncio
async def test_an_automatic_open_does_not_swallow_a_real_one(forward, session, user):
    sent = await one_email(session, user)

    await forward(event(sent, SENT_AT + 8 * SECOND), event(sent, SENT_AT + 11 * SECOND))

    assert [row.likely_automatic for row in await stored(session)] == [True, False]


@pytest.mark.parametrize("seconds, automatic", [(3, True), (600, False)])
@pytest.mark.asyncio
async def test_an_open_before_the_send_is_recorded(forward, session, user, seconds, automatic):
    sent = await one_email(
        session, user, status="SENDING", sent_at=None, claimed_at=SENT_AT
    )

    await forward(event(sent, SENT_AT + seconds * SECOND))

    (row,) = await stored(session)
    assert row.likely_automatic is automatic


@pytest.mark.asyncio
async def test_events_out_of_order_keep_the_earliest_first_open(forward, session, user):
    sent = await one_email(session, user)

    await forward(event(sent, SENT_AT + 2 * HOUR))
    await forward(event(sent, SENT_AT + HOUR))
    await forward(event(sent, SENT_AT + HOUR - 2 * SECOND))  # A duplicate, but earlier.

    assert (await reload(session, sent)).first_opened_at == SENT_AT + HOUR - 2 * SECOND


@pytest.mark.asyncio
async def test_absurd_times_are_clamped(forward, session, user):
    sent = await one_email(session, user)
    before = utcnow()

    await forward(event(sent, before + 30 * 24 * HOUR))
    await forward(event(sent, SENT_AT - 30 * 24 * HOUR))

    early, late = await stored(session)
    assert (early.opened_at, early.likely_automatic) == (SENT_AT, True)
    assert before <= late.opened_at <= utcnow()


@pytest.mark.asyncio
async def test_long_and_odd_values_are_cut_to_fit(forward, session, user):
    sent = await one_email(session, user)

    await forward(event(sent, SENT_AT + HOUR, user_agent="a\x00" + "b" * 900, ip="1" * 90))

    (row,) = await stored(session)
    assert row.user_agent == "a" + "b" * 511
    assert len(row.ip_address) == 45


@pytest.mark.asyncio
async def test_unknown_and_mismatched_events_are_acknowledged(forward, session, user):
    sent = await one_email(session, user)
    events = [
        event(sent, SENT_AT + HOUR, tracking_id=str(uuid.uuid4())),
        event(sent, SENT_AT + HOUR, user_id=user.id + 1),
    ]

    assert await forward(*events) == [item["event_id"] for item in events]

    assert await stored(session) == []
    assert (await reload(session, sent)).is_opened is False


@pytest.mark.asyncio
async def test_an_open_of_a_deleted_campaign_is_acknowledged(forward, client, session, user):
    sent = await one_email(session, user)
    opened = event(sent, SENT_AT + HOUR)
    assert (await client.delete(f"/api/campaigns/{sent.campaign_id}")).status_code == 204

    assert await forward(opened) == [opened["event_id"]]
    assert await session.scalar(select(func.count(Email.id))) == 0


@pytest.mark.asyncio
async def test_recent_opens_lists_the_latest_first(forward, client, session, user):
    intro = await seed.template(session, user.id)
    contacts, (ada, grace) = await seed.contact_list(
        session, user.id, "Ada Lovelace", "Grace Hopper"
    )
    spring = await seed.campaign(session, user.id, intro.id, contacts.id)
    first = await seed.email(session, user.id, spring.id, ada.id)
    second = await seed.email(session, user.id, spring.id, grace.id)
    await forward(
        event(first, SENT_AT + HOUR),
        event(first, SENT_AT + 3 * HOUR),
        event(second, SENT_AT + 2 * HOUR),
    )

    body = (await client.get("/api/analytics/recent-opens")).json()["recent_opens"]

    assert [(r["contact_name"], r["company"], r["open_count"]) for r in body] == [
        ("Ada Lovelace", "Acme", 2),
        ("Grace Hopper", "Acme", 1),
    ]
    assert datetime.datetime.fromisoformat(body[0]["last_opened_at"]) == SENT_AT + 3 * HOUR
    assert datetime.datetime.fromisoformat(body[0]["first_opened_at"]) == SENT_AT + HOUR
    limited = await client.get("/api/analytics/recent-opens", params={"limit": 1})
    assert len(limited.json()["recent_opens"]) == 1
    too_many = await client.get("/api/analytics/recent-opens", params={"limit": 101})
    assert too_many.status_code == 422


@pytest.mark.asyncio
async def test_recent_opens_shows_only_the_users_own(forward, client, session, user):
    from app.models import User

    other = await seed.add(session, User(google_id="g-2", email="o@example.com", name="Other"))
    _, _, _, _, theirs = await seed.sent_campaign(session, other.id)
    await forward(event(theirs, SENT_AT + HOUR))

    assert (await client.get("/api/analytics/recent-opens")).json() == {"recent_opens": []}


@pytest.mark.asyncio
async def test_the_built_in_pixel_records_through_the_same_rules(client, session, user):
    sent = await one_email(session, user)
    url = f"/track/{user.id}/{sent.tracking_id}.gif"

    await client.get(url, headers={"User-Agent": "Mail"})
    await client.get(url)

    (row,) = await stored(session)
    assert (row.event_id, row.user_agent, row.likely_automatic) == (None, "Mail", False)
    assert (await reload(session, sent)).first_opened_at == row.opened_at
