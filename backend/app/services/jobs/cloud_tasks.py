"""Send from an HTTP request that Google Cloud Tasks makes, for Cloud Run."""
import asyncio
import base64
import datetime
import json
import logging
from collections.abc import Awaitable, Callable

import google.auth
import google.auth.transport.requests
import httpx

from app.timeutils import utcnow

logger = logging.getLogger(__name__)

API = "https://cloudtasks.googleapis.com/v2"
SEND_PATH = "/internal/jobs/send"
TOKEN_HEADER = "X-Internal-Job-Token"
_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


def _default_access_token() -> Callable[[], Awaitable[str]]:
    """Tokens for the service account this process runs as."""
    credentials = None

    def refresh() -> str:
        nonlocal credentials
        if credentials is None:
            credentials, _ = google.auth.default(scopes=[_SCOPE])
        if not credentials.valid:
            credentials.refresh(google.auth.transport.requests.Request())
        return credentials.token

    async def access_token() -> str:
        return await asyncio.to_thread(refresh)

    return access_token


class CloudTasksJobs:
    def __init__(
        self,
        *,
        queue: str,  # projects/{project}/locations/{location}/queues/{queue}
        target_url: str,
        job_token: str,
        transport: httpx.AsyncBaseTransport | None = None,
        access_token: Callable[[], Awaitable[str]] | None = None,
        clock: Callable[[], datetime.datetime] = utcnow,
    ):
        self._url = f"{API}/{queue}/tasks"
        self._target = f"{target_url.rstrip('/')}{SEND_PATH}"
        self._job_token = job_token
        self._transport = transport
        self._access_token = access_token or _default_access_token()
        self._clock = clock

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def trigger(self, user_id: int, delay_seconds: float = 0) -> bool:
        body = base64.b64encode(json.dumps({"user_id": user_id}).encode()).decode()
        task: dict = {
            "httpRequest": {
                "httpMethod": "POST",
                "url": self._target,
                "headers": {"Content-Type": "application/json", TOKEN_HEADER: self._job_token},
                "body": body,
            }
        }
        if delay_seconds > 0:
            when = self._clock() + datetime.timedelta(seconds=delay_seconds)
            task["scheduleTime"] = when.isoformat().replace("+00:00", "Z")
        try:
            headers = {"Authorization": f"Bearer {await self._access_token()}"}
            async with httpx.AsyncClient(transport=self._transport, timeout=10) as client:
                response = await client.post(self._url, json={"task": task}, headers=headers)
            response.raise_for_status()
        except Exception as exc:
            logger.error("Could not enqueue a send task: %s", type(exc).__name__)
            return False
        return True
