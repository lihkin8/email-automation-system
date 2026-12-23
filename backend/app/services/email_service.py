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

            if attachments:
                logger.info(f"Processing {len(attachments)} attachments")
                for attachment in attachments:
                    try:
                        # attachment can be either a file path (str) or a tuple (filename, bytes, mime_type)
                        if isinstance(attachment, str):
                            file_path = attachment
                            logger.info(f"Attaching file: {file_path}")
                            with open(file_path, 'rb') as f:
                                data = f.read()
                            filename = os.path.basename(file_path)
                            mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
                        else:
                            filename, data, mime_type = attachment
                            logger.info(f"Attaching in-memory file: {filename}")

                        subtype = (mime_type.split("/", 1)[1] if "/" in mime_type else "octet-stream")
                        part = MIMEApplication(data, _subtype=subtype, Name=filename)
                        part['Content-Disposition'] = f'attachment; filename="{filename}"'
                        message.attach(part)
                        logger.info(f"Successfully attached: {filename}")
                    except Exception as e:
                        logger.error(f"Error attaching file: {str(e)}")
                        raise

            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
            self.service.users().messages().send(userId='me', body={'raw': raw_message}).execute()
            return True
        except HttpError as error:
            logger.error(f"Error sending email to {to_email}: {error}")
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
