import base64
import email
import logging
from unittest.mock import MagicMock

from googleapiclient.errors import HttpError

from app.services.email_service import GmailService


def test_attachment_filenames_survive_any_characters():
    api = MagicMock()

    GmailService(api)._send_email_sync(
        "ada@example.com", "Hi", "<p>x</p>", [("Résumé.docx", b"x", "application/msword")]
    )

    raw = api.users().messages().send.call_args.kwargs["body"]["raw"]
    part = email.message_from_bytes(base64.urlsafe_b64decode(raw)).get_payload()[1]
    assert part.get_filename() == "Résumé.docx"
    assert part.get_content_type() == "application/msword"


def test_logs_do_not_name_recipients_or_contents(caplog):
    api = MagicMock()
    api.users().messages().send().execute.side_effect = HttpError(
        MagicMock(status=400, reason="Invalid to: ada@example.com"), b"ada@example.com"
    )

    with caplog.at_level(logging.INFO):
        ok = GmailService(api)._send_email_sync(
            "ada@example.com", "Secret subject", "Secret body", [("Ada CV.pdf", b"x", "application/pdf")]
        )

    assert ok is False
    assert "400" in caplog.text
    for private in ("ada@example.com", "Secret", "Ada CV"):
        assert private not in caplog.text
