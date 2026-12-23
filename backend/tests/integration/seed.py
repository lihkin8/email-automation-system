"""Builders for the rows the integration tests need."""
import datetime
import uuid

from app.models import Campaign, ContactList, Email, EmailTracking, Recruiter, Template

LONG_AGO = datetime.datetime(2020, 1, 1, 12, 0, 0, tzinfo=datetime.UTC)


async def add(session, row):
    session.add(row)
    await session.commit()
    return row


async def template(session, user_id, **fields) -> Template:
    values = {
        "name": "Intro",
        "type": "MAIN",
        "subject": "Hello {{ first_name }}",
        "body_html": "<p>About {{ company }}</p>",
        **fields,
    }
    return await add(session, Template(user_id=user_id, **values))


async def contact_list(session, user_id, *names) -> tuple[ContactList, list[Recruiter]]:
    contacts = await add(session, ContactList(user_id=user_id, name="Leads", source="TEXT_FILE"))
    recruiters = [
        await add(
            session,
            Recruiter(
                user_id=user_id,
                contact_list_id=contacts.id,
                name=name,
                email=f"{name.split()[0].lower()}@example.com",
                company="Acme",
            ),
        )
        for name in names or ("Ada Lovelace",)
    ]
    return contacts, recruiters


async def campaign(session, user_id, template_id, contact_list_id, **fields) -> Campaign:
    return await add(
        session,
        Campaign(
            user_id=user_id,
            name="Spring",
            template_id=template_id,
            contact_list_id=contact_list_id,
            **fields,
        ),
    )


async def email(session, user_id, campaign_id, recruiter_id, *, opens=0, **fields) -> Email:
    values = {
        "email_type": "MAIN",
        "subject": "Hello",
        "status": "SENT",
        "tracking_id": str(uuid.uuid4()),
        "created_at": LONG_AGO,
        "sent_at": LONG_AGO,
        "is_opened": opens > 0,
        **fields,
    }
    row = await add(
        session,
        Email(user_id=user_id, campaign_id=campaign_id, recruiter_id=recruiter_id, **values),
    )
    for _ in range(opens):
        await add(session, EmailTracking(user_id=user_id, email_id=row.id, user_agent="test"))
    return row


async def sent_campaign(session, user_id, *, opens=0):
    """One campaign that has sent one email."""
    intro = await template(session, user_id)
    contacts, (recruiter,) = await contact_list(session, user_id)
    spring = await campaign(session, user_id, intro.id, contacts.id)
    sent = await email(session, user_id, spring.id, recruiter.id, opens=opens)
    return intro, contacts, recruiter, spring, sent
