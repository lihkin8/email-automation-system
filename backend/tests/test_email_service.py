"""The Gmail client: what it sends, and what each kind of failure means."""
import base64
import email
import json
import logging
import secrets
from urllib.parse import parse_qs

import httpx
import pytest

from app.services.email_service import (
    GmailAuthError,
    GmailDeliveryUnknownError,
    GmailRejectedError,
    GmailRetryableError,
    GmailService,
)


class Google:
    """A MockTransport for the token and send endpoints."""

    def __init__(self, *send_results, token_result=None):
        self.send_results = list(send_results)
        self.token_result = token_result
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if request.url.host == "oauth2.googleapis.com":
            result = self.token_result
            if result is None:
                result = httpx.Response(200, json={"access_token": secrets.token_hex(8)})
        else:
            result = self.send_results.pop(0) if self.send_results else httpx.Response(200)
        if isinstance(result, Exception):
            raise result
        return result

    @property
    def sends(self):
        return [r for r in self.requests if r.url.host == "gmail.googleapis.com"]


def _gmail(google):
    return GmailService("refresh", transport=httpx.MockTransport(google))


async def _send(google, **kwargs):
    gmail = _gmail(google)
    try:
        await gmail.send_email("ada@example.com", "Secret subject", "<p>Secret</p>", **kwargs)
    finally:
        await gmail.aclose()


def _error(status, reason, message="", headers=None):
    body = {"error": {"code": status, "message": message, "errors": [{"reason": reason}]}}
    return httpx.Response(status, json=body, headers=headers)


@pytest.mark.asyncio
async def test_sends_the_message_with_a_token_from_the_refresh_token():
    google = Google()

    await _send(google, attachments=[("Résumé.docx", b"x", "application/msword")])

    grant = parse_qs(google.requests[0].content.decode())
    assert grant["grant_type"] == ["refresh_token"] and grant["refresh_token"] == ["refresh"]
    (request,) = google.sends
    assert request.headers["authorization"].startswith("Bearer ")
    raw = json.loads(request.content)["raw"]
    message = email.message_from_bytes(base64.urlsafe_b64decode(raw))
    assert message["to"] == "ada@example.com"
    part = message.get_payload()[1]
    assert part.get_filename() == "Résumé.docx"
    assert part.get_content_type() == "application/msword"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        _error(429, "rateLimitExceeded"),
        _error(403, "rateLimitExceeded"),
        _error(403, "userRateLimitExceeded"),
        _error(403, "quotaExceeded"),
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("slow"),
    ],
)
async def test_failures_that_certainly_sent_nothing_can_be_retried(response):
    with pytest.raises(GmailRetryableError) as caught:
        await _send(Google(response))

    assert caught.value.daily_quota is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        _error(403, "dailyLimitExceeded"),
        _error(429, "rateLimitExceeded", "Daily user sending limit exceeded."),
    ],
)
async def test_the_daily_quota_is_told_apart(response):
    with pytest.raises(GmailRetryableError) as caught:
        await _send(Google(response))

    assert caught.value.daily_quota is True


@pytest.mark.asyncio
async def test_retry_after_is_reported():
    with pytest.raises(GmailRetryableError) as caught:
        await _send(Google(_error(429, "rateLimitExceeded", headers={"Retry-After": "90"})))

    assert caught.value.retry_after == 90


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        _error(500, "backendError"),
        _error(503, "backendError"),
        httpx.ReadTimeout("slow"),
        httpx.WriteTimeout("slow"),
        httpx.ReadError("reset"),
        httpx.RemoteProtocolError("closed"),
    ],
)
async def test_failures_after_the_request_left_are_unknown_and_not_repeated(response):
    google = Google(response)

    with pytest.raises(GmailDeliveryUnknownError):
        await _send(google)

    assert len(google.sends) == 1


@pytest.mark.asyncio
async def test_other_refusals_are_permanent_and_readable():
    with pytest.raises(GmailRejectedError) as caught:
        await _send(Google(_error(400, "invalidArgument", "Invalid To: ada@example.com")))

    assert "400" in str(caught.value) and "invalidArgument" in str(caught.value)
    assert "ada@example.com" not in str(caught.value)


@pytest.mark.asyncio
async def test_a_revoked_grant_asks_to_reconnect():
    google = Google(token_result=httpx.Response(400, json={"error": "invalid_grant"}))

    with pytest.raises(GmailAuthError):
        await _send(google)

    assert google.sends == []


@pytest.mark.asyncio
async def test_an_expired_access_token_is_refreshed_once():
    google = Google(_error(401, "authError"), httpx.Response(200))

    await _send(google)

    assert len(google.sends) == 2 and len(google.requests) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "responses",
    [
        [_error(401, "authError"), _error(401, "authError")],
        [_error(403, "insufficientPermissions")],
    ],
)
async def test_a_grant_that_cannot_send_asks_to_reconnect(responses):
    with pytest.raises(GmailAuthError):
        await _send(Google(*responses))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "token_result", [httpx.Response(503), httpx.ReadTimeout("slow"), httpx.ConnectError("no")]
)
async def test_a_token_outage_sends_nothing_and_can_be_retried(token_result):
    google = Google(token_result=token_result)

    with pytest.raises(GmailRetryableError):
        await _send(google)

    assert google.sends == []


@pytest.mark.asyncio
async def test_logs_do_not_name_recipients_or_contents(caplog):
    with caplog.at_level(logging.DEBUG), pytest.raises(GmailRejectedError):
        await _send(
            Google(_error(400, "invalidArgument", "Invalid To: ada@example.com")),
            attachments=[("Ada CV.pdf", b"x", "application/pdf")],
        )

    for private in ("ada@example.com", "Secret", "Ada CV"):
        assert private not in caplog.text
