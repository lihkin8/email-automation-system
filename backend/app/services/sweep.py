"""The periodic clean-up: recover, queue automatic follow-ups and restart queues."""
import logging

from sqlalchemy import select

from app.models import Campaign
from app.services.campaigns import queue_follow_ups, start_sending
from app.services.jobs import Jobs
from app.services.outbox import complete_if_done, recover_abandoned, users_with_due_work
from app.timeutils import utcnow

logger = logging.getLogger(__name__)


async def run_sweep(sessions, jobs: Jobs, *, clock=utcnow) -> None:
    async with sessions() as session, session.begin():
        await recover_abandoned(session, clock())
        running = await session.scalars(
            select(Campaign.id).where(Campaign.status == "RUNNING").order_by(Campaign.id)
        )
        for campaign_id in running.all():
            await complete_if_done(session, campaign_id)

    async with sessions() as session:
        automatic = (
            await session.execute(
                select(Campaign.id, Campaign.user_id).where(
                    Campaign.auto_follow_up.is_(True),
                    Campaign.follow_up_template_id.is_not(None),
                    Campaign.status.in_(("RUNNING", "COMPLETED")),
                )
            )
        ).all()
    for campaign_id, user_id in automatic:
        try:
            async with sessions() as session:
                await queue_follow_ups(session, user_id, campaign_id, now=clock())
        except Exception as exc:
            # One campaign's problem must not stop the others.
            logger.warning(
                "No follow-ups queued for campaign %d: %s", campaign_id, type(exc).__name__
            )

    async with sessions() as session:
        user_ids = await users_with_due_work(session, clock())
    for user_id in user_ids:
        await start_sending(jobs, user_id)
