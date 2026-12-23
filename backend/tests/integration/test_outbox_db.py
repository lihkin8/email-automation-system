"""Queueing and sending against a real database, with a fake Gmail."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select

import seed
from app.models import Campaign, Email, Recruiter
from app.services.auth_service import encrypt_token
from app.services.email_service import (
    GmailAuthError,
    GmailDeliveryUnknownError,
    GmailRejectedError,
    GmailRetryableError,
)

NAMES = ("Ada Lovelace", "Bob Stone", "Cy Young")
ADA, BOB, CY = "ada@example.com", "bob@example.com", "cy@example.com"


@pytest_asyncio.fixture
async def spring(client, session, user):
    """A campaign with three contacts, ready to send."""
    user.gmail_refresh_token = encrypt_token("refresh")
    await session.commit()
    intro = await seed.template(session, user.id)
    contacts, _ = await seed.contact_list(session, user.id, *NAMES)
    return await seed.campaign(session, user.id, intro.id, contacts.id)


@pytest.fixture
def queue(client, spring):
    async def send():
        response = await client.post(f"/api/campaigns/{spring.id}/send")
        assert response.status_code == 202, response.text
        return response.json()

    return send


@pytest.fixture
def rows(session_factory):
    """The queued emails by recipient address, read afresh."""

    async def read():
        async with session_factory() as db:
            found = await db.execute(
                select(Recruiter.email, Email).join(Email).order_by(Email.id)
            )
            return {address: email for address, email in found.all()}

    return read


@pytest.fixture
def campaign_row(session_factory, spring):
    async def read():
        async with session_factory() as db:
            return await db.get(Campaign, spring.id)

    return read


async def _drain(outbox, user_id, clock, limit=50):
    """Run batches, moving time on, until the queue asks for no more."""
    for _ in range(limit):
        retry_in = await outbox.send_batch(user_id)
        if retry_in is None:
            return
        clock.advance(seconds=retry_in)
    raise AssertionError("the queue never drained")


@pytest.mark.asyncio
async def test_sends_each_queued_email_once_with_a_delay_between(
    queue, outbox, user, gmail, clock, rows, campaign_row
):
    assert await queue() == {"campaign_id": 1, "queued": 3, "skipped": 0}
    assert gmail.attempts == []

    assert await outbox.send_batch(user.id) is None

    assert sorted(gmail.recipients) == [ADA, BOB, CY]
    assert clock.slept == [2, 2]
    sent = await rows()
    assert {e.status for e in sent.values()} == {"SENT"}
    assert all(e.sent_at and e.body_html is None and e.attempts == 1 for e in sent.values())
    assert (await campaign_row()).status == "COMPLETED"
    _, subject, body, _ = gmail.attempts[gmail.recipients.index(ADA)]
    assert subject == "Hello Ada"
    assert f"/track/{user.id}/{sent[ADA].tracking_id}.gif" in body


@pytest.mark.asyncio
async def test_the_resume_is_fetched_once_per_batch(queue, outbox, user, session, gmail):
    user.resume_url, user.resume_filename = "resumes/1/cv.pdf", "CV.pdf"
    await session.commit()
    await queue()
    attachment = ("CV.pdf", b"%PDF", "application/pdf")

    with patch(
        "app.services.storage.resume_attachment", new=AsyncMock(return_value=attachment)
    ) as fetch:
        await outbox.send_batch(user.id)

    fetch.assert_awaited_once()
    assert [attempt[3] for attempt in gmail.attempts] == [[attachment]] * 3


@pytest.mark.asyncio
async def test_nothing_is_sent_without_the_resume(queue, outbox, user, session, gmail, rows):
    user.resume_url = "resumes/1/cv.pdf"
    await session.commit()
    await queue()

    with patch(
        "app.services.storage.resume_attachment", new=AsyncMock(side_effect=OSError("down"))
    ):
        retry_in = await outbox.send_batch(user.id)

    assert gmail.attempts == [] and retry_in > 0
    assert all("resume" in e.last_error and e.attempts == 0 for e in (await rows()).values())


@pytest.mark.asyncio
async def test_a_row_is_committed_as_sending_before_gmail_is_called(
    queue, outbox, user, gmail, rows
):
    seen = []

    async def look(to):
        seen.append((await rows())[to])

    gmail.during_send = look
    await queue()

    await outbox.send_batch(user.id)

    assert [(e.status, e.attempts, e.claimed_at is not None) for e in seen] == [
        ("SENDING", 1, True)
    ] * 3


@pytest.mark.asyncio
async def test_pausing_stops_before_the_next_email(
    queue, outbox, user, gmail, client, spring, rows, campaign_row
):
    async def pause(to):
        await client.put(f"/api/campaigns/{spring.id}", json={"status": "PAUSED"})

    gmail.during_send = pause
    await queue()

    assert await outbox.send_batch(user.id) is None

    assert len(gmail.attempts) == 1
    assert sorted(e.status for e in (await rows()).values()) == ["PENDING", "PENDING", "SENT"]
    assert (await campaign_row()).status == "PAUSED"

    gmail.during_send = None
    assert (await queue())["queued"] == 0  # Resuming adds nothing new.
    await outbox.send_batch(user.id)
    assert sorted(gmail.recipients) == [ADA, BOB, CY]


@pytest.mark.asyncio
async def test_two_workers_never_send_at_the_same_time(queue, outbox, user, gmail, clock):
    second = []

    async def compete(to):
        second.append(await outbox.send_batch(user.id))

    gmail.during_send = compete
    await queue()

    await outbox.send_batch(user.id)

    assert sorted(gmail.recipients) == [ADA, BOB, CY]
    # Each looks again later, in case the busy sender dies, even on the last email.
    assert all(retry_in > 0 for retry_in in second)


@pytest.mark.asyncio
async def test_concurrent_workers_send_each_email_once(queue, outbox, user, gmail, clock):
    async def slow(to):
        await asyncio.sleep(0)

    gmail.during_send = slow
    await queue()

    await asyncio.gather(*(outbox.send_batch(user.id) for _ in range(5)))
    await _drain(outbox, user.id, clock)

    assert sorted(gmail.recipients) == [ADA, BOB, CY]


@pytest.mark.asyncio
async def test_the_delay_holds_across_batches(queue, outbox, user, clock, gmail):
    await queue()
    outbox.budget_seconds = 1

    assert await outbox.send_batch(user.id) == 0
    assert await outbox.send_batch(user.id) == 0

    # The wait did not fit the budget, so the second batch sent nothing.
    assert (clock.slept, len(gmail.attempts)) == ([], 1)
    clock.advance(seconds=2)
    assert await outbox.send_batch(user.id) == 0
    assert len(gmail.attempts) == 2


@pytest.mark.asyncio
async def test_a_batch_stops_when_its_time_is_up(queue, outbox, user, gmail, clock):
    async def take_a_minute(to):
        clock.advance(seconds=60)

    gmail.during_send = take_a_minute
    outbox.budget_seconds = 100
    await queue()

    assert await outbox.send_batch(user.id) == 0
    assert len(gmail.attempts) == 2
    assert await outbox.send_batch(user.id) is None
    assert len(gmail.attempts) == 3


@pytest.mark.asyncio
async def test_shutdown_stops_between_emails(queue, outbox, user, gmail):
    stopping = asyncio.Event()

    async def stop(to):
        stopping.set()

    gmail.during_send = stop
    await queue()

    assert await outbox.send_batch(user.id, stopping) == 0  # The rest is due now.
    assert len(gmail.attempts) == 1


@pytest.mark.asyncio
async def test_a_worker_killed_mid_send_never_leads_to_a_duplicate(
    queue, outbox, user, gmail, clock, rows, campaign_row
):
    gmail.failures = [asyncio.CancelledError()]  # Killed between claim and result.
    await queue()
    with pytest.raises(asyncio.CancelledError):
        await outbox.send_batch(user.id)
    (killed,) = gmail.recipients
    assert (await rows())[killed].status == "SENDING"

    # While the claim is fresh it may still be sending, so nobody else starts.
    assert await outbox.send_batch(user.id) > 0
    assert len(gmail.attempts) == 1

    clock.advance(minutes=11)
    await outbox.send_batch(user.id)

    lost = (await rows())[killed]
    assert (lost.status, lost.body_html) == ("FAILED", None)
    assert lost.last_error.startswith("Delivery unknown")
    assert sorted(gmail.recipients) == [ADA, BOB, CY]
    assert (await queue())["queued"] == 0  # Not even when send is pressed again.
    assert len(gmail.attempts) == 3
    assert (await campaign_row()).status == "COMPLETED"


@pytest.mark.asyncio
async def test_a_claim_abandoned_on_the_last_email_is_looked_at_again(
    queue, outbox, user, gmail, clock, campaign_row
):
    gmail.failures = [None, None, asyncio.CancelledError()]
    await queue()
    with pytest.raises(asyncio.CancelledError):
        await outbox.send_batch(user.id)

    retry_in = await outbox.send_batch(user.id)  # What the job runner does next.
    clock.advance(seconds=retry_in)
    assert await outbox.send_batch(user.id) is None

    assert len(gmail.attempts) == 3
    assert (await campaign_row()).status == "COMPLETED"


@pytest.mark.asyncio
async def test_emails_from_before_the_queue_are_never_sent(
    queue, outbox, user, session, spring, gmail, rows
):
    ada = (await session.execute(select(Recruiter).where(Recruiter.email == ADA))).scalar_one()
    await seed.email(session, user.id, spring.id, ada.id, status="PENDING", sent_at=None)

    assert await queue() == {"campaign_id": spring.id, "queued": 2, "skipped": 1}
    await outbox.send_batch(user.id)

    assert sorted(gmail.recipients) == [BOB, CY]


@pytest.mark.asyncio
async def test_rate_limits_back_off_and_then_retry(
    queue, outbox, user, gmail, clock, rows, campaign_row, client, spring
):
    gmail.failures = [GmailRetryableError("Gmail rate limit reached.")]
    await queue()

    retry_in = await outbox.send_batch(user.id)

    assert len(gmail.attempts) == 1 and 15 <= retry_in <= 30
    waiting = await rows()
    assert {e.status for e in waiting.values()} == {"PENDING"}
    progress = (await client.get(f"/api/campaigns/{spring.id}/send-progress")).json()
    assert "rate limit" in progress["reason"]
    assert await outbox.send_batch(user.id) == pytest.approx(retry_in)
    assert len(gmail.attempts) == 1

    await _drain(outbox, user.id, clock)
    assert len(gmail.attempts) == 4
    done = await rows()
    assert {(e.status, e.last_error) for e in done.values()} == {("SENT", None)}
    assert (await campaign_row()).status == "COMPLETED"


@pytest.mark.asyncio
async def test_backoff_grows_and_honours_retry_after(queue, outbox, user, gmail, clock):
    gmail.failures = [GmailRetryableError("limited") for _ in range(3)]
    await queue()

    delays = []
    for _ in range(3):
        delays.append(await outbox.send_batch(user.id))
        clock.advance(seconds=delays[-1])

    assert 15 <= delays[0] <= 30
    assert 30 <= delays[1] <= 60
    assert 60 <= delays[2] <= 120
    gmail.failures = [GmailRetryableError("limited", retry_after=900)]
    assert await outbox.send_batch(user.id) == pytest.approx(900)


@pytest.mark.asyncio
async def test_the_daily_quota_waits_hours_without_using_up_attempts(
    queue, outbox, user, gmail, clock, rows
):
    gmail.failures = [GmailRetryableError("Daily limit.", daily_quota=True) for _ in range(9)]
    await queue()

    for _ in range(9):
        retry_in = await outbox.send_batch(user.id)
        assert retry_in >= 4 * 3600
        clock.advance(seconds=retry_in)

    assert {e.status for e in (await rows()).values()} == {"PENDING"}
    assert {e.attempts for e in (await rows()).values()} == {0}


@pytest.mark.asyncio
async def test_retrying_gives_up_after_the_last_attempt_but_send_can_requeue_it(
    queue, outbox, user, gmail, clock, rows
):
    gmail.failures = [GmailRetryableError("limited") for _ in range(6)]
    await queue()

    await _drain(outbox, user.id, clock)

    first = (await rows())[gmail.recipients[0]]
    assert (first.status, first.attempts) == ("FAILED", 6)
    assert first.body_html is not None
    assert (await queue())["queued"] == 1


@pytest.mark.asyncio
async def test_a_rejected_email_fails_alone_and_can_be_queued_again(
    queue, outbox, user, gmail, rows, campaign_row
):
    gmail.failures = [None, GmailRejectedError("Gmail rejected this email (status 400).")]
    await queue()

    await outbox.send_batch(user.id)

    bad = gmail.recipients[1]
    assert {a: e.status for a, e in (await rows()).items()} == {
        a: "FAILED" if a == bad else "SENT" for a in (ADA, BOB, CY)
    }
    assert "status 400" in (await rows())[bad].last_error
    assert (await campaign_row()).status == "COMPLETED"

    assert (await queue())["queued"] == 1
    assert (await campaign_row()).status == "RUNNING"
    await outbox.send_batch(user.id)
    assert gmail.recipients[3:] == [bad]
    assert (await rows())[bad].status == "SENT"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", [GmailDeliveryUnknownError("?"), TimeoutError(), RuntimeError("anything")]
)
async def test_an_ambiguous_failure_is_never_sent_again(
    queue, outbox, user, gmail, rows, failure
):
    gmail.failures = [failure]
    await queue()

    await outbox.send_batch(user.id)

    lost = (await rows())[gmail.recipients[0]]
    assert (lost.status, lost.body_html) == ("FAILED", None)
    assert lost.last_error.startswith("Delivery unknown")
    assert (await queue())["queued"] == 0
    assert len(gmail.attempts) == 3


@pytest.mark.asyncio
async def test_repeated_ambiguous_failures_stop_the_batch(
    queue, outbox, user, gmail, rows, session, spring
):
    for name in ("Di Fox", "Ed Ray"):
        session.add(
            Recruiter(
                user_id=user.id,
                contact_list_id=spring.contact_list_id,
                name=name,
                email=f"{name.split()[0].lower()}@example.com",
                company="Acme",
            )
        )
    await session.commit()
    gmail.failures = [GmailDeliveryUnknownError("?") for _ in range(5)]
    await queue()

    assert await outbox.send_batch(user.id) > 0

    assert len(gmail.attempts) == 3
    assert sorted(e.status for e in (await rows()).values()) == ["FAILED"] * 3 + ["PENDING"] * 2


@pytest.mark.asyncio
async def test_a_revoked_grant_pauses_instead_of_failing_everyone(
    queue, outbox, user, gmail, rows, client, spring
):
    gmail.failures = [GmailAuthError("revoked")]
    await queue()

    assert await outbox.send_batch(user.id) is None

    assert len(gmail.attempts) == 1
    assert {(e.status, e.attempts) for e in (await rows()).values()} == {("PENDING", 0)}
    progress = (await client.get(f"/api/campaigns/{spring.id}/send-progress")).json()
    assert progress["status"] == "PAUSED"
    assert "Reconnect Gmail" in progress["reason"]

    await queue()  # Resume.
    await outbox.send_batch(user.id)
    assert {e.status for e in (await rows()).values()} == {"SENT"}


@pytest.mark.asyncio
async def test_disconnected_gmail_pauses_the_queue(queue, outbox, user, session, campaign_row):
    await queue()
    user.gmail_refresh_token = None
    await session.commit()

    assert await outbox.send_batch(user.id) is None

    paused = await campaign_row()
    assert paused.status == "PAUSED" and "Reconnect Gmail" in paused.pause_reason
