"""Campaign endpoints. All of them need a signed-in user and see only their rows.

Sending only queues: the send queue (services/outbox.py) does the rest.
"""
import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.dependencies import get_current_user_id, get_jobs
from app.repositories import (
    CampaignRepository,
    EmailRepository,
    RecruiterRepository,
    TemplateRepository,
    UserRepository,
)
from app.schemas.campaigns import (
    CampaignCreate,
    CampaignMetricsOut,
    CampaignOut,
    CampaignPreviewOut,
    CampaignUpdate,
    ContactEmailOpenHistoryOut,
    ContactOpenEventOut,
    FollowUpRunResponse,
    QueueResponse,
    SendProgressOut,
    UnopenedContactOut,
)
from app.services import campaigns as campaign_service
from app.services.campaigns import check_references
from app.services.jobs import Jobs
from app.services.template_render import build_recruiter_context, render_body, render_subject
from app.timeutils import utcnow

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("", status_code=201, response_model=CampaignOut)
async def create_campaign(
    body: CampaignCreate,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    await check_references(
        session,
        user_id,
        template_id=body.template_id,
        follow_up_template_id=body.follow_up_template_id,
        contact_list_id=body.contact_list_id,
    )
    repo = CampaignRepository(session)
    campaign = await repo.create(
        user_id=user_id,
        name=body.name,
        template_id=body.template_id,
        contact_list_id=body.contact_list_id,
        follow_up_template_id=body.follow_up_template_id,
        follow_up_days=body.follow_up_days,
        auto_follow_up=body.auto_follow_up,
        status=body.status,
    )
    return campaign


@router.get("", response_model=list[CampaignOut])
async def list_campaigns(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    repo = CampaignRepository(session)
    return await repo.get_all(user_id)


@router.get("/{campaign_id}", response_model=CampaignOut)
async def get_campaign(
    campaign_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    repo = CampaignRepository(session)
    campaign = await repo.get_by_id(campaign_id, user_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    return campaign


@router.put("/{campaign_id}", response_model=CampaignOut)
async def update_campaign(
    campaign_id: int,
    body: CampaignUpdate,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    repo = CampaignRepository(session)
    if await repo.get_by_id(campaign_id, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    await check_references(
        session,
        user_id,
        template_id=body.template_id,
        follow_up_template_id=body.follow_up_template_id,
        contact_list_id=body.contact_list_id,
    )
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes:
        changes["pause_reason"] = None  # Chosen by the user, not caused by an error.
    campaign = await repo.update(campaign_id, user_id, **changes)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    return campaign


@router.delete("/{campaign_id}", status_code=204)
async def delete_campaign(
    campaign_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    repo = CampaignRepository(session)
    deleted = await repo.delete(campaign_id, user_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")


@router.post("/{campaign_id}/send", status_code=202, response_model=QueueResponse)
async def send_campaign(
    campaign_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
    jobs: Jobs = Depends(get_jobs),
):
    """Queue the campaign's emails. Also resumes a paused campaign."""
    queued, skipped = await campaign_service.enqueue_campaign(session, user_id, campaign_id)
    await campaign_service.start_sending(jobs, user_id)
    return QueueResponse(campaign_id=campaign_id, queued=queued, skipped=skipped)


@router.get("/{campaign_id}/send-progress", response_model=SendProgressOut)
async def send_progress(
    campaign_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    return await campaign_service.send_progress(session, user_id, campaign_id)


@router.post(
    "/{campaign_id}/follow-ups/run", status_code=202, response_model=FollowUpRunResponse
)
async def run_follow_ups(
    campaign_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
    jobs: Jobs = Depends(get_jobs),
):
    """Queue the follow-ups that are due now, whether or not they are automatic."""
    queued = await campaign_service.queue_follow_ups(session, user_id, campaign_id)
    if queued:
        await campaign_service.start_sending(jobs, user_id)
    return FollowUpRunResponse(campaign_id=campaign_id, queued=queued)


@router.get("/{campaign_id}/metrics", response_model=CampaignMetricsOut)
async def campaign_metrics(
    campaign_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    campaign_repo = CampaignRepository(session)
    email_repo = EmailRepository(session)

    campaign = await campaign_repo.get_by_id(campaign_id, user_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    sent, opened = await email_repo.get_campaign_main_sent_opened_counts(user_id=user_id, campaign_id=campaign_id)
    open_rate_pct = (opened / sent * 100.0) if sent else 0.0
    return CampaignMetricsOut(
        campaign_id=campaign_id,
        sent_main_count=sent,
        opened_main_count=opened,
        open_rate_pct=open_rate_pct,
    )


@router.get("/{campaign_id}/unopened", response_model=list[UnopenedContactOut])
async def campaign_unopened(
    campaign_id: int,
    cutoff_days: int | None = Query(None, ge=0, le=3650),
    exclude_followed_up: bool = False,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    campaign_repo = CampaignRepository(session)
    email_repo = EmailRepository(session)

    campaign = await campaign_repo.get_by_id(campaign_id, user_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    cutoff_date = None
    if cutoff_days is not None:
        cutoff_date = utcnow() - datetime.timedelta(days=int(cutoff_days))

    rows = await email_repo.list_campaign_unopened(
        user_id=user_id,
        campaign_id=campaign_id,
        cutoff_date=cutoff_date,
        exclude_followed_up=exclude_followed_up,
    )
    return [
        UnopenedContactOut(
            recruiter_id=r.id,
            recruiter_name=r.name,
            recruiter_email=r.email,
            company=r.company,
            email_id=e.id,
            sent_date=e.created_at,
        )
        for (r, e) in rows
    ]


@router.get("/{campaign_id}/contacts/{recruiter_id}/opens", response_model=list[ContactEmailOpenHistoryOut])
async def campaign_contact_opens(
    campaign_id: int,
    recruiter_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    campaign_repo = CampaignRepository(session)
    recruiter_repo = RecruiterRepository(session)
    email_repo = EmailRepository(session)

    campaign = await campaign_repo.get_by_id(campaign_id, user_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    recruiter = await recruiter_repo.get_by_id(recruiter_id, user_id)
    if recruiter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recruiter not found")

    emails = await email_repo.list_for_campaign_recruiter(
        user_id=user_id, campaign_id=campaign_id, recruiter_id=recruiter_id
    )
    return [
        ContactEmailOpenHistoryOut(
            email_id=e.id,
            email_type=str(e.email_type),
            status=str(e.status),
            is_opened=bool(e.is_opened),
            sent_date=e.created_at,
            opens=[
                ContactOpenEventOut(
                    opened_at=t.opened_at, user_agent=t.user_agent, ip_address=t.ip_address
                )
                for t in sorted(e.tracking_events, key=lambda t: t.opened_at, reverse=True)
            ],
        )
        for e in emails
    ]


@router.get("/{campaign_id}/preview", response_model=CampaignPreviewOut)
async def campaign_preview(
    campaign_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    campaign_repo = CampaignRepository(session)
    template_repo = TemplateRepository(session)
    recruiter_repo = RecruiterRepository(session)
    user_repo = UserRepository(session)

    campaign = await campaign_repo.get_by_id(campaign_id, user_id)
    if campaign is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    template = await template_repo.get_by_id(campaign.template_id, user_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    recruiters = await recruiter_repo.get_by_contact_list(campaign.contact_list_id, user_id)
    if not recruiters:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Contact list is empty")
    sample = recruiters[0]

    user = await user_repo.get_by_id(user_id)
    resolved = build_recruiter_context(sample, user)
    subject_rendered = render_subject(template.subject, resolved)
    body_html_rendered = render_body(template.body_html, resolved)
    return CampaignPreviewOut(
        campaign_id=campaign_id,
        sample_contact={"id": sample.id, "name": sample.name, "email": sample.email, "company": sample.company},
        subject_rendered=subject_rendered,
        body_html_rendered=body_html_rendered,
        resolved_variables=resolved,
    )

