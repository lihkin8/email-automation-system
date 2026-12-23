"""Sending through the Gmail REST API.

The API is called with httpx, which never repeats a request on its own. (The
Google client library's transport can re-send a POST after a dropped
connection, which would send an email twice.)

Every failure is raised as one of four errors, which say what the caller may
safely do next. Their messages are shown to users and never name a recipient.
"""
import base64
import datetime
import logging
import re
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import parsedate_to_datetime

import httpx

from app.config import settings
from app.timeutils import utcnow

logger = logging.getLogger(__name__)

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
# Applies to each connect, read and write.
_HTTP_TIMEOUT_SECONDS = 60
_RATE_REASONS = frozenset(
    {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "dailyLimitExceeded"}
)
_SCOPE_REASONS = frozenset({"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"})
# The request never reached Google.
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class GmailError(Exception):
    pass


class GmailAuthError(GmailError):
    """The user's grant no longer works. Nothing was sent."""


class GmailRetryableError(GmailError):
    """Nothing was sent, and trying again later may work."""

    def __init__(self, message, *, retry_after: float | None = None, daily_quota: bool = False):
        super().__init__(message)
        self.retry_after = retry_after
        self.daily_quota = daily_quota


class GmailRejectedError(GmailError):
    """Gmail refused this email. Nothing was sent."""


class GmailDeliveryUnknownError(GmailError):
    """The email may or may not have been sent."""


def build_message(to_email: str, subject: str, body: str, attachments=None) -> str:
    """The MIME message in the form the API takes. Attachments are (name, bytes, type)."""
    message = MIMEMultipart()
    message["to"] = to_email
    message["subject"] = subject
    message.attach(MIMEText(body, "html"))
    for filename, data, mime_type in attachments or []:
        subtype = mime_type.split("/", 1)[1] if "/" in mime_type else "octet-stream"
        part = MIMEApplication(data, _subtype=subtype, Name=filename)
        # add_header encodes names that are not ASCII.
        part.add_header("Content-Disposition", "attachment", filename=filename)
        message.attach(part)
    return base64.urlsafe_b64encode(message.as_bytes()).decode()


def _json(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "").strip()
    if value.isdigit():
        return float(value)
    try:
        when: datetime.datetime = parsedate_to_datetime(value)
        return max(0.0, (when - utcnow()).total_seconds())
    except (TypeError, ValueError):
        return None


class GmailService:
    """One user's Gmail account, for the length of a batch."""

    def __init__(self, refresh_token: str, *, transport: httpx.AsyncBaseTransport | None = None):
        self._refresh_token = refresh_token
        self._token: str | None = None
        self._client = httpx.AsyncClient(transport=transport, timeout=_HTTP_TIMEOUT_SECONDS)

    @classmethod
    def from_refresh_token(cls, refresh_token: str) -> "GmailService":
        return cls(refresh_token)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send_email(self, to_email: str, subject: str, body: str, attachments=None) -> None:
        try:
            raw = build_message(to_email, subject, body, attachments)
        except Exception as exc:
            raise GmailRejectedError("This email could not be put together.") from exc
        response = await self._post(raw)
        if response.status_code == 401:
            # Refused before anything was accepted, so a second try is safe.
            self._token = None
            response = await self._post(raw)
        if not response.is_success:
            error = self._error_for(response)
            # The response text can repeat the address, so log the status only.
            logger.warning("Gmail answered %d (%s)", response.status_code, type(error).__name__)
            raise error

    async def _post(self, raw: str) -> httpx.Response:
        token = await self._access_token()
        try:
            return await self._client.post(
                SEND_URL, json={"raw": raw}, headers={"Authorization": f"Bearer {token}"}
            )
        except _NOT_SENT as exc:
            raise GmailRetryableError("Could not connect to Gmail.") from exc
        except httpx.HTTPError as exc:
            raise GmailDeliveryUnknownError("The connection to Gmail was lost.") from exc

    async def _access_token(self) -> str:
        if self._token:
            return self._token
        try:
            response = await self._client.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._refresh_token,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                },
            )
        except httpx.HTTPError as exc:
            raise GmailRetryableError("Could not reach Google to sign in.") from exc
        body = _json(response)
        if body.get("error") == "invalid_grant":
            raise GmailAuthError("Google no longer accepts this sign-in.")
        if not response.is_success or not body.get("access_token"):
            raise GmailRetryableError(f"Google sign-in failed (status {response.status_code}).")
        self._token = body["access_token"]
        return self._token

    def _error_for(self, response: httpx.Response) -> GmailError:
        status = response.status_code
        error = _json(response).get("error")
        error = error if isinstance(error, dict) else {}
        details = error.get("errors") or [{}]
        reason = re.sub(r"\W", "", str(details[0].get("reason") or error.get("status") or ""))[:40]
        if status == 429 or (status == 403 and reason in _RATE_REASONS):
            daily = reason == "dailyLimitExceeded" or "daily" in str(error.get("message")).lower()
            return GmailRetryableError(
                "Gmail's daily sending limit was reached." if daily
                else "Gmail's rate limit was reached.",
                retry_after=_retry_after(response),
                daily_quota=daily,
            )
        if status == 401 or (status == 403 and reason in _SCOPE_REASONS):
            return GmailAuthError("Google does not allow sending with this sign-in.")
        if 400 <= status < 500 and status != 408:
            suffix = f", {reason}" if reason else ""
            return GmailRejectedError(f"Gmail rejected this email (status {status}{suffix}).")
        return GmailDeliveryUnknownError(f"Gmail answered with status {status}.")
