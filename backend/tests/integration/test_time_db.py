"""Stored instants must not depend on the server's time zone."""
import datetime
import time

import pytest
from sqlalchemy import select

import seed
from app.models import EmailTracking
from app.services.auth_service import encrypt_token
from app.services.outbox import Outbox
from app.timeutils import utcnow

UTC = datetime.UTC
# Before this revision rows held naive Pacific wall-clock time.
_BEFORE = "0008"


def test_legacy_rows_keep_their_instant(empty_database, alembic, sql):
    alembic("upgrade", _BEFORE)
    sql(
        "INSERT INTO users (google_id, email, name, created_at) VALUES"
        " ('w', 'w@example.com', 'Winter', '2026-01-15 09:30:00'),"
        " ('s', 's@example.com', 'Summer', '2026-07-15 09:30:00'),"
        " ('n', 'n@example.com', 'None', NULL)"
    )

    alembic("upgrade", "head")

    query = "SELECT created_at FROM users ORDER BY id"
    assert [row[0] for row in sql(query)] == [
        datetime.datetime(2026, 1, 15, 17, 30, tzinfo=UTC),
        datetime.datetime(2026, 7, 15, 16, 30, tzinfo=UTC),
        None,
    ]

    alembic("downgrade", _BEFORE)

    assert [row[0] for row in sql(query)] == [
        datetime.datetime(2026, 1, 15, 9, 30),
        datetime.datetime(2026, 7, 15, 9, 30),
        None,
    ]


def test_every_timestamp_column_has_a_time_zone(migrated_database, sql):
    rows = sql(
        "SELECT table_name, column_name FROM information_schema.columns"
        " WHERE table_schema = 'public' AND data_type = 'timestamp without time zone'"
    )

    assert rows == []


@pytest.fixture(params=["UTC", "America/Los_Angeles"])
def server_time_zone(request, monkeypatch):
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield request.param
    monkeypatch.undo()
    time.tzset()


@pytest.mark.asyncio
@pytest.mark.parametrize("age_seconds, automatic", [(2, True), (60, False)])
async def test_opens_just_after_sending_are_marked_automatic(
    server_time_zone, client, session, user, age_seconds, automatic
):
    _, _, _, _, sent = await seed.sent_campaign(session, user.id)
    sent.sent_at = utcnow() - datetime.timedelta(seconds=age_seconds)
    await session.commit()

    await client.get(f"/track/{user.id}/{sent.tracking_id}.gif")

    assert await session.scalar(select(EmailTracking.likely_automatic)) is automatic


@pytest.mark.asyncio
async def test_cutoff_days_counts_real_time(server_time_zone, client, session, user):
    _, _, _, spring, sent = await seed.sent_campaign(session, user.id)
    url = f"/api/campaigns/{spring.id}/unopened"

    for hours, expected in ((73, 1), (71, 0)):
        sent.created_at = utcnow() - datetime.timedelta(hours=hours)
        await session.commit()
        assert len((await client.get(url, params={"cutoff_days": 3})).json()) == expected


@pytest.mark.asyncio
async def test_sent_at_is_the_current_instant(
    server_time_zone, session, session_factory, user, gmail
):
    user.gmail_refresh_token = encrypt_token("refresh")
    _, _, _, spring, sent = await seed.sent_campaign(session, user.id)
    spring.status = "RUNNING"
    sent.status, sent.sent_at = "PENDING", None
    sent.dedupe_key, sent.body_html = "k", "<p>x</p>"
    await session.commit()

    before = utcnow()
    await Outbox(session_factory, gmail_for=lambda _: gmail).send_batch(user.id)
    await session.refresh(sent)

    assert before <= sent.sent_at <= utcnow()


@pytest.mark.asyncio
async def test_api_datetimes_carry_an_offset(server_time_zone, client, session, user):
    _, contacts, _, spring, _ = await seed.sent_campaign(session, user.id, opens=1)

    values = [
        (await client.get(f"/api/campaigns/{spring.id}")).json()["created_at"],
        (await client.get("/api/templates")).json()[0]["created_at"],
        (await client.get(f"/api/contacts/lists/{contacts.id}")).json()["created_at"],
        (await client.get("/api/analytics")).json()["analytics"][0]["sent_date"],
    ]

    for value in values:
        assert datetime.datetime.fromisoformat(value).utcoffset() is not None, value
