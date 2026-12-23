"""The built-in pixel: it always answers with the image."""
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_session
from app.main import app


@pytest.fixture
def record(monkeypatch):
    mock = AsyncMock()
    monkeypatch.setattr("app.routers.tracking.record_open", mock)
    app.dependency_overrides[get_session] = lambda: None
    yield mock
    app.dependency_overrides.clear()


def _get(path, **headers):
    return TestClient(app, client=("192.0.2.1", 50000)).get(path, headers=headers)


def _assert_image(response):
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/gif"
    assert "no-store" in response.headers["cache-control"]
    assert response.content.startswith(b"GIF89a")


def _event(record):
    return record.await_args.args[1]


def test_the_open_is_passed_on(record):
    _assert_image(_get("/track/7/abc.gif", **{"User-Agent": "Mail"}))

    event = _event(record)
    assert (event.user_id, event.tracking_id, event.user_agent) == (7, "abc", "Mail")
    assert event.ip == "192.0.2.1"
    assert event.event_id is None
    assert event.opened_at.tzinfo


@pytest.mark.parametrize("user_id", [1_000_000_000, 2**31 - 1])
def test_every_id_the_column_holds_is_recorded(record, user_id):
    """The same range the tracker Worker accepts."""
    _assert_image(_get(f"/track/{user_id}/abc.gif"))

    assert _event(record).user_id == user_id


def test_a_database_error_still_returns_the_image(record, caplog):
    record.side_effect = RuntimeError("password=not-to-be-logged")

    _assert_image(_get("/track/7/abc.gif"))

    assert "RuntimeError" in caplog.text
    assert "not-to-be-logged" not in caplog.text


@pytest.mark.parametrize("user_id", ["x", "0", "-1", "2147483648", "99999999999"])
def test_a_malformed_user_id_gets_the_image_and_records_nothing(record, user_id):
    _assert_image(_get(f"/track/{user_id}/abc.gif"))

    record.assert_not_awaited()


@pytest.mark.parametrize(
    "trusted, forwarded, expected",
    [
        (False, "198.51.100.7", "192.0.2.1"),
        (True, "198.51.100.7", "198.51.100.7"),
        # Only the last entry was written by the proxy; the rest is the caller's.
        (True, "10.0.0.1, 2001:db8::7", "2001:db8::7"),
        (True, "not an address", "192.0.2.1"),
        (True, None, "192.0.2.1"),
    ],
)
def test_the_client_address(record, monkeypatch, trusted, forwarded, expected):
    monkeypatch.setattr(settings, "trusted_proxy", trusted)
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}

    _get("/track/7/abc.gif", **headers)

    assert _event(record).ip == expected


def test_compat_pixel_returns_410_deprecated():
    response = TestClient(app).get("/track/pixel?email_id=999")

    assert response.status_code == 410
    assert response.headers["x-deprecated"] == "use /track/{user_id}/{tracking_id}.gif"
