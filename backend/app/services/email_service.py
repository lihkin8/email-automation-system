# app/services/email_service.py
import base64
import logging
import asyncio
import os
import mimetypes
from concurrent.futures import ThreadPoolExecutor
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from app.config import settings

logger = logging.getLogger(__name__)
executor = ThreadPoolExecutor(max_workers=5)

class GmailService:
    SCOPES = ['https://www.googleapis.com/auth/gmail.send']

    def __init__(self, service):
        self.service = service

    @classmethod
    def from_refresh_token(cls, refresh_token: str) -> "GmailService":
        """Build a GmailService from a stored per-user OAuth refresh token.

        Each user has their own Gmail OAuth grant, captured at /auth/callback
        and stored Fernet-encrypted on the users table.
        """
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            scopes=cls.SCOPES,
        )
        return cls(build("gmail", "v1", credentials=creds))

    def _send_email_sync(self, to_email: str, subject: str, body: str, attachments: list = None) -> bool:
        try:
            message = MIMEMultipart()
            message['to'] = to_email
            message['subject'] = subject
            message.attach(MIMEText(body, 'html'))

            for attachment in attachments or []:
                # attachment can be either a file path (str) or a tuple (filename, bytes, mime_type)
                if isinstance(attachment, str):
                    with open(attachment, 'rb') as f:
                        data = f.read()
                    filename = os.path.basename(attachment)
                    mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
                else:
                    filename, data, mime_type = attachment

                subtype = (mime_type.split("/", 1)[1] if "/" in mime_type else "octet-stream")
                part = MIMEApplication(data, _subtype=subtype, Name=filename)
                # add_header encodes names that are not ASCII.
                part.add_header('Content-Disposition', 'attachment', filename=filename)
                message.attach(part)
            if attachments:
                logger.info("Attached %d file(s)", len(attachments))

            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
            self.service.users().messages().send(userId='me', body={'raw': raw_message}).execute()
            return True
        except HttpError as error:
            # The error text can repeat the recipient's address, so log the status only.
            logger.error("Gmail rejected an email with status %s", error.resp.status)
            return False

    async def send_email(self, to_email: str, subject: str, body: str, attachments: list = None) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            executor,
            self._send_email_sync,
            to_email,
            subject,
            body,
            attachments
        )
