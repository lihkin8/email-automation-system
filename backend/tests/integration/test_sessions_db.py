"""One database session per request, and the indexes the main queries need."""
import pytest

import seed
from app import database
from app.main import app
from app.services.auth_service import create_jwt


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method, url",
    [("get", "/auth/me"), ("get", "/api/analytics"), ("get", "/api/templates"), ("patch", "/api/users/settings")],
)
async def test_a_request_uses_one_session(
    anonymous_client, session_factory, session, user, monkeypatch, method, url
):
    await seed.sent_campaign(session, user.id)
    app.dependency_overrides.clear()  # The real dependency, on the test database.
    opened = []

    def counting_factory():
        opened.append(1)
        return session_factory()

    monkeypatch.setattr(database, "async_session", counting_factory)
    anonymous_client.cookies.set("session_token", create_jwt(user.id))
    kwargs = {"json": {"follow_up_days": 4}} if method == "patch" else {}

    response = await getattr(anonymous_client, method)(url, **kwargs)

    assert response.status_code == 200
    assert len(opened) == 1


def test_core_queries_are_indexed(migrated_database, sql):
    rows = sql("SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = 'public'")
    indexed = {(table, definition.split("(", 1)[1].rstrip(")")) for table, definition in rows}

    assert indexed >= {
        ("emails", "user_id, created_at"),
        ("emails", "recruiter_id"),
        ("email_tracking", "email_id"),
        ("recruiters", "user_id, contact_list_id"),
        ("campaigns", "user_id"),
        ("templates", "user_id"),
        ("contact_lists", "user_id"),
    }
