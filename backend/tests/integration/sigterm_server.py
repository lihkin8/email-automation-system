"""The real server, with a Gmail whose first send lasts until the server has
been told to stop. Run by test_shutdown_db.py, never on its own."""
import asyncio

from app import serve, shutdown
from app.dependencies import get_jobs
from app.main import app
from app.services.email_service import GmailService


class SlowGmail:
    sent = 0

    async def send_email(self, to_email, subject, body, attachments=None):
        SlowGmail.sent += 1
        print(f"SENDING {SlowGmail.sent}", flush=True)
        if SlowGmail.sent == 1:
            await asyncio.wait_for(shutdown.stopping().wait(), timeout=30)

    async def aclose(self):
        pass


class PrintingJobs:
    async def trigger(self, user_id, delay_seconds=0):
        print(f"TRIGGER {user_id} {delay_seconds:g}", flush=True)
        return True


GmailService.from_refresh_token = classmethod(lambda cls, token: SlowGmail())
app.dependency_overrides[get_jobs] = PrintingJobs
serve.main()
