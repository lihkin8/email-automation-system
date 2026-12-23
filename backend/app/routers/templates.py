"""Templates router — KAN-19.

CRUD endpoints for email templates.
All endpoints require authentication and scope data to the authenticated user.

POST   /templates           — create a new template (201)
GET    /templates           — list all templates for the current user (200)
GET    /templates/{id}      — get a single template (200 / 404)
PUT    /templates/{id}      — update a template (200 / 404)
DELETE /templates/{id}      — delete a template (204 / 404)
"""
import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.dependencies import get_current_user_id
from app.models import TemplateType
from app.repositories import TemplateRepository
from app.services.template_render import (
    MAX_BODY_LENGTH,
    MAX_SUBJECT_LENGTH,
    TemplateError,
    validate_template,
)
from app.validation import Name

router = APIRouter(prefix="/templates", tags=["templates"])


# ── Pydantic schemas ──────────────────────────────────────────────────────────

class TemplateCreate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    name: Name
    type: TemplateType
    subject: str
    body_html: str
    variables: dict | None = Field(None, max_length=100)


class TemplateUpdate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    name: Name | None = None
    type: TemplateType | None = None
    subject: str | None = None
    body_html: str | None = None
    variables: dict | None = Field(None, max_length=100)


class TemplateOut(BaseModel):
    id: int
    name: str
    type: str
    subject: str
    body_html: str
    variables: dict | None
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


def _check_templates(subject: str | None, body_html: str | None) -> None:
    for label, source, limit in (
        ("Subject", subject, MAX_SUBJECT_LENGTH),
        ("Body", body_html, MAX_BODY_LENGTH),
    ):
        if source is None:
            continue
        try:
            validate_template(source, max_length=limit)
        except TemplateError as exc:
            raise HTTPException(status_code=422, detail=f"{label}: {exc}") from exc


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("", status_code=201, response_model=TemplateOut)
async def create_template(
    body: TemplateCreate,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Create a new email template for the current user."""
    _check_templates(body.subject, body.body_html)
    repo = TemplateRepository(session)
    template = await repo.create(
        user_id=user_id,
        name=body.name,
        type=body.type,
        subject=body.subject,
        body_html=body.body_html,
        variables=body.variables,
    )
    return template


@router.get("", response_model=list[TemplateOut])
async def list_templates(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """List all templates belonging to the current user."""
    repo = TemplateRepository(session)
    return await repo.get_all(user_id)


@router.get("/{template_id}", response_model=TemplateOut)
async def get_template(
    template_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Get a single template by ID. Returns 404 if not found or not owned by user."""
    repo = TemplateRepository(session)
    template = await repo.get_by_id(template_id, user_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    return template


@router.put("/{template_id}", response_model=TemplateOut)
async def update_template(
    template_id: int,
    body: TemplateUpdate,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Update a template. Returns 404 if not found or not owned by user."""
    _check_templates(body.subject, body.body_html)
    repo = TemplateRepository(session)
    template = await repo.update(
        template_id,
        user_id,
        **body.model_dump(exclude_none=True),
    )
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    return template


@router.delete("/{template_id}", status_code=204)
async def delete_template(
    template_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    """Delete a template. Returns 404 if not found or not owned by user."""
    repo = TemplateRepository(session)
    deleted = await repo.delete(template_id, user_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
