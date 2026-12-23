import asyncio
import logging

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from app.config import settings
from app.models import User
from app.repositories import UserRepository
from app.database import get_session
from app.services.auth_service import get_current_user
from app.services import storage
from app.services.uploads import (
    EXTENSIONS,
    MAX_RESUME_BYTES,
    display_filename,
    read_limited,
    sniff_document_type,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/users", tags=["users"])

class SettingsResponse(BaseModel):
    email: str
    name: str
    avatar_url: Optional[str]
    resume_url: Optional[str]
    resume_filename: Optional[str]
    follow_up_days: int
    gmail_connected: bool


class UpdateSettingsRequest(BaseModel):
    follow_up_days: int = Field(..., ge=1, le=30)


@router.get("/settings", response_model=SettingsResponse)
async def get_settings(current_user: User = Depends(get_current_user)):
    resume_url = None
    resume_filename = None
    if current_user.resume_url:
        key = current_user.resume_url
        # Resumes uploaded before the name was stored have it at the end of the key.
        resume_filename = current_user.resume_filename or key.split("/")[-1]
        resume_url = storage.get_presigned_url(key, filename=resume_filename)
    return SettingsResponse(
        email=current_user.email,
        name=current_user.name,
        avatar_url=current_user.avatar_url,
        resume_url=resume_url,
        resume_filename=resume_filename,
        follow_up_days=current_user.follow_up_days or 3,
        gmail_connected=current_user.gmail_refresh_token is not None,
    )


@router.patch("/settings")
async def update_settings(
    body: UpdateSettingsRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    repo = UserRepository(session)
    await repo.update_settings(current_user.id, follow_up_days=body.follow_up_days)
    return {"follow_up_days": body.follow_up_days}


async def _delete_quietly(key: str, user_id: int) -> None:
    """Remove an object nothing refers to any more; a failure only leaves it behind."""
    try:
        await asyncio.to_thread(storage.delete_resume, key)
    except Exception as exc:
        # Old keys contain filenames, so the key is not logged.
        logger.warning("Could not delete a resume of user %s: %s", user_id, type(exc).__name__)


@router.post("/resume")
async def upload_resume(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if file.content_type not in EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only PDF, DOC, and DOCX files are allowed")
    content = await read_limited(file, MAX_RESUME_BYTES)
    if sniff_document_type(content) != file.content_type:
        raise HTTPException(status_code=400, detail="The file is not a valid PDF, DOC, or DOCX")

    user_id, old_key = current_user.id, current_user.resume_url
    extension = EXTENSIONS[file.content_type]
    filename = display_filename(file.filename, extension)
    key = await asyncio.to_thread(storage.upload_resume, user_id, content, extension)
    try:
        await UserRepository(session).update_settings(
            user_id, resume_url=key, resume_filename=filename
        )
    except Exception:
        await _delete_quietly(key, user_id)
        raise
    if old_key:
        await _delete_quietly(old_key, user_id)
    return {"resume_url": storage.get_presigned_url(key, filename=filename)}


@router.get("/resume/file")
async def resume_file(current_user: User = Depends(get_current_user)):
    """The signed-in user's resume, from the local storage folder. With cloud
    storage the settings link to the file there and this route does not exist."""
    missing = HTTPException(status_code=404, detail="No resume on file")
    key = current_user.resume_url
    if settings.storage_backend != "local" or not key:
        raise missing
    try:
        folder = storage.local_path(f"resumes/{current_user.id}")
        if storage.local_path(key).parent != folder:
            raise missing
        content, key_name = await asyncio.to_thread(storage.download_resume, key)
    except (OSError, ValueError):
        raise missing from None
    return Response(
        content,
        media_type=sniff_document_type(content) or "application/octet-stream",
        headers={
            "Content-Disposition": storage.content_disposition(
                current_user.resume_filename or key_name
            ),
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/resume", status_code=204)
async def delete_resume(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not current_user.resume_url:
        raise HTTPException(status_code=404, detail="No resume on file")
    user_id, old_key = current_user.id, current_user.resume_url
    await UserRepository(session).update_settings(user_id, resume_url=None, resume_filename=None)
    await _delete_quietly(old_key, user_id)
