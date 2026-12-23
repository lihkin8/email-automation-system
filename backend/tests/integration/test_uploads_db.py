"""Resume and contact file uploads, with an in-memory stand-in for R2."""
import io
import threading
import zipfile
from unittest.mock import AsyncMock, patch

import pytest

import seed
from app.services import storage

MB = 1024 * 1024
PDF = b"%PDF-1.7\nbody"
DOC = bytes.fromhex("d0cf11e0a1b11ae1") + b"body"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _zip(*names) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, "x")
    return buffer.getvalue()


class FakeR2:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.threads: set[int] = set()
        self.fail_delete = False

    def put_object(self, *, Bucket, Key, Body):
        self.threads.add(threading.get_ident())
        self.objects[Key] = Body

    def delete_object(self, *, Bucket, Key):
        self.threads.add(threading.get_ident())
        if self.fail_delete:
            raise RuntimeError("storage is down")
        self.objects.pop(Key, None)

    def get_object(self, *, Bucket, Key):
        self.threads.add(threading.get_ident())
        return {"Body": io.BytesIO(self.objects[Key])}

    def generate_presigned_url(self, operation, *, Params, ExpiresIn):
        return f"https://storage.invalid/{Params['Key']}"


@pytest.fixture
def r2(monkeypatch):
    fake = FakeR2()
    monkeypatch.setattr(storage, "r2_client", fake)
    return fake


async def _upload(client, name, content, content_type="application/pdf"):
    return await client.post("/users/resume", files={"file": (name, content, content_type)})


@pytest.mark.asyncio
async def test_keys_are_generated_and_the_filename_is_still_shown(client, r2, user):
    response = await _upload(client, "../../Ada Résumé (final).pdf", PDF)

    assert response.status_code == 200
    (key,) = r2.objects
    prefix, name = key.rsplit("/", 1)
    assert prefix == f"resumes/{user.id}"
    assert len(name) == 36 and name.endswith(".pdf")
    settings = (await client.get("/users/settings")).json()
    assert settings["resume_filename"] == "Ada Résumé (final).pdf"
    assert threading.get_ident() not in r2.threads


@pytest.mark.asyncio
async def test_resumes_stored_before_filenames_were_kept(client, session, user, r2):
    user.resume_url = f"resumes/{user.id}/old-cv.pdf"
    await session.commit()

    settings = (await client.get("/users/settings")).json()

    assert settings["resume_filename"] == "old-cv.pdf"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name, content, content_type",
    [
        ("cv.pdf", PDF, "application/pdf"),
        ("cv.doc", DOC, "application/msword"),
        ("cv.docx", _zip("[Content_Types].xml", "word/document.xml"), DOCX_TYPE),
    ],
)
async def test_real_documents_are_accepted(client, r2, name, content, content_type):
    assert (await _upload(client, name, content, content_type)).status_code == 200
    assert next(iter(r2.objects)).endswith(name[2:])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content, content_type",
    [
        (b"MZ not a document", "application/pdf"),
        (PDF, "application/msword"),
        (_zip("evil.exe"), DOCX_TYPE),
        (b"PK\x03\x04 truncated", DOCX_TYPE),
        (b"", "application/pdf"),
    ],
)
async def test_the_content_must_match_the_type(client, r2, content, content_type):
    response = await _upload(client, "cv.pdf", content, content_type)

    assert response.status_code == 400
    assert r2.objects == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [5 * MB + 1, 7 * MB])
async def test_large_resumes_are_refused(client, r2, size):
    response = await _upload(client, "cv.pdf", PDF.ljust(size, b"0"))

    assert response.status_code == 413
    assert r2.objects == {}
    assert (await _upload(client, "cv.pdf", PDF.ljust(5 * MB, b"0"))).status_code == 200


@pytest.mark.asyncio
async def test_reading_stops_at_the_limit_without_a_content_length(client, r2):
    sent = []

    async def endless():
        yield (
            b'--b\r\nContent-Disposition: form-data; name="file"; filename="cv.pdf"\r\n'
            b"Content-Type: application/pdf\r\n\r\n%PDF"
        )
        for _ in range(100):
            sent.append(1)
            yield b"0" * MB

    response = await client.post(
        "/users/resume",
        content=endless(),
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )

    assert response.status_code == 413
    assert len(sent) < 10


@pytest.mark.asyncio
async def test_the_old_resume_is_deleted_only_after_the_new_one_is_saved(client, r2):
    await _upload(client, "first.pdf", PDF)
    (first,) = r2.objects

    with patch.object(r2, "put_object", side_effect=RuntimeError("storage is down")):
        with pytest.raises(RuntimeError):
            await _upload(client, "second.pdf", PDF)
    assert list(r2.objects) == [first]
    assert (await client.get("/users/settings")).json()["resume_filename"] == "first.pdf"

    await _upload(client, "second.pdf", PDF)
    assert first not in r2.objects and len(r2.objects) == 1


@pytest.mark.asyncio
async def test_a_failed_delete_does_not_fail_the_request(client, r2):
    await _upload(client, "first.pdf", PDF)
    r2.fail_delete = True

    assert (await _upload(client, "second.pdf", PDF)).status_code == 200
    assert (await client.get("/users/settings")).json()["resume_filename"] == "second.pdf"
    assert (await client.delete("/users/resume")).status_code == 204
    assert (await client.get("/users/settings")).json()["resume_filename"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name, content, mime_type",
    [("cv.doc", DOC, "application/msword"), ("cv.pdf", PDF, "application/pdf")],
)
@pytest.mark.parametrize("path", ["send", "follow-ups/run"])
async def test_attachments_have_their_own_type_and_name(
    client, session, user, r2, path, name, content, mime_type
):
    await _upload(client, name, content, mime_type)
    user_row = await session.get(type(user), user.id, populate_existing=True)
    user_row.gmail_refresh_token = "encrypted"
    await session.commit()
    intro, contacts, recruiter, spring, _ = await seed.sent_campaign(session, user.id)
    spring.follow_up_template_id = intro.id
    await session.commit()

    gmail = AsyncMock()
    gmail.send_email.return_value = True
    module = "app.routers.campaigns" if path == "send" else "app.services.scheduler_service"
    with patch(f"{module}.GmailService") as gmail_class, patch(
        f"{module}.decrypt_token", return_value="t"
    ):
        gmail_class.from_refresh_token.return_value = gmail
        response = await client.post(
            f"/campaigns/{spring.id}/{path}", params={"delay_seconds": 0}
        )

    assert response.status_code == 200
    assert gmail.send_email.await_args.kwargs["attachments"] == [(name, content, mime_type)]


@pytest.mark.asyncio
async def test_contact_files_must_be_utf8_text(client):
    response = await client.post("/contacts/upload", files={"file": ("c.txt", b"Acm\xe9:\n")})

    assert response.status_code == 400
    assert "UTF-8" in response.json()["detail"]


@pytest.mark.asyncio
async def test_a_byte_order_mark_is_ignored(client):
    content = "Acme:\nada@example.com - Ada\n".encode("utf-8-sig")

    response = await client.post("/contacts/upload", files={"file": ("c.txt", content)})

    assert response.json()["contacts"][0]["company"] == "Acme"


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [MB + 1, 3 * MB])
async def test_large_contact_files_are_refused(client, size):
    response = await client.post("/contacts/upload", files={"file": ("c.txt", b"\n" * size)})

    assert response.status_code == 413
