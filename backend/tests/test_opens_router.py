"""Who may post to /internal/opens, and what it accepts."""
import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_session
from app.main import app

TOKEN = uuid.uuid4().hex


@pytest.fixture
def record(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr("app.routers.opens.record_open", mock)
    app.dependency_overrides[get_session] = lambda: None
    yield mock
    app.dependency_overrides.clear()


def _post(events, token=TOKEN, **headers):
    if token is not None:
        headers["X-Tracking-Token"] = token
    return TestClient(app).post("/internal/opens", json={"events": events}, headers=headers)


def _event(**fields):
    return {
        "event_id": str(uuid.uuid4()),
        "user_id": 1,
        "tracking_id": str(uuid.uuid4()),
        "opened_at": "2026-01-01T10:00:00.000Z",
        "ip": None,
        "user_agent": None,
        **fields,
    }


def test_the_route_does_not_exist_without_a_token(record, monkeypatch):
    monkeypatch.setattr(settings, "tracking_forward_token", "")

    assert _post([_event()]).status_code == 404
    record.assert_not_awaited()


@pytest.mark.parametrize("given", [None, "", "wrong", "wr\u00f6ng"])
def test_a_wrong_token_is_refused(record, monkeypatch, given):
    monkeypatch.setattr(settings, "tracking_forward_token", TOKEN)
    header = given.encode() if given else given

    assert _post([_event()], token=header).status_code == 401
    record.assert_not_awaited()


def test_the_job_token_is_not_accepted(record, monkeypatch):
    monkeypatch.setattr(settings, "tracking_forward_token", TOKEN)
    monkeypatch.setattr(settings, "internal_job_token", "job-" + TOKEN)

    assert _post([_event()], token="job-" + TOKEN).status_code == 401


def test_another_sites_page_cannot_post(record, monkeypatch):
    monkeypatch.setattr(settings, "tracking_forward_token", TOKEN)

    assert _post([_event()], Origin="https://elsewhere.example").status_code == 403
    assert _post([_event()]).status_code == 200


@pytest.mark.parametrize(
    "events",
    [
        [_event(user_id=0)],
        [_event(event_id="nope")],
        [_event(opened_at="2026-01-01T10:00:00")],  # No time zone.
        [_event(tracking_id="")],
        [_event() for _ in range(101)],
    ],
)
def test_bad_batches_are_refused_whole(record, monkeypatch, events):
    monkeypatch.setattr(settings, "tracking_forward_token", TOKEN)

    assert _post(events).status_code == 422
    record.assert_not_awaited()
