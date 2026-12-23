"""Resume files in Cloudflare R2.

These calls block, so async code runs them with ``asyncio.to_thread``.
"""
import asyncio
import uuid
from typing import Tuple
from urllib.parse import quote

import boto3

from app.config import settings
from app.services.uploads import sniff_document_type

r2_client = boto3.client(
    "s3",
    endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
    aws_access_key_id=settings.r2_access_key_id,
    aws_secret_access_key=settings.r2_secret_access_key,
    region_name="auto",
)


def upload_resume(user_id: int, content: bytes, extension: str) -> str:
    """Upload file bytes to R2 under a generated key. Returns the object key."""
    key = f"resumes/{user_id}/{uuid.uuid4().hex}.{extension}"
    r2_client.put_object(Bucket=settings.r2_bucket_name, Key=key, Body=content)
    return key


def delete_resume(key: str) -> None:
    """Delete the R2 object at the given key."""
    r2_client.delete_object(Bucket=settings.r2_bucket_name, Key=key)


def get_presigned_url(key: str, expires_in: int = 3600, filename: str | None = None) -> str:
    """Generate a presigned GET URL, optionally naming the file for the browser."""
    params = {"Bucket": settings.r2_bucket_name, "Key": key}
    if filename:
        params["ResponseContentDisposition"] = f"inline; filename*=UTF-8''{quote(filename)}"
    return r2_client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_in)


def download_resume(key: str) -> Tuple[bytes, str]:
    """Download the resume object bytes from R2. Returns (content_bytes, key_name)."""
    obj = r2_client.get_object(Bucket=settings.r2_bucket_name, Key=key)
    content: bytes = obj["Body"].read()
    filename = key.split("/")[-1] if key else "resume"
    return content, filename


async def resume_attachment(key: str, filename: str | None) -> tuple[str, bytes, str]:
    """The stored resume as an email attachment: (filename, content, MIME type)."""
    content, key_name = await asyncio.to_thread(download_resume, key)
    mime_type = sniff_document_type(content) or "application/octet-stream"
    return filename or key_name, content, mime_type
