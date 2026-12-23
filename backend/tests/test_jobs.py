"""The pluggable trigger that gets queued emails sent."""
import asyncio
import base64
import datetime
import json
import secrets

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.services.jobs import CloudTasksJobs, InlineJobs, NoJobs, build_jobs

NOW = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)


async def _until(condition):
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition was never met")


def _never_sleep_ends():
    """A sleep that lasts until it is cancelled, and remembers what was asked."""
    asked = []

    async def sleep(seconds):
        asked.append(seconds)
        await asyncio.Event().wait()

    return asked, sleep


class Batches:
    """Stands in for the sender; each call returns the next scripted result."""

    def __init__(self, *results):
        self.users, self.results, self.gate = [], list(results), None

    async def __call__(self, user_id, stopping):
        self.users.append(user_id)
        if self.gate:
            await self.gate.wait()
        result = self.results.pop(0) if self.results else None
        if isinstance(result, Exception):
            raise result
        return result


async def _no_sweep(jobs):
    return None


def _inline(batches, sweep=_no_sweep, sleep=None):
    asked, never = _never_sleep_ends()
    jobs = InlineJobs(batches, sweep, sweep_interval_seconds=3600, sleep=sleep or never)
    return jobs, asked


@pytest.mark.asyncio
async def test_inline_runs_a_batch_in_the_background():
    batches = Batches()
    jobs, _ = _inline(batches)

    assert await jobs.trigger(7) is True

    await _until(lambda: batches.users == [7])
    await jobs.stop()


@pytest.mark.asyncio
async def test_inline_runs_one_batch_per_user_at_a_time_and_then_once_more():
    batches = Batches()
    batches.gate = asyncio.Event()
    jobs, _ = _inline(batches)

    await jobs.trigger(1)
    await _until(lambda: batches.users == [1])
    await jobs.trigger(1)
    await jobs.trigger(1)
    assert batches.users == [1]

    batches.gate.set()
    await _until(lambda: batches.users == [1, 1])
    await jobs.stop()
    assert batches.users == [1, 1]


@pytest.mark.asyncio
async def test_inline_continues_at_once_or_later_as_the_batch_asks():
    batches = Batches(0, 90.0)
    jobs, asked = _inline(batches)

    await jobs.trigger(1)

    await _until(lambda: asked == [90.0])
    assert batches.users == [1, 1]
    await jobs.stop()


@pytest.mark.asyncio
async def test_inline_retries_a_batch_that_crashed():
    batches = Batches(RuntimeError("database went away"))
    jobs, asked = _inline(batches)

    await jobs.trigger(1)

    await _until(lambda: len(asked) == 1 and asked[0] > 0)
    await jobs.stop()


@pytest.mark.asyncio
async def test_inline_sweeps_at_startup_and_shuts_down_cleanly():
    swept = []

    async def sweep(jobs):
        swept.append(jobs)

    jobs, asked = _inline(Batches(), sweep=sweep)
    await jobs.start()
    await _until(lambda: swept == [jobs] and asked == [3600])

    await jobs.stop()

    assert await jobs.trigger(1) is False
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


@pytest.mark.asyncio
async def test_inline_lets_a_running_batch_finish_on_shutdown():
    finished = []

    async def batch(user_id, stopping):
        await stopping.wait()  # A batch notices the shutdown between emails.
        finished.append(user_id)

    jobs, _ = _inline(batch)
    await jobs.trigger(3)
    await asyncio.sleep(0)

    await jobs.stop()

    assert finished == [3]


def _cloud(handler, token):
    async def access_token():
        return "access"

    return CloudTasksJobs(
        queue="projects/p/locations/l/queues/q",
        target_url="https://app.example.org/",
        job_token=token,
        transport=httpx.MockTransport(handler),
        access_token=access_token,
        clock=lambda: NOW,
    )


@pytest.mark.asyncio
async def test_cloud_tasks_enqueues_an_authenticated_request():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={})

    token = secrets.token_hex(16)
    assert await _cloud(handler, token).trigger(5) is True
    assert await _cloud(handler, token).trigger(5, delay_seconds=60) is True

    assert str(seen[0].url) == (
        "https://cloudtasks.googleapis.com/v2/projects/p/locations/l/queues/q/tasks"
    )
    assert seen[0].headers["authorization"] == "Bearer access"
    task = json.loads(seen[0].content)["task"]
    assert "scheduleTime" not in task
    call = task["httpRequest"]
    assert call["url"] == "https://app.example.org/internal/jobs/send"
    assert call["httpMethod"] == "POST"
    assert call["headers"]["X-Internal-Job-Token"] == token
    assert json.loads(base64.b64decode(call["body"])) == {"user_id": 5}
    assert json.loads(seen[1].content)["task"]["scheduleTime"] == "2026-01-01T00:01:00Z"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["status", "network"])
async def test_cloud_tasks_reports_a_failed_enqueue(failure):
    def handler(request):
        if failure == "network":
            raise httpx.ConnectError("no route")
        return httpx.Response(500)

    assert await _cloud(handler, "t").trigger(1) is False


def _settings(**values):
    return Settings(_env_file=None, **values)


@pytest.mark.asyncio
async def test_none_backend_does_nothing_at_all():
    async def forbidden(*args):
        raise AssertionError("JOB_BACKEND=none must not send or sweep")

    jobs = build_jobs(_settings(job_backend="none"), forbidden, forbidden)
    await jobs.start()
    assert await jobs.trigger(1) is False
    await jobs.stop()
    assert isinstance(jobs, NoJobs)


def test_the_default_backend_is_inline():
    assert isinstance(build_jobs(_settings(), Batches(), _no_sweep), InlineJobs)


def test_cloud_tasks_needs_its_settings():
    with pytest.raises(ValidationError) as error:
        _settings(job_backend="cloud_tasks")

    assert "CLOUD_TASKS_QUEUE" in str(error.value)
    assert "INTERNAL_JOB_TOKEN" in str(error.value)


def test_unknown_backends_are_refused():
    with pytest.raises(ValidationError):
        _settings(job_backend="celery")


def test_a_batch_must_outlast_the_delay_between_sends():
    with pytest.raises(ValidationError):
        _settings(send_delay_seconds=30, send_time_budget_seconds=30)
