"""The engine's settings and the application's lifespan."""
from fastapi.testclient import TestClient

from app import dependencies
from app.config import Settings
from app.database import engine
from app.main import app
from app.middleware import UPLOAD_LIMITS


def test_sql_is_not_logged_unless_asked():
    assert Settings.model_fields["sql_echo"].default is False


def test_the_pool_checks_connections_and_stays_small():
    assert engine.pool._pre_ping is True
    assert engine.pool.size() <= 5


def test_the_job_queue_runs_for_the_life_of_the_app(monkeypatch):
    events = []

    class Jobs:
        async def start(self):
            events.append("start")

        async def stop(self):
            events.append("stop")

    monkeypatch.setattr(dependencies, "build_jobs", lambda *args: Jobs())
    dependencies.get_jobs.cache_clear()

    with TestClient(app):
        assert events == ["start"]

    assert events == ["start", "stop"]
    dependencies.get_jobs.cache_clear()


def test_internal_routes_are_not_in_the_api_schema():
    assert not [path for path in app.openapi()["paths"] if path.startswith("/internal")]


def test_json_routes_live_under_api_and_fixed_urls_stay_at_the_root():
    """/campaigns, /contacts and /templates are page URLs. The OAuth callback,
    pixels in sent emails and the tracker Worker need the root paths."""
    paths = set(app.openapi()["paths"])
    at_root = {path for path in paths if not path.startswith("/api/")}

    assert at_root == {
        "/auth/login",
        "/auth/callback",
        "/auth/me",
        "/auth/logout",
        "/track/{user_id}/{tracking_id}.gif",
        "/track/pixel",
        "/health",
    }
    assert {"/api/campaigns", "/api/contacts", "/api/templates", "/api/analytics"} <= paths


def test_an_unknown_api_path_is_a_json_404():
    response = TestClient(app).get("/api/nothing-here")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_every_upload_limit_names_a_real_route():
    """A limit for a path that does not exist limits nothing."""
    assert set(UPLOAD_LIMITS) <= set(app.openapi()["paths"])
