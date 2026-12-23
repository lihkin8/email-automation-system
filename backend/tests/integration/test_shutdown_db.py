"""SIGTERM during a send job, to a real server process."""
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading

import httpx
import pytest
from sqlalchemy import select

import seed
from app.models import Email
from app.services.auth_service import encrypt_token
from conftest import BACKEND_DIR, INTEGRATION_DIR


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.asyncio
async def test_sigterm_stops_a_batch_between_emails_and_the_queue_goes_on(
    session, session_factory, user, database_url
):
    user.gmail_refresh_token = encrypt_token("refresh")
    await session.commit()
    intro = await seed.template(session, user.id)
    contacts, recruiters = await seed.contact_list(session, user.id, "Ada L", "Bob S", "Cy Y")
    spring = await seed.campaign(session, user.id, intro.id, contacts.id, status="RUNNING")
    for number, recruiter in enumerate(recruiters):
        await seed.email(
            session, user.id, spring.id, recruiter.id,
            status="PENDING", sent_at=None, dedupe_key=f"k{number}", body_html="<p>x</p>",
        )

    token, port = secrets.token_hex(16), _free_port()
    server = subprocess.Popen(
        [sys.executable, str(INTEGRATION_DIR / "sigterm_server.py")],
        cwd=BACKEND_DIR,
        env={
            **os.environ,
            "PYTHONPATH": str(BACKEND_DIR),
            "DATABASE_URL": database_url,
            "PORT": str(port),
            "INTERNAL_JOB_TOKEN": token,
            # As on Cloud Run: nothing sends except a request to the job route.
            "JOB_BACKEND": "cloud_tasks",
            "CLOUD_TASKS_QUEUE": "projects/test/locations/test/queues/test",
            "SEND_DELAY_SECONDS": "0",
            "STORAGE_BACKEND": "local",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    watchdog = threading.Timer(60, server.kill)  # A hung server fails the test.
    watchdog.start()
    lines: list[str] = []

    def read_until(marker: str) -> None:
        for line in server.stdout:
            lines.append(line.rstrip())
            if marker in line:
                return
        raise AssertionError(f"server ended before {marker!r}:\n" + "\n".join(lines))

    try:
        read_until("Uvicorn running on")
        answer: list[httpx.Response] = []
        request = threading.Thread(
            target=lambda: answer.append(
                httpx.post(
                    f"http://127.0.0.1:{port}/internal/jobs/send",
                    json={"user_id": user.id},
                    headers={"X-Internal-Job-Token": token},
                    timeout=60,
                )
            )
        )
        request.start()
        read_until("SENDING 1")

        server.send_signal(signal.SIGTERM)

        read_until("Application shutdown complete")
        request.join(timeout=30)
        server.wait(timeout=30)
        lines += server.stdout.read().splitlines()
    finally:
        watchdog.cancel()
        if server.poll() is None:
            server.kill()
            server.wait()
        server.stdout.close()

    assert answer and answer[0].status_code == 200, lines
    assert answer[0].json() == {"retry_in": 10}
    assert [line for line in lines if line.startswith("SENDING")] == ["SENDING 1"]
    assert f"TRIGGER {user.id} 10" in lines  # Somebody else sends the rest.
    async with session_factory() as db:
        statuses = (await db.scalars(select(Email.status).order_by(Email.id))).all()
    assert statuses == ["SENT", "PENDING", "PENDING"]
