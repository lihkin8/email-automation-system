"""What the campaign endpoints accept and return."""
import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import CampaignStatus
from app.validation import Name, RowId

# RUNNING and COMPLETED describe what the server is doing, so only it sets them.
ClientStatus = Literal[CampaignStatus.DRAFT, CampaignStatus.PAUSED]


class CampaignCreate(BaseModel):
    model_config = ConfigDict(use_enum_values=True, validate_default=True)

    name: Name
    template_id: RowId
    contact_list_id: RowId
    follow_up_template_id: RowId | None = None
    follow_up_days: int = Field(5, ge=1, le=30)
    auto_follow_up: bool = False
    status: ClientStatus = CampaignStatus.DRAFT


class CampaignUpdate(BaseModel):
    """Only the fields that are sent change. A null clears the follow-up template."""

    model_config = ConfigDict(use_enum_values=True)

    name: Name | None = None
    template_id: RowId | None = None
    contact_list_id: RowId | None = None
    follow_up_template_id: RowId | None = None
    follow_up_days: int | None = Field(None, ge=1, le=30)
    auto_follow_up: bool | None = None
    status: ClientStatus | None = None

    @model_validator(mode="after")
    def _required_fields_are_not_null(self):
        for field in self.model_fields_set - {"follow_up_template_id"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class CampaignOut(BaseModel):
    id: int
    name: str
    template_id: int
    contact_list_id: int
    follow_up_template_id: int | None
    follow_up_days: int
    auto_follow_up: bool
    status: str
    created_at: datetime.datetime

    model_config = {"from_attributes": True}

class QueueResponse(BaseModel):
    campaign_id: int
    queued: int
    skipped: int


class SendProgressOut(BaseModel):
    """Counts of MAIN emails, plus the follow-ups still waiting."""

    campaign_id: int
    status: str
    total: int
    pending: int
    sending: int
    sent: int
    failed: int
    follow_ups_pending: int
    reason: str | None


class FollowUpRunResponse(BaseModel):
    campaign_id: int
    queued: int


class CampaignMetricsOut(BaseModel):
    campaign_id: int
    sent_main_count: int
    opened_main_count: int
    open_rate_pct: float


class UnopenedContactOut(BaseModel):
    recruiter_id: int
    recruiter_name: str
    recruiter_email: str
    company: str
    email_id: int
    sent_date: datetime.datetime


class ContactOpenEventOut(BaseModel):
    opened_at: datetime.datetime
    user_agent: str | None
    ip_address: str | None


class ContactEmailOpenHistoryOut(BaseModel):
    email_id: int
    email_type: str
    status: str
    is_opened: bool
    sent_date: datetime.datetime
    opens: list[ContactOpenEventOut]


class CampaignPreviewOut(BaseModel):
    campaign_id: int
    sample_contact: dict
    subject_rendered: str
    body_html_rendered: str
    resolved_variables: dict
