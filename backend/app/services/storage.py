"""Resume files, in any S3-compatible service or a local folder for development.

These calls block, so async code runs them with ``asyncio.to_thread``.
"""
import asyncio
import uuid
from pathlib import Path
from typing import Tuple
from urllib.parse import quote

import boto3

from app.config import settings
from app.services.uploads import sniff_document_type

s3_client = None
if settings.storage_backend == "s3":
    s3_client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key,
        region_name=settings.s3_region,
    )


def local_path(key: str) -> Path:
    """Where the local folder keeps ``key``. Refuses a key that leads outside it."""
    root = Path(settings.local_storage_dir).resolve()
    path = (root / key).resolve()  # Also refuses NUL bytes, with a ValueError.
    if path == root or not path.is_relative_to(root):
        raise ValueError("Unsafe storage key")
    return path


def upload_resume(user_id: int, content: bytes, extension: str) -> str:
    """Store the file under a generated key. Returns the key."""
    key = f"resumes/{user_id}/{uuid.uuid4().hex}.{extension}"
    if settings.storage_backend == "local":
        path = local_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    else:
        s3_client.put_object(Bucket=settings.s3_bucket_name, Key=key, Body=content)
    return key


def delete_resume(key: str) -> None:
    """Delete the file at the given key."""
    if settings.storage_backend == "local":
        local_path(key).unlink(missing_ok=True)
    else:
        s3_client.delete_object(Bucket=settings.s3_bucket_name, Key=key)


def get_presigned_url(key: str, expires_in: int = 3600, filename: str | None = None) -> str:
    """A link to the file, optionally naming it for the browser.

    For the local folder it is a route that serves the signed-in user their own file.
    """
    if settings.storage_backend == "local":
        return f"{settings.base_url.rstrip('/')}/api/users/resume/file"
    params = {"Bucket": settings.s3_bucket_name, "Key": key}
    if filename:
        params["ResponseContentDisposition"] = content_disposition(filename)
    return s3_client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_in)


def content_disposition(filename: str) -> str:
    return f"inline; filename*=UTF-8''{quote(filename)}"


def download_resume(key: str) -> Tuple[bytes, str]:
    """The stored file. Returns (content_bytes, key_name)."""
    if settings.storage_backend == "local":
        content = local_path(key).read_bytes()
    else:
        content = s3_client.get_object(Bucket=settings.s3_bucket_name, Key=key)["Body"].read()
    filename = key.split("/")[-1] if key else "resume"
    return content, filename


async def resume_attachment(key: str, filename: str | None) -> tuple[str, bytes, str]:
    """The stored resume as an email attachment: (filename, content, MIME type)."""
    content, key_name = await asyncio.to_thread(download_resume, key)
    mime_type = sniff_document_type(content) or "application/octet-stream"
    return filename or key_name, content, mime_type
